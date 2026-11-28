"""Offline checks for the optional lab step lab-hardening2 (evidence/lab-hardening2.md): P1-21 (kagent Postgres: no trust
rule left), ADM-IMP-01 (kagent-tools without cluster-admin) and their rollbacks, probes and evidence packets."""

import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / "scripts/lab-hardening2"
EVIDENCE = ROOT / "evidence/lab-hardening2"
SCRIPTS = ["lib.sh", "pg-auth-apply.sh", "pg-auth-rollback.sh", "kagent-tools-apply.sh", "kagent-tools-rollback.sh"]
CLIENT_LINE = ("hostssl kagent kagent_owner_user,kagent_readwrite_user,substrate_owner_user,substrate_readwrite_user "
               "all cert")
FORBIDDEN_VERBS = {"*", "impersonate", "escalate", "bind", "approve", "sign", "create", "update", "patch", "delete",
                   "deletecollection"}


def hba(path):
    return json.loads(path.read_text(encoding="utf-8"))["data"]["pg_hba.conf"].splitlines()


class PostgresAuth(unittest.TestCase):
    def test_hardened_file_has_no_trust_and_keeps_the_client_certificate_rule(self):
        lines = hba(STEP / "pg-hba-hardened.json")
        self.assertEqual(lines[0], "local all postgres peer", "the socket: only the OS user postgres, as postgres")
        self.assertFalse([l for l in lines if "trust" in l.split()], "no trust rule at all")
        self.assertFalse([l for l in lines if l.split()[0] == "host"], "no plain TCP rule: TLS only")
        self.assertIn("hostssl all postgres all reject", lines)
        self.assertIn(CLIENT_LINE, lines, "the two clients keep client-certificate authentication")

    def test_only_the_socket_rule_changes_from_the_recorded_before_state(self):
        before, after = hba(EVIDENCE / "before-kagent-postgresql-pg_hba.json"), hba(STEP / "pg-hba-hardened.json")
        self.assertEqual(before[0], "local all all trust")
        self.assertEqual(before[1:], after[1:])

    def test_apply_waits_for_the_file_and_reloads_without_a_restart(self):
        text = (STEP / "pg-auth-apply.sh").read_text(encoding="utf-8")
        self.assertIn("patch configmap kagent-postgresql --type merge", text)
        self.assertIn("pg_reload_conf()", text)
        self.assertNotRegex(text, r"rollout restart|delete pod")

    def test_probe_covers_every_client_user_plaintext_superuser_and_a_forged_certificate(self):
        text = (STEP / "pg_auth_probe.py").read_text(encoding="utf-8")
        for user in ("kagent_owner_user", "kagent_readwrite_user", "substrate_owner_user", "substrate_readwrite_user"):
            self.assertIn('"nocert-%s"' % user, text)
        for case in ('"plaintext-kagent_owner_user"', '"postgres-superuser"', '"forged-cert-kagent_owner_user"'):
            self.assertIn(case, text)
        self.assertIn('"delete", "networkpolicy", "-n", "kagent", POLICY', text, "the temporary policy is removed")
        self.assertIn('startswith("kind-")', text)
        self.assertIn("free_gib() < 5", text)


