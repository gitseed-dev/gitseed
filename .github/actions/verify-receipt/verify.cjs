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

/** Structural equality for JSON values so tampered `receipt` objects can't hitchhike on signed JSON. */
function deepEqual(a, b) {
  if (a === b) return true
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false
  if (Array.isArray(a) !== Array.isArray(b)) return false
  if (Array.isArray(a)) {
    if (a.length !== b.length) return false
    for (let i = 0; i < a.length; i++) {
      if (!deepEqual(a[i], b[i])) return false
    }
    return true
  }
  const keysA = Object.keys(a)
  const keysB = Object.keys(b)
  if (keysA.length !== keysB.length) return false
  for (const k of keysA) {
    if (!Object.prototype.hasOwnProperty.call(b, k) || !deepEqual(a[k], b[k])) return false
  }
  return true
}

/** Returns the signed receipt payload if `envelope` verifies under any trusted Ed25519 key, else null. */
function verifyEnvelopeSignature(envelope, keys) {
  if (!keys.length || typeof envelope?.canonical_json !== 'string' || typeof envelope?.signature !== 'string') {
    return null
  }
  let signedReceipt
  try {
    signedReceipt = JSON.parse(envelope.canonical_json)
  } catch {
    return null
  }
  if (!deepEqual(envelope.receipt, signedReceipt)) return null
  const msg = Buffer.from(envelope.canonical_json, 'utf8')
  const sig = Buffer.from(envelope.signature, 'base64url')
  if (sig.length !== 64) return null
  for (const key of keys) {
    try {
      if (crypto.verify(null, msg, key, sig)) return signedReceipt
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
  const seenSignatures = new Set()
  const verifiedCandidates = []
  const unverifiedCandidates = []
  for (const item of extracted) {
    const signed = verifyEnvelopeSignature(item.envelope, trustedKeys)
    if (signed) {
      if (signed?.seed?.branch_name === pr.head.ref && !seenSignatures.has(item.envelope.signature)) {
        seenSignatures.add(item.envelope.signature)
        verifiedCandidates.push({
          json: item.json,
          ts: parseTimestamp(signed.generated_at),
          generatedAt: signed.generated_at,
        })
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
  unverifiedCandidates.sort(compareByGeneratedAtDesc)
  const candidates = (verifiedCandidates.length ? verifiedCandidates : unverifiedCandidates).slice(0, MAX_CANDIDATES)
  if (!candidates.length) return { ok: false, detail: 'No receipt found on this pull request.' }

  const dir = fs.mkdtempSync(path.join(process.env.RUNNER_TEMP || os.tmpdir(), 'receipt-'))
  try {
    const keyFile = path.join(dir, 'public-key.pem')
    fs.writeFileSync(keyFile, publicKey)
    const args = ['--repository', `${repo.owner}/${repo.repo}`, '--commit', pr.head.sha, '--base', pr.base.ref]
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
