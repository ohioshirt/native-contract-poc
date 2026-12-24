"""Print the verdict and the first violation of each integration case."""

import json
from pathlib import Path
import sys


def reports(value):
    if isinstance(value, dict):
        if "scenarioId" in value and "classification" in value:
            yield value
        for child in value.values():
            yield from reports(child)
    elif isinstance(value, list):
        for child in value:
            yield from reports(child)


for path in sorted(Path(sys.argv[1]).rglob("scenario-results.json")):
    for row in reports(json.loads(path.read_text())):
        violations = row.get("violations") or (row.get("report") or {}).get("violations") or []
        print("CASE", row["scenarioId"], row.get("variantId"), row["classification"],
              sorted({v.get("invariant") for v in violations if isinstance(v, dict)}, key=str))
        for violation in violations[:1]:
            print("  FIRST", json.dumps(violation, ensure_ascii=False)[:600])
        detail = row.get("detail") or row.get("missingObservations")
        if detail and row["classification"] not in ("PASS", "SEMANTIC_FAIL"):
            print("  DETAIL", json.dumps(detail, ensure_ascii=False)[:600])
