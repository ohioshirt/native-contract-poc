#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
experiment=issue5
second=mismatch
gradle_args=(-p android :async-library:installDist)
if [[ "${1:-}" == --probe ]]; then
    experiment=issue6
    second=failure
    gradle_args+=(--offline)
    shift
fi
out="${1:-reports/$experiment}"
work="$(mktemp -d "${TMPDIR:-/tmp}/counter.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
swift build --package-path ios --product AsyncTraceRunner
./android/gradlew "${gradle_args[@]}"
for variant in smaller "$second"; do
    mkdir "$work/$variant"
    cp -R ios/Sources ios/Tests ios/Package.swift "$work/$variant/"
    python3 - "$work/$variant" "$variant" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1]) / "Sources/AsyncNativeContract/AsyncSession.swift"
source = path.read_text()
before = "guard state == .refreshing, pendingRequestId == requestId else {"
condition = {
    "smaller": "requestId < pending",
    "mismatch": "requestId != pending",
    "failure": "requestId < pending, case .refreshRejected = event",
}[sys.argv[2]]
if source.count(before) != 1:
    raise RuntimeError("expected one response guard")
path.write_text(source.replace(before, before + f"""
                if let pending = pendingRequestId, {condition} {{
                    nextRequestId = 1
                }}"""))

PY
    swift build --package-path "$work/$variant" --product AsyncTraceRunner
done
python3 -m verification.async_counter --second "$second" --output "$out" --work "$work"
