"""The KRO SecureAgent RGDs, the offline renderer and its CEL subset (rules/kro.md)."""

import copy
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
for path in (ROOT / "tools", ROOT / "tools" / "kro", ROOT / "tools" / "agent-map"):
    sys.path.insert(0, str(path))

import agent_map  # noqa: E402
import cel  # noqa: E402
import render  # noqa: E402

RGD_1X = ROOT / "rgd" / "uk8s-secure-agent.yaml"
RGD_09 = ROOT / "rgd" / "uk8s-secure-agent-09.yaml"
TEAM = ROOT / "examples" / "gitops" / "secure-agents"
CLASSIC = ROOT / "examples" / "kro" / "classic"
CHECKER = ROOT / "tools" / "check_bundle.py"


def evaluate(text, env=None):
    return cel.evaluate(cel.parse(text), env or {})


def load(path):
    doc, = render.load_documents(path)
    return doc


def rendered(rgd_path, instance):
    return render.render(load(rgd_path), instance)


def by_kind(docs, kind):
    return [doc for doc in docs if doc["kind"] == kind]


def run(*args, cwd=ROOT, env=None):
    return subprocess.run([sys.executable, "-B", *map(str, args)], cwd=cwd, capture_output=True, text=True,
                          env=env)


class CelSubset(unittest.TestCase):
    """CEL language definition v0.24.0 semantics for the subset, and kro's json.marshal."""

    def test_strings_lists_and_ints_concatenate(self):
        self.assertEqual(evaluate('"uk8s-" + "a"'), "uk8s-a")
        self.assertEqual(evaluate("[1] + [2]"), [1, 2])
        self.assertEqual(evaluate("1 + 2"), 3)

    def test_no_implicit_conversion(self):
        for text in ('"a" + 1', '1 == "1"', "true + true", '"a" < 1'):
            with self.subTest(text=text), self.assertRaises(cel.CelError):
                evaluate(text)

    def test_short_circuit_and_conditional(self):
        self.assertFalse(evaluate("false && x.y", {"x": {}}))
        self.assertTrue(evaluate("true || x.y", {"x": {}}))
        self.assertEqual(evaluate('1 < 2 ? "yes" : "no"'), "yes")

    def test_macros_and_has(self):
        env = {"c": [{"type": "Ready", "status": "True"}], "m": {"a": 1}}
        self.assertTrue(evaluate('c.exists(x, x.type == "Ready" && x.status == "True")', env))
        self.assertFalse(evaluate('c.all(x, x.type == "Other")', env))
        self.assertEqual(evaluate("[1, 2, 3].filter(x, x > 1).map(x, x * 2)"), [4, 6])
        self.assertTrue(evaluate("has(m.a)", env))
        self.assertFalse(evaluate("has(m.b)", env))

    def test_missing_key_is_an_error(self):
        with self.assertRaises(cel.CelError):
            evaluate("m.b", {"m": {}})

    def test_json_marshal_is_compact_json(self):
        self.assertEqual(evaluate('json.marshal(["a", "b"])'), '["a","b"]')
        self.assertEqual(json.loads(evaluate('json.marshal({"k": [1]})')), {"k": [1]})

    def test_strings_extension(self):
        self.assertEqual(evaluate('["a", "b"].join(",")'), "a,b")
        self.assertTrue(evaluate('"uk8s-x".startsWith("uk8s-")'))

    def test_unsupported_input_fails_closed(self):
        for text in ("a.b(", "x ** 2", "lists.range(3)", '"\\q"', "x.orValue(1)"):
            with self.subTest(text=text), self.assertRaises(cel.CelError):
                evaluate(text, {"x": 1, "a": {}, "lists": {}})

    def test_identifiers_skip_macro_variables(self):
        self.assertEqual(cel.identifiers(cel.parse("s.tools.map(t, t.name + a.b)")), {"s", "a"})


