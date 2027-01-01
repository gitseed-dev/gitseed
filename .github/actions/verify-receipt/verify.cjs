// Sets the "GitSeed receipt" commit status on a pull request's latest commit.
//
// The receipt comes from a pull request comment, which anyone can write. Nothing in it is
// trusted until `gitseed receipt verify` has checked it against the pinned public key.
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')

const STATUS_CONTEXT = 'GitSeed receipt'
const MARKER = '<!-- gitseed-governance-receipt -->'
const MAX_CANDIDATES = 20

/** The signed JSON in a receipt comment, or null if there isn't any. */
function extractReceipt(body) {
  const text = (body || '').replace(/\r\n/g, '\n')
  if (!text.includes(MARKER)) return null
  const start = text.lastIndexOf('\n```json\n')
  const end = text.indexOf('\n```', start + 9)
  if (start === -1 || end === -1) return null
  try {
    const json = text.slice(start + 9, end)
    const envelope = JSON.parse(json)
    return envelope?.receipt?.seed ? { json, envelope, receipt: envelope.receipt } : null
  } catch {
    return null
  }
}

/** Extracts valid Ed25519 public key objects from one or more concatenated PEM blocks. */
function extractPublicKeys(pemText) {
  const blocks = String(pemText || '').match(/-----BEGIN PUBLIC KEY-----[\s\S]*?-----END PUBLIC KEY-----/g) || []
  const keys = []
  for (const block of blocks) {
    try {
      const key = crypto.createPublicKey(block)
      if (key.asymmetricKeyType === 'ed25519') keys.push(key)
    } catch {
      // Ignore malformed blocks; the CLI surfaces the detailed key error if none verify
    }
  }
  return keys
}

/** Computes the 16-hex SHA-256 key identifier from an Ed25519 public key object. */
function computePublicKeyId(key) {
  const spki = key.export({ format: 'der', type: 'spki' })
  const raw = spki.subarray(spki.length - 32)
  return crypto.createHash('sha256').update(raw).digest('hex').slice(0, 16)
}

/** Deterministic compact UTF-8 JSON matching Python `json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=False)`. */
function canonicalizeReceipt(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value)
  if (Array.isArray(value)) return `[${value.map((item) => canonicalizeReceipt(item === undefined ? null : item)).join(',')}]`
  const keys = Object.keys(value)
    .filter((k) => value[k] !== undefined)
    .sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
  return `{${keys.map((k) => `${JSON.stringify(k)}:${canonicalizeReceipt(value[k])}`).join(',')}}`
}

/** Returns the signed receipt payload if `envelope` verifies under any trusted Ed25519 key, else null. */
function verifyEnvelopeSignature(envelope, keys) {
  if (
    !keys.length
    || typeof envelope?.signature !== 'string'
    || !envelope?.receipt
    || typeof envelope.receipt !== 'object'
    || Array.isArray(envelope.receipt)
  ) {
    return null
  }
  if (envelope.algorithm != null && String(envelope.algorithm).trim() !== 'Ed25519') {
    return null
  }
  const expectedCanonical = canonicalizeReceipt(envelope.receipt)
  if (typeof envelope.canonical_json === 'string') {
    if (envelope.canonical_json !== expectedCanonical) return null
  } else if (envelope.canonical_json != null) {
    return null
  }
  const msg = Buffer.from(expectedCanonical, 'utf8')
  const sig = Buffer.from(envelope.signature.trim(), 'base64url')
  if (sig.length !== 64) return null
  const envKeyId = typeof envelope.key_id === 'string' ? envelope.key_id.trim() : ''
  for (const key of keys) {
    try {
      if (envKeyId && computePublicKeyId(key) !== envKeyId) continue
      if (crypto.verify(null, msg, key, sig)) return envelope.receipt
    } catch {
      // Try next trusted key
    }
  }
  return null
}

/** Parses ISO-8601 `generated_at` into epoch ms, or -Infinity when missing/invalid. */
function parseTimestamp(value) {
  if (typeof value !== 'string' || !value.trim()) return -Infinity
  const ms = Date.parse(value)
  return Number.isFinite(ms) ? ms : -Infinity
}

