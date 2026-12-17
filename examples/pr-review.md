# pr-review instructions for <team or repo>

<!--
Copy to one of:
  ~/.claude/pr-review.md        just for you
  <repo>/.claude/pr-review.md   for everyone reviewing that repo (read from the base branch)
  anywhere, listed in "instructions" in ~/.claude/pr-review.json, e.g. a file in a shared team repo
Delete the sections you don't need. Plain prose works; the skill reads it as guidance.
-->

## Context

What the product does and what "wrong" costs here, in a few lines. Reviewers rank findings with this.
Example: We build a payments API. A wrong amount, a double charge or a leaked card number is high severity; a misleading log line is low.

## Repos and bots

- GitHub org: `acme`. Shared libraries live in `acme/platform-libs`; cite files there when relevant.
- Threads from `some-review-bot[bot]` count as existing reviews; don't repeat them.

## Also flag

- Money handled as floats instead of integer cents.
- New endpoints without an authorization check.
- Database migrations that lock large tables.

## Don't flag

- Our logging style (`log.Infof` with `%v`) — it's repo-wide.

## Comment style

- Cite the ticket the PR claims to fix when the code doesn't match it.
- Paste one or two real comments you liked here; they're the best style guide.

## Local checks

- Go: `make lint test` on the changed packages.
- Frontend: `pnpm lint && pnpm test --changed`.

## Defaults

- Always ask before posting inline comments on repos outside `acme`.
- Fix loop: local only, never push.

## Hands off

- Don't review or touch PRs labelled `do-not-review`.