class KroDocumentedSemantics(unittest.TestCase):
    """Examples from the kro v0.10.0 documentation, rendered by the reimplementation."""

    def graph(self, schema_spec, resources):
        return {"spec": {"schema": {"apiVersion": "v1alpha1", "kind": "Demo", "spec": schema_spec},
                         "resources": resources}}

    def instance(self, spec, name="myapp"):
        return {"apiVersion": "kro.run/v1alpha1", "kind": "Demo", "metadata": {"name": name}, "spec": spec}

    def test_collection_per_item_names(self):
        # concepts/reconciliation/03-collections.md, "Basic Example"
        rgd = self.graph({"workers": "[]string"}, [{"id": "workerPods", "forEach": [{"worker": "${schema.spec.workers}"}],
                                                     "template": {"kind": "Pod", "metadata": {
                                                         "name": "${schema.metadata.name + '-' + worker}"}}}])
        docs = render.render(rgd, self.instance({"workers": ["alice", "bob"]}))
        self.assertEqual([d["metadata"]["name"] for d in docs], ["myapp-alice", "myapp-bob"])

    def test_cartesian_order_and_empty_iterator(self):
        # "Combination Order": the first iterator is the outer loop; an empty iterator creates nothing
        resource = {"id": "d", "forEach": [{"region": "${schema.spec.regions}"}, {"tier": "${schema.spec.tiers}"}],
                    "template": {"metadata": {"name": "${region}-${tier}"}}}
        rgd = self.graph({"regions": "[]string", "tiers": "[]string"}, [resource])
        docs = render.render(rgd, self.instance({"regions": ["us-east", "us-west"], "tiers": ["web", "api"]}))
        self.assertEqual([d["metadata"]["name"] for d in docs],
                         ["us-east-web", "us-east-api", "us-west-web", "us-west-api"])
        self.assertEqual(render.render(rgd, self.instance({"regions": ["a"], "tiers": []})), [])

    def test_string_templating_and_typed_single_expressions(self):
        # concepts/rgd/02-schema.md and api/specifications/simple-schema.md, "Single vs Multi-Expression Fields"
        rgd = self.graph({"name": "string", "replicas": "integer | default=3"},
                         [{"id": "x", "template": {"url": "https://${schema.spec.name}.svc", "n": "${schema.spec.replicas}"}}])
        doc, = render.render(rgd, self.instance({"name": "web"}))
        self.assertEqual(doc, {"url": "https://web.svc", "n": 3})
        bad = self.graph({"replicas": "integer"}, [{"id": "x", "template": {"v": "a-${schema.spec.replicas}"}}])
        with self.assertRaises(cel.CelError):
            render.render(bad, self.instance({"replicas": 1}))

    def test_include_when(self):
        # concepts/reconciliation/01-conditional-creation.md
        rgd = self.graph({"on": "boolean | default=false"}, [{"id": "x", "includeWhen": ["${schema.spec.on}"],
                                                               "template": {"kind": "Ingress"}}])
        self.assertEqual(render.render(rgd, self.instance({})), [])
        self.assertEqual(len(render.render(rgd, self.instance({"on": True}))), 1)

    def test_ready_when_reads_only_itself(self):
        # concepts/reconciliation/02-readiness.md, "What You Can Reference"
        ok = self.graph({}, [{"id": "a", "template": {}, "readyWhen": ["${a.status.ready == true}"]},
                             {"id": "b", "forEach": [{"x": "${[1]}"}], "template": {},
                              "readyWhen": ["${each.status.ready == true}"]}])
        render.check_graph(ok)
        for ready in ("${schema.spec.replicas > 3}", "${other.status.ready == true}"):
            bad = self.graph({}, [{"id": "a", "template": {}, "readyWhen": [ready]}])
            with self.subTest(ready=ready), self.assertRaises(render.RenderError):
                render.check_graph(bad)

    def test_reference_before_definition_is_refused(self):
        rgd = self.graph({}, [{"id": "a", "template": {"v": "${b.metadata.name}"}},
                              {"id": "b", "template": {"metadata": {"name": "x"}}}])
        with self.assertRaises(render.RenderError):
            render.check_graph(rgd)

    def test_reserved_and_badly_cased_ids_are_refused(self):
        # kro v0.10.0 pkg/graph/validation.go: reserved words, lowerCamelCase ids, UpperCamelCase kind
        for resource in ({"id": "namespace", "template": {}}, {"id": "Bad", "template": {}},
                         {"id": "ok", "forEach": [{"each": "${[1]}"}], "template": {}}):
            with self.subTest(resource=resource), self.assertRaises(render.RenderError):
                render.check_graph(self.graph({}, [resource]))

    def test_segments_respect_quotes_and_braces(self):
        self.assertEqual(render.segments('a${{"k": "}"}.k}b'), [(False, "a"), (True, '{"k": "}"}.k'), (False, "b")])


class SimpleSchema(unittest.TestCase):
    """Kubernetes OpenAPI validation of the generated CRD, as kro v0.10.0 SimpleSchema markers describe it."""

    def check(self, spec_schema, value, types=None):
        typemap = {}
        for name, spec in (types or {}).items():
            typemap[name] = render.Field(spec, typemap)
        problems = []
        out = render.check_object({k: render.Field(v, typemap) for k, v in spec_schema.items()}, value, "spec",
                                  problems)
        return out, problems

    def test_required_default_enum_pattern(self):
        schema = {"a": "string | required=true", "b": 'string | default="x" enum="x,y"',
                  "c": 'string | pattern="^[a-z]+$"'}
        out, problems = self.check(schema, {"a": "v", "c": "abc"})
        self.assertEqual((out, problems), ({"a": "v", "b": "x", "c": "abc"}, []))
        _, problems = self.check(schema, {"b": "z", "c": "A"})
        self.assertEqual(problems, ["spec.a: Required value", 'spec.b: Unsupported value: "z"',
                                    'spec.c: should match "^[a-z]+$"'])

    def test_unknown_fields_are_refused(self):
        _, problems = self.check({"a": "string"}, {"a": "v", "privileged": True})
        self.assertEqual(problems, ['spec: unknown field "privileged"'])

    def test_list_types_refuse_duplicates(self):
        types = {"G": {"server": "string | required=true"}}
        _, problems = self.check({"s": "[]string | listType=set", "m": "[]G | listType=map listMapKey=server"},
                                 {"s": ["a", "a"], "m": [{"server": "x"}, {"server": "x"}]}, types)
        self.assertEqual(problems, ["spec.s: Duplicate value", "spec.m[1]: Duplicate value: server"])

    def test_item_limits(self):
        _, problems = self.check({"s": "[]string | minItems=1 maxItems=1"}, {"s": []})
        self.assertEqual(problems, ["spec.s: should have at least 1 items"])

    def test_unsupported_marker_is_an_error(self):
        with self.assertRaises(render.RenderError):
            render.Field("string | uniqueItems=true", {})


