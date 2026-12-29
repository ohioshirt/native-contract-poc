#!/usr/bin/env python3
"""Rerun a failed workflow run when its only problem is jobs that never got a runner.

GitHub cancels a macOS job that no hosted runner picks up in about 15 minutes
(https://github.com/actions/runner-images/issues/15291). A job that did run and
failed, in this attempt or an earlier one, is never retried here: its result stands.
"""

import json
import os
import subprocess
from urllib.parse import quote


MAX_ATTEMPTS = 6
NOT_ACQUIRED = "not acquired by Runner"
# Fails whenever a ledger is missing, so its failure alone says nothing about the code.
AGGREGATE_JOB = "Recheck and aggregate both platform ledgers"


def decide(run, jobs, annotations, branch_head):
    """Return (rerun?, reason).

    `jobs` covers every attempt of the run; `annotations` maps a job id to its messages.
    """
    if run["conclusion"] != "failure":
        return False, f"run concluded {run['conclusion']}"
    if run["run_attempt"] >= MAX_ATTEMPTS:
        return False, f"attempt {run['run_attempt']} reached the limit of {MAX_ATTEMPTS}"
    if branch_head != run["head_sha"]:
        # Rerunning an old commit could cancel or delay the run of a newer one.
        return False, "the branch has moved on or was deleted"
    unstarted = []
    for job in jobs:
        if job["conclusion"] in ("success", "skipped", "neutral"):
            continue
        if (job["conclusion"] == "cancelled" and not job["runner_id"]
                and any(NOT_ACQUIRED in message for message in annotations(job["id"]))):
            if job["run_attempt"] == run["run_attempt"]:
                unstarted.append(job["name"])
        elif job["name"] != AGGREGATE_JOB:
            return False, (f"{job['name']} concluded {job['conclusion']} for another reason "
                           f"in attempt {job['run_attempt']}")
    if not unstarted:
        return False, "every job got a runner"
    return True, "no runner for: " + ", ".join(unstarted)


def api(path, *options):
    return subprocess.run(["gh", "api", *options, path], check=True, capture_output=True, text=True).stdout


def branch_head(repository, branch):
    # matching-refs answers an empty list, not an error, for a deleted branch.
    refs = json.loads(api(f"repos/{repository}/git/matching-refs/heads/{quote(branch)}"))
    return next((ref["object"]["sha"] for ref in refs if ref["ref"] == f"refs/heads/{branch}"), None)


def main():
    repository, run_id = os.environ["GITHUB_REPOSITORY"], int(os.environ["RUN_ID"])
    root = f"repos/{repository}/actions/runs/{run_id}"
    run = json.loads(api(root))
    rerun, reason = decide(
        run,
        # One page holds every job: at most MAX_ATTEMPTS attempts of 8 jobs.
        json.loads(api(f"{root}/jobs?filter=all&per_page=100"))["jobs"],
        lambda job_id: [row["message"] or "" for row in
                        json.loads(api(f"repos/{repository}/check-runs/{job_id}/annotations"))],
        branch_head(repository, run["head_branch"]),
    )
    if rerun:
        api(f"{root}/rerun-failed-jobs", "--method", "POST")
    print(f"::notice::{'Rerunning' if rerun else 'Not rerunning'} {run['name']} "
          f"run {run_id} attempt {run['run_attempt']}: {reason}")


if __name__ == "__main__":
    main()
