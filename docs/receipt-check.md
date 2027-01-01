# Require a GitSeed receipt on pull requests

GitSeed posts a signed [Governance Receipt](./concepts.md#governance-receipt) on each pull request it opens. This GitHub Action turns the receipt into a required check: a pull request can only be merged if its latest commit is the one that passed Review in GitSeed.

The check fails when:

- there is no receipt
- the receipt was changed, or was signed by a different GitSeed server
- commits were pushed after Review
- the pull request targets a different branch than the one it was reviewed for

It needs GitSeed 0.1.4 or later.

## Set it up

**1. Save your server's public key.** Get it from GitSeed:

```bash
curl -s https://gitseed.example.com/api/v1/receipts/public-key | jq -r .public_key_pem
```

In the GitHub repository, open **Settings → Secrets and variables → Actions → Variables** and save it as `GITSEED_RECEIPT_PUBLIC_KEY`. The key isn't secret, but only people you trust should be able to change it.

**2. Add the workflow** to the default branch as `.github/workflows/gitseed-receipt.yml`:

```yaml
name: GitSeed receipt

# Both triggers run the default branch's copy of this file, with permission to set
# statuses. Never check out or run code from the pull request here.
on:
  pull_request_target:
    types: [opened, reopened, synchronize, edited]
  issue_comment:
    types: [created, edited, deleted]

permissions:
  issues: read
  pull-requests: read
  statuses: write

jobs:
  receipt:
    # Must differ from the "GitSeed receipt" status, which is the one to require
    name: GitSeed receipt job
    runs-on: ubuntu-latest
    if: |
      github.event_name == 'pull_request_target'
      || (github.event.issue.pull_request != null
          && (contains(github.event.comment.body, 'gitseed-governance-receipt')
              || contains(github.event.changes.body.from, 'gitseed-governance-receipt')))
    concurrency:
      group: gitseed-receipt-${{ github.event.pull_request.number || github.event.issue.number }}
      cancel-in-progress: false
    steps:
      - uses: gitseed-dev/gitseed/.github/actions/verify-receipt@v0.1.4
        with:
          public-key: ${{ vars.GITSEED_RECEIPT_PUBLIC_KEY }}
```

> **Pinning by commit SHA (recommended):** Because `pull_request_target` runs with `statuses: write`, pin the action to the release tag's full 40-character commit SHA instead of a mutable tag. Look up the commit SHA for a release tag once it is published:
> ```bash
> git ls-remote https://github.com/gitseed-dev/gitseed 'refs/tags/v0.1.4^{}' refs/tags/v0.1.4
> ```
> Use the `refs/tags/v0.1.4^{}` SHA if present (annotated tag), otherwise the `refs/tags/v0.1.4` SHA, and write `uses: gitseed-dev/gitseed/.github/actions/verify-receipt@<commit-sha> # v0.1.4`.

**3. Require it.** In the branch protection rule or ruleset for your default branch, add **`GitSeed receipt`** as a required status check. Don't require `GitSeed receipt job`: that only says the check ran. The name appears in GitHub's list after the check has run once.

## Good to know

- **Pull requests people open themselves** have no receipt, so they fail. To let them through, set `gitseed-branches-only: "true"`. The check then only applies to branches that start with `gitseed/`, so anyone who can push a branch with another name can avoid it.
- **Timing:** GitSeed updates the receipt within about a minute of a review, an approval or a change being sent back. The check runs again each time.
- **What it proves:** this exact commit passed Review under the seed's policy. It doesn't wait for the final Merge approval, because GitSeed merges as soon as that is given. If the seed's policy has no Review stage, it covers the commit that the Merge run examined.
- **A failing receipt check never starts a repair run.** GitSeed shows it as the reason the pull request can't merge.
- **Changing the signing key:** save the old and new public keys in the variable, one after the other, until open pull requests have new receipts.
- **If someone deletes the receipt comment,** sync the pull request from the seed in GitSeed to post it again.

## GitLab, Bitbucket and other CI

There is no ready-made job for these yet. `gitseed receipt verify` does the same check on a receipt file, and exits with an error if it fails:

```bash
gitseed receipt verify receipt.json --offline --public-key-file gitseed.pem \
  --repository acme/api --commit "$COMMIT_SHA" --base main
```
