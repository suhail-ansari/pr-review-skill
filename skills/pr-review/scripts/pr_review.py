#!/usr/bin/env python3
"""pr-review helpers: fetch PR context, check comment anchors, post one review per PR, print the report, list threads."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

FOOTER = "🤖 Generated with [Claude Code](https://claude.com/claude-code)"
DEFAULT_BODY = (
    "Multi-agent adversarial review: {n} inline finding(s). Each one was checked by a separate skeptic agent. "
    "Findings it refuted, or that repeat existing review threads, are left out. "
    "Findings marked *plausible* were traced in the code but not reproduced.\n\n" + FOOTER
)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


def sh(*cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"{' '.join(cmd)} failed:\n{r.stderr.strip()}")
    return r.stdout


def json_stream(text):
    """Parse concatenated JSON docs (what `gh api --paginate` emits) into one list."""
    dec, i, out = json.JSONDecoder(), 0, []
    while i < len(text):
        if text[i].isspace():
            i += 1
            continue
        doc, i = dec.raw_decode(text, i)
        out.extend(doc if isinstance(doc, list) else [doc])
    return out


def gh_list(path):
    return json_stream(sh("gh", "api", path, "--paginate"))


def load_meta(scratch, n):
    return json.loads((Path(scratch) / f"meta-{n}.json").read_text())


def fetch(a):
    out = Path(a.scratch)
    out.mkdir(parents=True, exist_ok=True)
    for n in a.prs:
        meta = json.loads(sh("gh", "pr", "view", str(n), "-R", a.repo, "--json",
                             "number,title,url,author,baseRefName,headRefName,headRefOid,body,isDraft,additions,deletions,changedFiles"))
        base = meta["baseRefName"]
        sh("git", "fetch", "-q", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}",
           f"+refs/pull/{n}/head:refs/remotes/pr/{n}")
        meta["base_ref"] = f"origin/{base}"
        meta["fetched_head"] = sh("git", "rev-parse", f"pr/{n}").strip()
        (out / f"meta-{n}.json").write_text(json.dumps(meta, indent=1))
        (out / f"body-{n}.md").write_text(meta.get("body") or "")

        # Everything already said on the PR, so reviewers don't repeat it.
        lines = []
        for c in gh_list(f"repos/{a.repo}/pulls/{n}/comments"):
            reply = " (reply)" if c.get("in_reply_to_id") else ""
            lines.append(f"[{c['user']['login']}] {c['path']}:{c.get('line') or c.get('original_line')}{reply}\n{c['body']}\n---")
        for r in gh_list(f"repos/{a.repo}/pulls/{n}/reviews"):
            if r.get("body"):
                lines.append(f"[{r['user']['login']}] review {r['state']}\n{r['body']}\n---")
        for c in gh_list(f"repos/{a.repo}/issues/{n}/comments"):
            lines.append(f"[{c['user']['login']}] conversation\n{c['body']}\n---")
        (out / f"existing-{n}.txt").write_text("\n".join(lines) or "(no existing comments)")

        mb = sh("git", "merge-base", meta["base_ref"], f"pr/{n}").strip()
        tip = sh("git", "rev-parse", meta["base_ref"]).strip()
        stale = "" if mb == tip else f"  (merge-base {mb[:8]} behind {meta['base_ref']} {tip[:8]})"
        print(f"#{n} {meta['title']} — {meta['author']['login']}, base {base}, "
              f"+{meta['additions']}/-{meta['deletions']} in {meta['changedFiles']} files, "
              f"{len(lines)} existing comment(s){stale}")


def right_ranges(base, ref, path):
    diff = sh("git", "diff", f"{base}...{ref}", "--", path, check=False)
    return [(int(s), int(s) + int(c if c is not None else 1) - 1) for s, c in HUNK.findall(diff) if c != "0"]


def postable(f):
    # Refuted findings and ones the fix loop already fixed are never posted.
    return f.get("verdict") != "refuted" and not (f.get("status") or "open").startswith("fixed")


def check_findings(scratch, findings):
    bad = []
    for f in findings:
        if not postable(f):
            continue
        meta = load_meta(scratch, f["target"])
        ranges = right_ranges(meta["base_ref"], f"pr/{f['target']}", f["file"])
        if not any(lo <= f["line"] <= hi for lo, hi in ranges):
            bad.append((f, ranges))
    return bad


def check(a):
    findings = json.loads(Path(a.findings or Path(a.scratch) / "findings.json").read_text())
    bad = check_findings(a.scratch, findings)
    for f, ranges in bad:
        print(f"OUTSIDE DIFF  #{f['target']} {f['file']}:{f['line']}  hunks={ranges}  — {f['title']}")
    live = [f for f in findings if postable(f)]
    print(f"{len(live) - len(bad)}/{len(live)} anchors OK")
    sys.exit(1 if bad else 0)


def post(a):
    findings = json.loads(Path(a.findings or Path(a.scratch) / "findings.json").read_text())
    if skipped := [f for f in findings if f.get("verdict") in (None, "unverified")]:
        sys.exit(f"{len(skipped)} finding(s) have no verdict; verify them and set confirmed/plausible/refuted first.")
    if bad := check_findings(a.scratch, findings):
        sys.exit(f"{len(bad)} anchor(s) outside the diff; run `check` and fix them first.")

    by_pr = {}
    for f in findings:
        if not postable(f):
            continue
        tag = " (plausible, not reproduced)" if f["verdict"] == "plausible" else ""
        body = f"**[{f['severity']}] {f['title']}**{tag}\n\n{f['body']}"
        by_pr.setdefault(str(f["target"]), []).append({"path": f["file"], "line": f["line"], "side": "RIGHT", "body": body})
    # The outsider's correctness summary becomes the review body, so a PR with one posts even without inline comments.
    for p in Path(a.scratch).glob("correctness-*.md"):
        by_pr.setdefault(p.stem.removeprefix("correctness-"), [])

    for n, comments in sorted(by_pr.items()):
        meta = load_meta(a.scratch, n)
        head = json.loads(sh("gh", "pr", "view", n, "-R", a.repo, "--json", "headRefOid"))["headRefOid"]
        if head != meta["fetched_head"]:
            sys.exit(f"#{n}: head moved {meta['fetched_head'][:8]} -> {head[:8]} since fetch; re-fetch and re-check.")
        cfile = Path(a.scratch) / f"correctness-{n}.md"
        body = cfile.read_text().strip() + "\n\n" + FOOTER if cfile.exists() else (a.body or DEFAULT_BODY)
        # replace, not format: correctness text can contain literal braces.
        payload = {"commit_id": head, "event": "COMMENT",
                   "body": body.replace("{n}", str(len(comments))), "comments": comments}
        path = Path(a.scratch) / f"review-{n}.json"
        path.write_text(json.dumps(payload, indent=1))
        if not a.post:
            print(f"[dry run] #{n}: {len(comments)} comment(s), body from {cfile.name if cfile.exists() else 'default'} -> {path}")
            for c in comments:
                print(f"   {c['path']}:{c['line']}  {c['body'].splitlines()[0]}")
            continue
        r = json.loads(sh("gh", "api", "-X", "POST", f"repos/{a.repo}/pulls/{n}/reviews", "--input", str(path)))
        (Path(a.scratch) / f"posted-{n}.txt").write_text(r.get("html_url") or "posted")
        print(f"#{n}: posted {len(comments)} comment(s) -> {r.get('html_url')}")


SEV = {"high": 0, "medium": 1, "low": 2}
VERDICT = {"confirmed": 0, "plausible": 1, "unverified": 2}


def report(a):
    """Print the fixed-format report from findings.json, correctness-*.md and meta/posted files."""
    sc = Path(a.scratch)
    fpath = Path(a.findings) if a.findings else sc / "findings.json"
    findings = json.loads(fpath.read_text()) if fpath.exists() else []
    labels = {str(f["target"]) for f in findings}
    labels |= {p.stem.removeprefix("correctness-") for p in sc.glob("correctness-*.md")}
    labels |= {p.stem.removeprefix("meta-") for p in sc.glob("meta-*.json")}
    # PR numbers in numeric order, then any other labels (e.g. HEAD).
    order = sorted(labels, key=lambda x: (not x.isdigit(), int(x) if x.isdigit() else 0, x))

    def meta(n):
        m = sc / f"meta-{n}.json"
        return json.loads(m.read_text()) if m.exists() else {}

    def name(n):
        m = meta(n)
        return f"[#{n}]({m['url']})" if m.get("url") else (f"#{n}" if n.isdigit() else n)

    def review_state(n):
        if (p := sc / f"posted-{n}.txt").exists():
            url = p.read_text().strip()
            return f"[posted]({url})" if url.startswith("http") else "posted"
        return "dry run" if (sc / f"review-{n}.json").exists() else "not posted"

    def where(f):
        return f"`{f['file']}:{f['line']}`"

    live = lambda n: sorted(
        (f for f in findings if str(f["target"]) == n and f.get("verdict") != "refuted"),
        key=lambda f: (SEV.get(f["severity"], 9), VERDICT.get(f.get("verdict"), 9), f["file"], f["line"]))
    dropped = lambda n: sorted(
        (f for f in findings if str(f["target"]) == n and f.get("verdict") == "refuted"),
        key=lambda f: (f["file"], f["line"]))

    out = [f"# PR review: {a.repo}" if a.repo else "# PR review", "",
           "| Target | Title | High | Medium | Low | Dropped | Review |", "|---|---|---|---|---|---|---|"]
    if not order:
        out = out[:2] + ["Nothing reviewed: no findings, correctness or meta files in this scratch directory."]
    for n in order:
        fs = live(n)
        c = {k: sum(f["severity"] == k for f in fs) for k in SEV}
        out.append(f"| {name(n)} | {meta(n).get('title', '')} | {c['high']} | {c['medium']} | {c['low']} "
                   f"| {len(dropped(n))} | {review_state(n)} |")

    for n in order:
        title = meta(n).get("title")
        out += ["", f"## {name(n)}" + (f": {title}" if title else ""), "", "### Summary", ""]
        cfile = sc / f"correctness-{n}.md"
        out.append(cfile.read_text().strip().replace("{n}", str(len(live(n)))) if cfile.exists()
                   else "No correctness issues beyond the findings below.")
        out += ["", "### Findings", ""]
        fs = live(n)
        if not fs:
            out.append("None.")
        for i, f in enumerate(fs, 1):
            tags = [f.get("verdict") or "unverified", f.get("status") or "open"]
            out += [f"**{i}. [{f['severity']}] {f['title']}**", f"{where(f)} · {' · '.join(tags)}", "", f["body"].strip(), ""]
        if dr := dropped(n):
            out += ["### Dropped", ""]
            out += [f"- {where(f)} [{f['severity']}] {f['title']}: {f.get('reason') or 'refuted'}" for f in dr]
    text = "\n".join(out).rstrip() + "\n"
    (sc / "report.md").write_text(text)
    print(text)


THREADS_Q = """query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){
reviewThreads(first:100){nodes{id isResolved isOutdated path line
comments(first:30){nodes{databaseId author{login} body}}}}}}}"""


def threads(a):
    owner, name = a.repo.split("/")
    data = json.loads(sh("gh", "api", "graphql", "-f", f"query={THREADS_Q}", "-F", f"o={owner}", "-F", f"r={name}", "-F", f"n={a.pr}"))
    nodes = data["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
    for t in nodes:
        if t["isResolved"] and not a.all:
            continue
        cs = t["comments"]["nodes"]
        flags = " [outdated]" if t["isOutdated"] else ""
        print(f"=== {t['path']}:{t['line']}{flags}  thread={t['id']}  reply_to={cs[0]['databaseId'] if cs else ''}")
        for c in cs:
            print(f"[{(c['author'] or {}).get('login')}] {c['body']}\n")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="fetch PR refs, description, existing comments")
    f.add_argument("--repo", required=True)
    f.add_argument("--scratch", required=True)
    f.add_argument("--prs", nargs="+", type=int, required=True)
    for name in ("check", "post"):
        s = sub.add_parser(name)
        s.add_argument("--repo", required=True)
        s.add_argument("--scratch", required=True)
        s.add_argument("--findings", help="defaults to <scratch>/findings.json")
        if name == "post":
            s.add_argument("--post", action="store_true", help="actually post (default: dry run)")
            s.add_argument("--body", help="review body when <scratch>/correctness-N.md is absent; {n} = comment count")
    r = sub.add_parser("report", help="print the fixed-format review report (also written to <scratch>/report.md)")
    r.add_argument("--scratch", required=True)
    r.add_argument("--repo", help="shown in the heading")
    r.add_argument("--findings", help="defaults to <scratch>/findings.json")
    t = sub.add_parser("threads", help="list unresolved review threads on a PR")
    t.add_argument("--repo", required=True)
    t.add_argument("--pr", type=int, required=True)
    t.add_argument("--all", action="store_true", help="include resolved threads")
    a = p.parse_args()
    {"fetch": fetch, "check": check, "post": post, "report": report, "threads": threads}[a.cmd](a)


if __name__ == "__main__":
    main()
