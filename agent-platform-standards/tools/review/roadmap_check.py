#!/usr/bin/env python3
"""Docs, map and roadmap check for a pull or merge request (rule REV-008).

    roadmap_check.py BASE HEAD [--repo DIR] [--out DIR] [--build-docs]

Answers the three questions the reviewing agent must ask of every change:
  1. Are the docs up to date?  Each changed tool directory with a README must change that README too (advisory), and
     with --build-docs the MkDocs site must build in strict mode (blocking: it also fails on an unlabelled tool).
  2. Is the map up to date?    scripts/sync.sh --check must pass on HEAD (blocking, as REV-006).
  3. Does it move the roadmap? ROADMAP.md must parse; a stage marked done must link evidence that exists (blocking).
     Items whose watched paths the change touches are listed, with every stage the change moves between BASE and HEAD.
Writes roadmap.json and roadmap.md to --out (default build/review). Offline: git, Python 3.11+, standard library.
Exit 0 when nothing blocks, 1 on a blocking finding, 2 on a usage error.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

ROADMAP = "ROADMAP.md"
STAGES = ("Engineering", "Development", "Production")
VALUES = ("done", "doing", "next", "n/a")
HEADER = ("ID", "Outcome", *STAGES, "Watches", "Evidence", "Backlog")
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
CODE = re.compile(r"`([^`]+)`")


class UsageError(Exception):
    pass


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if done.returncode:
        raise UsageError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def show(repo, rev, path):
    done = subprocess.run(["git", "-C", str(repo), "show", f"{rev}:{path}"], capture_output=True, text=True)
    return done.stdout if done.returncode == 0 else None


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(text):
    """({id: item}, [problems]) from ROADMAP.md text. An item has stages, watches, evidence and its line."""
    items, problems, header = {}, [], None
    for number, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            header = None if not line.strip() else header
            continue
        row = cells(line)
        if tuple(row) == HEADER:
            header = row
            continue
        if header is None or set(line.replace("|", "").strip()) <= set("-: "):
            continue
        if len(row) != len(HEADER):
            problems.append((number, f"row has {len(row)} cells, expected {len(HEADER)}"))
            continue
        ident, outcome, *stages, watches, evidence, _backlog = row
        if not re.fullmatch(r"R-\d{2,}", ident):
            problems.append((number, f"ID {ident!r} is not R-<number>"))
            continue
        if ident in items:
            problems.append((number, f"{ident} appears twice"))
            continue
        for stage, value in zip(STAGES, stages):
            if value not in VALUES:
                problems.append((number, f"{ident} {stage} is {value!r}, expected one of {', '.join(VALUES)}"))
        items[ident] = {"id": ident, "outcome": outcome, "line": number,
                        "stages": dict(zip(STAGES, stages)), "watches": CODE.findall(watches),
                        "evidence": LINK.findall(evidence)}
    if not items:
        problems.append((1, f"no outcome table with the header | {' | '.join(HEADER)} |"))
    return items, problems


def matches(path, pattern):
    if pattern.endswith("/**"):
        return path == pattern[:-3] or path.startswith(pattern[:-2])
    return fnmatch.fnmatchcase(path, pattern)


def check(repo, base, head, build_docs=False):
    repo = Path(repo).resolve()
    git(repo, "rev-parse", "--verify", base + "^{commit}")
    git(repo, "rev-parse", "--verify", head + "^{commit}")
    changed = [p for p in git(repo, "diff", "--name-only", f"{base}...{head}").splitlines() if p]
    blocking, advisory, passed = [], [], []

    # 1. Docs
    stale = []
    for directory in sorted({str(Path(p).parent) for p in changed if p.startswith("tools/") and p.endswith(".py")}):
        readme = f"{directory}/README.md"
        if show(repo, head, readme) is not None and readme not in changed:
            stale.append(readme)
    for readme in stale:
        advisory.append({"check": "docs", "file": readme,
                         "message": "code in this directory changed but its README did not: is it still true?"})
    if not stale:
        passed.append("docs: every changed tool directory with a README changed it too")
    if build_docs:
        done = subprocess.run([sys.executable, "-B", "tools/site/build_site.py", "--site-dir", "build/review-site"],
                              cwd=repo, capture_output=True, text=True)
        tail = [l for l in (done.stdout + done.stderr).splitlines() if l.startswith(("build_site:", "agent-catalog:", "agent-map:"))]
        if done.returncode:
            blocking.append({"check": "docs", "file": "tools/site/build_site.py",
                             "message": "the docs site does not build: " + "; ".join(tail[-3:])})
        else:
            passed.append("docs: the MkDocs site builds in strict mode, every tool has an access label")

    # 2. Map
    sync = repo / "scripts" / "sync.sh"
    if sync.is_file():
        done = subprocess.run(["bash", str(sync), "--check"], cwd=repo, capture_output=True, text=True)
        if done.returncode:
            blocking.append({"check": "map", "file": "scripts/sync.sh",
                             "message": "the committed map or graph is stale: run scripts/sync.sh and commit (REV-006)"})
        else:
            passed.append("map: scripts/sync.sh --check passes")

    # 3. Roadmap
    text = show(repo, head, ROADMAP)
    moves, touched = [], []
    if text is None:
        blocking.append({"check": "roadmap", "file": ROADMAP, "message": "ROADMAP.md is missing"})
    else:
        items, problems = parse(text)
        for line, message in problems:
            blocking.append({"check": "roadmap", "file": f"{ROADMAP}:{line}", "message": message})
        for item in items.values():
            for stage, value in item["stages"].items():
                if value != "done":
                    continue
                exists = [e for e in item["evidence"] if show(repo, head, e) is not None]
                if not exists:
                    blocking.append({"check": "roadmap", "file": f"{ROADMAP}:{item['line']}",
                                     "message": f"{item['id']} {stage} is done but links no evidence file that exists"})
        old_text = show(repo, base, ROADMAP)
        old = parse(old_text)[0] if old_text else {}
        for ident, item in items.items():
            before = old.get(ident, {}).get("stages", {})
            for stage, value in item["stages"].items():
                if before.get(stage) != value:
                    moves.append({"id": ident, "stage": stage, "from": before.get(stage, "new"), "to": value,
                                  "outcome": item["outcome"]})
            hits = sorted({p for p in changed for w in item["watches"] if matches(p, w)})
            if hits:
                touched.append({"id": ident, "outcome": item["outcome"], "stages": item["stages"], "files": hits})
        for ident in sorted(set(old) - set(items)):
            moves.append({"id": ident, "stage": "all", "from": "listed", "to": "removed", "outcome": old[ident]["outcome"]})
        moved = {m["id"] for m in moves}
        for item in touched:
            if item["id"] not in moved:
                advisory.append({"check": "roadmap", "file": ROADMAP,
                                 "message": f"{item['id']} ({item['outcome']}) watches {len(item['files'])} changed "
                                            "file(s) but no stage moved: does this change advance it?"})
        if not problems:
            passed.append(f"roadmap: {len(items)} outcomes parse, every done stage links existing evidence")
    return {"base": base, "head": head, "changed": len(changed), "blocking": blocking, "advisory": advisory,
            "passed": passed, "moves": moves, "touched": touched,
            "verdict": "BLOCKED" if blocking else "OK"}


def markdown(result):
    lines = ["# Docs, map and roadmap check (REV-008)", "",
             f"Verdict: {result['verdict']} ({len(result['blocking'])} blocking, {len(result['advisory'])} advisory, "
             f"{result['changed']} changed files)", ""]
    lines += ["## Roadmap moves", ""]
    lines += [f"- {m['id']} {m['stage']}: {m['from']} -> {m['to']} ({m['outcome']})" for m in result["moves"]] or \
             ["- none: this change moves no roadmap stage"]
    lines += ["", "## Roadmap items this change touches", ""]
    lines += [f"- {t['id']} ({t['outcome']}): " + ", ".join(f"{s} {v}" for s, v in t["stages"].items())
              + f"; files: {', '.join(t['files'][:5])}" for t in result["touched"]] or ["- none"]
    for title, key in (("Blocking", "blocking"), ("Advisory", "advisory")):
        lines += ["", f"## {title}", ""]
        lines += [f"- {f['check']} {f['file']}: {f['message']}" for f in result[key]] or ["- none"]
    lines += ["", "## Passed", ""] + [f"- {p}" for p in result["passed"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="roadmap_check.py", description=__doc__.splitlines()[0])
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--out", default="build/review")
    parser.add_argument("--build-docs", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = check(args.repo, args.base, args.head, args.build_docs)
    except UsageError as error:
        print(f"roadmap_check: {error}", file=sys.stderr)
        return 2
    out = Path(args.repo) / args.out if not Path(args.out).is_absolute() else Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "roadmap.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "roadmap.md").write_text(markdown(result), encoding="utf-8")
    print(markdown(result), end="")
    return 1 if result["blocking"] else 0


if __name__ == "__main__":
    sys.exit(main())