class KagentToolsRole(unittest.TestCase):
    def setUp(self):
        self.docs = [d for d in yaml.safe_load_all((STEP / "kagent-tools-least.yaml").read_text(encoding="utf-8")) if d]
        self.role = next(d for d in self.docs if d["kind"] == "ClusterRole")
        self.binding = next(d for d in self.docs if d["kind"] == "ClusterRoleBinding")

    def test_read_only_without_secrets_or_dangerous_subresources(self):
        for rule in self.role["rules"]:
            self.assertFalse(set(rule["verbs"]) & FORBIDDEN_VERBS, rule)
            self.assertEqual(sorted(rule["verbs"]), ["get", "list", "watch"])
            self.assertNotIn("nonResourceURLs", rule)
            self.assertNotIn("*", rule["apiGroups"], "no wildcard group: that would include core Secrets")
            if "" in rule["apiGroups"]:
                self.assertEqual(rule["apiGroups"], [""])
                self.assertNotIn("*", rule["resources"])
                for res in rule["resources"]:
                    self.assertNotIn(res.split("/")[0], {"secrets", "bindings"})
                    self.assertNotIn(res.split("/")[-1], {"exec", "attach", "portforward", "proxy", "token",
                                                          "ephemeralcontainers", "eviction", "binding"})

    def test_binding_is_for_the_tools_service_account_only(self):
        self.assertEqual(self.binding["roleRef"], {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole",
                                                   "name": "uk8s-kagent-tools-least"})
        self.assertEqual(self.binding["subjects"], [{"kind": "ServiceAccount", "name": "kagent-tools", "namespace": "kagent"}])

    def test_apply_empties_the_chart_role_and_rollback_restores_it(self):
        apply = (STEP / "kagent-tools-apply.sh").read_text(encoding="utf-8")
        rollback = (STEP / "kagent-tools-rollback.sh").read_text(encoding="utf-8")
        self.assertIn('"path": "/rules", "value": []', apply)
        self.assertIn("before-kagent-tools-clusterrole.json", rollback)
        before = json.loads((EVIDENCE / "before-kagent-tools-clusterrole.json").read_text(encoding="utf-8"))
        self.assertEqual(before["rules"][0], {"apiGroups": ["*"], "resources": ["*"], "verbs": ["*"]})

    def test_probe_expects_impersonate_refused_after(self):
        text = (STEP / "kagent_tools_probe.py").read_text(encoding="utf-8")
        for res in ("users", "groups", "serviceaccounts", "userextras/scopes", "uids"):
            self.assertIn('("impersonate", "%s", [], "no")' % res, text)


class RebuildStep(unittest.TestCase):
    def test_optional_off_by_default_after_http_hops(self):
        text = (ROOT / "cluster/rebuild.sh").read_text(encoding="utf-8")
        steps = re.search(r"^STEPS=\((.*)\)$", text, re.M).group(1).split()
        self.assertEqual(steps[steps.index("http-hops") + 1:], ["lab-hardening2", "attack"])
        self.assertIn('[[ "$s" == lab-hardening2 && -z "${LAB_HARDENING2:-}"', text)
        body = text[text.index("step_lab_hardening2() {"):]
        body = body[:body.index("\n}\n")]
        self.assertIn("HARDEN2_BEFORE", body, "before-state per cluster, never this lab's evidence copy")
        self.assertIn("pg-auth-apply.sh", body)
        self.assertIn("kagent-tools-apply.sh", body)

    def test_apply_records_a_missing_before_state_and_never_an_emptied_role(self):
        apply = (STEP / "kagent-tools-apply.sh").read_text(encoding="utf-8")
        self.assertIn('if [[ ! -s "$before" ]]', apply)
        self.assertIn("refusing to overwrite it with an emptied role", apply)
        self.assertIn('if [[ ! -s "$before" ]]', (STEP / "pg-auth-apply.sh").read_text(encoding="utf-8"))


class ScriptRules(unittest.TestCase):
    def test_every_cluster_call_names_the_kind_context(self):
        for name in SCRIPTS[1:]:
            text = (STEP / name).read_text(encoding="utf-8")
            self.assertIn('need_context "${1:-}"', text, name)
            code = [l for l in text.splitlines() if not l.lstrip().startswith("#")]
            self.assertFalse([l for l in code if re.search(r"(^|[\s(])kubectl\s", l)], "%s: kubectl only via ${K[@]}" % name)
        self.assertIn('K=(kubectl --context "$CONTEXT")', (STEP / "lib.sh").read_text(encoding="utf-8"))

    def test_no_rm_and_no_bash_c(self):
        for path in [p for p in STEP.iterdir() if p.is_file()]:
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"(^|[\s;&|])rm\s", path.name)
            self.assertNotIn("bash -c", text, path.name)

    def test_memory_floor(self):
        self.assertIn("avail >= 5", (STEP / "lib.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
