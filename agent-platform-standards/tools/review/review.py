#!/usr/bin/env python3
"""Review gate for a change that adds or edits agents (rules/review.md, REV-001 to REV-007).

    review.py BASE HEAD [--out DIR] [--repo DIR] [--matrix PATH] [--denylist FILE]

Finds the agent files changed between two commits, renders kro owner requests with tools/kro, and runs the bundle's
own checks on exactly those: naming, schema, manifests (security, encryption and mesh rules), the readiness scan for
the detected kagent profile, the drift grant comparison against the approved grant matrix, the public-safety scan and
scripts/sync.sh --check. Writes review.md and review.json. Offline: git, Python 3.11+ and the standard library.

Exit 0 when nothing blocks, 1 on a blocking finding, 2 on a usage or internal error.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
for extra in (TOOLS, TOOLS / "kro", TOOLS / "drift", TOOLS / "agent-map"):
    sys.path.insert(0, str(extra))
sys.dont_write_bytecode = True
import check_bundle  # noqa: E402
import check_manifests  # noqa: E402
import check_naming  # noqa: E402
import check_schema  # noqa: E402
import drift  # noqa: E402
import render as kro  # noqa: E402

MATRIX = "examples/grant-matrix.json"
KAGENT_API = re.compile(r"^apiVersion:\s*(api\.)?kagent\.dev/", re.M)
OWNER_API = re.compile(r"^apiVersion:\s*" + re.escape(kro.GROUP) + "/", re.M)
KIND = re.compile(r"^kind:\s*\S", re.M)
# REV-004: tool-name verbs that change state, and description words that promise the agent will not.
MUTATING = re.compile(r"(?i)(^|_)(delete|remove|create|update|patch|write|put|exec|apply|deploy|scale|restart|merge|"
                      r"approve|admin|drain|cordon|rollback|close|assign)(_|$)")
READ_ONLY = re.compile(r"(?i)\bread[- ]only\b|\bonly reads?\b|\bnever (changes|writes|modifies)\b")
PROFILE_RELEASE = {"kagent-1.0": "templates/secure-1.0/release.yaml", "kagent-0.9": "templates/secure-0.9/release.yaml"}
RGD_PROFILE = {"SecureAgent": "kagent-1.0", "ClassicSecureAgent": "kagent-0.9"}


class UsageError(Exception):
    pass


class Report:
    def __init__(self, terms):
        self.terms = terms
        self.blocking, self.advisory, self.passed = [], [], []
        self.reviewed, self.profiles = [], {}

    def add(self, blocking, rule, path, line, severity, evidence, fix, check):
        entry = {"rule_id": rule, "file": path, "line": int(line or 1), "severity": severity,
                 "evidence": check_bundle.scrub(str(evidence), self.terms), "fix": fix, "check": check}
        target = self.blocking if blocking else self.advisory
        if entry not in target:
            target.append(entry)

    def ok(self, check, what):
        self.passed.append({"check": check, "checked": what})


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if done.returncode:
        raise UsageError(f"git {args[0]} failed: {done.stderr.strip()[:200]}")
    return done.stdout


def export(repo, ref, dest):
    """The tree of one commit, written to dest (never the caller's working tree)."""
    archive = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref], capture_output=True)
    if archive.returncode:
        raise UsageError(f"cannot export {ref}")
    subprocess.run(["tar", "-x", "-C", str(dest)], input=archive.stdout, check=True)


def is_agent_path(path, text):
    """REV-002: owner requests, kagent manifests, any file in a GitOps path, the RGDs and the grant matrix."""
    if path == MATRIX or path.startswith("rgd/"):
        return True
    if "/gitops/" in "/" + path and path.endswith((".yaml", ".yml", ".md", ".json")):
        return True
    return path.endswith((".yaml", ".yml")) and bool(OWNER_API.search(text) or KAGENT_API.search(text))


def line_of(lines, key, default=1):
    pattern = re.compile(r"^\s*-?\s*" + re.escape(key) + r"\s*:")
    return next((n for n, text in enumerate(lines, 1) if pattern.match(text)), default)


def item_line(lines, value, default):
    pattern = re.compile(r"^\s*-\s*['\"]?" + re.escape(value) + r"['\"]?\s*$")
    return next((n for n, text in enumerate(lines, 1) if pattern.match(text)), default)


