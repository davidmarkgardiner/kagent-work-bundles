"""Exercise port-forward startup and EXIT cleanup without opening sockets."""
import os
from pathlib import Path
import subprocess
import tempfile
import textwrap
import unittest

HELPER = Path(__file__).resolve().parents[1] / "cluster/lib/port-forward.sh"


class PortForwardTest(unittest.TestCase):
    def run_forward(self, busy="", exit_code=0, fallback_fails=False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            events = path / "events"
            stub = path / "kubectl"
            stub.write_text(textwrap.dedent("""\
                #!/usr/bin/env python3
                import os
                import signal
                import sys

                def log(message):
                    with open(os.environ["EVENTS"], "a") as out:
                        print(message, file=out)

                def terminate(*_):
                    log(f"stopped {os.getpid()}")
                    sys.exit(0)

                signal.signal(signal.SIGTERM, terminate)
                local, remote = sys.argv[-1].split(":")
                log(f"started {os.getpid()} {local}:{remote}")
                if local and local == os.environ["BUSY"]:
                    sys.exit("bind: address already in use")
                if not local and os.environ["FALLBACK_FAILS"] == "1":
                    sys.exit("could not listen")
                print(f"Forwarding from 127.0.0.1:{local or 49152} -> {remote}", flush=True)
                signal.pause()
                """))
            stub.chmod(0o755)
            ss = path / "ss"
            ss.write_text(textwrap.dedent("""\
                #!/usr/bin/env bash
                printf 'LISTEN 0 4096 127.0.0.1:18190 *:* users:(("kubectl",pid=%s,fd=9))\\n' "$STALE_PID"
                """))
            ss.chmod(0o755)
            # Simulate another run's still-live forward through the bind error and ss output.
            stale = subprocess.Popen(["sleep", "20"])
            try:
                result = subprocess.run(
                    ["bash", "-c", textwrap.dedent("""\
                        set -euo pipefail
                        source "$1"
                        trap stop_port_forwards EXIT
                        port=18190
                        start_port_forward "$2" port 8443 kubectl port-forward svc/gateway
                        printf '%s\\n' "$port"
                        exit "$3"
                        """), "forward-test", str(HELPER), str(path / "forward.log"), str(exit_code)],
                    env=dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", EVENTS=str(events),
                             BUSY=busy, STALE_PID=str(stale.pid), FALLBACK_FAILS=str(int(fallback_fails))),
                    capture_output=True, text=True, timeout=10,
                )
                self.assertIsNone(stale.poll(), "cleanup signalled another run's process")
                return result, [line.split() for line in events.read_text().splitlines()], stale.pid
            finally:
                stale.terminate()
                stale.wait(timeout=5)

    def test_preferred_port_and_cleanup_on_success_and_failure(self):
        for status in (0, 7):
            with self.subTest(status=status):
                result, events, _ = self.run_forward(exit_code=status)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(result.stdout.strip(), "18190")
                self.assertEqual(events, [["started", events[0][1], "18190:8443"], ["stopped", events[0][1]]])

    def test_stale_forward_triggers_os_assigned_port_and_survives_cleanup(self):
        result, events, stale = self.run_forward(busy="18190")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "49152")
        self.assertIn(f"pid={stale}", result.stderr)
        self.assertEqual(events, [["started", events[0][1], "18190:8443"],
                                  ["started", events[1][1], ":8443"], ["stopped", events[1][1]]])

    def test_busy_port_with_failed_fallback_reports_holder(self):
        result, events, stale = self.run_forward(busy="18190", fallback_fails=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"pid={stale}", result.stderr)
        self.assertEqual([event[0] for event in events], ["started", "started"])
