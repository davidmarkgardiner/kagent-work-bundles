"""Target guard and the untrusted-CA check for the stack scripts (stack-green review): scripts/stack/guard.sh,
scripts/stack/frontdoor-probe.sh and scripts/catalog/migrate.sh refuse anything but a verified disposable kind cluster
and write nothing without --apply; the untrusted-CA probe passes only on curl exit 60 between two listener controls."""

import base64
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "scripts/stack/guard.sh"
CA_PEM = "-----BEGIN CERTIFICATE-----\nMIIBkindnodeca\n-----END CERTIFICATE-----"
CA_B64 = base64.b64encode((CA_PEM + "\n").encode()).decode()

STUBS = {
    "kind": """#!/usr/bin/env bash
case "$1 $2" in
  "get clusters") printf '%s\\n' $KIND_CLUSTERS ;;
  "get kubeconfig") echo kubeconfig ;;
esac
""",
    "kubectl": """#!/usr/bin/env bash
echo "$*" >>"$CALLS"
case " $* " in
  *" config view "*--kubeconfig*) cat >/dev/null; printf '%s' "$EXPECTED" ;;
  *" config view "*) printf '%s' "$ACTUAL" ;;
  *" get nodes "*) printf '%s' "$NODES" ;;
  " --context kind-uk8s-proof -n uk8s-stack-system get configmap uk8s-stack-owner -o jsonpath={.data.createdBy} ")
    printf '%s' "$OWNER_CREATED_BY"; exit "$OWNER_RC" ;;
esac
""",
    "docker": """#!/usr/bin/env bash
case $1 in
  inspect) case $3 in *Labels*) echo "$LABEL" ;; *Networks*) echo "$IPS" ;; esac ;;
  port) echo "0.0.0.0:$PUBLISHED" ;;
  exec) printf '%s\\n' "$NODE_CA" ;;
esac
""",
    "curl": """#!/usr/bin/env bash
case " $* " in
  *" --cacert "*) printf '%s' "$CONTROL"; exit 0 ;;
  *) exit "$NOCA_RC" ;;
esac
""",
}


class Stubbed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / "bin"
        self.bin.mkdir()
        for name, body in STUBS.items():
            path = self.bin / name
            path.write_text(body, encoding="utf-8")
            path.chmod(0o755)
        self.calls = Path(self.tmp.name) / "calls"
        self.calls.write_text("", encoding="utf-8")
        self.protected = Path(self.tmp.name) / ".config/agent-platform-standards/protected-contexts.txt"
        self.protected.parent.mkdir(parents=True)
        self.protected.touch()
        self.env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "HOME": self.tmp.name, "CALLS": str(self.calls),
            "KIND_CLUSTERS": "uk8s-proof", "LABEL": "uk8s-proof", "IPS": "192.0.2.2", "PUBLISHED": "40123",
            "ACTUAL": f"https://127.0.0.1:40123 {CA_B64}", "EXPECTED": f"https://127.0.0.1:40123 {CA_B64}",
            "NODE_CA": CA_PEM, "NODES": "uk8s-proof-control-plane uk8s-proof-worker",
            "OWNER_CREATED_BY": "scripts/stack/up.sh", "OWNER_RC": "0",
            "CONTROL": "404", "NOCA_RC": "60",
        }

    def bash(self, script, **env):
        return subprocess.run(["bash", "-c", f". {GUARD}; {script}"], env={**self.env, **env},
                              capture_output=True, text=True, timeout=30)

    def target(self, name="uk8s-proof", context=None, **env):
        return self.bash(f"kind_target {name} {context or 'kind-' + name}", **env)


class KindTarget(Stubbed):
    def test_disposable_kind_cluster_on_loopback_passes(self):
        result = self.target()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_kind_node_address_passes(self):
        server = f"https://192.0.2.2:6443 {CA_B64}"
        self.assertEqual(self.target(ACTUAL=server, EXPECTED=server).returncode, 0)

    def test_workbench_and_wrong_context_are_refused(self):
        self.assertIn("workbench", self.target("kagent-lab", KIND_CLUSTERS="kagent-lab").stderr)
        self.assertNotEqual(self.target(context="prod-aks").returncode, 0)

    def test_protected_context_file_is_honoured(self):
        listed = Path(self.tmp.name) / "protected"
        listed.write_text("# private\nkind-uk8s-proof\n", encoding="utf-8")
        result = self.target(KIND_TARGET_PROTECTED=str(listed))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("protected", result.stderr)

    def test_missing_protected_context_file_is_refused(self):
        self.protected.unlink()
        result = self.target()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"cannot read protected-contexts file {self.protected}", result.stderr)
        self.assertIn("Create it with one protected context per line", result.stderr)

    @unittest.skipIf(os.geteuid() == 0, "root can read a mode-000 file")
    def test_unreadable_protected_context_file_is_refused(self):
        self.protected.chmod(0)
        result = self.target()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"cannot read protected-contexts file {self.protected}", result.stderr)

    def test_missing_owner_marker_is_refused(self):
        result = self.target(OWNER_CREATED_BY="", OWNER_RC="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected uk8s-stack-system/uk8s-stack-owner", result.stderr)

    def test_wrong_owner_created_by_is_refused(self):
        for created_by in ("another-script.sh", "scripts/stack/up.sh\n"):
            with self.subTest(created_by=created_by):
                result = self.target(OWNER_CREATED_BY=created_by)
                self.assertEqual(result.returncode, 1)
                self.assertIn("data.createdBy=scripts/stack/up.sh", result.stderr)

    def test_unknown_cluster_and_foreign_container_are_refused(self):
        self.assertNotEqual(self.target(KIND_CLUSTERS="other").returncode, 0)
        self.assertNotEqual(self.target(LABEL="other").returncode, 0)

    def test_renamed_context_to_another_server_is_refused(self):
        result = self.target(ACTUAL=f"https://203.0.113.3:443 {CA_B64}")
        self.assertIn("differs", result.stderr)

    def test_remote_server_even_if_kind_says_so_is_refused(self):
        server = f"https://203.0.113.3:443 {CA_B64}"
        self.assertIn("neither loopback", self.target(ACTUAL=server, EXPECTED=server).stderr)

    def test_unpublished_loopback_port_is_refused(self):
        self.assertIn("not published", self.target(PUBLISHED="6443").stderr)

    def test_ca_not_the_nodes_own_is_refused(self):
        self.assertIn("CA", self.target(NODE_CA="-----BEGIN CERTIFICATE-----\nother\n-----END CERTIFICATE-----").stderr)

    def test_foreign_node_is_refused(self):
        self.assertIn("node aks-pool", self.target(NODES="uk8s-proof-control-plane aks-pool-1").stderr)


