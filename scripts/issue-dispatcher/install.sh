#!/bin/bash
# Install the dispatcher outside every directory the agent can write. Run by a person, never by an agent run.
# It does not load the LaunchAgent; README gives the commands for that.
set -euo pipefail
umask 077
here="$(cd "$(dirname "$0")" && pwd)"
source_repo="$(cd "$here/../.." && pwd)"
label=com.ohioshirt.native-contract-poc-dispatcher
data="$HOME/Library/Application Support/native-contract-poc-dispatcher"
worker="$HOME/.local/share/native-contract-poc-worker"
agent="$HOME/Library/LaunchAgents/$label.plist"
backup="$data/backup/$(date +%Y%m%dT%H%M%S)"

if launchctl print "gui/$(id -u)/$label" >/dev/null 2>&1; then
  echo "Unload the LaunchAgent first: launchctl bootout gui/$(id -u)/$label" >&2
  exit 1
fi

mkdir -p "$backup" "$data/app" "$worker"/{home,inbox,outbox,tmp,bin,probe-home}
[ ! -f "$agent" ] || cp -p "$agent" "$backup/"
[ ! -f "$data/state.json" ] || cp -p "$data/state.json" "$backup/"
for file in dispatch.py config.json; do
  [ ! -f "$data/app/$file" ] || mv "$data/app/$file" "$backup/"
  install -m 400 "$here/$file" "$data/app/$file"
done
install -m 500 "$here/swift-wrapper.sh" "$worker/bin/swift"
install -m 500 "$here/java-wrapper.sh" "$worker/bin/java"
install -m 500 "$here/mktemp-wrapper.sh" "$worker/bin/mktemp"
install -m 600 "$here/$label.plist" "$agent"
plutil -lint "$agent"

if [ ! -d "$worker/repo" ]; then
  git clone --quiet https://github.com/ohioshirt/native-contract-poc.git "$worker/repo"
  # The agent is offline, so seed the ignored dependency caches once.
  for cache in .gradle-home .formal-cache; do
    [ ! -d "$source_repo/$cache" ] || cp -R "$source_repo/$cache" "$worker/repo/"
  done
fi
echo "Installed. Backup: $backup"