function compareByGeneratedAtDesc(a, b) {
  const diff = b.ts - a.ts
  if (diff !== 0) return diff
  return String(b.generatedAt || '').localeCompare(String(a.generatedAt || ''))
}

function normalizePrUrl(value) {
  if (typeof value !== 'string' || !value.trim()) return ''
  const trimmed = value.trim()
  try {
    const parsed = new URL(trimmed)
    return `${parsed.protocol.toLowerCase()}//${parsed.host.toLowerCase()}${parsed.pathname.replace(/\/+$/, '')}`
  } catch {
    return trimmed.replace(/\/+$/, '')
  }
}

function prRepoPrefix(normalizedUrl) {
  if (!normalizedUrl) return ''
  const stripped = normalizedUrl.replace(/\/(?:-\/)?(?:pull|pulls|merge_requests|pull-requests)\/\d+$/i, '')
  return stripped !== normalizedUrl ? stripped : ''
}

function isReceiptPrUrlCompatible(receipt, normalizedPrUrl, repoFullName) {
  if (!normalizedPrUrl) return true
  const recordedNorm = normalizePrUrl(receipt?.seed?.pr_url)
  if (!recordedNorm || recordedNorm === normalizedPrUrl) return true
  const repoClean = String(repoFullName || '').trim().toLowerCase()
  if (!repoClean) return false
  const recPrefix = prRepoPrefix(recordedNorm).toLowerCase()
  const expPrefix = prRepoPrefix(normalizedPrUrl).toLowerCase()
  const reviewed = receipt?.reviewed_commits
  if (!recPrefix || !expPrefix || recPrefix === expPrefix || !expPrefix.endsWith(`/${repoClean}`) || !Array.isArray(reviewed)) {
    return false
  }
  const reviewedRepos = new Set(
    reviewed
      .map((c) => (c && typeof c === 'object' ? String(c.repository || '').trim().toLowerCase() : ''))
      .filter(Boolean),
  )
  if (!reviewedRepos.has(repoClean)) return false
  for (const sib of reviewedRepos) {
    if (sib !== repoClean && recPrefix.endsWith(`/${sib}`)) return true
  }
  return false
}

/** Runs the CLI pinned to this action's own version, with dependencies from its lockfile. */
async function verifyWithCli({ exec, dir, file, keyFile, args }) {
  const project = path.resolve(__dirname, '../../..')
  const { stdout, stderr } = await exec.getExecOutput(
    'uv',
    ['run', '--frozen', '--no-dev', '--project', project, '--package', 'gitseed-cli', 'gitseed', '-o', 'json',
      'receipt', 'verify', file, '--offline', '--public-key-file', keyFile, ...args],
    { ignoreReturnCode: true, silent: true, env: { ...process.env, UV_PROJECT_ENVIRONMENT: path.join(dir, 'venv') } },
  )
  try {
    return JSON.parse(stdout)
  } catch {
    throw new Error(`gitseed receipt verify did not run: ${stderr.trim().slice(-500)}`)
  }
}

