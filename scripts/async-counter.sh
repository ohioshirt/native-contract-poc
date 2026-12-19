#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:-reports/issue5}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
swift build --package-path ios --product AsyncTraceRunner
./android/gradlew -p android :async-library:installDist
for variant in smaller mismatch; do
    mkdir "$work/$variant"
    cp -R ios/Sources ios/Tests ios/Package.swift "$work/$variant/"
    python3 - "$work/$variant" "$variant" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1]) / "Sources/AsyncNativeContract/AsyncSession.swift"
source = path.read_text()
before = "guard state == .refreshing, pendingRequestId == requestId else {"
op = {"smaller": "<", "mismatch": "!="}[sys.argv[2]]
if source.count(before) != 1:
    raise RuntimeError("expected one response guard")
path.write_text(source.replace(before, before + f"""
                if let pending = pendingRequestId, requestId {op} pending {{
                    nextRequestId = 1
                }}"""))

PY
    swift build --package-path "$work/$variant" --product AsyncTraceRunner
done
python3 -m verification.async_counter --output "$out" --work "$work"