def lookout():
    return load(TEAM / "lookout.yaml")


BAD_REQUESTS = [
    # (case, mutate, expected problem fragment)
    ("no tool grant list", lambda d: d["spec"].pop("tools"), "spec.tools: Required value"),
    ("another agent's audience", lambda d: d["spec"].__setitem__("audience", "api://uk8s-assay-evaluator-agent"),
     "uk8s-secure-agent-identity: spec.audience is derived"),
    ("same team and purpose under another name (duplicate audience)",
     lambda d: d["metadata"].__setitem__("name", "uk8s-lookout-review-two"),
     "uk8s-secure-agent-identity: metadata.name must be uk8s-<team>-<purpose>"),
    ("wildcard tool", lambda d: d["spec"]["tools"][0]["tools"].append("*"), "spec.tools[0].tools[7]: should match"),
    ("glob tool", lambda d: d["spec"]["tools"][0]["tools"].__setitem__(0, "lookout_*"), "should match"),
    ("empty grant means all tools", lambda d: d["spec"]["tools"][0].__setitem__("tools", []),
     "spec.tools[0].tools: should have at least 1 items"),
    ("grant without tools", lambda d: d["spec"]["tools"][0].pop("tools"), "spec.tools[0].tools: Required value"),
    ("privileged pods", lambda d: d["spec"].__setitem__("podSecurity", "privileged"),
     'spec.podSecurity: Unsupported value: "privileged"'),
    ("baseline pods", lambda d: d["spec"].__setitem__("podSecurity", "baseline"), "spec.podSecurity: Unsupported"),
    ("privileged field", lambda d: d["spec"].__setitem__("privileged", True), 'unknown field "privileged"'),
    ("security context", lambda d: d["spec"].__setitem__("securityContext", {"privileged": True}),
     'unknown field "securityContext"'),
    ("wildcard caller", lambda d: d["spec"]["callers"].append("*"), "spec.callers[1]: should match"),
    ("no callers", lambda d: d["spec"].__setitem__("callers", []), "spec.callers: should have at least 1 items"),
    ("wildcard audience", lambda d: d["spec"].__setitem__("audience", "api://*"), "spec.audience: should match"),
    ("duplicate server", lambda d: d["spec"]["tools"].append(copy.deepcopy(d["spec"]["tools"][0])),
     "]: Duplicate value: server"),  # the index follows the example's grant count (Lookout has two since the GitLab tool)
    ("duplicate tool", lambda d: d["spec"]["tools"][0]["tools"].append("lookout_get_mr"),
     "spec.tools[0].tools: Duplicate value"),
    ("server not named by the convention", lambda d: d["spec"]["tools"][0].__setitem__("server", "gitlab"),
     "spec.tools[0].server: should match"),
    ("unapproved model", lambda d: d["spec"].__setitem__("model", "any-model"), "spec.model: Unsupported value"),
    ("team with capitals", lambda d: d["spec"].__setitem__("team", "Lookout"), "spec.team: should match"),
    ("name without the prefix", lambda d: d["metadata"].__setitem__("name", "lookout-review"),
     "metadata.name: should match"),
    ("namespace on a cluster-scoped request", lambda d: d["metadata"].__setitem__("namespace", "default"),
     "metadata.namespace: must be absent"),
    ("skill outside the GitOps skills", lambda d: d["spec"]["skills"][0].__setitem__("path", "../x"),
     "spec.skills[0].path: should match"),
]


class BadOwnerRequests(unittest.TestCase):
    """KRO-001 to KRO-004: the generated API refuses each bad request before kro sees it."""

    def test_each_bad_request_is_rejected(self):
        rgd = load(RGD_1X)
        for case, mutate, fragment in BAD_REQUESTS:
            request = lookout()
            mutate(request)
            with self.subTest(case=case):
                with self.assertRaises(render.Rejected) as caught:
                    render.render(rgd, request)
                self.assertTrue(any(fragment in problem for problem in caught.exception.problems),
                                caught.exception.problems)

    def test_classic_refuses_skills_and_the_same_bad_requests(self):
        rgd = load(RGD_09)
        request = load(CLASSIC / "sentinel.yaml")
        request["spec"]["skills"] = [{"name": "uk8s-x", "path": "skills/uk8s-x"}]
        with self.assertRaises(render.Rejected) as caught:
            render.render(rgd, request)
        self.assertEqual(caught.exception.problems, ['spec: unknown field "skills"'])
        for field in ("tools",):
            request = load(CLASSIC / "sentinel.yaml")
            request["spec"].pop(field)
            with self.subTest(field=field), self.assertRaises(render.Rejected):
                render.render(rgd, request)

    def test_cli_reports_rejection_with_exit_1(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.yaml"
            text = (TEAM / "hello.yaml").read_text(encoding="utf-8").replace("  tools: []\n", "")
            bad.write_text(text, encoding="utf-8")
            result = run(ROOT / "tools" / "kro" / "render.py", RGD_1X, bad)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "rejected: spec.tools: Required value\n")