def problem_rule(problem):
    """The KRO or NAM rule a rejected owner request breaks."""
    field = problem.split(":", 1)[0]
    if field == "uk8s-secure-agent-identity" or "audience" in field or "callers" in field:
        return "KRO-003"
    if field.startswith("spec.tools"):
        return "KRO-001" if "Required" in problem or "at least" in problem else "KRO-002"
    if "podSecurity" in field:
        return "KRO-004"
    if field in ("metadata.name", "spec.team", "spec.purpose"):
        return "NAM-001"
    return "KRO-007"


def place(line, at):
    """(line, evidence prefix): a rendered set's findings point at the owner request (at) and name the rendered line."""
    return (line, "") if at is None else (at, f"rendered line {line}: ")


def checker_findings(report, display, full, at=None):
    """Naming and schema findings for one file, attributed to display."""
    for item in check_naming.check_paths([str(full)], report.terms):
        line, label = place(item.line, at)
        report.add(True, item.rule_id, display, line, "high", f"{label}{item.message}",
                   "Rename to the convention in naming/CONVENTION.md.", "naming")
    for item in check_schema.check_file(str(full), display, report.terms):
        line, label = place(item.line, at)
        report.add(True, "MAN-001", display, line, "high", f"{label}{item.message}",
                   "Match the pinned CRD schema in schemas/.", "schema")


def manifest_set(report, display_dir, folder, at=None):
    """The manifest check on one agent set: the SEC, MSH, ENC and MAN rules tools/check_manifests.py enforces."""
    docs = []
    for full in sorted(folder.glob("*.y*ml")):
        docs.extend(check_manifests.load_file(str(full), f"{display_dir}/{full.name}"))
    for item in check_manifests.check_set(display_dir, docs, report.terms):
        line, label = place(item.line, at)
        path = display_dir if at is not None else item.path
        report.add(True, item.rule_id, path, line, "high", f"{label}{item.kind} {item.name}: {item.reason}",
                   "Follow the rule's MUST; templates/secure-1.0/ shows a passing set.", "manifests")


def review_owner(report, tree, path, rgds, work):
    full = tree / path
    lines = full.read_text(encoding="utf-8").splitlines()
    sets = []
    for index, instance in enumerate(kro.load_documents(str(full))):
        rgd = kro.rgd_for(rgds, instance)
        if rgd is None:
            report.add(True, "KRO-007", path, line_of(lines, "kind"), "high", "no RGD in rgd/ defines this kind",
                       "Use kind SecureAgent or ClassicSecureAgent.", "kro")
            continue
        spec = instance.get("spec") if isinstance(instance, dict) else None
        purpose_fit(report, path, lines, spec if isinstance(spec, dict) else {})
        try:
            docs = kro.render(rgd, instance)
        except kro.Rejected as error:
            for problem in error.problems:
                key = problem.split(":", 1)[0].split(".")[-1].split("[")[0]
                report.add(True, problem_rule(problem), path, line_of(lines, key, line_of(lines, "spec")), "high",
                           f"owner request rejected: {problem}", "Fix the field so the RGD schema accepts it.", "kro")
            continue
        out = work / "rendered" / f"{path.replace('/', '__')}.{index}"
        out.mkdir(parents=True)
        rendered = out / "rendered.yaml"
        rendered.write_text(kro.dump_documents(docs), encoding="utf-8")
        at = line_of(lines, "kind")
        checker_findings(report, path, rendered, at)
        manifest_set(report, path, out, at)
        sets.append((path, out, RGD_PROFILE.get(instance.get("kind")), at))
        report.ok("kro", f"{path} renders with {rgd.get('metadata', {}).get('name', 'its RGD')}")
    return sets


def purpose_fit(report, path, lines, spec):
    """REV-004: a grant that changes state while the stated purpose promises the agent only reads, and wide grants."""
    said = " ".join(str(spec.get(k, "")) for k in ("description", "systemPrompt"))
    tools = [t for grant in spec.get("tools") or [] if isinstance(grant, dict)
             for t in grant.get("tools") or [] if isinstance(t, str)]
    for tool in tools:
        if not MUTATING.search(tool):
            continue
        line = item_line(lines, tool, line_of(lines, "tools"))
        if READ_ONLY.search(said):
            report.add(True, "REV-004", path, line, "high",
                       f"the description says the agent only reads, but it is granted {tool!r}, which changes state",
                       "Remove the tool, or change the stated purpose and ask for grant review.", "purpose")
        else:
            report.add(False, "REV-004", path, line, "medium",
                       f"{tool!r} changes state; SEC-014 asks for human approval of high-impact tools",
                       "Confirm the purpose needs it and that a human approves its calls.", "purpose")
    if len(tools) > 10:
        report.add(False, "REV-004", path, line_of(lines, "tools"), "medium", f"{len(tools)} tools granted",
                   "Split the agent or justify each grant in the change description.", "purpose")


