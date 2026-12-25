"""Replay Issue #4 comparison mutants against the unchanged trace oracle."""
import argparse
from pathlib import Path
from time import perf_counter

from verification.async_contract import (
    _wire_shape_errors, expected_traces, oracle, validate_input, validate_output,
)
from verification.async_translation import fixed, search
from verification.async_verify import ROOT, _run
from verification.io import load_contract, read_document, write_document


def groups(spec):
    _, rows = expected_traces(spec)
    collisions = {"unissued-low32-collision", "unissued-double-collision"}
    yield "baseline", [r for r in rows if r["scenario"] not in collisions]
    yield "fixed", list(fixed())
    yield "search", list(search())
    probes = [r for r in rows if r["scenario"] in collisions]
    control = {"scenario": "low32-neighbor", "nextRequestId": 1, "events": [
        {"event": "LoginSucceeded"}, {"event": "TokenExpired"},
        {"event": "RefreshRejected", "requestId": (1 << 32) + 2},
        {"event": "RefreshSucceeded", "requestId": 1},
    ]}
    yield "probes", probes + [control]


def evaluate(document, rows, expected, spec):
    errors = _wire_shape_errors(document, expected, spec)
    if errors:
        raise ValueError(errors[0])
    failures = []
    for row, actual, want in zip(rows, document["traces"], expected):
        if validate_output({"traces": [actual]}, [want], spec):
            index = next(i for i, (a, b) in enumerate(zip(actual["steps"], want["steps"])) if a != b)
            failures.append({"input": row, "step": index, "expected": want["steps"][index],
                             "actual": actual["steps"][index]})
    return failures


def run_group(out, rows, runners, spec):
    out.mkdir(parents=True, exist_ok=True)
    source = out / "input.json"
    write_document({"scenarios": rows}, source)
    normalized = validate_input(read_document(source), spec)
    expected = [oracle(r["scenario"], r["events"], spec, r["nextRequestId"]) for r in normalized]
    report = {"columns": len(rows), "steps": sum(len(r["events"]) for r in rows)}
    for name, path in runners.items():
        target = out / f"{name}.json"
        start = perf_counter()
        _run(name, path, source, target, out)
        seconds = round(perf_counter() - start, 6)
        failures = evaluate(read_document(target), normalized, expected, spec)
        report[name] = {"seconds": seconds, "failed": len(failures), "differences": failures}
        print(out.name, len(rows), name, seconds, len(failures), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    args = parser.parse_args()
    spec, _ = load_contract()
    runners = {"swift": ROOT / "ios/.build/debug/AsyncTraceRunner",
               "kotlin": ROOT / "android/async-library/build/install/async-library/bin/async-library"}
    for name in ("low32", "double"):
        runners[name] = args.work.resolve() / name / ".build/debug/AsyncTraceRunner"
    results = {group: run_group(args.output / group, rows, runners, spec)
               for group, rows in groups(spec)}
    write_document(results, args.output / "summary.json")


if __name__ == "__main__":
    main()
