"""Issue #6: expose the allocator using only the public phase and pending ID."""
from verification.async_contract import MAX_ID, expected_traces, oracle
from verification.async_translation import EXPIRE, LOGIN, response


def suffix(state, pending):
    if state == "Authenticated":
        return [EXPIRE]
    if state == "Unauthenticated":
        return [LOGIN, EXPIRE]
    if state == "Refreshing" and pending is not None:
        return [response("RefreshSucceeded", pending), EXPIRE]
    raise ValueError("invalid observation")


def prefixes(rows, traces):
    for row, trace in zip(rows, traces):
        issued = set()
        pending = None
        for i, step in enumerate(trace["steps"]):
            reply = step["event"].get("requestId")
            if pending is not None and reply in issued and reply != pending:
                yield {**row, "scenario": f"{row['scenario']}-at-{i}",
                       "events": row["events"][:i+1]}, step
            issued.update(e["requestId"] for e in step["effects"]
                          if e["effect"] == "RequestTokenRefresh")
            pending = step["pendingRequestId"]


def extensions(name, cuts):
    for mode in ("uniform", "state"):
        rows = []
        added = 0
        for row, observation in cuts:
            tail = ([EXPIRE] if mode == "uniform" else
                    suffix(observation["state"], observation["pendingRequestId"]))
            rows.append({**row, "events": row["events"] + tail})
            added += len(tail)
        yield name + mode, rows, added


def probe_groups(spec):
    traces, rows = expected_traces(spec)
    yield "baseline", rows, 0
    yield from extensions("", list(prefixes(rows, traces)))
    boundary = []
    for kind in ("RefreshSucceeded", "RefreshRejected"):
        events = [LOGIN, EXPIRE, response("RefreshSucceeded", MAX_ID - 1),
                  EXPIRE, response(kind, MAX_ID - 1)]
        row = {"scenario": kind, "nextRequestId": MAX_ID - 1, "events": events}
        boundary.append((row, oracle(kind, events, spec, MAX_ID - 1)["steps"][-1]))
    yield from extensions("boundary-", boundary)