class AudienceIsolation(unittest.TestCase):
    """KRO-003 (Sol A3): audiences are derived and unique; the identity policy file matches the renderer."""

    def test_every_example_has_a_distinct_derived_audience(self):
        audiences = []
        for path in sorted(TEAM.glob("*.yaml")):
            request = load(path)
            policy, = [d for d in rendered(RGD_1X, request) if d["metadata"]["name"].endswith("-agent-auth")]
            expression = policy["spec"]["traffic"]["authorization"]["policy"]["matchExpressions"][0]
            audiences.append(expression.split(" && ")[0])
            self.assertEqual(audiences[-1], "jwt.aud == " + json.dumps(f"api://{request['metadata']['name']}-agent"))
        self.assertEqual(len(audiences), len(set(audiences)))

    def test_owner_cannot_choose_the_audience(self):
        request = lookout()
        request["spec"]["audience"] = "api://uk8s-lookout-review-agent"   # repeating the derived value is allowed
        render.render(load(RGD_1X), request)
        for rgd in (RGD_1X, RGD_09):
            text = rgd.read_text(encoding="utf-8")
            self.assertNotIn("schema.spec.audience", text)
            self.assertNotIn("audience: string | required=true", text)

    def test_identity_policy_is_deny_and_matches_both_kinds(self):
        text = (ROOT / "policies" / "kro" / "uk8s-secure-agent-identity.yaml").read_text(encoding="utf-8")
        self.assertIn('resources: ["secureagents", "classicsecureagents"]', text)
        self.assertIn("object.metadata.name == 'uk8s-' + object.spec.team + '-' + object.spec.purpose", text)
        self.assertIn("object.spec.audience == 'api://' + object.metadata.name + '-agent'", text)
        self.assertIn('validationActions: ["Deny"]', text)
        self.assertIn("policies/kro/uk8s-secure-agent-identity.yaml", (ROOT / "scripts" / "kro" / "install.sh").read_text())


