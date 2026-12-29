import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rerun-unstarted-jobs.py"
WORKFLOWS = ROOT / ".github" / "workflows"
NOT_ACQUIRED = "The job was not acquired by Runner of type hosted even after multiple attempts"
SHA = "a" * 40


def load():
    spec = importlib.util.spec_from_file_location("rerun_unstarted_jobs", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def yaml(path):
    return json.loads(subprocess.check_output(
        ["ruby", "-ryaml", "-rjson", "-e", "puts JSON.generate(YAML.load_file(ARGV[0]))", str(path)], text=True))


def job(job_id, name, conclusion, runner_id=7, attempt=1):
    return {"id": job_id, "name": name, "conclusion": conclusion, "runner_id": runner_id, "run_attempt": attempt}


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.module = load()
        self.run = {"conclusion": "failure", "run_attempt": 1, "head_sha": SHA}
        self.jobs = [
            job(1, "iOS 18.2 shard-1 native stage ledger", "cancelled", 0),
            job(2, "iOS 18.2 shard-2 native stage ledger", "success"),
            job(3, self.module.AGGREGATE_JOB, "failure"),
        ]
        self.annotations = {1: [NOT_ACQUIRED]}

    def decide(self, branch_head=SHA):
        return self.module.decide(self.run, self.jobs, lambda i: self.annotations.get(i, []), branch_head)[0]

    def test_reruns_when_only_unacquired_jobs_and_their_aggregate_failed(self):
        self.assertTrue(self.decide())

    def test_any_failure_that_ran_on_a_runner_blocks_the_rerun(self):
        for conclusion in ("failure", "timed_out", "cancelled", "startup_failure"):
            with self.subTest(conclusion=conclusion):
                self.jobs[1]["conclusion"] = conclusion
                self.assertFalse(self.decide())

    def test_a_failed_aggregate_alone_is_a_real_failure(self):
        self.jobs[0] = job(1, "iOS 18.2 shard-1 native stage ledger", "success")
        self.assertFalse(self.decide())

    def test_a_job_cancelled_for_another_reason_before_it_started_is_not_retried(self):
        self.annotations = {1: ["Canceling since a higher priority waiting request exists"]}
        self.assertFalse(self.decide())

    def test_a_job_that_had_a_runner_is_not_retried_whatever_its_annotation_says(self):
        self.jobs[0]["runner_id"] = 7
        self.assertFalse(self.decide())

    def second_attempt(self, shard_2_first):
        """Attempt 2 reran both shards; shard-1 got a runner this time, shard-2 did not."""
        self.run["run_attempt"] = 2
        self.jobs[1]["conclusion"] = shard_2_first
        self.jobs += [
            job(4, "iOS 18.2 shard-1 native stage ledger", "success", attempt=2),
            job(5, "iOS 18.2 shard-2 native stage ledger", "cancelled", 0, attempt=2),
            job(6, self.module.AGGREGATE_JOB, "failure", attempt=2),
        ]
        self.annotations[5] = [NOT_ACQUIRED]

    def test_a_job_that_failed_on_a_runner_in_an_earlier_attempt_blocks_the_rerun(self):
        self.second_attempt("failure")
        self.assertFalse(self.decide())

    def test_a_job_unacquired_in_every_attempt_is_still_retried(self):
        self.second_attempt("cancelled")
        self.jobs[1]["runner_id"] = 0
        self.annotations[2] = [NOT_ACQUIRED]
        self.assertTrue(self.decide())

    def test_a_job_unacquired_only_in_an_earlier_attempt_is_no_reason_to_rerun(self):
        self.second_attempt("success")
        self.jobs[4]["conclusion"] = "success"
        self.assertFalse(self.decide())

    def test_stops_at_the_attempt_limit(self):
        for row in self.jobs:
            row["run_attempt"] = self.module.MAX_ATTEMPTS - 1
        self.run["run_attempt"] = self.module.MAX_ATTEMPTS - 1
        self.assertTrue(self.decide())
        self.run["run_attempt"] = self.module.MAX_ATTEMPTS
        self.assertFalse(self.decide())

    def test_leaves_superseded_deleted_and_non_failed_runs_alone(self):
        self.assertFalse(self.decide(branch_head="b" * 40))
        self.assertFalse(self.decide(branch_head=None))
        for conclusion in ("cancelled", "success"):
            with self.subTest(conclusion=conclusion):
                self.run["conclusion"] = conclusion
                self.assertFalse(self.decide())

    def rerun_requested(self):
        """Run main() against an API that, like GitHub's, lists only the latest attempt unless asked for all."""
        calls = []

        def api(path, *options):
            calls.append((path, *options))
            if "/annotations" in path:
                return json.dumps([{"message": m} for m in self.annotations.get(int(path.split("/")[-2]), [])])
            if "/jobs?" in path:
                return json.dumps({"jobs": [row for row in self.jobs if "filter=all" in path
                                            or row["run_attempt"] == self.run["run_attempt"]]})
            if "/git/matching-refs/" in path:
                return json.dumps([{"ref": "refs/heads/main", "object": {"sha": SHA}}])
            return json.dumps({**self.run, "head_branch": "main", "name": "w"})

        self.module.api = api
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "RUN_ID": "9"}), \
                contextlib.redirect_stdout(io.StringIO()):
            self.module.main()
        return ("repos/o/r/actions/runs/9/rerun-failed-jobs", "--method", "POST") in calls

    def test_main_considers_every_attempt_before_it_reruns(self):
        self.assertTrue(self.rerun_requested())
        self.second_attempt("failure")
        self.assertFalse(self.rerun_requested())


