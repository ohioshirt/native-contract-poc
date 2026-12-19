#!/bin/sh
# Without a template, mktemp on macOS ignores TMPDIR and uses a directory the sandbox denies.
case "$*" in
  ""|-d|-q|-dq|-qd|"-d -q"|"-q -d") exec /usr/bin/mktemp "$@" "$TMPDIR/tmp.XXXXXXXXXX" ;;
esac
exec /usr/bin/mktemp "$@"