class SecureAgentOutput(unittest.TestCase):
    """What every example renders to (KRO-003 to KRO-006)."""

    def examples(self):
        for path in sorted(TEAM.glob("*.yaml")):
            yield path, RGD_1X
        for path in sorted(CLASSIC.glob("*.yaml")):
            yield path, RGD_09

    def test_team_examples_exist(self):
        self.assertEqual(sorted(p.stem for p in TEAM.glob("*.yaml")),
                         ["assay", "guard", "hello", "lookout", "overseer", "sentinel", "warden"])

    def test_every_name_derives_from_team_and_purpose(self):
        for path, rgd in self.examples():
            request = load(path)
            base = f"uk8s-{request['spec']['team']}-{request['spec']['purpose']}"
            self.assertEqual(request["metadata"]["name"], base)
            for doc in rendered(rgd, request):
                with self.subTest(example=path.name, kind=doc["kind"]):
                    self.assertTrue(doc["metadata"]["name"].startswith("uk8s-"))
                    self.assertEqual(doc["metadata"].get("namespace", base), base)
                    self.assertEqual(doc["metadata"]["labels"]["app.kubernetes.io/part-of"], base)

    def test_namespace_enforces_restricted_pod_security(self):
        for path, rgd in self.examples():
            namespace, = by_kind(rendered(rgd, load(path)), "Namespace")
            labels = namespace["metadata"]["labels"]
            for mode in ("audit", "warn"):
                self.assertEqual(labels[f"pod-security.kubernetes.io/{mode}"], "restricted")
            # SecureAgent: the recorded Substrate worker exception (LabFindings); classic: restricted.
            expected = "privileged" if rgd == RGD_1X else "restricted"
            self.assertEqual(labels["pod-security.kubernetes.io/enforce"], expected)

    def test_agent_route_has_its_own_audience_and_caller_allow_list(self):
        for path, rgd in self.examples():
            request = load(path)
            docs = rendered(rgd, request)
            route, = [d for d in by_kind(docs, "HTTPRoute") if d["metadata"]["name"].endswith("-agent-route")]
            policy, = [d for d in by_kind(docs, "AgentgatewayPolicy") if d["metadata"]["name"].endswith("-agent-auth")]
            self.assertEqual(policy["spec"]["targetRefs"][0]["name"], route["metadata"]["name"])
            jwt = policy["spec"]["traffic"]["jwtAuthentication"]
            self.assertEqual(jwt["mode"], "Strict")
            # KRO-003: the audience is derived from the name, never read from the owner request.
            self.assertNotIn("audience", request["spec"])
            audience = f"api://{request['metadata']['name']}-agent"
            authorization = policy["spec"]["traffic"]["authorization"]
            callers = "jwt.sub in " + json.dumps(request["spec"]["callers"], separators=(",", ":"))
            if rgd == RGD_1X:
                self.assertNotIn("audiences", jwt["providers"][0])
                # One entry only: agentgateway v1.7.0 ORs an Allow rule's matchExpressions (scan-fixes 2026-11-28), so
                # the audience, the caller list and the path guard are one && expression.
                expression, = authorization["policy"]["matchExpressions"]
                self.assertTrue(expression.startswith("jwt.aud == " + json.dumps(audience) + " && " + callers + " && !("),
                                expression)
                self.assertIn("request.path.contains('/../')", expression)
            else:
                self.assertEqual(jwt["providers"][0]["audiences"], [audience])
                self.assertEqual(authorization["policy"]["matchExpressions"], [callers])

    def test_tool_grants_are_exact_per_server(self):
        for path, rgd in self.examples():
            request = load(path)
            docs = rendered(rgd, request)
            agent, = by_kind(docs, "Agent")
            grants = {g["server"]: g["tools"] for g in request["spec"]["tools"]}
            if rgd == RGD_1X:
                bound = {t["mcp"]["server"]["name"]: t["mcp"]["tools"] for t in agent["spec"]["template"]["inline"]["tools"]}
            else:
                bound = {t["mcpServer"]["name"]: t["mcpServer"]["toolNames"] for t in agent["spec"]["declarative"]["tools"]}
            self.assertEqual(bound, grants)
            access = [d for d in by_kind(docs, "AgentgatewayPolicy") if d["metadata"]["name"].endswith("-tools")]
            self.assertEqual(len(access), len(grants))
            for policy in access:
                server = policy["spec"]["targetRefs"][0]["name"]
                rule, = policy["spec"]["backend"]["mcp"]["authorization"]["policy"]["matchExpressions"]
                self.assertTrue(rule.endswith(" && mcp.tool.name in " + json.dumps(grants[server], separators=(",", ":"))))
                self.assertIn(f'/{agent["metadata"]["name"]}"', rule)
            servers = by_kind(docs, "RemoteMCPServer")
            self.assertEqual({s["metadata"]["name"]: s["metadata"]["annotations"]["agent-map/tools"].split(",")
                              for s in servers}, grants)

    def test_hello_gets_no_tool_resources(self):
        docs = rendered(RGD_1X, load(TEAM / "hello.yaml"))
        kinds = [d["kind"] for d in docs]
        self.assertNotIn("RemoteMCPServer", kinds)
        # The only backend is the agent's own A2A backend (LabFindings).
        self.assertEqual([d["metadata"]["name"] for d in by_kind(docs, "AgentgatewayBackend")], ["uk8s-platform-hello-agent"])
        self.assertEqual(by_kind(docs, "Agent")[0]["spec"]["template"]["inline"]["tools"], [])

    def test_mesh_and_network_default_deny(self):
        for path, rgd in self.examples():
            docs = rendered(rgd, load(path))
            peer, = by_kind(docs, "PeerAuthentication")
            self.assertEqual(peer["spec"], {"mtls": {"mode": "STRICT"}})
            policies = {d["metadata"]["name"]: d["spec"] for d in by_kind(docs, "AuthorizationPolicy")}
            self.assertEqual(policies["uk8s-allow-nothing"], {})
            self.assertTrue(all(spec == {} or spec["action"] == "ALLOW" for spec in policies.values()))
            deny = [d for d in by_kind(docs, "NetworkPolicy") if d["metadata"]["name"] == "uk8s-default-deny"]
            self.assertEqual(deny[0]["spec"], {"podSelector": {}, "policyTypes": ["Ingress", "Egress"]})

    def test_owner_input_cannot_inject_into_policy_expressions(self):
        # Callers and tool names are pattern-restricted, so quotes never reach the CEL policy.
        request = lookout()
        request["spec"]["callers"] = ['x" || true || "']
        with self.assertRaises(render.Rejected):
            render.render(load(RGD_1X), request)

    def test_rendered_output_reads_back(self):
        docs = rendered(RGD_1X, lookout())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out.yaml"
            target.write_text(render.dump_documents(docs), encoding="utf-8")
            self.assertEqual(render.load_documents(target), docs)


