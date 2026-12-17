export const meta = {
  name: 'adversarial-pr-review',
  description: 'Adversarial multi-agent PR review: reviewer and outsider per target, cross-target reviewer, skeptic verification',
  whenToUse: 'pr-review skill, all modes',
  phases: [
    { title: 'Review', detail: 'a deep reviewer and a fresh-eyes outsider per target, plus a cross-target interaction reviewer' },
    { title: 'Verify', detail: 'a skeptic per target tries to refute every finding' },
  ],
}

// args: { repo, repo_dir, scratch, context, outsider, targets: [{ label, ref, base, focus }] }
// repo_dir: local checkout of `repo` (the agents' cwd may be a different repo).
// outsider: false skips the fresh-eyes reviewer (fix-loop rounds after the first).
const S = args.scratch
const T = args.targets
const D = args.repo_dir
const WITH_OUTSIDER = args.outsider !== false
const refs = T.map(t => `${t.ref} (base ${t.base})`).join(', ')

// BASE has no insider context, so the outsider judges the change only by what's in the repo.
const BASE = `
Repo: ${args.repo}, checked out at ${D || 'the cwd'}. Refs already fetched: ${refs}.
${D ? `Your cwd may be a DIFFERENT repo: run every git command as \`git -C ${D} ...\`.` : ''}
Do NOT checkout/switch branches or modify that checkout (others share it). Read code with \`git diff <base>...<ref>\`, \`git show <ref>:<path>\`, and \`git grep <pattern> <ref>\`. To run tests, create your OWN worktree: \`git -C ${D || '.'} worktree add --detach ${S}/wt-<label>-<role> <ref>\`, run them there, and remove it when done with \`git worktree remove --force\`.
If they exist, ${S}/body-<label>.md is the description and ${S}/existing-<label>.txt holds existing review comments or already-fixed findings (bots, teammates, author replies, earlier fix rounds). Do NOT re-report anything raised there, fixed or not, unless the claimed fix is itself wrong or incomplete (then say so explicitly).
Review LLM prompt text as code: look for rules that contradict each other or the deterministic code, rules that reference data the model never receives, and loopholes that clear real risk or flag benign work.
Not findings: formatting, naming without semantic or wire consequences, taste refactors, speculative performance, repo-wide conventions the change merely follows, and pre-existing issues the change neither touches nor makes reachable.`

const COMMON = `${BASE}
Context: ${args.context || 'none given; read the repo CLAUDE.md and any SPEC/design doc the diff touches.'}`

const FINDINGS = {
  type: 'object',
  properties: {
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          target: { type: 'string', description: 'label of the target whose diff the fix belongs in' },
          file: { type: 'string', description: 'repo-relative path, as on the target ref' },
          line: { type: 'integer', description: 'line in the target ref version of the file; must be inside one of its diff hunks' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
          title: { type: 'string', description: 'the defect stated as a claim, one line' },
          body: { type: 'string', description: 'the comment as posted, without the title: mechanism (cite file:line), a concrete scenario, then "Fix: ...". Plain markdown, at most 150 words, no praise.' },
          evidence: { type: 'string', description: 'file:line references and reasoning that prove it' },
        },
        required: ['target', 'file', 'line', 'severity', 'title', 'body', 'evidence'],
      },
    },
  },
  required: ['findings'],
}

const OUTSIDER = {
  type: 'object',
  properties: {
    findings: FINDINGS.properties.findings,
    correctness: { type: 'string', description: 'PR-level correctness summary, plain markdown, under 200 words' },
  },
  required: ['findings', 'correctness'],
}

const VERDICTS = {
  type: 'object',
  properties: {
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          index: { type: 'integer' },
          verdict: { type: 'string', enum: ['confirmed', 'plausible', 'refuted'] },
          reason: { type: 'string' },
          corrected_line: { type: 'integer', description: 'corrected target-ref line if the given one is wrong or outside the diff; else the same line' },
          corrected_title: { type: 'string' },
          corrected_body: { type: 'string', description: 'tightened final body (mechanism, scenario, Fix:), at most 150 words; empty if refuted' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
        },
        required: ['index', 'verdict', 'reason', 'corrected_line', 'corrected_title', 'corrected_body', 'severity'],
      },
    },
  },
  required: ['verdicts'],
}

const reviewPrompt = (t) => `${COMMON}
You are an ADVERSARIAL senior reviewer of target "${t.label}" (diff: \`git diff ${t.base}...${t.ref}\`). Focus: ${t.focus}
Read the whole diff AND the unchanged code it interacts with: callers, consumers, tests, docs. Hunt for real defects: logic bugs, fail-open paths, edge cases (None/empty/case/unicode/subdomains), wrong or stale comments/docs/PR description/SPEC, tests that would still pass if the change were reverted, drift between duplicated lists or constants, contract changes that break consumers, dependency pins on untagged commits, rollout/ops risk. Run tests if that settles a question.
Report only issues you can back with evidence. Line numbers must be in the ${t.ref} version and inside its diff hunks (check with \`git diff ${t.base}...${t.ref} -- <file>\`). Set target="${t.label}". Return an empty list if nothing is real.`

