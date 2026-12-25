import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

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

    def test_terminate_without_a_reply_is_decided_by_the_absence_probe(self):
        runner, calls = self._runner({"terminate": 9, "spawn": 1}, {"spawn": (0, IDLE, "")})
        events = []
        rows = controller._ios_terminate_app("OWNED-UUID", PROCESS, 1, events, command_runner=runner)
        self.assertEqual(calls, ["terminate", "spawn", "spawn"])
        self.assertEqual([event["kind"] for event in events], ["forceStopped", "terminated"])
        self.assertEqual((rows[0]["exitCode"], rows[0]["timedOut"]), (None, True))

    def test_terminate_without_a_reply_and_a_live_app_is_rejected(self):
        alive = IDLE + "42\t0\tUIKitApplication:dev.nativecontract.demo.ios[abc]\n"
        runner, _ = self._runner({"terminate": 9}, {"spawn": (0, alive, "")})
        events = []
        with self.assertRaisesRegex(OSError, "still running"):
            controller._ios_terminate_app("OWNED-UUID", PROCESS, 1, events, command_runner=runner)
        self.assertEqual(events, [])

    def test_hanging_probe_is_an_os_error_the_case_can_report(self):
        runner, calls = self._runner({"spawn": 9}, {"terminate": (0, "", "")})
        events = []
        with self.assertRaisesRegex(OSError, "simctl spawn timed out in 4 tries"):
            controller._ios_terminate_app("OWNED-UUID", PROCESS, 1, events, command_runner=runner)
        self.assertEqual(calls, ["terminate"] + ["spawn"] * 4)
        self.assertEqual(events, [])

    def _export(self, hangs, **known):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "Documents/native-harness" / PROCESS / "native-events.jsonl"
            source.parent.mkdir(parents=True)
            source.write_text(json.dumps({"processInstanceId": PROCESS, "localSequence": 1}) + "\n")
            runner, calls = self._runner({"get_app_container": hangs}, {"get_app_container": (0, temporary + "\n", "")})
            if known:
                known = {"ios_container": Path(temporary)}
            events, _, _ = controller._copy_ios_process_artifacts(
                "OWNED-UUID", PROCESS, 1, "APP-13", Path(temporary) / "case", command_runner=runner, **known
            )
        self.assertEqual(len(events), 1)
        return calls

    def test_slow_container_query_is_asked_again_for_the_trace_export(self):
        self.assertEqual(self._export(3), ["get_app_container"] * 4)

    def test_trace_export_reuses_the_container_found_during_the_test(self):
        self.assertEqual(self._export(9, ios_container=True), [])

    def test_xctest_failure_lines_are_found_for_the_job_log(self):
        failure = "/src/ScenarioUITests.swift:610: error: -[UITests.ScenarioUITests testFrozenScenarioHarness] : failed"
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(controller.xctest_failures(temporary), [])
            (Path(temporary) / "stdout.log").write_text(f"Test Case started\n{failure}\n** TEST FAILED **\n")
            self.assertEqual(controller.xctest_failures(temporary), [failure])

    def test_xcodebuild_lines_are_reported_when_no_test_started(self):
        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "stdout.log").write_text(
                "Testing started\n" + "noise\n" * 40 + "Testing failed:\n\tRunner never connected\n"
                "\"accessToken\": \"demo-A-v0\"\n** TEST EXECUTE FAILED **\n"
            )
            (Path(temporary) / "stderr.log").write_text("xcodebuild: error: Failed to launch\n")
            lines = controller.xctest_failures(temporary)
        self.assertEqual(lines[:2], ["Testing failed:", "xcodebuild: error: Failed to launch"])
        self.assertEqual(lines[-2:], ["Runner never connected", "** TEST EXECUTE FAILED **"])
        self.assertNotIn("accessToken", "".join(lines))

    def test_container_is_found_on_disk_without_simctl(self):
        def install(home, name, identifier):
            container = Path(home, "Library/Developer/CoreSimulator/Devices/OWNED-UUID/data/Containers/Data/Application", name)
            container.mkdir(parents=True)
            raw = plistlib.dumps({"MCMMetadataIdentifier": identifier}, fmt=plistlib.FMT_BINARY) if identifier else b"torn"
            (container / ".com.apple.mobile_container_manager.metadata.plist").write_bytes(raw)
            return container

        runner, calls = self._runner({}, {"get_app_container": (0, "/from-simctl\n", "")})
        with tempfile.TemporaryDirectory() as home, patch.object(controller.Path, "home", return_value=Path(home)):
            install(home, "other", "com.example.other")
            install(home, "torn", None)
            self.assertEqual(controller.query_ios_app_container("OWNED-UUID", command_runner=runner), Path("/from-simctl"))
            ours = install(home, "ours", "dev.nativecontract.demo.ios")
            self.assertEqual(controller.query_ios_app_container("OWNED-UUID", command_runner=runner), ours)
            self.assertEqual(calls, ["get_app_container"])
            # Two candidates are ambiguous, so simctl decides.
            install(home, "stale", "dev.nativecontract.demo.ios")
            self.assertEqual(controller.query_ios_app_container("OWNED-UUID", command_runner=runner), Path("/from-simctl"))


if __name__ == "__main__":
    unittest.main()
