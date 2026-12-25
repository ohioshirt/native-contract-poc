import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from integration import controller

PROCESS = "attempt-01/APP-13/p1"
IDLE = "PID\tStatus\tLabel\n-\t0\tcom.apple.example\n"


class IosCleanupRetryTests(unittest.TestCase):
    def _runner(self, hangs, replies):
        """Time out the first `hangs[name]` calls of each simctl subcommand."""
        calls = []

        def runner(argv, **kwargs):
            name = argv[2]
            calls.append(name)
            if calls.count(name) <= hangs.get(name, 0):
                raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
            code, stdout, stderr = replies[name]
            return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr=stderr)

        return runner, calls

    def test_slow_terminate_and_probe_are_asked_again(self):
        gone = (3, "", "domain=NSPOSIXErrorDomain, code=3: found nothing to terminate")
        runner, calls = self._runner({"terminate": 1, "spawn": 1}, {"terminate": gone, "spawn": (0, IDLE, "")})
        events = []
        controller._ios_terminate_app("OWNED-UUID", PROCESS, 1, events, command_runner=runner)
        self.assertEqual(calls, ["terminate", "terminate", "spawn", "spawn"])
        self.assertEqual([event["kind"] for event in events], ["forceStopped", "terminated"])

    def test_hanging_terminate_is_an_os_error_the_case_can_report(self):
        runner, calls = self._runner({"terminate": 9}, {})
        events = []
        with self.assertRaisesRegex(OSError, "timed out in 2 tries"):
            controller._ios_terminate_app("OWNED-UUID", PROCESS, 1, events, command_runner=runner)
        self.assertEqual(calls, ["terminate", "terminate"])
        self.assertEqual(events, [])

    def test_slow_container_query_is_asked_again_for_the_trace_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "Documents/native-harness" / PROCESS / "native-events.jsonl"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({"processInstanceId": PROCESS, "localSequence": 1}) + "\n")
            runner, calls = self._runner({"get_app_container": 1}, {"get_app_container": (0, temporary + "\n", "")})
            events, _, _ = controller._copy_ios_process_artifacts(
                "OWNED-UUID", PROCESS, 1, "APP-13", Path(temporary) / "case", command_runner=runner
            )
        self.assertEqual(len(events), 1)
        self.assertEqual(calls, ["get_app_container"] * 2)


if __name__ == "__main__":
    unittest.main()
