"""Pod readiness waits (rollout status, pod Ready) must allow a cold image cache.

The first cold proof on a lab VM (2026-11-28) failed in scripts/replica/up.sh: uk8s-hello needed 1m29s waiting for
its image pull plus container start under disk load, and the fixed 180s rollout timeout expired. Every wait that
depends on a pod starting uses ROLLOUT_TIMEOUT (default 600s) instead of a short fixed value.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = sorted(list((ROOT / "scripts").rglob("*.sh")) + list((ROOT / "cluster").glob("*.sh")))
POD_WAIT = re.compile(r"rollout status (?!deploy/coredns)|wait --for=condition=Ready pod/")


class ColdCacheTimeouts(unittest.TestCase):
    def test_pod_waits_use_the_cold_cache_timeout(self):
        offenders = []
        for path in SCRIPTS:
            text = path.read_text()
            for n, line in enumerate(text.splitlines(), 1):
                if line.lstrip().startswith("#") or not POD_WAIT.search(line):
                    continue
                if "--timeout" in line and '"$ROLLOUT_TIMEOUT"' not in line and "--timeout=10s" not in line:
                    offenders.append(f"{path.relative_to(ROOT)}:{n}")
        self.assertEqual(offenders, [])

    def test_default_is_at_least_ten_minutes(self):
        for path in SCRIPTS:
            text = path.read_text()
            if '"$ROLLOUT_TIMEOUT"' in text:
                self.assertIn("ROLLOUT_TIMEOUT=${ROLLOUT_TIMEOUT:-600s}", text, str(path))


if __name__ == "__main__":
    unittest.main()