def detect_profile(folder):
    text = "\n".join(p.read_text(encoding="utf-8") for p in folder.glob("*.y*ml"))
    if re.search(r"^apiVersion:\s*api\.kagent\.dev/v1alpha3", text, re.M):
        return "kagent-1.0"
    if re.search(r"^apiVersion:\s*kagent\.dev/v1alpha2", text, re.M):
        return "kagent-0.9"
    return None


def readiness(report, tree, display, folder, profile, work, at=None):
    """The readiness scan for one set under its kagent profile; static declarations only, so it advises."""
    if profile is None:
        report.add(False, "REV-002", display, 1, "low", "no kagent profile detected; readiness scan not run",
                   "Declare a kagent Agent so the profile can be chosen.", "readiness")
        return
    slug = display.replace("/", "__")
    target, out = work / "scan" / slug, work / "scan-out" / slug
    target.mkdir(parents=True)
    out.mkdir(parents=True)
    for f in folder.glob("*.y*ml"):
        shutil.copy(f, target / f.name)
    shutil.copy(tree / PROFILE_RELEASE[profile], target / "zz-profile-release.yaml")
    done = subprocess.run([sys.executable, "-B", str(TOOLS / "readiness" / "scan.py"), str(target), "--out", str(out)],
                          capture_output=True, text=True)
    report.profiles[display] = profile
    if done.returncode == 2 or not (out / "gap-report.json").is_file():
        report.add(False, "REV-002", display, 1, "medium", f"readiness scan incomplete for profile {profile}",
                   "Run tools/readiness/scan.py on the set and read its diagnostics.", "readiness")
        return
    model = json.loads((out / "gap-report.json").read_text(encoding="utf-8"))
    for row in model["findings"]:
        line, label = place(row["line"], at)
        if at is None and row["file"] != "zz-profile-release.yaml":
            display_file = f"{display}/{row['file']}"
        else:
            display_file = display
        report.add(False, row["rule_id"], display_file, line, row["severity"],
                   f"{label}readiness ({profile}, static): {row['evidence']}", row["fix"], "readiness")
    if not model["findings"]:
        report.ok("readiness", f"{display}: no static gaps for {profile}")


def grants(report, folders, matrix_path, changed_matrix):
    """REV-005: the drift grant comparison (SEC-002, SEC-003) for the agents in the reviewed sets."""
    if changed_matrix:
        report.add(False, "REV-005", MATRIX, 1, "medium", "the change edits the approved grant matrix",
                   "A grant reviewer approves the matrix change on its own, never the author.", "drift")
    try:
        config = drift.matrix(matrix_path)
    except (OSError, ValueError, drift.InputError) as error:
        report.add(True, "REV-005", MATRIX, 1, "high", f"grant matrix unreadable: {type(error).__name__}",
                   f"Add a valid {MATRIX} (format: tools/drift/README.md).", "drift")
        return
    for path, folder in folders:
        try:
            docs = drift.gitops(folder, drift.Audit(config))
        except (drift.InputError, ValueError, OSError) as error:
            report.add(False, "REV-005", path, 1, "low", f"grant comparison not run: {error}", "", "drift")
            continue
        for agent in drift.select(docs, drift.AGENT):
            ns, name = agent.key[2:]
            rows = [r for r in config["grants"] if (r["namespace"], r["agent"]) == (ns, name)]
            actual = drift.agent_grants(agent, docs)
            if actual is None:
                report.add(False, "REV-005", path, 1, "low", f"agent {name}: grants not comparable (the drift "
                           "comparison reads api.kagent.dev/v1alpha3 only)", "Review the grants by hand.", "drift")
                continue
            desired = {(r["server"], t) for r in rows for t in r["tools"]}
            if ns not in config["namespaces"] or actual != desired:
                extra = ", ".join(sorted(f"{s}/{t}" for s, t in actual - desired)) or "none"
                missing = ", ".join(sorted(f"{s}/{t}" for s, t in desired - actual)) or "none"
                report.add(True, "SEC-002", path, 1, "high", f"agent {name}: grants differ from {MATRIX}; "
                           f"not approved: {extra}; approved but absent: {missing}",
                           f"Grant exactly the approved tools, or add a reviewed row to {MATRIX}.", "drift")
            else:
                report.ok("drift", f"{path}: agent {name} grants match {MATRIX}")
            for row in rows:
                backend = docs.get((*drift.BACKEND, ns, row["backend"]))
                if backend is None:
                    report.add(False, "SEC-003", path, 1, "medium", f"agent {name}: no gateway MCP backend "
                               f"{row['backend']} in the set, so the gateway does not enforce the grant",
                               "Install through rgd/ (KRO-006) or add the backend and its policy.", "drift")
                    continue
                policies = [p for p in drift.select(docs, drift.POLICY) if p.key[2] == ns and drift.targets(p, backend)]
                expected = {(row["subject"], t) for t in row["tools"]}
                if len(policies) != 1 or drift.backend_grants(policies[0], backend) != expected:
                    report.add(True, "SEC-003", path, 1, "high", f"agent {name}: the gateway policy for "
                               f"{row['backend']} does not enforce exactly the approved subject and tools",
                               "One MCP Allow policy per backend with the approved tools (KRO-006).", "drift")


