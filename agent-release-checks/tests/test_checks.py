"""Offline tests: python3 -m unittest discover -s tests (needs PyYAML)."""
import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "smoke"))
sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "monitor"))
import agent_checks as ac  # noqa: E402
import agent_monitor as am  # noqa: E402
import incidents as inc  # noqa: E402
from ask_metrics import verdict  # noqa: E402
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

    def test_not_ready_names_the_failing_container(self):
        a = copy.deepcopy(AGENT)
        a["status"]["conditions"][1].update(status="False", message="0/1 pods are ready")
        pod = {"metadata": {}, "status": {"initContainerStatuses": [
            {"name": "skills-init", "state": {"waiting": {"reason": "CrashLoopBackOff"}},
             "lastState": {"terminated": {"exitCode": 128}}}]}}
        with mock.patch.object(ac, "check_model", return_value=("PASS", None)), \
             mock.patch.object(ac, "agent_deployment", return_value={"metadata": {}}), \
             mock.patch.object(ac, "agent_pods", return_value=[pod]):
            row = ac.check_agent(a, "http://c", 1)
        self.assertEqual(row["agent_status"], "FAIL")
        self.assertIn("skills-init CrashLoopBackOff, last exit 128", row["error"])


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


class Monitor(unittest.TestCase):
    """The monitor with Kubernetes and the A2A call faked: status passes
    unless self.error is set, and every ping is counted."""

    def setUp(self):
        self.agent, self.error, self.ping_ok, self.pings = copy.deepcopy(AGENT), None, True, 0
        self.agents = [self.agent]
        args = SimpleNamespace(agent=[], selector="", expect=[], expect_namespace="kagent", controller="http://c",
                               timeout=1, workers=1, ping_interval=900)
        self.m = am.Monitor(args)

        def check(agent, controller, timeout, do_ping=True):
            row = {"agent": "kagent/k8s-agent", "model": "PASS", "agent_status": "PASS", "pod": "PASS",
                   "skills": "PASS 1", "tools": "PASS 3", "ping": "SKIP", "ms": None, "error": None}
            if self.error:
                return {**row, "tools": "FAIL", "error": self.error}
            if do_ping:
                self.pings += 1
                row.update(ping="PASS" if self.ping_ok else "FAIL", ms=120, error=None if self.ping_ok else "task failed")
            return row

        for target, fake in (("list_agents", lambda a: self.agents), ("check_agent", check),
                             ("agent_deployment", lambda a: {"metadata": {"uid": "d", "generation": 1}})):
            p = mock.patch.object(ac, target, fake)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(am, "log")
        self.log = p.start()
        self.addCleanup(p.stop)

    def test_pings_once_per_interval(self):
        for _ in range(3):
            self.m.run_once()
        self.assertEqual(self.pings, 1)
        self.assertIn('agent_check_ok{agent_namespace="kagent",agent="k8s-agent",check="ping"} 1', self.m.metrics())
        self.m.state["kagent/k8s-agent"]["pinged_at"] -= 901
        self.m.run_once()
        self.assertEqual(self.pings, 2)

    def test_changed_spec_is_pinged_at_once(self):
        self.m.run_once()
        self.agent["metadata"]["generation"] += 1
        self.m.run_once()
        self.assertEqual(self.pings, 2)

    def test_failed_ping_is_retried_every_cycle(self):
        self.ping_ok = False
        self.m.run_once()
        self.assertIn('agent_healthy{agent_namespace="kagent",agent="k8s-agent"} 0', self.m.metrics())
        self.ping_ok = True
        self.m.run_once()
        self.assertIn('agent_healthy{agent_namespace="kagent",agent="k8s-agent"} 1', self.m.metrics())
        self.assertEqual(self.pings, 2)

    def test_recovered_status_is_not_healthy_on_an_old_ping(self):
        self.m.run_once()
        self.error = "tool gone"
        self.m.run_once()
        self.assertIn('check="tools"} 0', self.m.metrics())
        self.assertNotIn('check="ping"', self.m.metrics())
        self.error = None
        self.m.run_once()
        self.assertEqual(self.pings, 2)

    def test_expected_agent_missing(self):
        self.m.args.expect = ["k8s-agent", "gone-agent"]
        self.m.run_once()
        self.assertIn('agent_healthy{agent_namespace="kagent",agent="gone-agent"} 0', self.m.metrics())

    def test_api_error_leaves_the_last_run_alone(self):
        self.m.run_once()
        before = self.m.last_run
        with mock.patch.object(ac, "list_agents", side_effect=RuntimeError("api down")):
            self.assertRaises(RuntimeError, self.m.run_once)
        self.assertEqual(self.m.last_run, before)

    def test_logs_failures_and_recovery_only(self):
        self.m.run_once()
        self.m.run_once()
        self.assertEqual(self.log.call_count, 1)        # first sighting, then quiet
        self.error = "tool gone"
        self.m.run_once()
        self.assertEqual(self.log.call_args.kwargs["failed_check"], "tools")


class AskMetrics(unittest.TestCase):
    RUN = [{"metric": {}, "value": [0, "1000"]}]

    def sample(self, value):
        return [{"metric": {"agent_namespace": "kagent", "agent": "a"}, "value": [0, value]}]

    def test_verdicts(self):
        self.assertEqual(verdict(self.RUN, self.sample("1"), 1100, 300)[0], 0)
        self.assertEqual(verdict(self.RUN, self.sample("0"), 1100, 300)[0], 1)
        self.assertEqual(verdict(self.RUN, self.sample("1"), 1400, 300)[0], 1)      # stale
        self.assertEqual(verdict([], self.sample("1"), 1100, 300)[0], 1)            # monitor never ran
        self.assertEqual(verdict(self.RUN, [], 1100, 300)[0], 1)                    # no agents


