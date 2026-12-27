// Contributor License Agreement check, run by .github/workflows/cla.yml.
//
// Every run re-reads the PR's commits and comments, so a missed or cancelled run
// is repaired by the next one (or by commenting `recheck`). PR content is only
// ever read through the API; it is never checked out or executed.

const SIGN_PHRASE = 'I have read the CLA Document and I hereby sign the CLA'
const BRANCH = 'cla-signatures'
const PATH = 'signatures/cla.json'
const STATUS_CONTEXT = 'CLA'
const MARKER = '<!-- gitseed-cla -->'
const BOT_LOGIN = 'github-actions[bot]'
const EXEMPT = new Set(['trentseed', 'dependabot[bot]', 'renovate[bot]', BOT_LOGIN])
const MAX_COMMITS = 250 // GitHub lists at most this many commits per PR
const MAX_ATTEMPTS = 5

const normalize = (text) => (text || '').trim().replace(/\s+/g, ' ').toLowerCase()
const isSignature = (text) => normalize(text) === normalize(SIGN_PHRASE)
const isExempt = (user) => EXEMPT.has(user.login.toLowerCase())

/** Everyone who must sign: the PR author plus each commit author. */
function findContributors(pr, commits) {
  const required = new Map()
  const unlinked = []
  if (!isExempt(pr.user)) required.set(pr.user.id, pr.user.login)
  for (const commit of commits) {
    // `author` is null when the commit email isn't linked to a GitHub account.
    if (!commit.author?.id) unlinked.push(commit.sha.slice(0, 7))
    else if (!isExempt(commit.author)) required.set(commit.author.id, commit.author.login)
  }
  return { required, unlinked }
}

/** Unedited signing comments by required contributors. Maintainers can edit others' comments, so edits don't count. */
function findNewSignatures(comments, required, signedIds) {
  const found = new Map()
  for (const c of comments) {
    if (!c.user || !required.has(c.user.id) || signedIds.has(c.user.id) || found.has(c.user.id)) continue
    if (isSignature(c.body) && c.created_at === c.updated_at) found.set(c.user.id, c)
  }
  return [...found.values()]
}

async function readStore(github, repo) {
  const { data } = await github.rest.repos.getContent({ ...repo, path: PATH, ref: BRANCH })
  const store = JSON.parse(Buffer.from(data.content, 'base64').toString('utf8'))
  if (!Array.isArray(store.signatures)) throw new Error(`${PATH} has no "signatures" list`)
  return { store, sha: data.sha }
}

/** Appends signatures, re-reading and retrying if another PR's run wrote first. Returns all signed user ids. */
async function saveSignatures(github, repo, entries) {
  for (let attempt = 1; ; attempt++) {
    const { store, sha } = await readStore(github, repo)
    const ids = new Set(store.signatures.map((s) => s.id))
    const added = entries.filter((e) => !ids.has(e.id))
    if (!added.length) return ids
    store.signatures.push(...added)
    try {
      await github.rest.repos.createOrUpdateFileContents({
        ...repo,
        path: PATH,
        branch: BRANCH,
        sha,
        message: `chore(cla): ${added.map((e) => e.login).join(', ')} signed in #${added[0].pull_request}`,
        content: Buffer.from(`${JSON.stringify(store, null, 2)}\n`).toString('base64'),
      })
      return new Set(store.signatures.map((s) => s.id))
    } catch (err) {
      if (err.status !== 409 || attempt >= MAX_ATTEMPTS) throw err
    }
  }
}

function buildComment({ unsigned, unlinked, tooMany, claUrl }) {
  if (!unsigned.length && !unlinked.length && !tooMany) {
    return `${MARKER}\nAll contributors have signed the CLA. Thank you! 🌱`
  }
  const parts = [MARKER]
  if (unsigned.length) {
    parts.push(
      `Thanks for your contribution! Before we can merge it, please read the [GitSeed Contributor License Agreement](${claUrl}). You keep the copyright to your work; the CLA lets the project ship it under Apache-2.0 and future editions.`,
      `Still to sign: ${unsigned.map((login) => `@${login}`).join(', ')}`,
      'To sign, reply to this PR with the exact comment below. You only need to do this once.',
      `\`\`\`\n${SIGN_PHRASE}\n\`\`\``
    )
  }
  if (unlinked.length) {
    parts.push(
      `These commits use an email address that isn't linked to a GitHub account: ${unlinked.map((s) => `\`${s}\``).join(', ')}. Please [add the email to your account](https://docs.github.com/account-and-profile/setting-up-and-managing-your-personal-account-on-github/managing-email-preferences/adding-an-email-address-to-your-github-account) or change the commit author, then comment \`recheck\`.`
    )
  }
  if (tooMany) {
    parts.push(`This PR has more than ${MAX_COMMITS} commits, so its authors can't all be checked. Please squash or split it.`)
  }
  return parts.join('\n\n')
}

async function run({ github, context, core }) {
  const repo = context.repo
  const number = context.payload.pull_request?.number ?? context.payload.issue.number
  const { data: pr } = await github.rest.pulls.get({ ...repo, pull_number: number })
  const setStatus = (state, description) =>
    github.rest.repos.createCommitStatus({
      ...repo,
      sha: pr.head.sha,
      context: STATUS_CONTEXT,
      state,
      description,
      target_url: pr.html_url,
    })

  try {
    const commits = await github.paginate(github.rest.pulls.listCommits, { ...repo, pull_number: number, per_page: 100 })
    const comments = await github.paginate(github.rest.issues.listComments, { ...repo, issue_number: number, per_page: 100 })
    const { required, unlinked } = findContributors(pr, commits)
    const tooMany = pr.commits > MAX_COMMITS

    let signedIds = new Set()
    if (required.size) {
      signedIds = new Set((await readStore(github, repo)).store.signatures.map((s) => s.id))
      const fresh = findNewSignatures(comments, required, signedIds)
      if (fresh.length) {
        signedIds = await saveSignatures(
          github,
          repo,
          fresh.map((c) => ({
            id: c.user.id,
            login: c.user.login,
            signed_at: c.created_at,
            pull_request: number,
            comment_url: c.html_url,
            // Default-branch commit, identifying the CLA.md text in force.
            cla_commit: context.sha,
          }))
        )
      }
    }

    const unsigned = [...required].filter(([id]) => !signedIds.has(id)).map(([, login]) => login)
    const passed = !unsigned.length && !unlinked.length && !tooMany

    const claUrl = `https://github.com/${repo.owner}/${repo.repo}/blob/${pr.base.repo.default_branch}/CLA.md`
    const body = buildComment({ unsigned, unlinked, tooMany, claUrl })
    const existing = comments.find((c) => c.user?.login === BOT_LOGIN && c.body?.startsWith(MARKER))
    if (existing) {
      if (existing.body !== body) await github.rest.issues.updateComment({ ...repo, comment_id: existing.id, body })
    } else if (!passed) {
      // Stay quiet on PRs that never needed a signature.
      await github.rest.issues.createComment({ ...repo, issue_number: number, body })
    }

    await setStatus(passed ? 'success' : 'failure', passed ? 'CLA signed or not required' : 'CLA signature needed; see the PR comment')
    core.info(passed ? 'CLA satisfied' : `Waiting on: ${[...unsigned, ...unlinked].join(', ') || 'commit limit'}`)
  } catch (err) {
    await setStatus('error', 'CLA check failed to run; comment "recheck" to retry')
    throw err
  }
}

module.exports = { run, readStore, saveSignatures, SIGN_PHRASE, MARKER, MAX_COMMITS }
