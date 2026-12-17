# pr-review

A [Claude Code](https://claude.com/claude-code) skill for adversarial, multi-agent code review of GitHub pull requests.

Several agents review each change, then a separate **skeptic** agent tries to refute every finding. Only what survives is reported, so you get a short list of real defects instead of a long list of nits. Optionally it posts them as inline PR comments, or fixes them and re-reviews in a loop until the branch is green.

## What it does

| Mode | Say something like | You get |
|---|---|---|
| **Review others' PRs** | "review PR #465", "review these PRs: <urls>", a Slack thread of PR links | Verified findings, optionally posted as one inline review per PR |
| **Self-review** | "review my branch", "check this before I open the PR" | Findings in chat, optionally fixed in a loop until green |
| **Address feedback** | "address the review comments on my PR #512" | A triage table (fix / reply / follow-up), fixes, draft replies |

Per PR it runs:

- a **reviewer** with a focus area written from the diff and the description;
- an **outsider** who has never seen the codebase and checks the PR only against its description and any spec;
- a **cross-PR reviewer** when you review several PRs at once (merge conflicts, rules that contradict each other);
- a **skeptic** that tries to refute every finding, drops duplicates and anything already raised by other reviewers or bots, fixes line anchors and tightens the wording.

Each comment is a claim, its mechanism with `file:line`, a concrete scenario and a fix, in 150 words or fewer.

## Requirements

- Claude Code
- [`gh`](https://cli.github.com/), signed in (`gh auth login`)
- `git` and `python3`
- A local clone of each repo you review

It uses Claude Code's Workflow tool to run the agents when your session has it, and falls back to ordinary subagents when it doesn't.

## Install

**As a plugin** (easiest to update). In Claude Code:

```
/plugin marketplace add suhail-ansari/pr-review-skill
/plugin install pr-review@pr-review-skill
```

**As a personal skill.** Clone the repo and link the skill folder into `~/.claude/skills`:

```bash
git clone https://github.com/suhail-ansari/pr-review-skill.git ~/src/pr-review-skill
```

```bash
ln -s ~/src/pr-review-skill/skills/pr-review ~/.claude/skills/pr-review
```

Run `git pull` in the clone to update. To share it with a team through one repo instead, copy `skills/pr-review` into that repo's `.claude/skills/`.

## Use

From a clone of the repo you're reviewing, ask Claude Code in plain words, for example:

```
review https://github.com/acme/api/pull/465
```

```
review my branch and fix what you find until it's green
```

```
address the review comments on my PR #512
```

You can also call it directly with `/pr-review` (as a plugin: `/pr-review:pr-review`).

### Setup questions

Before it starts, the skill asks up to two questions that apply to the mode:

1. **Post findings as inline comments?** Post them / show me first / chat only.
2. **Fix and re-review until green?** Fix, push and wait for CI / fix locally only / review only.

The first time, it also offers to save your answers as defaults. Saying it in the request ("post inline comments", "just review") skips the question.

### Settings

Defaults live in `~/.claude/pr-review.json`:

```json
{ "inline_comments": "ask", "fix_loop": "ask", "max_iterations": 3, "instructions": [] }
```

| Key | Values |
|---|---|
| `inline_comments` | `post`: post without asking again. `show`: show in chat, ask before posting. `never`. `ask`: ask each run. |
| `fix_loop` | `push`: fix, commit, push and wait for CI. `local`: fix and commit, never push. `off`. `ask`. |
| `max_iterations` | How many review-and-fix rounds the loop may run (default 3). |
| `instructions` | Extra instruction files to load, e.g. `["~/source/team-docs/pr-review.md"]`. See below. |

Delete the file to be asked again. In a run that can't ask (a scheduled task, for example), `ask` means nothing is posted or pushed.

### The report

Every run ends with the same Markdown report, printed by the helper script so the layout never changes:

- a table with one row per PR: high / medium / low counts, how many findings were dropped, and whether the review was posted (with a link);
- per PR, a **Summary** (the outsider's correctness check), the **Findings** in a fixed order (severity, then confirmed before plausible, then file and line), each with `file:line`, verdict, status and the full comment, and the **Dropped** findings with the reason.

It's also saved as `report.md` in the run's scratch folder, so you can paste it into Slack or a ticket.

### Add your own instructions

The skill is generic. Teach it your codebase, your team's rules and your comment style with plain Markdown files:

| File | Who it's for |
|---|---|
| any path in `instructions` in `~/.claude/pr-review.json` | a team file kept in a shared repo, so it works across many repos |
| `~/.claude/pr-review.md` | just you |
| `.claude/pr-review.md` in a repo | everyone who reviews that repo |

All that exist are loaded in that order, and later ones win on conflicts. The repo file is read from the PR's **base branch**, so a PR can't change the rules it's reviewed by. Instructions can add context, things to flag or skip, comment style, local checks, bots to treat as reviewers and PRs to leave alone. They can't remove the guardrails below.

Start from [examples/pr-review.md](examples/pr-review.md).

### The fix loop

On your own branch, each round reviews the change, fixes the surviving findings (adding a test when a finding is about behavior), runs the repo's local checks, and makes one commit. In `push` mode it then pushes and waits for CI, and failing checks or new bot comments feed the next round.

It stops when the branch is **green** (no high or medium findings left, local checks passing and, in `push` mode, CI passing), when it reaches `max_iterations`, or when a round makes no progress. Findings that need your decision (an API name, scope, product behavior) are listed for you rather than guessed at.

## Guardrails

- It never checks out a PR branch in your working tree; it reads refs and uses its own temporary worktrees for tests.
- It never approves or requests changes unless you ask, and never force-pushes, rebases, amends or pushes to the default branch.
- Replying to or resolving review threads always needs your yes.
- Posting refuses if the PR head moved since it was fetched.

## Cost

Each reviewed PR uses about three agents (reviewer, outsider, skeptic); each later round of the fix loop uses two. A batch of large PRs can use a lot of tokens, so start with one.

## Files

```
examples/pr-review.md              template for your own instructions
skills/pr-review/
  SKILL.md                         instructions Claude follows
  references/adversarial-review.js the multi-agent review workflow
  references/comment-style.md      how comments are written
  scripts/pr_review.py             fetch PR context, check anchors, post reviews, list threads
```

`pr_review.py` also works by hand:

```bash
python3 skills/pr-review/scripts/pr_review.py --help
```

## License

MIT