class UntrustedCa(Stubbed):
    def check(self, **env):
        return self.bash("untrusted_ca_refused https://h:18443/agents/ h:18443:127.0.0.1 /ca.crt", **env)

    def test_certificate_verification_failure_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0)
        self.assertIn("exit 60", result.stdout)

    def test_refused_timeout_and_handshake_errors_fail(self):
        for rc in ("7", "28", "35", "0"):
            with self.subTest(rc=rc):
                result = self.check(NOCA_RC=rc)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"exit {rc}", result.stdout)

    def test_dead_listener_fails_even_with_exit_60(self):
        result = self.check(CONTROL="000")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("control", result.stdout)

    def test_probe_no_longer_accepts_000(self):
        probe = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        self.assertNotIn("000*", probe)
        self.assertIn("untrusted_ca_refused", probe)


class ProbeAndMigrationGuards(Stubbed):
    def run_script(self, argv, **env):
        return subprocess.run(argv, env={**self.env, **env}, capture_output=True, text=True, timeout=60, cwd=ROOT)

    def writes(self):
        return [line for line in self.calls.read_text(encoding="utf-8").splitlines()
                if any(verb in line.split() for verb in ("apply", "patch", "create", "annotate", "replace", "delete"))]

    def test_probe_without_apply_prints_the_plan_and_writes_nothing(self):
        result = self.run_script(["bash", "scripts/stack/frontdoor-probe.sh", "--cluster", "uk8s-proof", "--kill-switch"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nothing changed", result.stdout)
        self.assertIn("kill switch", result.stdout)
        self.assertEqual(self.writes(), [])

    def test_probe_refuses_an_unverified_target_before_any_write(self):
        result = self.run_script(["bash", "scripts/stack/frontdoor-probe.sh", "--cluster", "uk8s-proof", "--apply",
                                  "--kill-switch"], NODE_CA="other")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.writes(), [])

    def test_probe_rechecks_the_target_before_the_kill_switch(self):
        probe = (ROOT / "scripts/stack/frontdoor-probe.sh").read_text(encoding="utf-8")
        kill = probe.index("if $kill; then")
        self.assertLess(kill, probe.index('kind_target "$cluster"', kill))
        self.assertLess(probe.index('kind_target "$cluster"', kill), probe.index("patch", kill))
        self.assertLess(probe.index("if ! $apply"), probe.index(" apply -f -"))

    def migrate(self, context, *argv, **env):
        settings = Path(self.tmp.name) / "settings.env"
        settings.write_text(f"KRO_CONTEXT={context}\n", encoding="utf-8")
        return self.run_script(["bash", "scripts/catalog/migrate.sh", *argv, "uk8s-overseer-health=catalog/examples/overseer-health.json"],
                               KRO_SETTINGS=str(settings), **env)

    def test_migration_refuses_workbench_and_unverified_targets_before_reading(self):
        self.assertEqual(self.migrate("kind-kagent-lab", "--apply").returncode, 2)
        result = self.migrate("kind-uk8s-proof", "--apply", KIND_CLUSTERS="something-else")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nothing was read or changed", result.stderr)
        self.assertEqual(self.calls.read_text(encoding="utf-8"), "")

    def test_migration_writes_only_after_the_apply_gate(self):
        script = (ROOT / "scripts/catalog/migrate.sh").read_text(encoding="utf-8")
        gate = script.index("if ! $apply; then")
        self.assertLess(script.index("kind_target"), script.index("k get resourcegraphdefinition"))
        for write in ("k annotate", "k apply", "| k apply", "k replace"):
            self.assertLess(gate, script.index(write), write)
        self.assertIn("apply=false", script)


if __name__ == "__main__":
    unittest.main()
