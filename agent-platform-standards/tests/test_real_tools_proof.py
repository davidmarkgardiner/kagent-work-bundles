"""Offline regression for the live event check with stubbed Kubernetes and MCP replies."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parent.parent
RUN_ID = "test-run-1"
REASON = "UK8SProofProbe-" + RUN_ID
GRANTED = ["uk8s-sentinel-investigator", "uk8s-warden-completion"]

STUBS = """
set -euo pipefail
source scripts/kro/proof-checks.sh
failures=0
server=uk8s-k8s-reader-mcp
base=stub
work=$STUB_DIR
run_id=$REAL_TOOLS_RUN_ID
probe_events=()
first() { head -n 1 <<<"$1"; }
k() {
  echo "k $*" >> "$STUB_DIR/calls"
  case " $* " in
    *" create "*) cat > "$STUB_DIR/created.$(wc -l < "$STUB_DIR/calls")"; [ "$CREATE_FAILS" != yes ] ;;
    *" get pods "*) printf '%s-agent' "$2" ;;
    *) return 0 ;;
  esac
}
mcp() { echo "mcp $*" >> "$STUB_DIR/calls"; printf '%s\\n' "$MCP_REPLY"; }
"""


def section(text, start, end):
    return text.split(start, 1)[1].split(end, 1)[0]


@unittest.skipUnless(shutil.which("jq"), "jq required by the live proof")
class RealToolsProofTests(unittest.TestCase):
    def setUp(self):
        self.prove = (ROOT / "scripts/real-tools/prove.sh").read_text()
        self.event_check = section(self.prove, "# Events:", "# An agent without")
        self.delete = re.search(r"^delete_probe_events\(\) \{.*?^\}$", self.prove, re.S | re.M).group(0)

    def run_check(self, reply, create_fails="no"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        open(os.path.join(tmp, "calls"), "w").close()
        script = STUBS + self.delete + "\n# Events:" + self.event_check + "\ndelete_probe_events\n(( failures == 0 ))\n"
        result = subprocess.run(
            ["bash", "-s"], input=script, cwd=ROOT, text=True, capture_output=True,
            env={**os.environ, "STUB_DIR": tmp, "REAL_TOOLS_RUN_ID": RUN_ID, "MCP_REPLY": reply,
                 "CREATE_FAILS": create_fails},
        )
        calls = Path(tmp, "calls").read_text().splitlines()
        created = [json.loads(p.read_text()) for p in sorted(Path(tmp).glob("created.*"))]
        return result, calls, created

    def test_event_cell_requires_this_runs_probe_reason(self):
        event = {"kind": "Event", "reason": REASON}
        cases = (
            ("exact match", "200 ok\n" + json.dumps({"kind": "List", "items": [event]}), "no", 0),
            ("typed event list", "200 ok\n" + json.dumps({"kind": "EventList", "items": [{"reason": REASON}]}), "no", 0),
            ("probe event not created", "200 ok\n" + json.dumps({"kind": "List", "items": [event]}), "yes", 1),
            ("stale event of another run", "200 ok\n" + json.dumps(
                {"kind": "List", "items": [{"kind": "Event", "reason": "UK8SProofProbe-older"}]}), "no", 1),
            ("unrelated real event", "200 ok\n" + json.dumps(
                {"kind": "List", "items": [{"kind": "Event", "reason": "Scheduled"}]}), "no", 1),
            ("substring or message only", "200 ok\n" + json.dumps({"kind": "List", "items": [
                {"kind": "Event", "reason": REASON + "x", "message": REASON}]}), "no", 1),
            ("other resource kind", "200 ok\n" + json.dumps({"kind": "List", "items": [
                {"kind": "Pod", "reason": REASON}]}), "no", 1),
            ("no records", "200 ok", "no", 1),
            ("invalid JSON", "200 ok\n" + REASON, "no", 1),
            ("tool error", "200 error\n" + json.dumps({"kind": "List", "items": [event]}), "no", 1),
        )
        for label, reply, create_fails, exit_code in cases:
            with self.subTest(label=label):
                result, _, _ = self.run_check(reply, create_fails)
                self.assertEqual(result.returncode, exit_code, result.stdout + result.stderr)

    def test_probe_event_created_queried_and_deleted_by_name_in_each_granted_namespace(self):
        reply = "200 ok\n" + json.dumps({"kind": "List", "items": [{"kind": "Event", "reason": REASON}]})
        result, calls, created = self.run_check(reply)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        name = "uk8s-proof-probe-" + RUN_ID
        self.assertEqual([e["metadata"]["namespace"] for e in created], GRANTED)
        for ns, event in zip(GRANTED, created):
            self.assertEqual(event["kind"], "Event")
            self.assertEqual(event["metadata"]["name"], name)
            self.assertEqual(event["reason"], REASON)
            self.assertEqual(event["involvedObject"]["kind"], "ServiceAccount")
            self.assertEqual(event["involvedObject"]["namespace"], ns)
            self.assertTrue(any(c.startswith(f"mcp call stub/mcp/{ns}/uk8s-k8s-reader-mcp ") and "k8s_get_events" in c
                                and f'"namespace":"{ns}"' in c for c in calls), calls)
            self.assertIn(f"k -n {ns} delete event {name} --ignore-not-found --wait=false", calls)
        self.assertFalse([c for c in calls if " delete " in c and name not in c], calls)
        self.assertNotIn("k get events", "\n".join(calls))

    def test_cleanup_trap_deletes_probe_events(self):
        cleanup = re.search(r"^cleanup\(\) \{.*?^\}$", self.prove, re.S | re.M).group(0)
        self.assertIn("delete_probe_events", cleanup)
        self.assertIn("trap cleanup EXIT", self.prove)


if __name__ == "__main__":
    unittest.main()
