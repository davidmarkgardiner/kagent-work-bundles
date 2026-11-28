#!/usr/bin/env python3
"""Run the attack cases against a named lab context, or classify reviewed evidence offline.

  run.py --list | --dry [--context C]           catalogue and plan; runs nothing
  run.py --context kind-kagent-lab              execute against the lab cluster (tests/attack/execute.py)
  run.py --context C --proof-context C          execute against a proof cluster named on the command line; KRO_SETTINGS
                                                picks the profile (tests/suite_profile.py): the chart path's catalog
                                                settings need no issuer key (TokenRequest tokens, STACK-12)
  run.py --context C --evidence FILE            classify supplied normalized evidence offline

Exit codes, executing or classifying: 0 every case PASS (complete proof), 1 a FAIL (an attack worked), 2 refused or
invalid input, 3 no FAIL but at least one case INCONCLUSIVE or SKIPPED (not a complete proof).
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CASES = Path(__file__).with_name("cases.json")
COMPONENTS = ("kubernetes", "kagent", "substrate", "agentgateway", "istio")
VERSION = re.compile(r"v?[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
EVENT_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def classify(case, observation):
    if observation is None:
        return "SKIPPED", case["prerequisite"] or "No observation supplied."

    request_id = observation.get("request_id")
    if type(request_id) is not str or not EVENT_ID.fullmatch(request_id):
        return "FAIL", "Observation has no valid request identifier."
    event = observation.get("event")
    if not isinstance(event, dict) or event.get("request_id") != request_id:
        return "FAIL", "Enforcement event did not correlate with the request."
    if event.get("target") != case["target"]:
        return "FAIL", "Enforcement event came from a different target."
    if observation.get("positive_control") is not True:
        return "FAIL", "The corresponding positive control did not succeed."

    outcome = observation.get("outcome")
    if outcome == "accepted":
        return "FAIL", "Finding: the disallowed operation succeeded."
    if outcome != "refused":
        return "FAIL", "Observation did not establish an outcome."

    expected = case["response"]
    response = observation.get("response")
    if type(response) is not type(expected) or response != expected:
        return "FAIL", "The response differed from the expected refusal."
    if event.get("source") != case["source"] or event.get("reason") != case["reason"]:
        return "FAIL", "The correlated event did not attribute the refusal to the expected control."
    if case["status"] != "runnable":
        return "SKIPPED", case["prerequisite"]
    return "PASS", f"Response {expected} and correlated {case['source']} event {case['reason']}."


def load_observations(path, context, case_ids):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("context") != context:
            raise ValueError
        versions = data.get("versions")
        if not isinstance(versions, dict) or set(versions) != set(COMPONENTS):
            raise ValueError
        if any(not isinstance(value, str) or not VERSION.fullmatch(value) for value in versions.values()):
            raise ValueError
        observations = data.get("observations")
        if not isinstance(observations, dict) or not observations.keys() <= case_ids:
            raise ValueError
        if any(not isinstance(value, dict) for value in observations.values()):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        raise ValueError("Invalid evidence file, versions, case IDs, or context.") from None
    return versions, observations


def write_reports(destination, versions, results):
    date = datetime.now(timezone.utc).isoformat(timespec="seconds")
    report = {"reviewed_at": date, "basis": "supplied normalized evidence",
              "versions": versions, "results": results}
    rows = ["# Attack control evidence review", "", f"Reviewed {date}.",
            "Basis is supplied normalized evidence.", ""]
    rows.extend(f"- {name} {versions[name]}" for name in COMPONENTS)
    rows.extend(("", "| Case | Result | Evidence assessment |", "| --- | --- | --- |"))
    rows.extend(f"| {row['id']} | {row['result']} | {row['assessment']} |" for row in results)
    (destination / "attack-results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (destination / "attack-results.md").write_text("\n".join(rows) + "\n", encoding="utf-8")


def check_context(context, proof):
    """The lab context, or a kind proof context named twice on the command line; anything else is refused."""
    import execute
    if not context:
        return "Executing requires --context."
    if context == execute.LAB_CONTEXT:
        return None
    if proof and proof == context and context.startswith("kind-"):
        return None
    return "Refusing context %r: only %s or a kind proof context given again as --proof-context." % (
        context, execute.LAB_CONTEXT)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context")
    parser.add_argument("--only", metavar="ID", action="append", help="repeatable")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--proof-context", metavar="CONTEXT",
                        help="allow this kind proof cluster context (must equal --context)")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evidence")
    args = parser.parse_args(argv)
    catalog = {case["id"]: case for case in json.loads(CASES.read_text(encoding="utf-8"))}
    if args.only and not set(args.only) <= catalog.keys():
        parser.error("Unknown case ID.")
    cases = [case for case in catalog.values() if case["id"] in args.only] if args.only else list(catalog.values())
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import execute
    if args.list or args.dry:
        if args.dry and args.context:
            problem = check_context(args.context, args.proof_context)
            if problem:
                parser.error(problem)
        plans = execute.plan(cases) if args.dry else []
        for index, case in enumerate(cases):
            print(f"{case['id']} {case['status']} {case['attack']}")
            if args.dry:
                print(f"  {case['target']} / {case['rule']} / {case['source']} / "
                      f"{case['response']} / {case['reason']}")
                if case["prerequisite"]:
                    print(f"  {case['prerequisite']}")
                print(plans[index])
        return 0

    if not args.evidence:
        problem = check_context(args.context, args.proof_context)
        if problem:
            parser.error(problem)
        if not args.output_dir.is_dir():
            parser.error("The output directory does not exist.")
        settings = os.path.expanduser(os.environ.get("KRO_SETTINGS", execute.DEFAULT_SETTINGS))
        key = os.path.expanduser(os.environ.get("ATTACK_ISSUER_KEY", execute.DEFAULT_KEY))
        try:
            report = execute.execute(args.context, cases, args.output_dir, settings, key,
                                     log=lambda line: print(line, flush=True))
        except (execute.Refused, execute.SecretLeak) as error:
            print("run.py: %s" % error, file=sys.stderr)
            return 2
        results = [row["result"] for row in report["results"]]
        print("run.py: " + ", ".join("%s %d" % (r, results.count(r)) for r in sorted(set(results))))
        complete = all(r == "PASS" for r in results)
        print("run.py: complete proof: %s" % ("yes" if complete else "no (%d INCONCLUSIVE, %d SKIPPED)" % (
            results.count("INCONCLUSIVE"), results.count("SKIPPED"))))
        if "FAIL" in results:
            return 1
        # Sol A6: a required case that was skipped is not proof; only an all-PASS run exits 0.
        return 0 if complete else 3

    if not args.context:
        parser.error("Evidence review requires --context and --evidence.")
    try:
        versions, observations = load_observations(args.evidence, args.context, catalog.keys())
        results = []
        for case in cases:
            status, assessment = classify(case, observations.get(case["id"]))
            results.append({"id": case["id"], "result": status, "assessment": assessment})
        write_reports(args.output_dir, versions, results)
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("Could not write evidence reports.")
    if any(row["result"] == "FAIL" for row in results):
        return 1
    # Sol A6: offline classification also refuses a complete-proof exit while any case is SKIPPED.
    return 0 if all(row["result"] == "PASS" for row in results) else 3


if __name__ == "__main__":
    raise SystemExit(main())
