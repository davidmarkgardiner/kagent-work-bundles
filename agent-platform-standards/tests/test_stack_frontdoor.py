"""Render the front door and check both authentication and TLS boundaries."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class StackFrontdoorTest(unittest.TestCase):
    def test_render(self):
        settings = {
            "INGRESS_NAMESPACE": "uk8s-ingress",
            "INGRESS_APP": "uk8s-ingress",
            "PUBLIC_AGENT_HOST": "agents.example.test",
            "PUBLIC_AGENT_TLS_SECRET_NAME": "agent-front-tls",
            "APPLICATION_ISSUER": "https://issuer.example.test",
            "APPLICATION_JWKS_URI": "https://issuer.example.test/jwks",
            "AGENT_LISTENER_SERVICE": "agents.uk8s-stack.svc.cluster.local",
            "AGENT_LISTENER_PORT": 8443,
            "AGENT_LISTENER_CA_SECRET_NAME": "agent-listener-ca",
            "APP_GATEWAY_NAMESPACE": "uk8s-stack-app",
            "APP_GATEWAY_TLS_SECRET_NAME": "agent-listener-tls",
            "ISTIOD_SERVICE": "istiod-1-31",
        }
        with tempfile.TemporaryDirectory() as work:
            env = Path(work) / "frontdoor.env"
            env.write_text("".join(f"{key}={value}\n" for key, value in settings.items()))
            rendered = subprocess.check_output([
                sys.executable, "-I", str(ROOT / "cluster/lib/helpers.py"), "render",
                str(ROOT / "templates/stack/frontdoor.yaml.tmpl"), str(env),
            ], text=True)
            listener = subprocess.check_output([
                sys.executable, "-I", str(ROOT / "cluster/lib/helpers.py"), "render",
                str(ROOT / "templates/stack/app-listener.yaml.tmpl"), str(env),
            ], text=True)
        parameters, app_gateway = list(yaml.safe_load_all(listener))
        self.assertEqual(parameters["spec"]["service"]["spec"]["type"], "ClusterIP")
        self.assertTrue(parameters["spec"]["istio"]["enabled"])
        https, tools = app_gateway["spec"]["listeners"]
        self.assertEqual(https["hostname"], settings["PUBLIC_AGENT_HOST"])
        self.assertEqual(https["port"], settings["AGENT_LISTENER_PORT"])
        self.assertEqual(https["allowedRoutes"]["namespaces"], {
            "from": "Selector", "selector": {"matchLabels": {"uk8s.io/secure-agent": "true"}},
        })
        # STACK-14: the per-server tool hosts on the same port, certificate and selector; HTTPS only, no plain listener.
        self.assertEqual((tools["name"], tools["hostname"]), ("https-tools", "*." + settings["PUBLIC_AGENT_HOST"]))
        self.assertEqual((tools["port"], tools["protocol"], tools["tls"]), (https["port"], "HTTPS", https["tls"]))
        self.assertEqual(tools["allowedRoutes"], https["allowedRoutes"])
        gateway, jwt, other, deny, route, destination = list(yaml.safe_load_all(rendered))
        self.assertEqual(gateway["spec"]["servers"][0]["port"]["protocol"], "HTTPS")
        self.assertTrue(jwt["spec"]["jwtRules"][0]["forwardOriginalToken"])
        # No ALLOW policy (the mesh-authorization admission refuses one without SPIFFE principals): DENY other hosts/paths.
        self.assertFalse([d for d in yaml.safe_load_all(rendered) if d["kind"] == "AuthorizationPolicy"
                          and d["spec"].get("action", "ALLOW") == "ALLOW"])
        self.assertEqual(other["spec"]["action"], "DENY")
        self.assertEqual(other["spec"]["rules"][0]["to"][0]["operation"]["notHosts"][0], settings["PUBLIC_AGENT_HOST"])
        self.assertEqual(other["spec"]["rules"][1]["to"][0]["operation"]["notPaths"], ["/agents/*"])
        self.assertEqual(deny["spec"]["action"], "DENY")
        self.assertEqual(deny["spec"]["rules"][0]["from"][0]["source"]["notRequestPrincipals"], ["*"])
        self.assertEqual(route["spec"]["http"][0]["match"][0]["uri"]["prefix"], "/agents/")
        backend = route["spec"]["http"][0]["route"][0]["destination"]
        tls_port = destination["spec"]["trafficPolicy"]["portLevelSettings"][0]
        self.assertEqual(backend["port"], tls_port["port"])
        self.assertEqual(backend["host"], destination["spec"]["host"])
        self.assertEqual(tls_port["tls"], {
            "mode": "SIMPLE", "credentialName": "agent-listener-ca",
            "sni": "agents.example.test", "subjectAltNames": ["agents.example.test"],
        })
