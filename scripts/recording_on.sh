#!/usr/bin/env bash
# Start the record/replay app in its own terminal window (does nothing if it is already running).
if pgrep -f '^\S*python[0-9.]* -m recorder[.]app' >/dev/null; then echo "Record & replay is already running."; exit 0; fi
source "$(dirname "$0")/arm_ports.sh"
need_arms follower leader
DISPLAY="${DISPLAY:-:1}" setsid gnome-terminal --title="Record & replay" --working-directory="$HOME/lerobot-apps" -- \
  bash -c 'source ~/lerobot/.venv/bin/activate; python -m recorder.app; echo; echo "(window closes in 5 s)"; sleep 5' \
  >/dev/null 2>&1 </dev/null &
echo "Record & replay started in its own window. Hold the leader still until it says Synced."
