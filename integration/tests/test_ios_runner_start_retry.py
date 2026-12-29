"""An iOS launch is repeated once, and only when no test could have begun."""

import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from integration import controller


ROOT = Path(__file__).resolve().parents[2]

# The lines a hosted runner printed when this happened (Actions job 162304758834).
NEVER_STARTED = (
    "2026-12-29 06:50:12.655 NativeContractDemoUITests-Runner[14418:48096] [Default] Running tests...\n"
    "Testing failed:\n"
    "\tNativeContractDemoUITests-Runner (14418) encountered an error (The test runner failed to initialize for UI "
    "testing. (Underlying Error: Timed out waiting for AX loaded notification))\n"
    "** TEST EXECUTE FAILED **\n"
)
STARTED = "Test Suite 'Selected tests' started at 2026-12-29 06:52:40.644.\n"


class _Bridge:
    known_server_sequences = set()
    end_seen = set()

    def __init__(self, **kwargs):
        self.ios_container_by_process = {}

    def bind_native_events(self, events):
        pass


class IosRunnerStartRetryTests(unittest.TestCase):
    def run_case(self, launches, *, scenario_id="APP-03", platform="ios", server_events=lambda process: [],
                 server_error=None, timeout_seconds=30, launch_seconds=0):
        """Run one case whose test launches end as (exit code, timed out, stdout[, stderr]) in turn."""
        scenario = next(row for row in json.loads((ROOT / "integration/scenarios.json").read_text())["scenarios"]
                        if row["id"] == scenario_id)
        attempt = controller.case_attempt_id("retry", platform, scenario_id, None)
        events = server_events(lambda ordinal: controller.android_process_instance_id(attempt, scenario_id, ordinal))
        outcomes = iter(launches)
        runs, exports = [], []

        class Run:
            run_id = "owned-run"
            base_url = "http://127.0.0.1:43129"
            __enter__ = lambda self: self
            __exit__ = lambda self, *error: False

            def events(self, *, timeout=5):
                # The case itself asks again after its launches; only the retry check meets the error.
                errors, server_errors[:] = list(server_errors), []
                if errors:
                    raise errors[0]
                return events, []

        server_errors = [server_error] if server_error else []

        def command(argv, *, output_directory, **kwargs):
            output_directory = Path(output_directory)
            if "xcresulttool" in argv:
                exports.append((list(argv), output_directory))
                return {"argv": argv, "exitCode": 0, "timedOut": False}
            exit_code, timed_out, stdout, *stderr = next(outcomes)
            time.sleep(launch_seconds)
            output_directory.mkdir(parents=True)  # a second launch must not reuse the first one's logs
            (output_directory / "stdout.log").write_text(stdout)
            (output_directory / "stderr.log").write_text("".join(stderr))
            runs.append({"argv": list(argv), "environment": kwargs["environment"], "output": output_directory})
            return {"argv": argv, "exitCode": exit_code, "timedOut": timed_out}

        def copy(*args, **kwargs):
            if "Test Suite" not in (runs[-1]["output"] / "stdout.log").read_text():
                raise FileNotFoundError("native-events.jsonl")
            return [], "native.jsonl", []

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(controller, "LoopbackRun", return_value=Run()), \
                patch.object(controller, "NativeProgressBridge", _Bridge), \
                patch.object(controller, "run_streaming_command", side_effect=command), \
                patch.object(controller, "append_server_controller_events"), \
                patch.object(controller, "_copy_ios_process_artifacts", side_effect=copy), \
                patch.object(controller, "_copy_android_process_artifacts", side_effect=copy), \
                patch.object(controller, "ios_screenshot_rows", return_value=[]), \
                patch.object(controller, "_ios_terminate_app", return_value=[]), \
                patch.object(controller, "_android_force_stop", return_value=[]), \
                patch.object(controller, "_await_android_device"), \
                patch.object(controller, "check_trace", return_value={"classification": "PASS"}):
            result, trace, _ = controller._run_case(
                platform=platform, candidate=ROOT, output=Path(temporary) / "stage" / platform, device="owned-device",
                scenario=scenario, resolved_scenario=scenario, variant=None, attempt_base="retry", contract={},
                build_hash="a" * 64, app_paths={"xctestrunPath": "/owned/test.xctestrun"},
                scenario_path=ROOT / "integration/scenarios.json",
                control_path=ROOT / "integration/control-scenarios.json",
                scenario_digest="b" * 64, control_digest="c" * 64, timeout_seconds=timeout_seconds, command_runner=None,
            )
        return result, trace, runs, exports

    @staticmethod
    def bundle(run):
        return run["argv"][run["argv"].index("-resultBundlePath") + 1]

    def test_a_runner_that_never_started_is_launched_once_more(self):
        result, trace, runs, exports = self.run_case([(65, False, NEVER_STARTED), (0, False, STARTED)])
        self.assertEqual(result["classification"], "PASS")
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[0]["environment"], runs[1]["environment"])
        self.assertNotEqual(self.bundle(runs[0]), self.bundle(runs[1]))
        self.assertEqual(len(exports), 1)
        self.assertIn(self.bundle(runs[1]), exports[0][0])
        self.assertEqual(exports[0][1].parent, runs[1]["output"])
        # The failed launch stays on record, apart from the launch the verdict rests on.
        self.assertEqual([row["exitCode"] for row in result["runnerStartFailures"]], [65])
        self.assertEqual([row["exitCode"] for row in result["runnerCommands"]], [0])
        self.assertEqual([row["launchOrdinal"] for row in trace["processInstances"]], [1])
        self.assertEqual([row["kind"] for row in trace["controllerEvents"]], ["launch"])

    def test_a_first_launch_that_works_is_not_repeated(self):
        result, _, runs, _ = self.run_case([(0, False, STARTED)])
        self.assertEqual((result["classification"], len(runs)), ("PASS", 1))
        self.assertEqual(result["runnerStartFailures"], [])

    def test_a_second_start_failure_is_final(self):
        result, _, runs, _ = self.run_case([(65, False, NEVER_STARTED)] * 2)
        self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 2))
        self.assertEqual([row["exitCode"] for row in result["runnerStartFailures"]], [65])
        self.assertEqual([row["exitCode"] for row in result["runnerCommands"]], [65])

    def test_a_failure_of_the_repeated_launch_is_kept(self):
        result, _, runs, _ = self.run_case([(65, False, NEVER_STARTED), (65, False, STARTED)])
        self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 2))

    def test_other_failures_are_not_repeated(self):
        for name, launch in {
            "a test had started": (65, False, STARTED + NEVER_STARTED),
            "a test case had started": (65, False, "Test Case '-[T testA]' started.\n" + NEVER_STARTED),
            "the test had reported progress": (65, False, controller._IOS_STATUS_PREFIX + "{}\n" + NEVER_STARTED),
            "a test had started, said on stderr": (65, False, NEVER_STARTED, STARTED),
            "another error": (65, False, "Testing failed:\n\tRunner crashed\n** TEST EXECUTE FAILED **\n"),
            "the time ran out": (-9, True, NEVER_STARTED),
        }.items():
            with self.subTest(name):
                result, _, runs, _ = self.run_case([launch])
                self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))
                self.assertEqual(result["runnerStartFailures"], [])

    def test_a_launch_that_succeeded_is_not_repeated_for_its_log_text(self):
        result, _, runs, _ = self.run_case([(0, False, NEVER_STARTED)])
        self.assertEqual(len(runs), 1)
        self.assertEqual(result["runnerStartFailures"], [])

    def test_the_error_is_also_found_on_stderr(self):
        result, _, runs, _ = self.run_case([(65, False, "", NEVER_STARTED), (0, False, STARTED)])
        self.assertEqual((result["classification"], len(runs)), ("PASS", 2))

    def test_a_launch_that_used_up_the_case_time_stays_on_record(self):
        result, _, runs, _ = self.run_case([(-9, True, STARTED)], timeout_seconds=0.2, launch_seconds=0.3)
        self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))
        self.assertEqual([(row["exitCode"], row["timedOut"]) for row in result["runnerCommands"]], [(-9, True)])

    def test_a_start_failure_that_used_up_the_case_time_stays_on_record(self):
        result, _, runs, _ = self.run_case([(65, False, NEVER_STARTED)], timeout_seconds=0.2, launch_seconds=0.3)
        self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))
        self.assertEqual([row["exitCode"] for row in result["runnerCommands"]], [65])

    def test_a_launch_is_not_repeated_when_the_server_cannot_be_asked(self):
        for error in (OSError("refused"), ValueError("invalid"), RuntimeError("not ready")):
            with self.subTest(type(error).__name__):
                result, _, runs, _ = self.run_case([(65, False, NEVER_STARTED)], server_error=error)
                self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))
                self.assertEqual([row["exitCode"] for row in result["runnerCommands"]], [65])

    def test_a_launch_whose_app_reached_the_server_is_not_repeated(self):
        for name, event in {
            "request": lambda process: {"kind": "requestHeld", "requestTag": process(1) + ":refresh:1"},
            "checkpoint": lambda process: {"kind": "checkpointPublished", "processInstanceId": process(1)},
        }.items():
            with self.subTest(name):
                result, _, runs, _ = self.run_case(
                    [(65, False, NEVER_STARTED)], server_events=lambda process: [event(process)])
                self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))

    def test_a_second_app_launch_is_repeated_despite_the_first_ones_requests(self):
        result, _, runs, _ = self.run_case(
            [(0, False, STARTED), (65, False, NEVER_STARTED), (0, False, STARTED)], scenario_id="APP-12-SAVED",
            server_events=lambda process: [{"kind": "requestHeld", "requestTag": process(1) + ":refresh:1"}])
        self.assertEqual((result["classification"], len(runs)), ("PASS", 3))

    def test_android_is_not_repeated(self):
        result, _, runs, _ = self.run_case([(65, False, NEVER_STARTED)], platform="android")
        self.assertEqual((result["classification"], len(runs)), ("INFRA_FAILURE", 1))
        self.assertEqual(result["runnerStartFailures"], [])


if __name__ == "__main__":
    unittest.main()
