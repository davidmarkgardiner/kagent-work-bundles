"""Build and verify the public, offline Agent Platform Standards export."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import sys
import tempfile

# Isolated Python does not add the script directory to the import path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_bundle as checker


ROOT = Path(__file__).resolve().parent.parent
NAME = "agent-platform-standards"
DIRECTORIES = set("""rules skills templates profiles naming tools scripts cluster rgd policies dashboards catalog charts
                     examples docs docs-site schemas tests evidence""".split())
FILES = set("""versions.lock.json mkdocs.yml requirements-docs.txt AGENTS.md README.md BUNDLE.md
               BACKLOG.md ROADMAP.md WORK-AGENT-PROMPT.md""".split())
PRIVATE_ROOTS = set("""factory specs tasks milestones build .agents .aws .claude .codex .worktrees
                       GOAL.md SPEC.md VISION.md DIRECT-RUN.txt DIRECT-RUN-review.txt
                       DIRECT-RUN-export.txt DIRECT-RUN-hardening2.txt DIRECT-RUN-rebuild-fix2.txt
                       DIRECT-RUN-proofs.txt""".split())
# The break-in suite ships with the bundle: it is defensive testing of the lab, written with placeholders, and the docs link to it.
SOURCE_ONLY_TESTS: set[str] = set()
GENERATED = {
    "FRONT-SHEET.md": "front-sheet.md.tmpl",
    "HUMAN-PREREQUISITES.md": "human-prerequisites.md.tmpl",
    "verify-bundle.sh": "verify-bundle.sh",
}
SCREENSHOTS = {
    f"docs/{folder}/{stem}-{theme}.png"
    for folder, stem in (
        ("agent-map", "agent-map"), ("agent-map/graph", "agent-map"),
        ("agent-map/live", "agent-map"), ("screenshots", "site"),
    )
    for theme in ("dark", "light")
}
CREDENTIAL_FILES = re.compile(r"(?:^|[._-])(?:kubeconfig|tokens?)(?:[._-]|$)", re.I)
KUBE_KIND = re.compile(r"""(?i)(?:^|[,{])\s*["']?kind["']?\s*:\s*["']?(?:Config|Kubeconfig)["']?(?=\s|[,}]|$)""")
KUBE_FIELDS = re.compile(
    r"""(?i)(?:^|[,{])\s*(?:-\s+)?["']?(clusters|users|contexts|current-context|"""
    r"""client-key-data|client-certificate-data|certificate-authority-data)["']?\s*:"""
)
BEARER = re.compile(r"""(?i)\bBearer[ \t]+([A-Za-z0-9_./+=-]{8,})""")
JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
EXTRA_TOKENS = re.compile(
    r"\b(?:glpat-[A-Za-z0-9_-]{15,}|gh[pousr]_[A-Za-z0-9]{20,}|"
    r"npm_[A-Za-z0-9]{30,}|pypi-[A-Za-z0-9_-]{30,})\b"
)
SECRET_FINDING = "secret"
PUBLIC_PRODUCT_NAMES = {"dice", "uk8s"}


class ExportError(Exception):
    """An unsafe input, failed scan or invalid export."""


def denied(path, directory):
    name = path.name.lower()
    if path.parts[0] in PRIVATE_ROOTS or path.parts[:2] == ("docs", "direct-runs"):
        return True
    if path.parts[:3] in {("charts", "uk8s-agent-stack", "charts"), ("charts", "uk8s-agent-stack", "crds")}:
        return True  # staged third-party archives and generated CRDs
    if len(path.parts) >= 2 and path.parts[0] == "tests" and path.parts[1] in SOURCE_ONLY_TESTS:
        return True
    if name.startswith((".git", ".env")) or name in {
        "factory", "specs", "tasks", "milestones", "build", ".worktrees", "__pycache__",
        ".venv", "venv", "node_modules", ".aws", ".kube", ".ssh",
    }:
        return True
    if name.endswith((".pem", ".key")) or name in {"kubeconfig", "token", "tokens"}:
        return True
    return not directory and bool(CREDENTIAL_FILES.search(name))


def entries(folder):
    return sorted(folder.iterdir(), key=lambda path: path.name)


def safe_path(path, terms):
    for pattern in (BEARER, JWT, EXTRA_TOKENS):
        path = pattern.sub("[redacted]", path)
    path = re.sub(re.escape(PRIVATE_MODEL_GATEWAY), "[redacted]", path, flags=re.I)
    return checker.scrub(path, terms)


def copy_tree(source, destination, terms, top=True, prefix=Path()):
    for entry in entries(source):
        relative = prefix / entry.name
        mode = entry.lstat().st_mode
        directory = stat.S_ISDIR(mode)
        if denied(relative, directory):
            continue
        label = safe_path(relative.as_posix(), terms)
        if top and entry.name not in DIRECTORIES | FILES:
            raise ExportError(f"{label}:1: unknown top-level path")
        if top and directory != (entry.name in DIRECTORIES):
            raise ExportError(f"{label}:1: unexpected top-level path type")
        target = destination / entry.name
        if directory:
            target.mkdir()
            copy_tree(entry, target, terms, False, relative)
        elif stat.S_ISREG(mode):
            shutil.copyfile(entry, target)
            target.chmod(0o755 if mode & 0o111 else 0o644)
        else:
            raise ExportError(f"{label}:1: expected a regular file or directory")


def inventory(root, terms):
    """Walk every output path, including paths the general bundle checker skips."""
    for current, dirs, files in os.walk(root, onerror=checker._raise):
        for name in sorted(dirs + files):
            path = Path(current) / name
            relative = path.relative_to(root)
            mode = path.lstat().st_mode
            directory = stat.S_ISDIR(mode)
            label = safe_path(relative.as_posix(), terms)
            if denied(relative, directory):
                raise ExportError(f"{label}:1: denied output path")
            if not directory and not stat.S_ISREG(mode):
                raise ExportError(f"{label}:1: expected a regular file or directory")
            if len(relative.parts) == 1:
                allowed = DIRECTORIES if directory else FILES | GENERATED.keys() | {"SHA256SUMS"}
                if name not in allowed:
                    raise ExportError(f"{label}:1: unknown output path")
            yield relative, directory


def plain_png(data):
    """Allow the repository's screenshot format, with no ancillary chunks or trailing data."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset = 8
    while offset + 12 <= len(data):
        length = int.from_bytes(data[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        offset += 12 + length
        if kind == b"IEND":
            return length == 0 and offset == len(data)
        if kind not in {b"IHDR", b"IDAT"}:
            return False
    return False


# PUB-001 (Sol A9): a Kubernetes service name observed on a cluster is an environment value. In evidence and docs a
# <service>.<namespace>.svc.cluster.local name is allowed only for this bundle's own uk8s-* namespaces (its public
# naming convention), kube-dns in kube-system, or placeholders; anything else must become <PLACEHOLDER> text.
OBSERVED_SERVICE = re.compile(r"(?<![<\w.-])([a-z0-9][a-z0-9-]*)\.([a-z0-9][a-z0-9-]*)\.svc\.cluster\.local\b")
OBSERVED_ROOTS = ("evidence/", "docs/")
PRIVATE_MODEL_GATEWAY = ".".join(("ai-gateway", "agentgateway-system"))


def observed_service_findings(record):
    if not record.path.startswith(OBSERVED_ROOTS):
        return
    for number, line in enumerate(record.lines, 1):
        for match in OBSERVED_SERVICE.finditer(line):
            service, namespace = match[1], match[2]
            if namespace.startswith("uk8s-") or (service, namespace) == ("kube-dns", "kube-system"):
                continue
            yield number, "public-safety: observed service name outside the uk8s-* namespaces [redacted]"


def extra_findings(record):
    yield from observed_service_findings(record)
    fields = {}
    kube_kind = False
    for number, line in enumerate(record.lines, 1):
        if PRIVATE_MODEL_GATEWAY in line.lower():
            yield number, "public-safety: private model gateway hostname [redacted]"
        kube_kind |= bool(KUBE_KIND.search(line))
        for field in KUBE_FIELDS.finditer(line):
            fields.setdefault(field[1].lower(), number)
        for pattern in (BEARER, JWT, EXTRA_TOKENS):
            for match in pattern.finditer(line):
                if not checker.is_placeholder(match[1] if match.lastindex else match[0]):
                    yield number, f"{SECRET_FINDING}: token-like value [redacted]"
    kube_fields = {"clusters", "users", "contexts", "current-context"}
    if (kube_kind and fields) or len(kube_fields & fields.keys()) >= 3:
        yield min(fields.values()), f"{SECRET_FINDING}: kubeconfig structure [redacted]"
    for key in fields.keys() - kube_fields:
        yield fields[key], f"{SECRET_FINDING}: kubeconfig credential field [redacted]"


def scan(root, terms):
    records, findings = [], set()
    for relative, directory in inventory(root, terms):
        path = relative.as_posix()
        for term in checker.denylist_terms_in(path, terms):
            findings.add((path, 1, f"denylist: path matches term #{term}"))
        for hit in checker.scan_line(path):
            findings.add((path, 1, f"{hit.category}: {hit.name} in path [redacted]"))
        if any(pattern.search(path) for pattern in (BEARER, JWT, EXTRA_TOKENS)):
            findings.add((path, 1, f"{SECRET_FINDING}: token-like value in path [redacted]"))
        if PRIVATE_MODEL_GATEWAY in path.lower():
            findings.add((path, 1, "public-safety: private model gateway hostname in path [redacted]"))
        if directory:
            continue
        data = (root / relative).read_bytes()
        if path in SCREENSHOTS and plain_png(data):
            continue
        try:
            if b"\0" in data:
                raise ValueError
            lines = data.decode("utf-8-sig").splitlines()
        except (UnicodeError, ValueError):
            findings.add((path, 1, "unsupported binary or non-UTF-8 file"))
            continue
        record = checker.Record(path, lines)
        records.append(record)
        findings.update((path, line, message) for line, message in extra_findings(record))

    # Pass the complete output inventory to the existing scanner, including fixtures and tools/site.
    context = checker.Context(root, len(records), records, None)
    for finding in checker.check_public_safety(context)[0]:
        category, name, _ = finding.message.split(": ", 2)
        findings.add((finding.path, finding.line, f"{category}: {name} [redacted]"))
    for record in records:
        # The source check exempts some planning filenames. The export has no such exemptions.
        for number, line in enumerate(record.lines, 1):
            for term in checker.denylist_terms_in(line, terms):
                findings.add((record.path, number, f"denylist: content matches term #{term}"))
    for path, line, message in sorted(findings):
        print(f"public-safety: {safe_path(path, terms)}:{line}: {message}", file=sys.stderr)
    if findings:
        raise ExportError(f"public-safety: {len(findings)} findings")
    state = "local denylist applied" if terms else "no local denylist terms"
    print(f"export public-safety: OK ({len(records)} text files, {state})", flush=True)


def checksums(root, terms):
    paths = sorted(path.as_posix() for path, directory in inventory(root, terms)
                   if not directory and path.as_posix() != "SHA256SUMS")
    result = []
    for path in paths:
        digest = hashlib.sha256((root / path).read_bytes()).hexdigest()
        escaped = path.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")
        prefix = "\\" if path != escaped else ""
        result.append(f"{prefix}{digest}  {escaped}\n")
    return "".join(result)


REVIEW_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REVIEW_HASH = re.compile(r"^([0-9a-f]{64})  (\S+)$")


def read_review(path):
    """Sol A7: the screenshot review record, a text file kept outside the source tree:
        reviewer: <name>
        date: <YYYY-MM-DD>
        <sha256>  <bundle path of a shipped PNG>     (one line per screenshot, as sha256sum prints it)
    Returns (reviewer, date, {path: sha256})."""
    path = Path(path).resolve()
    if path.is_relative_to(ROOT):
        raise ExportError("screenshot review record must be kept outside the source tree")
    reviewer = date = None
    hashes = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("reviewer:"):
            reviewer = line.partition(":")[2].strip()
        elif line.startswith("date:"):
            date = line.partition(":")[2].strip()
        elif REVIEW_HASH.match(line):
            digest, name = REVIEW_HASH.match(line).groups()
            hashes[name] = digest
        else:
            raise ExportError(f"screenshot review record:{number}: not 'reviewer:', 'date:' or '<sha256>  <path>'")
    if not reviewer:
        raise ExportError("screenshot review record: no reviewer")
    if not date or not REVIEW_DATE.match(date):
        raise ExportError("screenshot review record: date must be YYYY-MM-DD")
    return reviewer, date, hashes


def verify_review(stage, review):
    """Every PNG staged for publication must be listed with its exact SHA-256, and nothing else may be listed."""
    reviewer, date, hashes = review
    staged = {name: hashlib.sha256((stage / name).read_bytes()).hexdigest()
              for name in sorted(SCREENSHOTS) if (stage / name).is_file()}
    for name, digest in staged.items():
        if name not in hashes:
            raise ExportError(f"{name}:1: staged screenshot missing from the screenshot review record")
        if hashes[name] != digest:
            raise ExportError(f"{name}:1: staged screenshot differs from the reviewed one (SHA-256 mismatch)")
    extra = sorted(set(hashes) - set(staged))
    if extra:
        raise ExportError(f"screenshot review record lists files that are not staged: {', '.join(extra)}")
    print(f"Screenshot review: {len(staged)} staged screenshot(s) match the record by {reviewer} on {date}")


def build(out, terms, review=None):
    out = out.resolve()
    if out.is_relative_to(ROOT):
        raise ExportError("OUT_DIR must be outside the source tree")
    destination = out / NAME
    out.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(destination):
        raise ExportError("destination already exists; use a fresh OUT_DIR")
    with tempfile.TemporaryDirectory(prefix=".standards-export-", dir=out) as temp:
        stage = Path(temp) / NAME
        stage.mkdir()
        copy_tree(ROOT, stage, terms)
        agents = stage / "AGENTS.md"
        original = agents.read_text(encoding="utf-8")
        marker = "<!-- software-factory:"
        start, separator, rest = original.partition(marker + "start -->")
        if separator:
            _, end, public_tail = rest.partition(marker + "end -->")
            if not end:
                raise ExportError("AGENTS.md:1: unterminated factory instructions")
            agents.write_text(start.rstrip() + "\n" + public_tail, encoding="utf-8")
        for target, template in GENERATED.items():
            source = stage / "scripts" / "export" / template
            shutil.copyfile(source, stage / target)
            (stage / target).chmod(0o755 if target.endswith(".sh") else 0o644)
        (stage / "SHA256SUMS").write_text(checksums(stage, terms), encoding="utf-8")
        scan(stage, terms)
        if review is not None:
            verify_review(stage, review)
        stage.rename(destination)
    print(f"Exported {destination}")
    print("Run these commands manually from a separate publication workspace:")
    repo_url = shlex.quote(os.environ.get("PUBLIC_REPO_URL") or "<PUBLIC_REPO_URL>")
    print(f"git clone -- {repo_url} public-repository")
    print("cd public-repository")
    print(f"cp -a -- {shlex.quote(str(destination))} .")
    print(f"./{NAME}/verify-bundle.sh")
    print(f"git add -- {NAME}")
    print(f"git commit -m 'Add Agent Platform Standards bundle' -- {NAME}")
    print("git " + "push")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "publish", "verify"))
    parser.add_argument("path", type=Path)
    parser.add_argument("--screenshot-review", metavar="RECORD", type=Path,
                        help="publish only: the screenshot review record (reviewer, date, SHA-256 of each shipped "
                             "screenshot; docs/EXPORT.md), kept outside the source tree")
    args = parser.parse_args()
    try:
        denylist = os.environ.get("PUBLIC_SAFETY_DENYLIST")
        if args.action == "publish":
            # Sol A9: publication staging needs the approved private denylist and a recorded screenshot review.
            if not denylist:
                print("export: publish refused: set PUBLIC_SAFETY_DENYLIST to the approved private denylist",
                      file=sys.stderr)
                return 2
            if not args.screenshot_review:
                print("export: publish refused: complete the screenshot disclosure review (docs/EXPORT.md) and pass "
                      "--screenshot-review <record>", file=sys.stderr)
                return 2
        elif args.action == "build" and not denylist:
            print("export: warning: PUBLIC_SAFETY_DENYLIST is not set; this is a dry export, not for publication "
                  "(use publish with the approved denylist)", file=sys.stderr)
        terms = [term for term in checker.load_denylist(denylist)
                 if term.casefold() not in PUBLIC_PRODUCT_NAMES] if denylist else None
        review = None
        if args.action == "publish":
            # Sol A7: an empty list (or one holding only the public product names) would scan for nothing.
            if not terms:
                print("export: publish refused: PUBLIC_SAFETY_DENYLIST has no effective terms (empty, comments only, "
                      "or only public product names)", file=sys.stderr)
                return 2
            try:
                review = read_review(args.screenshot_review)
            except OSError:
                print("export: publish refused: cannot read the screenshot review record", file=sys.stderr)
                return 2
        if args.action in ("build", "publish"):
            build(args.path, terms, review)
        else:
            scan(args.path, terms)
            expected = checksums(args.path, terms).encode("utf-8")
            if (args.path / "SHA256SUMS").read_bytes() != expected:
                raise ExportError("SHA256SUMS:1: file inventory or content differs")
            print("SHA256SUMS: OK", flush=True)
        return 0
    except ExportError as error:
        print(f"export: {error}", file=sys.stderr)
        return 1
    except checker.UsageError:
        print("export: cannot read PUBLIC_SAFETY_DENYLIST", file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as error:
        # Filesystem errors can contain raw paths supplied by an untrusted source tree.
        print(f"export: unable to complete operation ({type(error).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
