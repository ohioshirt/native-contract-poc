#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="${1:-reports/async-translation}"
mkdir -p "$out"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -R ios/Sources ios/Tests ios/Package.swift "$work/"
python3 - "$work" <<'PY'
import json
import sys
from pathlib import Path

cases = json.loads(Path("verification/async-mutation-matrix.json").read_text())["cases"]
patch, = next(c["patches"] for c in cases if c["id"] == "swift-accepts-stale-at-id-four")
path = Path(sys.argv[1]) / Path(patch["file"]).relative_to("ios")
source = path.read_text()
if source.count(patch["before"]) != 1:
    raise RuntimeError("expected exactly one Swift mutation site")
path.write_text(source.replace(patch["before"], patch["after"]))
PY
swift build --package-path ios --product AsyncTraceRunner
swift build --package-path "$work" --product AsyncTraceRunner
./android/gradlew -p android :async-library:installDist
python3 -m verification.async_translation --output "$out" --mutant "$work/.build/debug/AsyncTraceRunner"
