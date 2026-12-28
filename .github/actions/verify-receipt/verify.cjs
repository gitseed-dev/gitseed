// Sets the "GitSeed receipt" commit status on a pull request's latest commit.
//
// The receipt comes from a pull request comment, which anyone can write. Nothing in it is
// trusted until `gitseed receipt verify` has checked it against the pinned public key.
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
    return envelope?.receipt?.seed ? { json, receipt: envelope.receipt } : null
  } catch {
    return null
  }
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
  // Receipts for another branch say nothing about this pull request
  const candidates = comments
    .map((c) => extractReceipt(c.body))
    .filter((c) => c && c.receipt.seed.branch_name === pr.head.ref)
    .sort((a, b) => String(b.receipt.generated_at).localeCompare(String(a.receipt.generated_at)))
    .slice(0, MAX_CANDIDATES)
  if (!candidates.length) return { ok: false, detail: 'No receipt found on this pull request.' }

  const dir = fs.mkdtempSync(path.join(process.env.RUNNER_TEMP || os.tmpdir(), 'receipt-'))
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
}

async function run({ github, context, core, exec, verify = verifyWithCli }) {
  const { repo, payload } = context
  const number = payload.pull_request?.number ?? payload.issue.number
  const { data: pr } = await github.rest.pulls.get({ ...repo, pull_number: number })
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
