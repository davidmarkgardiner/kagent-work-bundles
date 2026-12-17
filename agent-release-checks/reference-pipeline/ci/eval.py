"""Golden-question eval for the agents in a release, run before it is promoted
anywhere. Each release/evals/<agent>.json lists questions and what a good answer
must (or must not) contain, or must equal. Every case is asked several times and
scored as a pass rate, because real model answers vary. An agent passes when its
pass rate reaches its threshold.

The bar comes from ci/eval-policy.json, not from the release: the threshold used
is the higher of the suite's and the policy's, and every agent the release ships
(--agents) must have a suite with enough cases.

Writes a JSON report bound to the release and artifact digest; exits 1 on fail.
  python3 ci/eval.py --suite DIR --agents NS/A,NS/B --namespace NS
                     --controller URL --report FILE
"""
import argparse, glob, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "release" / "smoke"))
from agent_smoke import ask, normalise  # noqa: E402

POLICY = json.loads((ROOT / "ci" / "eval-policy.json").read_text())


def judge(case, ok, text, err):
    """(passed, why) for one answer."""
    if not ok:
        return False, err
    low = text.lower()
    if "expect_exact" in case and normalise(text) != normalise(case["expect_exact"]):
        return False, f"expected exactly {case['expect_exact']!r}"
    missing = [p for p in case.get("expect_contains", []) if p.lower() not in low]
    if missing:
        return False, f"missing {missing}"
    banned = [p for p in case.get("expect_not_contains", []) if p.lower() in low]
    if banned:
        return False, f"contains {banned}"
    return True, ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", required=True)
    ap.add_argument("--agents", required=True, help="agents the release ships, NAME,NAME")
    ap.add_argument("--namespace", default="kagent", help="where the eval copies run")
    ap.add_argument("--controller", default="http://localhost:18083")
    ap.add_argument("--report", required=True)
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()
    repeats = int(POLICY.get("repeats", 1))

    suites = {}
    for f in sorted(glob.glob(os.path.join(args.suite, "*.json"))):
        spec = json.load(open(f))
        suites[spec["agent"].rpartition("/")[2]] = spec

    results = []
    for name in [a for a in args.agents.split(",") if a]:
        spec = suites.get(name)
        if not spec or len(spec.get("cases", [])) < POLICY["min_cases_per_agent"]:
            results.append({"agent": name, "score": 0.0, "threshold": POLICY["min_threshold"], "passed": False,
                            "cases": [], "why": f"needs at least {POLICY['min_cases_per_agent']} eval case(s) "
                                                f"in release/evals"})
            continue
        threshold = max(float(spec.get("threshold", 1.0)), float(POLICY["min_threshold"]))
        cases = []
        for c in spec["cases"]:
            runs = []
            for _ in range(repeats):
                ok, text, err, ms = ask(args.controller, args.namespace, name, c["question"], args.timeout)
                passed, why = judge(c, ok, text, err)
                runs.append({"passed": passed, "why": why, "answer": text[:300], "ms": ms})
            rate = sum(r["passed"] for r in runs) / len(runs)
            fail = next((r for r in runs if not r["passed"]), None)
            cases.append({"name": c["name"], "pass_rate": round(rate, 2), "runs": len(runs),
                          "why": fail["why"] if fail else "", "answer": (fail or runs[0])["answer"]})
        score = sum(c["pass_rate"] for c in cases) / len(cases)
        results.append({"agent": name, "score": round(score, 2), "threshold": threshold,
                        "passed": score >= threshold, "cases": cases})

    print(f"{'AGENT':16} {'SCORE':6} {'NEEDS':6} RESULT   ({repeats} runs per question)")
    for r in results:
        print(f"{r['agent']:16} {r['score']:<6} {r['threshold']:<6} {'PASS' if r['passed'] else 'FAIL'}")
        if r.get("why"):
            print(f"  {r['why']}")
        for c in r["cases"]:
            if c["pass_rate"] < 1:
                print(f"  {c['name']}: {c['pass_rate']:.0%} passed; {c['why']}  answer={c['answer'][:100]!r}")
    report = {"release": os.environ.get("RELEASE"), "digest": os.environ.get("DIGEST"),
              "passed": bool(results) and all(r["passed"] for r in results), "agents": results}
    Path(args.report).write_text(json.dumps(report, indent=2))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