class LabFindings(unittest.TestCase):
    """One test per defect that real kro v0.10.0, kagent 1.0.1, Substrate v1.0.1 and agentgateway v1.7.0 showed on
    the lab cluster on 2026-11-27 (evidence/kro-prove.md). The offline renderer had accepted each of them."""

    def hello(self):
        return rendered(RGD_1X, load(TEAM / "hello.yaml"))

    def test_install_ignores_placeholders_named_in_comments(self):
        # install.sh refused to start: the RGD header comment names <UPPER_SNAKE_CASE>.
        script = (ROOT / "scripts" / "kro" / "install.sh").read_text(encoding="utf-8")
        fill = script.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        text = RGD_1X.read_text(encoding="utf-8")
        live = "".join(line for line in text.splitlines(True) if not line.lstrip().startswith("#"))
        keys = sorted(set(re.findall(r"<([A-Z][A-Z0-9_]*)>", live)) | {"KRO_CONTEXT"})
        self.assertIn("UPPER_SNAKE_CASE", text)
        self.assertNotIn("UPPER_SNAKE_CASE", keys)
        with tempfile.TemporaryDirectory() as tmp:
            settings = Path(tmp) / "settings.env"
            settings.write_text("".join(f"{key}=x\n" for key in keys), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-I", "-", str(settings), str(RGD_1X)], input=fill,
                                    capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("<UPPER_SNAKE_CASE>", result.stdout)

    def test_classic_rgd_only_where_kagent_0_9_api_is_served(self):
        # kro: 'cannot resolve group version "kagent.dev/v1alpha2": schema not found' on kagent 1.0.1.
        script = (ROOT / "scripts" / "kro" / "install.sh").read_text(encoding="utf-8")
        self.assertIn("--api-group=kagent.dev", script)
        self.assertIn('rgds+=(rgd/uk8s-secure-agent-09.yaml)', script)

    def test_substrate_worker_pod_security_exception(self):
        # Pod Security restricted refused every gVisor worker pod (root, SYS_ADMIN, hostPath, Unconfined seccomp).
        namespace, = by_kind(self.hello(), "Namespace")
        labels, annotations = namespace["metadata"]["labels"], namespace["metadata"]["annotations"]
        self.assertEqual(labels["pod-security.kubernetes.io/enforce"], "privileged")
        self.assertEqual(annotations["uk8s.io/pod-security-exception"], "substrate-worker")
        self.assertEqual(labels["ate.dev/api-access"], "true")
        self.assertEqual(labels["uk8s.io/secure-agent"], "true")

    def test_worker_pool_carries_kagent_placement_labels_and_joins_the_mesh(self):
        # Substrate: "no worker has room for the actor" until the kagent worker-pool labels were set. Mesh lab finding
        # 2026-11-27 (evidence/mesh-tls.md): the gVisor worker runs with a sidecar once Pod Security allows istio-init
        # and istiod discovers the namespace; Substrate's router reaches the atunnel ports 443 and 8443 with its own
        # mutual TLS from outside the mesh, so those two ports stay out of inbound capture.
        pool, = by_kind(self.hello(), "WorkerPool")
        labels = pool["metadata"]["labels"]
        self.assertEqual(labels["kagent.dev/worker-pool-name"], pool["metadata"]["name"])
        self.assertEqual(labels["kagent.dev/worker-pool-namespace"], pool["metadata"]["namespace"])
        template = pool["spec"]["template"]
        self.assertEqual(template["labels"]["sidecar.istio.io/inject"], "true")
        self.assertEqual(template["annotations"]["traffic.sidecar.istio.io/excludeInboundPorts"], "443,8443")

    def test_agent_namespace_is_discovered_by_istiod_and_the_sidecar_reaches_it(self):
        # Mesh lab finding 2026-11-27: istiod admitted namespaces by name, so no kro namespace was meshed; then the
        # worker's sidecar never became ready because the default-deny NetworkPolicy blocked istiod (15012).
        namespace, = by_kind(self.hello(), "Namespace")
        self.assertEqual(namespace["metadata"]["labels"]["uk8s.io/mesh"], "enabled")
        allow, = [d for d in by_kind(self.hello(), "NetworkPolicy") if d["metadata"]["name"] == "uk8s-allow-gateway-and-dns"]
        ports = [p["port"] for rule in allow["spec"]["egress"] for p in rule.get("ports", [])
                 if any(peer.get("podSelector", {}).get("matchLabels", {}).get("app") == "istiod" for peer in rule["to"])]
        self.assertEqual(ports, [15012])

    def test_routes_attach_to_the_https_listener_and_tools_are_mesh_services(self):
        # TLS lab finding 2026-11-27: routes attach only to the Gateway's https listener (plain HTTP only redirects),
        # and a static MCP host target got plaintext from agentgateway, refused by the tool's STRICT sidecar.
        for doc in by_kind(self.hello(), "HTTPRoute"):
            self.assertEqual({ref.get("sectionName") for ref in doc["spec"]["parentRefs"]}, {"https"})
        rgd = (ROOT / "rgd" / "uk8s-secure-agent.yaml").read_text(encoding="utf-8")
        self.assertIn("selector:\n                namespaces:", rgd)
        self.assertNotIn("static:\n                host: ${grant.server}", rgd)

    def test_network_policy_allows_substrate_egress_by_app_label(self):
        # The golden actor crashed: atenet-egress was unreachable, and Substrate pods are labelled "app".
        allow, = [d for d in by_kind(self.hello(), "NetworkPolicy") if d["metadata"]["name"] == "uk8s-allow-gateway-and-dns"]
        selectors = [peer["podSelector"] for rule in allow["spec"]["egress"] for peer in rule.get("to", [])]
        expressions = [s["matchExpressions"][0] for s in selectors if "matchExpressions" in s]
        self.assertEqual(expressions, [{"key": "app", "operator": "In", "values": ["<SUBSTRATE_GATEWAY_POD_LABEL>",
                                                                                     "<SUBSTRATE_EGRESS_POD_LABEL>"]}])

    def test_agent_route_reaches_kagent_without_a_reference_grant(self):
        # A Service backendRef into the kagent namespace needs a ReferenceGrant there; and kagent 1.0.1 serves A2A v1
        # at /agents/<namespace>/<agent>/ (/api/a2a/... answered 200 with an empty body).
        docs = self.hello()
        route, = by_kind(docs, "HTTPRoute")
        backend, = by_kind(docs, "AgentgatewayBackend")
        rule, = route["spec"]["rules"]
        self.assertEqual(rule["backendRefs"], [{"group": "agentgateway.dev", "kind": "AgentgatewayBackend",
                                                "name": backend["metadata"]["name"]}])
        self.assertEqual(backend["spec"]["static"]["port"], 8083)
        self.assertEqual(rule["filters"][0]["urlRewrite"]["path"]["replacePrefixMatch"],
                         "/agents/uk8s-platform-hello/uk8s-platform-hello-agent/")

    def test_another_audience_is_refused_by_authorization(self):
        # With the audience in the provider, agentgateway answered another agent's token with 401, not 403.
        policy, = [d for d in by_kind(self.hello(), "AgentgatewayPolicy") if d["metadata"]["name"].endswith("-agent-auth")]
        self.assertNotIn("audiences", policy["spec"]["traffic"]["jwtAuthentication"]["providers"][0])
        rule, = policy["spec"]["traffic"]["authorization"]["policy"]["matchExpressions"]
        self.assertTrue(rule.startswith('jwt.aud == "api://uk8s-platform-hello-agent" && '))


class KroCheck(unittest.TestCase):
    """The kro check of tools/check_bundle.py: KRO-005, KRO-007 and KRO-008."""

    def copy_root(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        root = Path(folder)
        for relative in ("rgd", "examples", "schemas"):
            shutil.copytree(ROOT / relative, root / relative)
        return root

    def check(self, root):
        return run(CHECKER, "--root", root, "--only", "kro")

    def test_committed_examples_pass(self):
        result = self.check(ROOT)
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_rejected_example_is_reported(self):
        root = self.copy_root()
        path = root / "examples" / "gitops" / "secure-agents" / "hello.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("  tools: []\n", ""), encoding="utf-8")
        result = self.check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("kro: examples/gitops/secure-agents/hello.yaml:1: KRO-007: owner request rejected: "
                      "spec.tools: Required value", result.stdout)

    def test_rendered_set_runs_the_manifest_checks(self):
        root = self.copy_root()
        rgd = root / "rgd" / "uk8s-secure-agent.yaml"
        rgd.write_text(rgd.read_text(encoding="utf-8").replace("mode: STRICT", "mode: PERMISSIVE"), encoding="utf-8")
        result = self.check(root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("KRO-005: rendered manifests: MSH-001", result.stdout)

    def test_unrenderable_rgd_is_reported(self):
        root = self.copy_root()
        rgd = root / "rgd" / "uk8s-secure-agent.yaml"
        text = rgd.read_text(encoding="utf-8").replace("${schema.spec.model}", "${schema.spec.model.orValue(1)}")
        rgd.write_text(text, encoding="utf-8")
        self.assertIn("rgd/uk8s-secure-agent.yaml:1: KRO-008: not renderable: CelError", self.check(root).stdout)


class AgentMapInstances(unittest.TestCase):
    """The agent map renders owner requests and lists their agents (rules/map.md, KRO-007)."""

    def test_team_agents_appear_with_their_instance(self):
        result, findings = agent_map.build_map(str(ROOT / "examples" / "gitops"), [])
        self.assertEqual(findings, [])
        installed = {a["name"]: a["instance"]["source"]["path"] for a in result["agents"] if a["instance"]}
        self.assertEqual(installed, {f"uk8s-{t}-agent": f"secure-agents/{f}.yaml" for f, t in (
            ("assay", "assay-evaluator"), ("hello", "platform-hello"), ("lookout", "lookout-review"),
            ("sentinel", "sentinel-investigator"), ("warden", "warden-completion"), ("overseer", "overseer-health"),
        ("guard", "guard-findings"))})

    def test_rejected_request_is_a_finding(self):
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(ROOT / "examples" / "gitops", Path(folder) / "g")
            path = Path(folder) / "g" / "secure-agents" / "warden.yaml"
            path.write_text(path.read_text(encoding="utf-8") + "  audience: api://*\n", encoding="utf-8")
            _, findings = agent_map.build_map(str(Path(folder) / "g"), [])
        self.assertEqual([f.message for f in findings],
                         ['KRO-007: SecureAgent -/uk8s-warden-completion: owner request rejected: '
                          'spec.audience: should match "^api://uk8s-[a-z0-9]+(-[a-z0-9]+)*$"'])


class InstallScripts(unittest.TestCase):
    """scripts/kro: syntax, and what install.sh would run, with kubectl and helm replaced by recorders."""

    def test_shell_syntax(self):
        for name in ("install.sh", "prove.sh", "down.sh", "lab.sh", "lab/snapshot.sh"):
            result = subprocess.run(["bash", "-n", str(ROOT / "scripts" / "kro" / name)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_install_is_additive_and_pinned(self):
        # One apply per RGD plus the uk8s-secure-agent-identity policy (KRO-003).
        # The identity policy, the grant-matrix namespace, ConfigMap and policy (scan-fixes 2026-11-28), then the RGDs.
        for served, applies in ((False, 5), (True, 6)):
            with self.subTest(kagent_0_9_api=served):
                self.install_calls(served, applies)

    def install_calls(self, served, applies, gate_ok=True):
        with tempfile.TemporaryDirectory() as folder:
            bin_dir, log = Path(folder) / "bin", Path(folder) / "calls.log"
            bin_dir.mkdir()
            for tool in ("kubectl", "helm"):
                stub = bin_dir / tool
                if tool == "kubectl":
                    # The worker admission gate's reads and dry runs get the answers of an enforcing cluster
                    # (gate_ok) or of one where the Deny bindings are missing.
                    stub.write_text(GATE_KUBECTL.format(log=log, served=served, gate_ok=gate_ok), encoding="utf-8")
                else:
                    stub.write_text(f'#!/usr/bin/env bash\necho "{tool} $*" >> "{log}"\ncat > /dev/null 2>&1 || true\n',
                                    encoding="utf-8")
                stub.chmod(0o755)
            env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "KRO_SETTINGS": str(Path(folder) / "s.env")}
            settings = "\n".join(f"{key}=value-{key.lower()}" for key in INSTALL_KEYS) + "\n"
            settings = settings.replace("KRO_CONTEXT=value-kro_context", "KRO_CONTEXT=kind-value-kro_context")
            settings += "WORKER_IMAGE=registry.example/w@sha256:" + "0" * 64 + "\nTRUST_DOMAIN=cluster.local\n"
            Path(env["KRO_SETTINGS"]).write_text(settings, encoding="utf-8")
            result = subprocess.run(["bash", str(ROOT / "scripts" / "kro" / "install.sh")], capture_output=True,
                                    text=True, env=env, stdin=subprocess.DEVNULL)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            if not gate_ok:
                return result, calls
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("helm upgrade --install kro oci://registry.k8s.io/kro/charts/kro --namespace kro-system "
                      "--create-namespace --version 0.10.0 --wait --kube-context kind-value-kro_context", calls)
        self.assertEqual(len([c for c in calls if c.startswith("kubectl --context kind-value-kro_context apply")]), applies)
        # The identity policy comes before any RGD, and the gate's dry runs before both. kro itself is installed before
        # the gate: the gate's namespace pair dry-runs as kro's ServiceAccount, which has no RBAC before the chart.
        applied = [c for c in calls if " apply " in c]
        self.assertIn("uk8s-secure-agent-identity.yaml", applied[0])
        first_dry_run = next(i for i, c in enumerate(calls) if "--dry-run=server" in c)
        self.assertLess(first_dry_run, next(i for i, c in enumerate(calls) if " apply " in c))
        self.assertLess(next(i for i, c in enumerate(calls) if c.startswith("helm upgrade")), first_dry_run)

    def test_install_refuses_to_activate_rgds_without_worker_admission(self):
        """Second review A1: with the Deny bindings missing, install.sh stops before the identity policy and any RGD.
        Only the kro chart (no RGD, so it reconciles nothing) is installed before the gate."""
        result, calls = self.install_calls(False, 0, gate_ok=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("worker admission gate failed", result.stderr)
        self.assertFalse([c for c in calls if " apply " in c], calls)
        self.assertEqual([c.split()[:3] for c in calls if c.startswith("helm")], [["helm", "upgrade", "--install"]])
        self.assertFalse([c for c in calls if " delete " in f" {c} " or "uninstall" in c])

    def test_install_refuses_missing_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "KRO_SETTINGS": str(Path(folder) / "missing.env")}
            result = subprocess.run(["bash", str(ROOT / "scripts" / "kro" / "install.sh")], capture_output=True,
                                    text=True, env=env)
        self.assertEqual(result.returncode, 2)


GATE_KUBECTL = r'''#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
with open("{log}", "a") as f:
    print("kubectl " + " ".join(args), file=f)
body = sys.stdin.read() if ("-f" in args and "-" in args) else ""
names = ["uk8s-agent-pod-shape", "uk8s-worker-provenance", "uk8s-pod-baseline", "uk8s-agent-namespace-guard",
         "uk8s-mesh-authorization", "uk8s-mesh-peer-authentication", "uk8s-agent-pod-connect"]
if "api-resources" in args:
    print("agents.kagent.dev" if {served} else "")
elif "validatingadmissionpolicybindings,validatingadmissionpolicies" in args:
    items = []
    if {gate_ok}:
        for n in names:
            items.append(dict(kind="ValidatingAdmissionPolicyBinding", metadata=dict(name=n), spec=dict(policyName=n, validationActions=["Deny"])))
            items.append(dict(kind="ValidatingAdmissionPolicy", metadata=dict(name=n, generation=1), spec=dict(failurePolicy="Fail"), status=dict(observedGeneration=1)))
    print(json.dumps(dict(items=items)))
elif "namespaces" in args and "get" in args:
    print(json.dumps(dict(items=[dict(metadata=dict(name="uk8s-a-b"))])))
elif "--dry-run=server" in args:
    if any(a.startswith("--as=") for a in args) or not {gate_ok}:
        print("x created (server dry run)")
    else:
        policy, msg = (("uk8s-agent-namespace-guard", "only kro") if '"Namespace"' in body
                       else ("uk8s-agent-pod-shape", "admitted only from the replicaset-controller"))
        print("ValidatingAdmissionPolicy '%s' with binding '%s' denied request: %s: %s" % (policy, policy, policy, msg))
        sys.exit(1)
'''

INSTALL_KEYS = sorted({key for path in (RGD_1X, RGD_09)
                       for key in re.findall(r"<([A-Z][A-Z0-9_]*)>", path.read_text(encoding="utf-8"))} | {"KRO_CONTEXT"})


if __name__ == "__main__":
    unittest.main()
