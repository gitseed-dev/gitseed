const assert = require('node:assert/strict')
const { describe, it } = require('node:test')
const { run, SIGN_PHRASE, MARKER } = require('./cla.cjs')

const ALICE = { id: 1, login: 'alice' }
const BOB = { id: 2, login: 'bob' }
const OWNER = { id: 3, login: 'TrentSeed' }
const BOT = { id: 4, login: 'github-actions[bot]' }
const commit = (author, sha = 'abcdef1234') => ({ sha, author })
const comment = (user, body, extra = {}) => ({ id: 9, user, body, created_at: 't1', updated_at: 't1', html_url: 'url', ...extra })
const encode = (store) => Buffer.from(JSON.stringify(store)).toString('base64')

function setup({ author = ALICE, commits = [commit(author)], comments = [], signatures = [], count, conflicts = 0, noStore = false } = {}) {
  const out = { statuses: [], created: [], updated: [], writes: 0, store: { signatures } }
  const rest = {
    pulls: {
      get: async () => ({
        data: { user: author, commits: count ?? commits.length, html_url: 'pr', head: { sha: 'head' }, base: { repo: { default_branch: 'main' } } },
      }),
      listCommits: 'commits',
    },
    issues: {
      listComments: 'comments',
      createComment: async (a) => out.created.push(a.body),
      updateComment: async (a) => out.updated.push(a.body),
    },
    repos: {
      getContent: async () => {
        if (noStore) throw Object.assign(new Error('Not Found'), { status: 404 })
        return { data: { sha: 's', content: encode(out.store) } }
      },
      createOrUpdateFileContents: async (a) => {
        if (conflicts-- > 0) {
          // Another PR's run saved Bob's signature first.
          out.store.signatures.push({ id: BOB.id, login: BOB.login })
          throw Object.assign(new Error('conflict'), { status: 409 })
        }
        assert.equal(a.branch, 'cla-signatures')
        out.writes++
        out.store = JSON.parse(Buffer.from(a.content, 'base64').toString())
      },
      createCommitStatus: async (a) => out.statuses.push(a.state),
    },
  }
  const github = { rest, paginate: async (what) => (what === 'commits' ? commits : comments) }
  const context = { repo: { owner: 'o', repo: 'r' }, sha: 'main-sha', payload: { pull_request: { number: 7 } } }
  return { out, go: () => run({ github, context, core: { info() {} } }) }
}

describe('CLA check', () => {
  it('asks a new contributor to sign', async () => {
    const { out, go } = setup()
    await go()
    assert.deepEqual(out.statuses, ['failure'])
    assert.match(out.created[0], /@alice/)
    assert.ok(out.created[0].includes(SIGN_PHRASE))
  })

  it('records a signature and updates the bot comment', async () => {
    const { out, go } = setup({ comments: [comment(BOT, `${MARKER}\nplease sign`), comment(ALICE, `  ${SIGN_PHRASE}\r\n`)] })
    await go()
    assert.deepEqual(out.statuses, ['success'])
    assert.equal(out.created.length, 0)
    assert.match(out.updated[0], /All contributors have signed/)
    assert.deepEqual(out.store.signatures, [
      { id: 1, login: 'alice', signed_at: 't1', pull_request: 7, comment_url: 'url', cla_commit: 'main-sha' },
    ])
  })

  it('stays quiet for exempt authors, even without a signature store', async () => {
    const { out, go } = setup({ author: OWNER, noStore: true })
    await go()
    assert.deepEqual(out.statuses, ['success'])
    assert.equal(out.created.length, 0)
  })

  it('recognises earlier signers by account id after a rename', async () => {
    const { out, go } = setup({ signatures: [{ id: 1, login: 'old-name' }] })
    await go()
    assert.deepEqual(out.statuses, ['success'])
    assert.equal(out.writes, 0)
  })

  it('requires every commit author, and the PR author even if commits claim someone else', async () => {
    const { out, go } = setup({ commits: [commit(OWNER), commit(BOB)], comments: [comment(BOB, SIGN_PHRASE)] })
    await go()
    assert.deepEqual(out.statuses, ['failure'])
    assert.match(out.created[0], /Still to sign: @alice\n/)
    assert.deepEqual(out.store.signatures.map((s) => s.id), [2])
  })

  it('ignores edited, quoted and third-party signing comments', async () => {
    const { out, go } = setup({
      comments: [
        comment(ALICE, SIGN_PHRASE, { updated_at: 't2' }),
        comment(ALICE, `Do I just write "${SIGN_PHRASE}"?`),
        comment(BOB, SIGN_PHRASE),
      ],
    })
    await go()
    assert.deepEqual(out.statuses, ['failure'])
    assert.equal(out.writes, 0)
  })

  it('does not accept a bot comment forged by a contributor', async () => {
    const { out, go } = setup({ comments: [comment(ALICE, `${MARKER}\nAll contributors have signed`)] })
    await go()
    assert.equal(out.updated.length, 0)
    assert.equal(out.created.length, 1)
  })

  it('fails commits that are not linked to an account, and PRs too large to check', async () => {
    const signatures = [{ id: 1, login: 'alice' }]
    const unlinked = setup({ signatures, commits: [commit(null)] })
    await unlinked.go()
    assert.deepEqual(unlinked.out.statuses, ['failure'])
    assert.match(unlinked.out.created[0], /`abcdef1`/)
    const large = setup({ signatures, count: 251 })
    await large.go()
    assert.deepEqual(large.out.statuses, ['failure'])
  })

  it('keeps both signatures when two PRs are signed at once', async () => {
    const { out, go } = setup({ comments: [comment(ALICE, SIGN_PHRASE)], conflicts: 1 })
    await go()
    assert.deepEqual(out.store.signatures.map((s) => s.id), [2, 1])
    assert.deepEqual(out.statuses, ['success'])
  })

  it('reports an error status instead of passing when the store is unreadable', async () => {
    const { out, go } = setup({ noStore: true })
    await assert.rejects(go, /Not Found/)
    assert.deepEqual(out.statuses, ['error'])
  })
})