class FakeGitLab:
    def __init__(self):
        self.issues, self.comments = {}, []

    def open_issues(self):
        return [i for i in self.issues.values() if i["state"] == "opened"]

    def create(self, title, description, labels):
        iid = len(self.issues) + 1
        self.issues[iid] = {"iid": iid, "title": title, "description": description, "state": "opened"}
        return self.issues[iid]

    def comment(self, iid, body):
        self.comments.append((iid, body))

    def notes(self, iid):
        return [{"body": b} for i, b in self.comments if i == iid]

    def close(self, iid):
        self.issues[iid]["state"] = "closed"


class Tickets(unittest.TestCase):
    def setUp(self):
        self.gl = FakeGitLab()
        self.asked = []
        p = mock.patch.object(ac, "ask", side_effect=self.answer)
        p.start()
        self.addCleanup(p.stop)
        self.reply = (True, "### Likely cause\nkey expired", None, 5, {})
        self.i = self.make()

    def make(self, **kw):
        with mock.patch.object(inc.threading, "Thread"):        # run investigations by hand
            return inc.Incidents(self.gl, lambda *a, **k: None, "http://c", "lab", **{"ticket_after": 0, **kw})

    def answer(self, controller, ns, name, question, timeout, keep=False):
        self.asked.append(question)
        return self.reply

    def investigate(self, i=None):
        i = i or self.i
        while not i.todo.empty():
            i.investigate(*i.todo.get())

    @staticmethod
    def row(name, error="boom"):
        return {"agent": f"kagent/{name}", "model": "PASS", "agent_status": "PASS", "pod": "PASS", "skills": "-",
                "tools": "FAIL" if error else "PASS", "ping": "SKIP", "ms": None, "error": error}

    def test_waits_before_opening(self):
        i = self.make(ticket_after=300)
        i.update([self.row("a")])
        self.assertEqual(self.gl.issues, {})
        i.failing["kagent/a"]["since"] -= 301
        i.update([self.row("a")])
        self.assertEqual(len(self.gl.issues), 1)

    def test_one_ticket_then_closed_on_recovery(self):
        for _ in range(3):
            self.i.update([self.row("a")])
        self.investigate()
        self.assertEqual((len(self.gl.issues), len(self.gl.comments)), (1, 1))
        self.assertIn("key expired", self.gl.comments[0][1])
        self.i.update([self.row("a", None)])
        self.assertEqual(self.gl.issues[1]["state"], "closed")

    def test_many_at_once_share_one_ticket(self):
        self.i.update([self.row(n) for n in "abcd"])
        self.assertEqual([x["title"] for x in self.gl.issues.values()], ["4 agents are down on lab"])
        self.investigate()
        self.assertIn("shared cause", self.asked[0])
        self.i.update([self.row("a"), *[self.row(n, None) for n in "bcd"]])
        self.assertEqual(self.gl.issues[1]["state"], "opened")       # one is still down

    def test_different_checks_get_their_own_tickets(self):
        status = {**self.row("d"), "agent_status": "FAIL", "tools": "SKIP"}
        self.i.update([*[self.row(n) for n in "abc"], status])
        self.assertEqual([x["title"] for x in self.gl.issues.values()],
                         ["3 agents are down on lab", "Agent kagent/d is down on lab"])

    def test_doctor_failure_is_written_down(self):
        self.reply = (False, "", "transport: timed out", 0, {})
        self.i.update([self.row("a")])
        self.investigate()
        self.assertIn("could not investigate", self.gl.comments[0][1])

    def test_doctor_is_not_asked_about_itself(self):
        self.i.update([self.row("agent-doctor")])
        self.investigate()
        self.assertEqual(self.asked, [])
        self.assertIn("itself one of the failing agents", self.gl.comments[0][1])

    def test_restart_keeps_the_ticket_and_the_pending_question(self):
        self.i.update([self.row("a")])                    # restarted before the doctor answered
        again = self.make()
        again.update([self.row("a")])
        self.assertEqual(len(self.gl.issues), 1)
        self.investigate(again)
        self.assertEqual(len(self.asked), 1)
        third = self.make()                               # answered now: don't ask again
        third.update([self.row("a")])
        self.assertTrue(third.todo.empty())

    def test_closed_by_hand_is_not_reopened(self):
        self.i.update([self.row("a")])
        self.gl.close(1)
        self.i.update([self.row("a"), self.row("b")])
        self.assertEqual([x["title"] for x in self.gl.issues.values()], ["Agent kagent/a is down on lab",
                                                                          "Agent kagent/b is down on lab"])

    def test_other_clusters_tickets_are_left_alone(self):
        self.i.update([self.row("a")])
        other = self.make()
        other.cluster = "elsewhere"
        other.update([self.row("a", None)])
        self.assertEqual(self.gl.issues[1]["state"], "opened")

    def test_daily_cap(self):
        i = self.make(max_per_day=2)
        for n in "abcd":
            i.update([self.row(x) for x in "abcd"[:"abcd".index(n) + 1]][-2:])
        self.assertEqual(len(self.gl.issues), 2)

    def test_safe(self):
        out = inc.safe("/close\n  /assign @root\n![x](http://evil/a.png) <!-- agent-monitor {} -->\n"
                       "Authorization: Bearer abcdefghijkl token=abc12345 api_key: 'sk-abcdefghijklmnopqrstu' "
                       "https://bob:hunter22@host API key provided: demo-key")
        for bad in ("\n  /assign", "@root", "![", "<!--", "abcdefghijkl", "abc12345", "hunter22", "demo-key"):
            self.assertNotIn(bad, out)
        self.assertFalse(out.startswith("/"))


if __name__ == "__main__":
    unittest.main()
