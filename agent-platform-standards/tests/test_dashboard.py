"""The Grafana dashboard for agents and the gateway (MAP-007): structure, metric names and labels.

The metric names come from agentgateway v1.7.0 schema/metrics.md and the labels from crates/agentgateway/src/telemetry/
metrics.rs at the same tag (commit 26f5aebe99a3, checked 2026-11-27). schemaVersion 42 is LATEST_VERSION in Grafana
v13.3.2 apps/dashboard/pkg/migration/schemaversion/migrations.go (commit b8e90ef2a99c, checked 2026-11-27).
"""

import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "dashboards" / "grafana" / "agent-gateway.json"
# The agentgateway v1.7.0 metrics the dashboard may use, with the histogram series Prometheus adds.
METRICS = {"agentgateway_requests_total", "agentgateway_request_duration_seconds_bucket",
           "agentgateway_mcp_requests_total"}
# HTTP and MCP labels in agentgateway v1.7.0 (HTTPLabels, MCPCall, RouteIdentifier) and le from the histogram. The
# earlier "agent" label is gone: no gateway on the real cluster had it (evidence/observability.md, 2026-11-27).
LABELS = {"backend", "protocol", "method", "status", "reason", "bind", "gateway", "listener", "route", "route_rule",
          "server", "resource", "resource_type", "le"}
# Label names Prometheus really scraped from agentgateway v1.7.0 on kind-kagent-lab on 2026-11-27.
REAL = json.loads((ROOT / "tests" / "fixtures" / "observability" / "agentgateway-v1.7.0-labels.json")
                  .read_text(encoding="utf-8"))["metrics"]
SOURCE = "${datasource}"


def exprs(dashboard):
    return [target["expr"] for panel in dashboard["panels"] for target in panel["targets"]]


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))

    def test_shape(self):
        self.assertEqual(self.dashboard["schemaVersion"], 42)
        self.assertEqual(self.dashboard["uid"], "agent-gateway-overview")
        ids = [panel["id"] for panel in self.dashboard["panels"]]
        self.assertEqual(len(ids), len(set(ids)))
        variables = {v["name"]: v for v in self.dashboard["templating"]["list"]}
        self.assertEqual((variables["datasource"]["type"], variables["datasource"]["query"]),
                         ("datasource", "prometheus"))

    def test_every_query_uses_the_datasource_variable(self):
        for panel in self.dashboard["panels"]:
            self.assertEqual(panel["datasource"], {"type": "prometheus", "uid": SOURCE}, panel["title"])
            for target in panel["targets"]:
                self.assertEqual(target["datasource"]["uid"], SOURCE)

    def test_only_upstream_metric_names_and_labels(self):
        for expr in exprs(self.dashboard):
            self.assertLessEqual(set(re.findall(r"\bagentgateway_[a-z_]+", expr)), METRICS, expr)
            labels = set(re.findall(r"\b([a-z_]+)\s*(?:=~|!=|=)\s*\"", expr))
            for group in re.findall(r"by \(([^)]*)\)", expr):
                labels |= {label.strip() for label in group.split(",")}
            self.assertLessEqual(labels, LABELS, expr)

    def test_every_label_exists_on_the_real_metric(self):
        """Each label a query filters or groups on is one the real gateway exposes for that metric (the defect fixed
        on 2026-11-27: the per-agent panels filtered on an "agent" label no gateway had, so they showed no data)."""
        for expr in exprs(self.dashboard):
            for metric, selector in re.findall(r"\b(agentgateway_[a-z_]+)\{([^}]*)\}", expr):
                used = set(re.findall(r"\b([a-z_]+)\s*(?:=~|!=|=)\s*\"", selector))
                for group in re.findall(r"by \(([^)]*)\)", expr):
                    used |= {label.strip() for label in group.split(",")}
                self.assertLessEqual(used, set(REAL[metric]), expr)
        for variable in self.dashboard["templating"]["list"][1:]:
            metric, label = re.match(r"label_values\((agentgateway_[a-z_]+)(?:\{[^}]*\})?, ([a-z_]+)\)",
                                     variable["definition"]).groups()
            self.assertIn(label, REAL[metric], variable["name"])

    def test_denial_counts_per_route_and_p95_in_window(self):
        table = [p for p in self.dashboard["panels"] if p["title"] == "401 and 403 per route in window"]
        self.assertEqual(len(table), 1)
        self.assertIn("by (route, status) (increase(agentgateway_requests_total", table[0]["targets"][0]["expr"])
        self.assertIn("[$__range]", table[0]["targets"][0]["expr"])
        p95 = [p for p in self.dashboard["panels"] if p["title"] == "p95 latency in window"]
        self.assertTrue(p95[0]["targets"][0]["expr"].startswith("histogram_quantile(0.95,"))

    def test_requests_denials_and_latency_per_route(self):
        by_agent = [e for e in exprs(self.dashboard) if re.search(r"by \((le, )?route\)", e)]
        self.assertTrue(any("agentgateway_requests_total{" in e and "status=" not in e for e in by_agent))
        for code in ("401", "403"):
            self.assertTrue(any(f'status="{code}"' in e for e in by_agent), code)
        latency = [e for e in by_agent if "agentgateway_request_duration_seconds_bucket" in e]
        self.assertEqual([re.match(r"histogram_quantile\(([0-9.]+),", e).group(1) for e in latency],
                         ["0.5", "0.95", "0.99"])


if __name__ == "__main__":
    unittest.main()
