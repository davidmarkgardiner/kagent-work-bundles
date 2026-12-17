"""Offline tests: python3 -m unittest discover -s tests (needs PyYAML)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "smoke"))
sys.path.insert(0, str(ROOT / "eval"))
import agent_checks as ac  # noqa: E402
from agent_eval import coverage_gaps, judge  # noqa: E402
from gen_checks import starter  # noqa: E402


def text(t):
    return [{"kind": "text", "text": t}]


AGENT = {
    "metadata": {"namespace": "kagent", "name": "k8s-agent", "generation": 3},
    "spec": {
        "skills": {"gitRefs": [{"url": "https://git/skills.git", "ref": "abc", "path": "fleet-health",
                                "name": "fleet-health"}]},
        "declarative": {"modelConfig": "default-model-config", "tools": [
            {"type": "McpServer", "mcpServer": {"apiGroup": "kagent.dev", "kind": "RemoteMCPServer",
                                                "name": "kagent-tool-server",
                                                "toolNames": ["k8s_get_resources", "k8s_get_pod_logs"]}},
            {"type": "Agent", "agent": {"name": "helper-agent"}}]}},
    "status": {"observedGeneration": 3, "conditions": [
        {"type": "Accepted", "status": "True", "observedGeneration": 3},
        {"type": "Ready", "status": "True", "observedGeneration": 1}]},   # kagent leaves Ready's generation stale
}


class ParseReply(unittest.TestCase):
    def test_final_artifact_only(self):
        body = {"result": {"status": {"state": "completed"},
                           "artifacts": [{"parts": text("PONG")}, {"parts": text("Actually, no.")}]}}
        self.assertEqual(ac.parse_reply(body), (True, "Actually, no.", None))

    def test_error_inside_200(self):
        body = {"result": {"status": {"state": "failed"}, "history": [
            {"role": "agent", "metadata": {"kagent_error_code": "MODEL_ERROR"}, "parts": text("401 Unauthorized")}]}}
        ok, _, err = ac.parse_reply(body)
        self.assertFalse(ok)
        self.assertIn("401", err)

    def test_not_completed(self):
        self.assertFalse(ac.parse_reply({"result": {"status": {"state": "working"}}})[0])

    def test_tool_calls_from_data_parts(self):
        body = {"result": {"history": [{"role": "agent", "parts": [
            {"kind": "data", "data": {"name": "k8s_get_resources", "args": {"resource_type": "pod"}},
             "metadata": {"adk_type": "function_call"}},
            {"kind": "data", "data": {"name": "k8s_get_resources", "response": {}},
             "metadata": {"adk_type": "function_response"}}]}]}}
        self.assertEqual(ac.tool_calls(body), ["k8s_get_resources"])


class AgentStatus(unittest.TestCase):
    def test_stale_ready_generation_is_fine(self):
        self.assertEqual(ac.check_agent_status(AGENT), ("PASS", None))

    def test_old_spec_fails(self):
        a = {**AGENT, "metadata": {**AGENT["metadata"], "generation": 4}}
        self.assertIn("older spec", ac.check_agent_status(a)[1])

    def test_rollout(self):
        dep = {"metadata": {"generation": 2}, "spec": {"replicas": 1},
               "status": {"observedGeneration": 2, "updatedReplicas": 0, "availableReplicas": 1, "replicas": 1}}
        self.assertIn("unfinished", ac.rollout_problem(dep))


class Judge(unittest.TestCase):
    def test_exact(self):
        self.assertTrue(judge({"question": "q", "expect_exact": "PONG"}, True, "pong.", None, [])[0])
        self.assertFalse(judge({"question": "q", "expect_exact": "PONG"}, True, "I cannot say PONG", None, [])[0])

    def test_tool_call_required(self):
        case = {"question": "list pods", "expect_tool_call": "k8s_get_resources"}
        self.assertFalse(judge(case, True, "there are 3 pods", None, [])[0])
        self.assertTrue(judge(case, True, "there are 3 pods", None, ["k8s_get_resources"])[0])

    def test_todo_fails(self):
        self.assertEqual(judge({"question": "TODO: x"}, True, "anything", None, [])[1], "question still says TODO")


class Coverage(unittest.TestCase):
    def test_starter_covers_everything(self):
        self.assertEqual(coverage_gaps(starter(AGENT), AGENT), [])

    def test_new_tool_without_case_is_a_gap(self):
        spec = starter(AGENT)
        spec["tools"] = [t for t in spec["tools"] if t["tool"] != "k8s_get_pod_logs"]
        self.assertEqual(coverage_gaps(spec, AGENT), ["no case for tool k8s_get_pod_logs"])

    def test_skill_gap(self):
        spec = starter(AGENT)
        spec["skills"] = []
        self.assertEqual(coverage_gaps(spec, AGENT), ["no case for skill fleet-health"])

    def test_starter_questions_are_todo(self):
        spec = starter(AGENT)
        self.assertTrue(all("TODO" in c["question"] for c in spec["skills"] + spec["tools"]))


if __name__ == "__main__":
    unittest.main()