async function checkPullRequest({ github, repo, pr, exec, publicKey, branchesOnly, verify }) {
  if (branchesOnly && !pr.head.ref.startsWith('gitseed/')) return { ok: true, detail: 'Not a GitSeed branch.' }
  if (!publicKey.includes('BEGIN PUBLIC KEY')) return { ok: false, detail: 'No public key is set for this repository.' }

  const comments = await github.paginate(github.rest.issues.listComments, { ...repo, issue_number: pr.number, per_page: 100 })
  const extracted = comments.map((c) => extractReceipt(c.body)).filter(Boolean)
  const trustedKeys = extractPublicKeys(publicKey)

  // Verify signatures before ranking/truncating so unsigned comment floods cannot eclipse genuine receipts.
  const repoFullName = `${repo.owner}/${repo.repo}`
  const prUrl = typeof pr.html_url === 'string' && pr.html_url.trim() ? pr.html_url.trim() : ''
  const normalizedPrUrl = normalizePrUrl(prUrl)
  const seenSignatures = new Set()
  const verifiedCandidates = []
  const mismatchedPrCandidates = []
  const unverifiedCandidates = []
  for (const item of extracted) {
    const signed = verifyEnvelopeSignature(item.envelope, trustedKeys)
    if (signed) {
      if (signed?.seed?.branch_name === pr.head.ref && !seenSignatures.has(item.envelope.signature)) {
        seenSignatures.add(item.envelope.signature)
        const candidate = {
          json: item.json,
          ts: parseTimestamp(signed.generated_at),
          generatedAt: signed.generated_at,
        }
        if (!isReceiptPrUrlCompatible(signed, normalizedPrUrl, repoFullName)) {
          mismatchedPrCandidates.push(candidate)
        } else {
          verifiedCandidates.push(candidate)
        }
      }
      continue
    }
    if (item.receipt?.seed?.branch_name === pr.head.ref) {
      unverifiedCandidates.push({
        json: item.json,
        ts: parseTimestamp(item.receipt.generated_at),
        generatedAt: item.receipt.generated_at,
      })
    }
  }

  verifiedCandidates.sort(compareByGeneratedAtDesc)
  mismatchedPrCandidates.sort(compareByGeneratedAtDesc)
  unverifiedCandidates.sort(compareByGeneratedAtDesc)
  const rankedSigned = verifiedCandidates.length ? verifiedCandidates : mismatchedPrCandidates
  const candidates = (rankedSigned.length ? rankedSigned : unverifiedCandidates).slice(0, MAX_CANDIDATES)
  if (!candidates.length) return { ok: false, detail: 'No receipt found on this pull request.' }

  const dir = fs.mkdtempSync(path.join(process.env.RUNNER_TEMP || os.tmpdir(), 'receipt-'))
  try {
    const keyFile = path.join(dir, 'public-key.pem')
    fs.writeFileSync(keyFile, publicKey)
    const args = [
      '--repository', `${repo.owner}/${repo.repo}`,
      '--commit', pr.head.sha,
      '--base', pr.base.ref,
      ...(prUrl ? ['--pr-url', prUrl] : []),
    ]
    let invalid
    for (const [i, { json }] of candidates.entries()) {
      const file = path.join(dir, `receipt-${i}.json`)
      fs.writeFileSync(file, json)
      const result = await verify({ exec, dir, file, keyFile, args })
      // The newest genuine receipt decides, so an older one can't be posted again to override it
      if (result.signature_valid) return { ok: result.valid, detail: result.detail }
      invalid ??= result.detail
    }
    return { ok: false, detail: invalid }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true })
  }
}

async function run({ github, context, core, exec, verify = verifyWithCli }) {
  const { repo, payload } = context
  const number = payload.pull_request?.number ?? payload.issue?.number
  if (!number) return core.info('Event is not associated with a pull request; nothing to check.')
  let pr
  try {
    ;({ data: pr } = await github.rest.pulls.get({ ...repo, pull_number: number }))
  } catch (error) {
    if (error?.status === 404 && !payload.pull_request && !payload.issue?.pull_request) {
      return core.info(`Issue #${number} is not a pull request; nothing to check.`)
    }
    throw error
  }
  if (pr.state !== 'open') return core.info(`Pull request #${number} is ${pr.state}; nothing to check.`)

  let state
  let detail
  try {
    const result = await checkPullRequest({
      github, repo, pr, exec, verify,
      publicKey: process.env.PUBLIC_KEY || '',
      branchesOnly: process.env.GITSEED_BRANCHES_ONLY === 'true',
    })
    state = result.ok ? 'success' : 'failure'
    detail = result.detail
  } catch (error) {
    state = 'error'
    detail = 'The receipt check could not run. See the workflow log.'
    core.warning(error.stack || String(error))
  }
  core.info(`${state}: ${detail}`)
  await github.rest.repos.createCommitStatus({
    ...repo,
    sha: pr.head.sha,
    state,
    context: STATUS_CONTEXT,
    description: detail.slice(0, 140),
    target_url: `${context.serverUrl}/${repo.owner}/${repo.repo}/actions/runs/${context.runId}`,
  })
}

module.exports = { run, extractReceipt, STATUS_CONTEXT, MARKER }
