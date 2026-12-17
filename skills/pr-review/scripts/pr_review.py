#!/usr/bin/env python3
"""pr-review helpers: fetch PR context, check comment anchors, post one review per PR, list threads."""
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


def check_findings(scratch, findings):
    bad = []
    for f in findings:
        if f.get("verdict") == "refuted":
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
    live = [f for f in findings if f.get("verdict") != "refuted"]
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
        if f["verdict"] == "refuted":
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
        print(f"#{n}: posted {len(comments)} comment(s) -> {r.get('html_url')}")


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
    t = sub.add_parser("threads", help="list unresolved review threads on a PR")
    t.add_argument("--repo", required=True)
    t.add_argument("--pr", type=int, required=True)
    t.add_argument("--all", action="store_true", help="include resolved threads")
    a = p.parse_args()
    {"fetch": fetch, "check": check, "post": post, "threads": threads}[a.cmd](a)


if __name__ == "__main__":
    main()
