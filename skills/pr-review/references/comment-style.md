# Comment style

The voice is a precise, collegial senior engineer: directive rather than questioning. It ranks how much something matters and concedes what's right. Shorter and plainer is better; never a 400-word essay.

## Anatomy

1. **Headline.** `**[severity] <claim>**`. The claim says what is wrong, not the topic.
   - Good: "Trailing space can survive `cleanShortLabel`". Bad: "Label cleaning".
   - Add ` (plausible, not reproduced)` after the headline when the skeptic couldn't prove it.
2. **Mechanism.** One to three sentences explaining why it happens. Cite `file:line`, including files outside the diff and other repos (`shared-libs/pkg/gating/gate.go`). Quoting the code's own docstring back is effective.
3. **Scenario.** Concrete inputs leading to the concrete wrong outcome, using realistic names, hosts and numbers.
4. **Fix.** `Fix: …` or `Suggest …`. Give one clear fix, or `Either X, or Y.` when the author should choose. Say "before merge" only for high severity.

Severity:
- `high`: wrong security or risk outcome, data loss, broken prod or cron, fail-open on a guarded path.
- `medium`: a real bug on a reachable but narrower path, or a contract or drift problem that will bite soon.
- `low`: misleading text, a missing metric, a narrow edge case. Say so in the prose ("Low severity, but easy to close").

## Examples

> **[low] Users with no session are described as 'not signed in with a company account'**
>
> A missing session email means we couldn't tell which account was used, not that a personal account was used. `tier_from_session` (auth/tiers.py:41) says so: session capture can be off per tenant. With this wording, normal SSO activity without session capture is shown to the analyst as "not signed in with a company account", which is exactly the false positive this PR is meant to remove.
>
> Fix: say "we could not tell which account was used".

> **[medium] New 'own documents' rule contradicts #470's 'personal AI uploads are always flagged'** (plausible, not reproduced)
>
> Once #470 lands, the verifier prompt gets two rules that disagree on the same case. This rule: a user's own documents sent to their own personal account give "no finding", even with a detector hit. #470's `PERSONAL_AI_RULE` says a personal-account AI upload is flagged "whatever the data".
>
> Example: the user's own payslip pasted into a personal chatbot account. One rule drops it, the other keeps it.
>
> Fix: state the order explicitly. Either the ownership rule decides whether there is a finding before the AI policy decides its category, or carve personal AI out of this rule.

> `perFileSubmitTimeout` bounds each submit but not their **sum**. *(followed by the scenario and a fix)*

> If `--region` is the last argument, `shift 2` fails under `set -e` and the script exits 1 without printing anything. Guard it, e.g. `--region) [[ $# -ge 2 ]] || usage; region="$2"; shift 2 ;;`.

> Flagging this as a decision to record rather than a bug: adding a second event type to the four per-subtype action types silently widens every **existing saved** search filter.

> A single metric on that third case turns a silent semantic inversion into something the rollout dashboard catches on day one. Cheap here; expensive to discover from customer reports.

## Review and approval bodies

- **Multi-agent review (COMMENT):** "Multi-agent adversarial review: N inline finding(s). Each one was checked by a separate skeptic agent. Findings it refuted, or that repeat existing review threads, are left out. Findings marked *plausible* were traced in the code but not reproduced." This is followed by the Claude Code footer.
- **Approvals, only when asked:**
  - "Approving. Please go through the inline comments from the earlier review before merging."
  - "Approving — generated code matching the proto change."
  - "Approving. No correctness issues; two log-noise nits inline."
  - "Approving to unblock. … Of the four findings above, two are fail-open paths I'd want fixed in this PR rather than after it."

## Avoid

- Praise, summaries of what the PR does, and "LGTM"-style comments.
- `Nit:` comments about style. If it's only a nit, don't post it.
- A "Severity: X" line, headers inside the body, or several paragraphs of background.
- Questions you could answer yourself by reading the code.
- Replies in existing threads. Every comment is top-level and self-contained.
