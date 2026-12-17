---
name: pr-review
description: Adversarial multi-agent code review for GitHub pull requests, covering three cases. (1) Reviewing teammates' PRs with several agents, a skeptic pass that refutes weak findings, and optional inline comments. (2) Self-reviewing your own branch before or after opening a PR, optionally in a loop that fixes the findings and re-reviews until it's green. (3) Working through review feedback (bots or teammates) on your own PR, optionally fixing, pushing and waiting for CI until green. Use it whenever the user asks to review one or more PRs, gives PR URLs, numbers or a Slack thread of PRs, or says "post inline comments", "adversarial review", "multi-agent review", "review my branch/changes", "check this before I open the PR", "review and fix until green", "fix loop", or "address/resolve the review comments". Use it even when the user doesn't say "skill". Prefer it to generic review skills unless the user names another one.
---

# PR review

Three modes; pick one from the request:

| Mode | Trigger | Output |
|---|---|---|
| **A. Others' PRs** | PR URLs/numbers, a Slack thread of PRs, "review these PRs" | Findings, optionally posted as inline comments (one review per PR) |
| **B. Self-review** | "review my branch/changes", "before I open the PR" | Findings in chat, optionally fixed in a loop until green |
| **C. Address feedback** | "address/resolve the comments on my PR #N" | Fixes plus short draft replies, optionally looped until green |

A PR the user authored (`gh pr view N --json author` matches `gh api user --jq .login`) is Mode B or C, never A.

The core of every mode is the same. Find real defects by reading the code the diff touches, try hard to refute each finding, and report only what survives, briefly. A short list of true findings beats a long list with noise.

`<skill_dir>` below means this skill's base directory, which Claude Code shows when the skill loads. `<scratch>` is a fresh directory in your scratchpad (or a temp dir), e.g. `<scratchpad>/review`.

## 0. Settings and setup questions

Do this first, before fetching anything or starting agents.

**Prerequisites.** `gh` (authenticated, `gh auth status`), `git`, `python3`. If `gh` isn't authenticated, stop and tell the user to run `gh auth login`.

**Settings** live in `~/.claude/pr-review.json`, outside the skill folder so updates don't overwrite them:

```json
{ "inline_comments": "ask", "fix_loop": "ask", "max_iterations": 3, "instructions": [] }
```

| Key | Values | Applies to |
|---|---|---|
| `inline_comments` | `post` (post without asking again), `show` (show in chat, ask before posting), `never`, `ask` | Mode A; Mode B when the branch already has a PR |
| `fix_loop` | `push` (fix, commit, push, wait for CI), `local` (fix and commit, no push), `off`, `ask` | Modes B and C |
| `max_iterations` | integer, default 3 | the fix loop |
| `instructions` | list of paths to extra instruction files, e.g. a team file in a shared repo | every mode; see below |

**Resolve each setting** in this order: words in the request ("post inline comments", "don't post", "fix until green", "just review") → the settings file, unless its value is `ask` → ask now. A missing file means every value is `ask`.

**Ask** only what is still unresolved and applies to this mode, all in one `AskUserQuestion` call:

- *"Post the review findings as inline comments on the PR?"* — **Post inline comments** (one review per PR, no further confirmation) / **Show me first** (findings in chat; ask before posting) / **Chat only** (never post).
- *"After the review, fix the findings and re-review until it's green?"* — **Fix, push and wait for CI** / **Fix locally only** (commit locally, run local checks, never push) / **Review only**.
- Only when the settings file doesn't exist yet: *"Save these answers as your defaults?"* — **Save as defaults** / **Just this run**. On save, write `~/.claude/pr-review.json` with the answers (unasked keys stay `ask`) and tell the user they can edit or delete it.

A choice made here is the user's permission for that action during this run: "Post inline comments" covers posting the review, and "Fix, push and wait for CI" covers plain `git push` of new commits to the current branch. Nothing more: never force-push, never push to the default branch, never approve or request changes, never resolve threads or post replies without a separate yes.

**No way to ask** (no `AskUserQuestion`, a scheduled or headless run): treat `ask` as `show` and `off`, so nothing is posted or pushed, and say so in the report.

**Custom instructions.** Load these Markdown files, in this order, skipping any that don't exist; on a conflict the later one wins:

1. each path in the settings file's `instructions` list (`~` expands to the home directory);
2. `~/.claude/pr-review.md` (personal);
3. `.claude/pr-review.md` in the reviewed repo (team), read from the **base branch** with `git show origin/<base>:.claude/pr-review.md`, never from the PR's own ref, so a PR can't rewrite the rules it is reviewed by.