def public_safety(report, tree, changed):
    """PUB-001 and SEC-001 over every changed file, with the bundle's own scanner."""
    for path in changed:
        full = tree / path
        if not full.is_file():
            continue
        try:
            lines = full.read_text(encoding="utf-8").splitlines()
        except UnicodeError:
            continue
        for number, line in enumerate(lines, 1):
            for hit in check_bundle.scan_line(line):
                shown = check_bundle.redact(line[hit.start:hit.end], report.terms)
                report.add(True, "SEC-001" if hit.category == "secret" else "PUB-001", path, number, "critical",
                           f"{hit.name} ({hit.category} pattern), shown redacted as {shown}",
                           "Remove the value; use a <UPPER_SNAKE_CASE> placeholder or a Secret reference.",
                           "public-safety")
            for term in check_bundle.denylist_terms_in(line, report.terms):
                report.add(True, "PUB-001", path, number, "critical", f"denylist term #{term}",
                           "Remove the term.", "public-safety")
        for number in check_bundle.secret_manifests(check_bundle.Record(path, lines)):
            report.add(True, "SEC-001", path, number, "critical", "literal value in a Secret's data or stringData",
                       "Reference the Secret; never commit its value.", "public-safety")
    report.ok("public-safety", f"{len(changed)} changed files scanned")


def sync_check(report, tree):
    """REV-006: scripts/sync.sh --check in the exported HEAD tree."""
    done = subprocess.run(["bash", "scripts/sync.sh", "--check"], cwd=tree, capture_output=True, text=True)
    if done.returncode == 0:
        report.ok("sync", "docs/agent-map (map, live map, graph) matches a fresh generation")
        return
    stale = [line.split("stale: ", 1)[1] for line in done.stdout.splitlines() if line.startswith("stale: ")]
    detail = "generated file is stale" if stale else "generation failed: " + (done.stdout + done.stderr)[-300:]
    for path in stale or ["docs/agent-map"]:
        report.add(True, "REV-006", path, 1, "high", detail,
                   "Run bash scripts/sync.sh (the pre-commit hook does) and commit the result.", "sync")


