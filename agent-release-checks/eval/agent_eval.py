"""Per-agent release eval: does each agent use its model, skills and tools well?

Reads one checks file per agent (checks/<agent>.yaml, started by
gen_checks.py) and asks every question several times through kagent's A2A
endpoint. Each case passes on a run when the answer:
  expect_exact         equals this (case, spaces, quotes, end punctuation ignored)
  expect_contains      contains every phrase
  expect_not_contains  contains none of these phrases
  expect_tool_call     shows the agent called this tool while answering
An agent's score is the average pass rate of its cases; it passes when the
score reaches its threshold (never below the policy minimum).

Coverage is enforced against the live Agent: every skill and every tool the
Agent declares needs at least one case, and a case still saying TODO fails.
So adding a tool to an agent without a question for it blocks the release.

  python3 agent_eval.py --checks checks/ --controller http://localhost:8083 \
      [--agent kagent/k8s-agent ...] [--namespace NS] [--report report.json]
--namespace runs the questions against copies of the agents in another
namespace (an eval namespace), while coverage still reads each Agent there.
Exit 1 if any agent fails. Needs PyYAML.
"""
import argparse
import glob
import json
import os
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "smoke"))
from agent_checks import ask, declared_skills, kagent_get, normalise, tool_calls  # noqa: E402

POLICY = {"min_threshold": float(os.environ.get("EVAL_MIN_THRESHOLD", "0.8")),
          "min_repeats": int(os.environ.get("EVAL_MIN_REPEATS", "3"))}


def judge(case, ok, text, err, called):
    if not ok:
        return False, err
    if "TODO" in str(case.get("question", "")):
        return False, "question still says TODO"
    low = text.lower()
    if "expect_exact" in case and normalise(text) != normalise(str(case["expect_exact"])):
        return False, f"expected exactly {case['expect_exact']!r}"
    missing = [p for p in case.get("expect_contains") or [] if str(p).lower() not in low]
    if missing:
        return False, f"missing {missing}"
    banned = [p for p in case.get("expect_not_contains") or [] if str(p).lower() in low]
    if banned:
        return False, f"contains {banned}"
    tool = case.get("expect_tool_call")
    if tool and tool not in called:
        return False, f"did not call {tool} (called {called or 'nothing'})"
    return True, ""


def cases_of(spec):
    """Flatten a checks file into (section, label, case) triples."""
    out = []
    if spec.get("ping"):
        out.append(("model", "ping", spec["ping"]))
    for c in spec.get("model") or []:
        out.append(("model", c.get("name", c.get("question", "")[:40]), c))
    for c in spec.get("skills") or []:
        out.append(("skill", c.get("skill", "?"), c))
    for c in spec.get("tools") or []:
        out.append(("tool", c.get("tool", "?"), c))
    return out


def coverage_gaps(spec, agent):
    """Declared skills and tools with no case in the checks file."""
    gaps = []
    if agent is None:
        return ["Agent not found in the cluster"]
    have_skills = {c.get("skill") for c in spec.get("skills") or []}
    for s in declared_skills(agent):
        short = s.rstrip("/").rpartition("/")[2]
        if s not in have_skills and short not in have_skills:
            gaps.append(f"no case for skill {s}")
    have_tools = {c.get("tool") for c in spec.get("tools") or []}
    for t in ((agent.get("spec") or {}).get("declarative") or {}).get("tools") or []:
        if t.get("agent"):
            name = t["agent"].get("name")
            if name not in have_tools:
                gaps.append(f"no case for sub-agent {name}")
            continue
        for name in (t.get("mcpServer") or {}).get("toolNames") or []:
            if name not in have_tools:
                gaps.append(f"no case for tool {name}")
    return gaps


def run_agent(spec, args):
    ns, _, name = spec["agent"].rpartition("/")
    run_ns = args.namespace or ns or "kagent"
    threshold = max(float(spec.get("threshold", 1.0)), POLICY["min_threshold"])
    repeats = max(int(spec.get("repeats", POLICY["min_repeats"])), POLICY["min_repeats"])
    agent = kagent_get(run_ns, "agents", name)
    gaps = coverage_gaps(spec, agent)
    result = {"agent": spec["agent"], "threshold": threshold, "repeats": repeats, "gaps": gaps, "cases": []}
    for section, label, case in cases_of(spec):
        runs = []
        for _ in range(repeats):
            ok, text, err, ms, body = ask(args.controller, run_ns, name, case["question"], args.timeout)
            passed, why = judge(case, ok, text, err, tool_calls(body))
            runs.append({"passed": passed, "why": why, "answer": text[:300], "ms": ms})
        rate = sum(r["passed"] for r in runs) / len(runs)
        bad = next((r for r in runs if not r["passed"]), None)
        result["cases"].append({"section": section, "name": label, "pass_rate": round(rate, 2),
                                "why": bad["why"] if bad else "", "answer": (bad or runs[0])["answer"]})
    cases = result["cases"]
    result["score"] = round(sum(c["pass_rate"] for c in cases) / len(cases), 2) if cases else 0.0
    result["passed"] = bool(cases) and not gaps and result["score"] >= threshold
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--checks", required=True, help="directory of <agent>.yaml checks files")
    ap.add_argument("--agent", action="append", default=[],
                    help="NS/NAME that must be evaluated (repeatable); default: every checks file")
    ap.add_argument("--namespace", default="", help="run against the agents in this namespace instead")
    ap.add_argument("--controller", default="http://localhost:8083")
    ap.add_argument("--report", default="")
    ap.add_argument("--timeout", type=int, default=120)
    args = ap.parse_args()

    specs = {}
    for f in sorted(glob.glob(os.path.join(args.checks, "*.y*ml"))):
        spec = yaml.safe_load(open(f))
        specs[spec["agent"].rpartition("/")[2]] = spec
    wanted = [a.rpartition("/")[2] for a in args.agent] or sorted(specs)

    results = []
    for name in wanted:
        if name not in specs:
            results.append({"agent": name, "passed": False, "score": 0.0, "threshold": POLICY["min_threshold"],
                            "gaps": ["no checks file: run gen_checks.py and fill it in"], "cases": []})
            continue
        results.append(run_agent(specs[name], args))

    print(f"{'AGENT':30} {'SCORE':6} {'NEEDS':6} RESULT")
    for r in results:
        print(f"{r['agent']:30} {r['score']:<6} {r['threshold']:<6} {'PASS' if r['passed'] else 'FAIL'}")
        for g in r.get("gaps") or []:
            print(f"  coverage: {g}")
        for c in r["cases"]:
            if c["pass_rate"] < 1:
                print(f"  {c['section']} {c['name']}: {c['pass_rate']:.0%} passed; {c['why']}  "
                      f"answer={c['answer'][:100]!r}")
    report = {"release": os.environ.get("RELEASE"), "digest": os.environ.get("DIGEST"),
              "passed": bool(results) and all(r["passed"] for r in results), "agents": results}
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