class WorkflowTests(unittest.TestCase):
    def test_retry_watches_both_macos_workflows_by_their_real_names(self):
        document = yaml(WORKFLOWS / "rerun-unstarted.yml")
        trigger = document.get("on", document.get("true"))["workflow_run"]
        self.assertEqual(trigger["types"], ["completed"])
        self.assertEqual(set(trigger["workflows"]),
                         {yaml(WORKFLOWS / name)["name"] for name in ("integration.yml", "verify.yml")})

    def test_retry_never_checks_out_the_triggering_commit(self):
        text = (WORKFLOWS / "rerun-unstarted.yml").read_text()
        self.assertNotIn("ref:", text)
        self.assertNotIn("workflow_run.head_sha", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("github.event.workflow_run.head_repository.id == github.repository_id", text)

    def test_aggregate_job_name_matches_the_integration_workflow(self):
        jobs = yaml(WORKFLOWS / "integration.yml")["jobs"]
        self.assertEqual(jobs["native-acceptance"]["name"], load().AGGREGATE_JOB)


class PartialRerunTests(unittest.TestCase):
    """A partial rerun has a new github.run_attempt but reuses the manifest and ledgers of the earlier attempt."""

    def test_downstream_jobs_name_everything_after_the_attempt_that_froze_the_manifest(self):
        text = (WORKFLOWS / "integration.yml").read_text()
        blocks = {b.split(":", 1)[0]: b for b in
                  re.split(r"(?m)^  (?=[a-z-]+:$)", text[text.index("\njobs:\n"):])[1:]}
        self.assertEqual(yaml(WORKFLOWS / "integration.yml")["jobs"]["evaluator-and-freeze"]["outputs"],
                         {"attempt": "${{ github.run_attempt }}"})
        for name in ("ios-native", "android-native", "native-acceptance"):
            with self.subTest(job=name):
                uses = [line.strip() for line in blocks[name].splitlines() if "github.run_attempt" in line]
                # Each acceptance attempt keeps its own verdict artifact.
                expected = (["name: standalone-native-aggregate-${{ github.run_id }}-${{ github.run_attempt }}"]
                            if name == "native-acceptance" else [])
                self.assertEqual(uses, expected)
                self.assertIn("needs.evaluator-and-freeze.outputs.attempt", blocks[name])

    def test_a_ledger_that_was_uploaded_is_never_overwritten(self):
        self.assertNotIn("overwrite:", (WORKFLOWS / "integration.yml").read_text())

    def ledgers(self):
        """Map each ledger job's name to its artifact's, as run 9 frozen in attempt 1 would show them."""
        jobs = yaml(WORKFLOWS / "integration.yml")["jobs"]
        names = {}
        for key, matrix in (("ios-native", jobs["ios-native"]["strategy"]["matrix"]["include"]),
                            ("android-native", [{"ledger": ""}])):
            upload = next(s for s in jobs[key]["steps"] if s.get("uses", "").startswith("actions/upload-artifact@"))
            for row in matrix:
                values = {"matrix.ledger": row["ledger"], "github.run_id": "9",
                          "needs.evaluator-and-freeze.outputs.attempt": "1"}
                job_name, artifact = (re.sub(r"\$\{\{ (\S+) \}\}", lambda m: values[m.group(1)], text)
                                      for text in (jobs[key]["name"], upload["with"]["name"]))
                names[job_name] = artifact
        self.assertEqual(len(names), 6)
        return names

    def recheck(self, counts, gh_status=0, jobs=(), attempt=1, frozen=1):
        """Run the real acceptance script with `gh` and `python` stubbed; return (exit, classification, aggregated?).

        The stub applies the script's own --jq filter to API-shaped answers.
        """
        job = yaml(WORKFLOWS / "integration.yml")["jobs"]["native-acceptance"]
        script = next(s["run"] for s in job["steps"] if s["name"].startswith("Recheck portable ledgers"))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = root / "reports/standalone/ci-9-1-manifest"
            manifest.mkdir(parents=True)
            (manifest / "manifest.json").write_text("{}")
            (manifest / "manifest.sha256").write_text("digest")
            stubs = root / "bin"
            stubs.mkdir()
            (stubs / "answers.json").write_text(json.dumps({"counts": counts, "jobs": list(jobs)}))
            (stubs / "gh").write_text(
                "#!/usr/bin/env python3\nimport json, pathlib, re, subprocess, sys\n"
                f"if {gh_status}: sys.exit({gh_status})\n"
                "_, _, path, _, query = sys.argv\n"
                "answers = json.loads(pathlib.Path(__file__).with_name('answers.json').read_text())\n"
                "if '/jobs?' in path:\n"
                f"    body = {{'jobs': [j for j in answers['jobs'] if 'filter=all' in path or j['run_attempt'] == {attempt}]}}\n"
                "else:\n"
                "    body = {'total_count': answers['counts'].get(re.search(r'[?&]name=([^&]+)', path).group(1), 1)}\n"
                "sys.exit(subprocess.run(['jq', '-r', query], input=json.dumps(body), text=True).returncode)\n")
            (stubs / "python").write_text("#!/bin/sh\ntouch aggregated\n")
            for stub in ("gh", "python"):
                (stubs / stub).chmod(0o755)
            result = subprocess.run(["bash", "-c", script], cwd=root, capture_output=True, text=True, env={
                **os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": temporary,
                "RUN_LABEL": "ci-9-1", "GITHUB_WORKSPACE": temporary, "GITHUB_REPOSITORY": "o/r",
                "GITHUB_RUN_ID": "9", "GITHUB_RUN_ATTEMPT": str(attempt), "FROZEN_ATTEMPT": str(frozen)})
            verdict = root / "reports/standalone/ci-9-1-aggregate.json"
            return (result.returncode, json.loads(verdict.read_text())["classification"] if verdict.exists() else None,
                    (root / "aggregated").exists())

    def test_acceptance_refuses_a_ledger_name_uploaded_by_more_than_one_attempt(self):
        # A same-named artifact from a later attempt does not fail the upload, and a
        # download silently takes the newest, so a rerun could hide a failed ledger.
        self.assertEqual(self.recheck({}), (0, None, True))
        for artifact in self.ledgers().values():
            with self.subTest(artifact=artifact):
                self.assertEqual(self.recheck({artifact: 2}), (2, "INCONCLUSIVE", False))

    def test_acceptance_leaves_a_missing_ledger_to_the_aggregate(self):
        for artifact in self.ledgers().values():
            with self.subTest(artifact=artifact):
                self.assertEqual(self.recheck({artifact: 0}), (0, None, True))

    def test_acceptance_refuses_a_rerun_of_a_job_that_failed_without_uploading_a_ledger(self):
        for name in self.ledgers():
            for conclusion in ("failure", "cancelled", "timed_out"):
                with self.subTest(job=name, conclusion=conclusion):
                    jobs = [job(1, name, conclusion), job(2, name, "success", attempt=2)]
                    self.assertEqual(self.recheck({}, jobs=jobs, attempt=2), (2, "INCONCLUSIVE", False))

    def test_acceptance_allows_reruns_that_hide_no_failure(self):
        name = next(iter(self.ledgers()))
        rerun = job(2, name, "success", attempt=2)
        cases = {
            "never got a runner": ([job(1, name, "cancelled", 0), rerun], 1),
            "succeeded before": ([job(1, name, "success"), rerun], 1),
            "only the aggregate failed": ([job(1, load().AGGREGATE_JOB, "failure"), rerun], 1),
            "failed before a full rerun": ([job(1, name, "failure"), rerun], 2),
            # The aggregate judges the current attempt from its ledgers.
            "failed in this attempt": ([job(2, name, "failure", attempt=2)], 1),
        }
        for case, (jobs, frozen) in cases.items():
            with self.subTest(case=case):
                self.assertEqual(self.recheck({}, jobs=jobs, attempt=2, frozen=frozen), (0, None, True))

    def test_acceptance_never_aggregates_when_the_artifacts_cannot_be_listed(self):
        status, _, aggregated = self.recheck({}, gh_status=1)
        self.assertNotEqual(status, 0)
        self.assertFalse(aggregated)

    def test_acceptance_may_list_the_artifacts_of_its_run(self):
        job = yaml(WORKFLOWS / "integration.yml")["jobs"]["native-acceptance"]
        self.assertEqual(job["permissions"], {"actions": "read", "contents": "read"})
        step = next(s for s in job["steps"] if s["name"].startswith("Recheck portable ledgers"))
        self.assertEqual(step["env"], {"GH_TOKEN": "${{ github.token }}",
                                       "FROZEN_ATTEMPT": "${{ needs.evaluator-and-freeze.outputs.attempt }}"})


if __name__ == "__main__":
    unittest.main()