def review(repo, base, head, matrix, terms):
    report = Report(terms)
    names = git(repo, "diff", "--name-status", "--no-renames", base, head).splitlines()
    status = {line.split("\t", 1)[1]: line[0] for line in names if "\t" in line}
    with tempfile.TemporaryDirectory(prefix="review-") as tmp:
        tree, work = Path(tmp, "head"), Path(tmp, "work")
        tree.mkdir()
        work.mkdir()
        export(repo, head, tree)

        def text(path):
            full = tree / path
            return full.read_text(encoding="utf-8", errors="replace") if full.is_file() else ""

        agent_files = sorted(p for p in status if is_agent_path(p, text(p)))
        report.reviewed = [{"file": p, "change": status[p]} for p in agent_files]
        if not agent_files:
            report.ok("scope", "no agent files changed")
            return report
        rgds = []
        for full in sorted((tree / "rgd").glob("*.yaml")):
            rgds.extend(kro.load_documents(str(full)))
        owners = [p for p in agent_files if status[p] != "D" and not p.startswith("rgd/") and OWNER_API.search(text(p))]
        if any(p.startswith("rgd/") for p in agent_files):  # a changed RGD changes every owner request it renders
            owners = sorted(set(owners) | {str(f.relative_to(tree)) for f in (tree / "examples").rglob("*.y*ml")
                                           if OWNER_API.search(f.read_text(encoding="utf-8"))})
        sets = []
        for path in owners:
            sets.extend(review_owner(report, tree, path, rgds, work))
        folders = sorted({str(Path(p).parent) for p in agent_files
                          if p.endswith((".yaml", ".yml")) and p not in owners and not p.startswith("rgd/")
                          and (status[p] == "D" or KIND.search(text(p)))})
        for folder in folders:
            full = tree / folder
            if not full.is_dir():
                continue
            for f in sorted(full.glob("*.y*ml")):
                if KIND.search(f.read_text(encoding="utf-8")):
                    checker_findings(report, f"{folder}/{f.name}", f)
            manifest_set(report, folder, full)
            sets.append((folder, full, detect_profile(full), None))
        for display, folder, profile, at in sets:
            readiness(report, tree, display, folder, profile, work, at)
        grants(report, [(d, f) for d, f, _, _ in sets], Path(matrix) if matrix else tree / MATRIX, MATRIX in status)
        public_safety(report, tree, sorted(p for p in status if status[p] != "D"))
        sync_check(report, tree)
        for check in ("naming", "schema", "manifests"):
            if sets and not any(f["check"] == check for f in report.blocking):
                report.ok(check, f"{len(sets)} reviewed agent sets")
    return report


def verdict(report):
    if report.blocking:
        return f"BLOCKED: {len(report.blocking)} blocking and {len(report.advisory)} advisory findings"
    return f"PASS: no blocking findings, {len(report.advisory)} advisory"


def markdown(report, base, head):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")
    out = ["# Agent change review", "", f"**Verdict:** {verdict(report)}", "",
           f"Base {base}, head {head}. Offline and static: nothing here is a runtime or cluster result.", "",
           "## Reviewed agent files", ""]
    out += [f"- {r['file']} ({r['change']})" for r in report.reviewed] or ["- none"]
    out += ["", "Profiles: " + (", ".join(f"{k} {v}" for k, v in sorted(report.profiles.items())) or "none")]
    for title, rows in (("Blocking", report.blocking), ("Advisory", report.advisory)):
        out += ["", f"## {title} ({len(rows)})", ""]
        if rows:
            out += ["| Rule | File | Line | Severity | Evidence | Fix |", "| --- | --- | --- | --- | --- | --- |"]
            out += ["| " + " | ".join(cell(r[k]) for k in ("rule_id", "file", "line", "severity", "evidence", "fix")) + " |"
                    for r in rows]
        else:
            out.append("None.")
    out += ["", f"## Passed ({len(report.passed)})", ""] + [f"- {p['check']}: {cell(p['checked'])}" for p in report.passed]
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="review.py", description=__doc__.splitlines()[0])
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("--out", default="build/review", help="where review.md and review.json go")
    parser.add_argument("--repo", default=".", help="the git repository (default: the current directory)")
    parser.add_argument("--matrix", help=f"approved grant matrix (default: {MATRIX} in HEAD)")
    parser.add_argument("--denylist", metavar="FILE", help="local file of forbidden terms")
    args = parser.parse_args(argv)
    try:
        terms = check_bundle.load_denylist(args.denylist) or []
        report = review(Path(args.repo), args.base, args.head, args.matrix, terms)
    except (UsageError, check_bundle.UsageError, subprocess.CalledProcessError) as error:
        print(f"review: {error}", file=sys.stderr)
        return 2
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data = {"verdict": verdict(report), "base": args.base, "head": args.head, "reviewed": report.reviewed,
            "profiles": report.profiles, "blocking": report.blocking, "advisory": report.advisory,
            "passed": report.passed}
    (out / "review.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (out / "review.md").write_text(markdown(report, args.base, args.head), encoding="utf-8")
    print(verdict(report))
    for row in report.blocking:
        print(f"blocking: {row['rule_id']}: {row['file']}:{row['line']}: {row['evidence']}")
    return 1 if report.blocking else 0


if __name__ == "__main__":
    sys.exit(main())