const outsiderPrompt = (t) => `${BASE}
You are an engineer from another team who has never seen this codebase or this feature. Review target "${t.label}" (diff: \`git diff ${t.base}...${t.ref}\`) with fresh eyes, judging it only by what's in the repo. Its claimed contract is its description plus any SPEC/design doc the diff touches or the description cites.
Answer: if I had to build the next piece on top of this, would I get it right from the spec and code alone? Where does the code not do what the SPEC/description says? Where would a newcomer be misled by names, comments or docs? Is prompt text consistent with the schemas and validators? Do the tests pin the claimed behavior (would deleting a guard leave them green)? Which edge cases (missing row, NULL, malformed input, one bad item in a batch) does it mishandle? Verify every claim by reading the code or running it; if tests can't run (e.g. they need a database), say so and reason from the code. Don't speculate.
findings: real defects only, same rules as any reviewer. Line numbers in the ${t.ref} version and inside its diff hunks. Set target="${t.label}".
correctness: the PR-level comment. One-sentence verdict on whether it implements what it claims; then what you verified and how (tests run, code traced); then one line per spec-vs-code mismatch or unverifiable claim. Don't repeat the findings in full; "apart from the issues inline" is enough. Under 200 words.`

const crossPrompt = `${COMMON}
You are an ADVERSARIAL reviewer of the INTERACTIONS between these targets, which will merge in some order: ${T.map(t => t.label).join(', ')}.
Find: (1) textual merge conflicts (try \`git merge-tree --write-tree <refA> <refB>\` for pairs); (2) SEMANTIC conflicts: rules, constants or behavior in one that contradict another, duplicated or overlapping lists, tests in one that break once another merges, migrations with multiple heads; (3) combined effects that open a loophole when stacked.
Anchor each issue to a line in the target whose diff should change (target = its label; line inside that target's diff hunks). Name the other target in the body. Empty list if nothing is real.`

const verifyPrompt = (label, findings) => `${COMMON}
You are a SKEPTIC. Below are candidate review findings anchored in target "${label}". For EACH, try hard to REFUTE it by reading the actual code: is the premise true? Is it handled elsewhere? Is the scenario reachable with real data? Is it already raised in ${S}/existing-${label}.txt (if that file exists)? Is it the same defect as another finding in this list (refute the weaker copy as a duplicate)? Is it a nit or a repo-wide convention? Run code or tests in your own worktree if that settles it.
verdict: 'refuted' if wrong, unreachable, a duplicate or a nit; 'plausible' if real but unproven; 'confirmed' only if you verified it in code or by running it. Re-check that the line is inside the target's diff hunk for that file and give corrected_line. Rewrite corrected_title and corrected_body as the final comment: claim headline; body = mechanism, concrete scenario, "Fix: ..."; at most 150 words; no headers, no "Severity" line, no praise. Adjust severity if it's overstated.
Findings (index: json):
${findings.map((f, i) => `${i}: ${JSON.stringify(f)}`).join('\n')}`

const verify = async (label, findings) => {
  if (!findings.length) return []
  const v = await agent(verifyPrompt(label, findings), { label: `verify:${label}`, phase: 'Verify', schema: VERDICTS })
  if (!v) return findings.map(f => ({ ...f, verdict: 'unverified' }))
  return findings.map((f, i) => {
    const x = v.verdicts.find(y => y.index === i)
    if (!x) return { ...f, verdict: 'unverified' }
    return { ...f, verdict: x.verdict, reason: x.reason, line: x.corrected_line, title: x.corrected_title || f.title, body: x.corrected_body || f.body, severity: x.severity }
  })
}

phase('Review')
const correctness = {}
const chains = [
  () => pipeline(
    T,
    async t => {
      const [r, o] = await parallel([
        () => agent(reviewPrompt(t), { label: `review:${t.label}`, phase: 'Review', schema: FINDINGS }),
        () => WITH_OUTSIDER ? agent(outsiderPrompt(t), { label: `outsider:${t.label}`, phase: 'Review', schema: OUTSIDER }) : null,
      ])
      if (o?.correctness) correctness[t.label] = o.correctness
      return [...(r?.findings || []), ...(o?.findings || []).map(f => ({ ...f, outsider: true }))]
    },
    (fs, t) => verify(t.label, fs.map(f => ({ ...f, target: t.label }))),
  ),
]
if (T.length > 1) {
  chains.push(async () => {
    const r = await agent(crossPrompt, { label: 'review:cross', phase: 'Review', schema: FINDINGS })
    const byTarget = {}
    for (const f of r?.findings || []) (byTarget[f.target] ||= []).push({ ...f, cross: true })
    return parallel(Object.entries(byTarget).map(([label, fs]) => () => verify(`${label}`, fs)))
  })
}
const out = (await parallel(chains)).filter(Boolean).flat(2).filter(Boolean)
log(`${out.length} candidate(s): ${out.filter(f => f.verdict !== 'refuted').length} survived the skeptics`)
return { findings: out, correctness }
