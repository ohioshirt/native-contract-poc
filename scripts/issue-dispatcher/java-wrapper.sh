#!/bin/sh
# Java on macOS ignores TMPDIR and would use a temporary directory shared with other programs.
exec "$JAVA_HOME/bin/java" "-Djava.io.tmpdir=$TMPDIR" "$@"