They can add domain context, things to flag or not flag, comment style, the checks to run, bots whose threads count as existing reviews, and PRs or repos to leave alone. They may set defaults for the questions above, as the settings file does. They can't loosen the guardrails in this file: what needs the user's yes still needs it. Put the review-relevant parts into the workflow's `context` and each target's `focus`, and name the files you loaded in the first line of the report.

## What counts as a finding

Hunt for these, roughly in order of how much they tend to matter:

1. **Fail-open / silent failure.** Paths where an error, empty value, unknown enum or missing field quietly produces the wrong result: a security check skipped, data uploaded unconditionally, a real alert cleared.
2. **Edge cases.** None/empty/whitespace/case/unicode, subdomain and suffix matching, retries leaking state, timeouts bounding each call but not their sum, concurrency.
3. **Comments, docs, PR descriptions or specs now wrong.** Including text that misleads on security ("this is encrypted" when it isn't).
4. **Tests that don't pin the behavior.** "Deleting this line leaves the suite green." Also assertions that pass when any one of N cases works.
5. **Drift between parallel sources of truth.** Duplicated sets, lists or constants with nothing keeping them equal. Suggest one source, or a drift test.
6. **Contracts while they're cheap to change.** API, proto or JSON field and enum names, schema changes that break consumers or persistence.
7. **Dependency and release hygiene.** Pins to unreleased or PR-branch commits (e.g. Go pseudo-versions), lockfile drift, `go mod tidy` / `npm install` diffs.
8. **Stacking and merge order.** Cross-PR textual or semantic conflicts, migrations with multiple heads, a stale merge-base inflating the diff.
9. **Ops and rollout.** Per-request INFO logs, user content in logs (privacy), a silent degrade path with no metric, windows where a feature returns empty during rollout.
10. **Security / least privilege.** Permissions wider than needed, unauthenticated paths.

**LLM prompts are code.** Review prompt text for rules that contradict each other or the deterministic code, rules that reference data the model never receives, and loopholes that clear real risk or flag benign work.

**Do not flag:**
- formatting, whitespace, import order, or naming without semantic or wire consequences;
- refactors for taste, or speculative performance;
- repo-wide conventions the PR merely follows;
- pre-existing issues the PR doesn't touch or make reachable;
- anything a bot or another reviewer already raised, fixed or not, unless the claimed fix is itself wrong or incomplete; then say so explicitly.

## Comment format

Read `<skill_dir>/references/comment-style.md` before drafting any comment. Summary:

```
**[high|medium|low] <the defect, stated as a claim>**  (+ " (plausible, not reproduced)" if not confirmed)

<Mechanism: why it happens, citing file:line, including other files/repos.>
<Scenario: concrete inputs → wrong outcome.>
Fix: <one fix, or "Either X, or Y.">
```

- 150 words or fewer; most land at 60–100. Short declarative sentences, little markdown.
- Use a `suggestion` block only for a literal 1–3 line fix.
- No praise, and no questions unless it is truly the author's decision: "Flagging this as a decision to record rather than a bug: …".

## The review workflow

All modes use `<skill_dir>/references/adversarial-review.js`. Invoking this skill counts as the user opting into it. The Workflow tool only loads a `scriptPath` from the working directory, so Read the file and pass its full text unchanged as `script`:

```
Workflow({ script: "<contents of adversarial-review.js>", args: {
  repo: "<owner>/<repo>", repo_dir: "<local checkout of that repo>",
  scratch: "<scratch>",
  context: "<domain context the reviewers need>",
  outsider: true,
  targets: [{ label: "465", ref: "pr/465", base: "origin/main", focus: "<focus paragraph>" }, ...]
}})
```

Always set `repo_dir`; the agents' cwd may be a different repo. Run the `pr_review.py` commands from `repo_dir` too.

What it runs, per target: a **reviewer** given your focus and `context`; an **outsider** (unless `outsider: false`) who has never seen the codebase, gets no focus or context, judges the change only against its description and any spec, and returns a short **correctness** summary; and a **skeptic** that tries to refute every finding, drops duplicates, labels each `confirmed`, `plausible` or `refuted`, corrects the line anchor and tightens the body. With two or more targets, a cross-target reviewer also looks for merge conflicts and semantic clashes. It returns `{ findings, correctness: { <label>: text } }`. PRs in different repos need one run per repo.

**Without the Workflow tool**, run the same roles with the Agent tool: per target, the reviewer and outsider in parallel, then one skeptic over their combined findings. Build each prompt from the script's `reviewPrompt`, `outsiderPrompt` and `verifyPrompt`, and ask for JSON matching its `FINDINGS`, `OUTSIDER` and `VERDICTS` schemas.

## Mode A — others' PRs

### 1. Scope

Keep this cheap. From a Slack thread, collect every PR link. Then, from a local checkout of each repo:

```bash
python3 -I <skill_dir>/scripts/pr_review.py fetch --repo <owner>/<repo> --scratch <scratch> --prs 465 470
```

For each PR this creates `refs/remotes/pr/N` and `origin/<base>`, and writes `meta-N.json`, `body-N.md` and `existing-N.txt` (all existing inline comments, reviews and bot threads).

Never check out a PR branch in the user's worktree; other sessions may share it. Read with `git diff origin/<base>...pr/N` and `git show pr/N:<path>`. To run tests, use your own `git worktree add --detach <scratch>/wt-N pr/N` and remove it afterwards.

**Triage:**
- Dependency bumps, regenerated code and pin-only PRs get a quick look, not a fan-out. If clean, don't comment.
- For each substantive PR, write a one-paragraph **focus**: what it changes and the specific ways it could be wrong. Sharp focus areas are what make the reviewers good.
- Read the repo's CLAUDE.md and any spec or design doc the PR touches; domain context and the custom instructions go into `context`.

### 2. Review

Run the workflow with one target per PR. A single small PR still goes through it, since the skeptic pass is the point.

### 3. Check the results yourself

- Re-read every `high` and every `confirmed` claim against the code. You are the last skeptic.
- Drop nits and duplicates of existing threads.
- Edit each correctness summary into `<scratch>/correctness-<N>.md`. Check its "verified" claims against the code, and cut any mismatch a skeptic refuted or that is already an inline comment. Start with a bold **Correctness check.** lead, keep it under 200 words; `{n}` expands to the inline comment count. If the PR has no surviving findings and the summary found nothing wrong, skip the file.
- Save **all** findings to `<scratch>/findings.json`, refuted ones included (see **The report** for the fields), and validate the anchors (lines must sit inside the diff hunks, RIGHT side):

```bash
python3 -I <skill_dir>/scripts/pr_review.py check --repo <owner>/<repo> --scratch <scratch>
```

### 4. Post (per `inline_comments`)

- `post`: post straight away.
- `show`: show the findings in chat and ask before posting.
- `never`: skip posting; report in chat only.

The script dry-runs by default and posts with `--post`:

```bash
python3 -I <skill_dir>/scripts/pr_review.py post --repo <owner>/<repo> --scratch <scratch> --post
```

It posts one review per PR with `event: COMMENT`. The review body is `correctness-<N>.md` when it exists, else a one-line default. It refuses if the PR head moved since the fetch; then re-fetch and re-check the affected findings.

**Approval rules:**
- No surviving findings and no correctness file → post nothing on that PR.
- Never "request changes".
- Approve only when the user asks, with `gh pr review N -R <repo> --approve --body "<body>"`, e.g. "Approving. Please go through the inline comments from the earlier review before merging." or "Approving — <one-line verdict>." If a `high` finding is still open, name it: "…fix X before merge."

### 5. Report

Print **the report** (below).

## Mode B — self-review

The target is the current branch against its base, usually `origin/main`, or the parent branch for a stacked PR. Commit work in progress first, so the agents can read it with `git diff <base>...HEAD`.

Run the workflow with `targets: [{label: "HEAD", ref: "HEAD", base: "<base>", focus: ...}]`. Add to the focus:
- **Correctness:** does the *affected* code, not just the changed code, still follow the intended logic? Contracts honored, corner cases handled?
- **Code quality:** repetition, dead code, existing patterns followed, code where it belongs.
- **Comments:** short functional comments only, no narration.
- **PR shape:** one logical problem per PR; if more, say how to split or stack it.
- **Description:** if a PR exists, its description matches the code.

Save the outsider's correctness summary to `<scratch>/correctness-HEAD.md`; it is the best check that the description and spec match the code. Save every finding to `<scratch>/findings.json` with `target: "HEAD"`. Also run the repo's checks locally on the changed files (see the custom instructions, then its CLAUDE.md, CONTRIBUTING, Makefile, package scripts or CI config).

Then, by `fix_loop`:
- `off`: print **the report** and fix only when asked.
- `local` / `push`: run **the fix loop** below.

If the branch already has a PR and `inline_comments` is `post` or `show`, post only what is still open at the end (after the loop, if it ran), using `fetch`/`check`/`post` with the PR number as the label.

## Mode C — addressing feedback on your PR

1. List the unresolved threads:

```bash
python3 -I <skill_dir>/scripts/pr_review.py threads --repo <owner>/<repo> --pr N
```

2. Triage each thread against the code:
   - **Valid:** make the smallest fix that fully addresses it.
   - **Partly valid or wrong:** draft a reply that says why, citing the code. Civil and brief.
   - **Valid but out of scope:** propose a follow-up PR or ticket instead of widening this one.
3. Show a table: thread → verdict → fix or reply. Replies are 1–3 sentences, no thanks-boilerplate. With the fix loop on, record each valid thread in `findings.json` (anchored at the thread's `path:line`, `verdict: "confirmed"`) so it appears in **the report**.
4. With `fix_loop` `local` or `push`, apply the fixes through **the fix loop**; the valid threads are round 1's findings, and later rounds add the workflow's own review of the fixes plus any new bot threads.
5. Ask before posting replies (`gh api -X POST repos/<repo>/pulls/N/comments/<id>/replies -f body=...`) and before resolving threads (`gh api graphql -f query='mutation{resolveReviewThread(input:{threadId:"<id>"}){thread{isResolved}}}'`). Ask once, at the end, with the full table.

Never touch PRs the user or the custom instructions mark hands-off.

## The fix loop

Runs on the user's own branch only, in their current checkout, which must already be on that branch (if not, ask them to switch; never check out a branch yourself in a shared worktree). Never push to the default branch: if that's where you are, use `local`.

**Green** means all of:
- no surviving `high` or `medium` finding (confirmed or plausible) and, in Mode C, no valid thread without a fix;
- the repo's local checks pass for the changed files;
- in `push` mode, the PR's CI checks pass (the required ones, if the repo marks any).

`low` findings don't block green. Fix them when the fix is a line or two; otherwise list them.

**Each round** (`N` = 1, 2, …, at most `max_iterations`):

1. **Review.** Round 1 is the normal review. From round 2, run the workflow again on the whole `base...HEAD` diff with `outsider: false`, a focus of "the fixes in `<round-start>..HEAD` and the code they touch; anything they broke", and every finding fixed so far written to `<scratch>/existing-HEAD.txt`, so reviewers don't repeat it unless the fix is wrong.
2. **Set aside decisions.** Findings that need the author's call (contract names, scope, product behavior) are not fixed; collect them for the report.
3. **Fix** each survivor with the smallest change that fully addresses it. When a finding is about behavior, add or tighten a test that would fail without the fix.
4. **Check.** Run the local checks. Failures become findings for this round; fix them before committing.
5. **Commit** once per round: `fix: address review findings (round N)` with one bullet per finding. Never amend, rebase or force-push.
6. **Push** (`push` mode only): `git push`, then wait for CI with `gh pr checks <N> --watch` (add `--required` if the repo marks required checks; run it in the background, it can take a while). On failure, read `gh run view <run-id> --log-failed`; the failures are next round's findings. In Mode C, re-run `threads` afterwards: new bot or teammate threads join the next round.

**Stop** when green, when `max_iterations` is reached, or when a round makes no progress (a finding comes back after its fix, or nothing could be fixed). Don't keep going past a stop to chase a clean run.

**Report:** keep `findings.json` current across rounds (new findings appended, `status` updated), then print **the report**. After it, add one line per round (findings fixed, commit, checks), the decisions waiting on the user, and CI status. In `local` mode, end by saying the commits are local and unpushed.

## The report

Every review ends with the same report, printed by the script so its layout never varies. Don't summarize or reformat it; paste its output into chat as is, then add anything else (round log, decisions, questions) after it.

```bash
python3 -I <skill_dir>/scripts/pr_review.py report --repo <owner>/<repo> --scratch <scratch>
```

It reads `<scratch>/findings.json`, `correctness-<label>.md`, `meta-<label>.json` and the post records, prints Markdown and also writes it to `<scratch>/report.md`:

1. A table with one row per target: high, medium and low counts, dropped count, and review state (posted with link, dry run, or not posted).
2. Per target: **Summary** (the correctness file, or a one-line default), **Findings** numbered in a fixed order (severity, then confirmed before plausible, then file and line), each with `file:line`, verdict, status and the full comment, then **Dropped** (refuted or set aside, with the reason).

Fields in each `findings.json` entry: `target`, `file`, `line`, `severity`, `title`, `body`, `verdict` (`confirmed` / `plausible` / `refuted`), plus optional `reason` (why it was dropped) and `status` (`open` by default; `fixed in <sha>`, `decision` or `won't fix` in the fix loop). Findings you drop yourself in step 3 are `refuted` with a reason such as "duplicate of an existing thread".
