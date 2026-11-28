"""Team completion on the lab cluster (evidence/team-complete.md): the OCI skill source for Lookout and Sentinel, its
two admission exceptions, and the Overseer and Guard owner requests reused from the reference team."""

import http.client
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
LAB = ROOT / "scripts" / "kro" / "lab"
SKILLS = ROOT / "examples" / "gitops" / "skills"
TEAM = ROOT / "examples" / "gitops" / "secure-agents"
sys.path.insert(0, str(LAB))
import skills_oci  # noqa: E402
import skills_registry  # noqa: E402


class OciSkillImage(unittest.TestCase):
    def test_digest_is_reproducible_and_pinned_form(self):
        first, _ = skills_oci.build(str(SKILLS))
        second, _ = skills_oci.build(str(SKILLS))
        self.assertEqual(first, second)
        self.assertRegex(first, r"^sha256:[0-9a-f]{64}$")

    def test_layer_holds_every_skill_under_skills(self):
        names = sorted(tarfile.open(fileobj=io.BytesIO(skills_oci.layer(str(SKILLS)))).getnames())
        for skill in sorted(p.name for p in SKILLS.iterdir() if p.is_dir()):
            self.assertIn("skills/%s/SKILL.md" % skill, names)
        with tarfile.open(fileobj=io.BytesIO(skills_oci.layer(str(SKILLS)))) as tar:
            for member in tar.getmembers():
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, skills_oci.MTIME), member.name)
                self.assertFalse(member.issym() or member.islnk(), member.name)

    def test_manifest_points_at_its_config_and_layer(self):
        digest, blobs = skills_oci.build(str(SKILLS))
        manifest = json.loads(blobs[digest])
        self.assertEqual(manifest["mediaType"], skills_oci.MANIFEST_TYPE)
        for desc in [manifest["config"]] + manifest["layers"]:
            self.assertIn(desc["digest"], blobs)
            self.assertEqual(desc["size"], len(blobs[desc["digest"]]))
        self.assertEqual(manifest["layers"][0]["mediaType"], skills_oci.LAYER_TYPE)

    def test_configmap_keys_are_valid_and_carry_the_digest(self):
        cm = skills_oci.configmap(str(SKILLS), "uk8s-skills-blobs", "uk8s-platform-skills")
        digest, blobs = skills_oci.build(str(SKILLS))
        self.assertEqual(cm["data"]["manifest"], digest)
        self.assertEqual(sorted(cm["binaryData"]), sorted(d.replace(":", "-") for d in blobs))
        for key in cm["binaryData"]:
            self.assertRegex(key, r"^[-._a-zA-Z0-9]+$")


class ReadOnlyRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cm = skills_oci.configmap(str(SKILLS), "x", "y")
        import base64
        for key, value in cm["binaryData"].items():
            pathlib.Path(cls.tmp.name, key).write_bytes(base64.b64decode(value))
        pathlib.Path(cls.tmp.name, "manifest").write_text(cm["data"]["manifest"])
        cls.digest = cm["data"]["manifest"]
        skills_registry.ROOT = cls.tmp.name
        cls.server = skills_registry.http.server.ThreadingHTTPServer(("127.0.0.1", 0), skills_registry.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def request(self, method, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        conn.request(method, path)
        resp = conn.getresponse()
        body = resp.read()
        conn.close()
        return resp.status, dict(resp.getheaders()), body

    def test_serves_the_manifest_and_blobs_by_digest(self):
        status, headers, body = self.request("GET", "/v2/uk8s-skills/manifests/" + self.digest)
        self.assertEqual((status, headers["Docker-Content-Digest"]), (200, self.digest))
        layer = json.loads(body)["layers"][0]["digest"]
        self.assertEqual(self.request("GET", "/v2/uk8s-skills/blobs/" + layer)[0], 200)
        self.assertEqual(self.request("HEAD", "/v2/")[0], 200)

    def test_refuses_writes_other_repositories_and_traversal(self):
        for method in ("PUT", "POST", "PATCH", "DELETE"):
            self.assertEqual(self.request(method, "/v2/uk8s-skills/blobs/uploads/")[0], 405, method)
        self.assertEqual(self.request("GET", "/v2/other/manifests/" + self.digest)[0], 404)
        self.assertEqual(self.request("GET", "/v2/uk8s-skills/blobs/../../etc/passwd")[0], 404)
        self.assertEqual(self.request("GET", "/v2/_catalog")[0], 404)


class RgdUsesOciSkills(unittest.TestCase):
    def test_skills_come_from_the_digest_pinned_oci_source_not_git(self):
        # Lab finding 2026-11-28: a git source is cloned inside the sandbox during the golden build, whose egress allows
        # only the kagent controller ("Could not resolve host"); an oci source is pulled by Substrate and mounted.
        text = (ROOT / "rgd" / "uk8s-secure-agent.yaml").read_text(encoding="utf-8")
        live = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        self.assertIn('"source": {"oci": "<SKILLS_OCI_REF>", "path": s.path}', live)
        self.assertNotIn('"git"', live)
        self.assertNotIn("EgressPolicy", live)


class SkillsScript(unittest.TestCase):
    def run_script(self, settings, *args):
        env = dict(os.environ, KRO_SETTINGS=settings)
        return subprocess.run(["bash", str(ROOT / "scripts" / "kro" / "skills.sh")] + list(args), env=env,
                              capture_output=True, text=True, timeout=60)

    def test_print_gives_the_pinned_reference_without_a_cluster(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as f:
            f.write("KRO_CONTEXT=kind-test\nASM_REVISION=1-31\nSKILLS_REGISTRY_IP=registry-address\n")
            f.flush()
            out = self.run_script(f.name, "--print")
        digest, _ = skills_oci.build(str(SKILLS))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "SKILLS_OCI_REF=registry-address:5000/uk8s-skills@" + digest)

    def test_requires_the_registry_address_setting(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as f:
            f.write("KRO_CONTEXT=kind-test\nASM_REVISION=1-31\n")
            f.flush()
            out = self.run_script(f.name, "--print")
        self.assertEqual(out.returncode, 2)
        self.assertIn("SKILLS_REGISTRY_IP is required", out.stderr)

    def test_refuses_a_context_that_is_not_kind(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as f:
            f.write("KRO_CONTEXT=work-cluster\nASM_REVISION=1-31\n")
            f.flush()
            out = self.run_script(f.name, "--print")
        self.assertEqual(out.returncode, 2)
        self.assertIn("refusing context", out.stderr)

    def test_manifest_keeps_the_source_read_only_and_meshed(self):
        text = (LAB / "uk8s-skills-source.yaml").read_text(encoding="utf-8")
        self.assertIn("uk8s.io/mesh: enabled", text)
        self.assertIn("readOnlyRootFilesystem: true", text)
        self.assertIn('methods: ["GET", "HEAD"]', text)
        self.assertIn("app: atelet", text)
        self.assertNotIn("hostPath", text)
        self.assertIn("@sha256:", (ROOT / "scripts" / "kro" / "skills.sh").read_text(encoding="utf-8"))


class ActorToolCallScript(unittest.TestCase):
    def test_refuses_a_context_that_is_not_kind_and_changes_nothing(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env") as f:
            f.write("KRO_CONTEXT=work-cluster\n")
            f.flush()
            out = subprocess.run(["bash", str(ROOT / "scripts" / "kro" / "actor-tool-call.sh")],
                                 env=dict(os.environ, KRO_SETTINGS=f.name), capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 2)
        self.assertIn("refusing context", out.stderr)
        text = (ROOT / "scripts" / "kro" / "actor-tool-call.sh").read_text(encoding="utf-8")
        for verb in (" apply ", " patch ", " delete ", " create ", " label ", " annotate "):
            self.assertNotIn("k" + verb, text)


class AdmissionExceptions(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "policies" / "admission" / "uk8s-admission.yaml").read_text(encoding="utf-8")

    def test_skill_source_exceptions_are_exact(self):
        self.assertIn("object.metadata.name == 'uk8s-skills-atelet-pull'", self.text)
        self.assertIn("'5000' in object.spec.portLevelMtls && object.spec.portLevelMtls['5000'].mode == 'PERMISSIVE'",
                      self.text)
        self.assertIn("object.metadata.name == 'uk8s-skills-allow-pull'", self.text)
        self.assertIn("t.operation.methods == ['GET', 'HEAD']", self.text)
        self.assertIn("t.operation.paths == ['/v2/', '/v2/uk8s-skills/*']", self.text)
        self.assertIn("{'app.kubernetes.io/name': 'uk8s-skills-registry'}", self.text)
        self.assertEqual(self.text.count("request.namespace == 'uk8s-platform-skills'"), 2)

    def test_the_live_objects_match_the_exceptions(self):
        text = (LAB / "uk8s-skills-source.yaml").read_text(encoding="utf-8")
        self.assertIn("name: uk8s-skills-atelet-pull", text)
        self.assertIn("name: uk8s-skills-allow-pull", text)
        self.assertIn('paths: ["/v2/", "/v2/uk8s-skills/*"]', text)

    def test_lookalikes_are_refused_fixtures(self):
        cases = json.loads((ROOT / "tests" / "fixtures" / "admission" / "cases.json").read_text())["cases"]
        files = {c["file"]: c["expect"] for c in cases}
        self.assertEqual(files.get("bad/peer-skills-lookalike.yaml"), "refused")
        self.assertEqual(files.get("bad/authz-skills-lookalike.yaml"), "refused")


class OverseerAndGuard(unittest.TestCase):
    def test_overseer_is_read_only_and_matches_the_grant_matrix(self):
        text = (TEAM / "overseer.yaml").read_text(encoding="utf-8")
        # Two grants (the stub server and, since RT-01, the real server in uk8s-tools-k8s), the same four tools each.
        tools = sorted(set(re.findall(r"^        - (k8s_[a-z_]+)$", text, re.M)))
        self.assertEqual(len(re.findall(r"^        - (k8s_[a-z_]+)$", text, re.M)), 8)
        self.assertIn("    - server: uk8s-k8s-reader-mcp\n      namespace: uk8s-tools-k8s\n", text)
        self.assertEqual(sorted(tools), ["k8s_describe_resource", "k8s_get_pod_logs", "k8s_get_resource_yaml",
                                         "k8s_get_resources"])
        matrix = json.loads((ROOT / "examples" / "grant-matrix.json").read_text())
        grant = [g for g in matrix["grants"] if g["namespace"] == "uk8s-overseer-health"
                 and g["server"] == "uk8s-kubernetes-readonly-mcp"]
        self.assertEqual(len(grant), 1)
        self.assertEqual(grant[0]["tools"], sorted(tools))
        # The real read-only server (docs/REAL-TOOLS.md) grants exactly the same tools, never more.
        real = [g for g in matrix["grants"] if g["namespace"] == "uk8s-overseer-health" and g["server"] == "uk8s-k8s-reader-mcp"]
        self.assertEqual([g["tools"] for g in real], [sorted(tools)])
        self.assertIn("READ-ONLY", text)

    def test_guard_has_no_tools(self):
        text = (TEAM / "guard.yaml").read_text(encoding="utf-8")
        self.assertIn("  tools: []", text)
        matrix = json.loads((ROOT / "examples" / "grant-matrix.json").read_text())
        self.assertFalse([g for g in matrix["grants"] if g["namespace"] == "uk8s-guard-findings"])
        self.assertIn("uk8s-guard-findings", matrix["namespaces"])

    def test_reuse_is_recorded(self):
        text = (ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
        self.assertIn("work-agent-bundles/kagent-a2a-eval-pipeline", text)
        self.assertIn("guard/manifests/agent-health-agent.yaml", text)
        self.assertIn("guard/manifests/guard-agent.yaml", text)


if __name__ == "__main__":
    unittest.main()
