"""Check that the assurance matrix tracks the bundle's rule statuses."""

import argparse
from pathlib import Path
import re

from check_bundle import CONVENTION, EVIDENCE_AREAS, Record, lab_evidence_problems, parse_rules, split_fences


REPORT = "docs/ASSURANCE.md"
HEADER = "| Rule | Meaning | Rule status | Bundle allows lab-proven | Lab evidence | Offline enforcement |"
RULE_ID = re.compile(r"[A-Z]{2,5}-[0-9]{3}")


def check_assurance(root):
    paths = sorted((root / "rules").glob("*.md"))
    if (root / CONVENTION).is_file():
        paths.append(root / CONVENTION)
    records = [Record(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8").splitlines())
               for path in paths]
    rules, heading_findings = parse_rules(records)
    findings = [f"{item.path}:{item.line}: {item.message}" for item in heading_findings]
    if not rules:
        findings.append("no rule definitions found")
    try:
        lines, _ = split_fences((root / REPORT).read_text(encoding="utf-8").splitlines())
    except OSError as error:
        return findings + [f"{REPORT}: {error.strerror}"]

    if lines.count(HEADER) != 1:
        return findings + [f"{REPORT}: expected one assurance matrix header"]
    start = lines.index(HEADER) + 1
    expected = {rule.id: rule for rule in rules}
    seen = set()
    for number, line in enumerate(lines[start + 1:], start + 2):
        if not line.startswith("|"):
            break
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        rule_id = cells[0]
        location = f"{REPORT}:{number}: {rule_id}"
        if len(cells) != 6 or not all(cells) or not RULE_ID.fullmatch(rule_id):
            findings.append(f"{location}: expected six populated assurance columns and a rule ID")
            continue
        if rule_id in seen:
            findings.append(f"{location}: duplicate rule row")
        seen.add(rule_id)
        rule = expected.get(rule_id)
        if rule is None:
            findings.append(f"{location}: unknown rule")
            continue
        status = rule.fields.get("Status", (0, ""))[1]
        statuses = {value.strip() for value in status.split(",")}
        area = rule_id.partition("-")[0]
        evidence = rule.fields.get("Lab evidence", (0, ""))[1]
        allows = ("lab-proven" in statuses and "work-unverified" in statuses
                  and (area not in EVIDENCE_AREAS or not list(lab_evidence_problems(evidence, status))))
        if cells[2] != status:
            findings.append(f"{location}: status must match the rule text ({status})")
        if cells[3] != ("yes" if allows else "no"):
            findings.append(f"{location}: lab-proven permission must match the rule and evidence format")

    findings.extend(f"{REPORT}: missing rule {rule_id}" for rule_id in sorted(expected.keys() - seen))
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    findings = check_assurance(args.root)
    for finding in findings:
        print(finding)
    if not findings:
        print("check_assurance: OK")
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
