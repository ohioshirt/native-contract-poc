#!/bin/sh
# SwiftPM cannot nest its own sandbox inside the agent sandbox, which already confines it. Its default
# build service drops the environment that keeps compiler temporary files inside the agent's directories.
case "$1" in
  build|test|run) command=$1; shift; exec /usr/bin/swift "$command" --disable-sandbox --build-system native "$@" ;;
  package) shift; exec /usr/bin/swift package --disable-sandbox "$@" ;;
esac
exec /usr/bin/swift "$@"
