#!/usr/bin/env bash
# Leader -> follower teleoperation, using the ports/IDs in common/hardware.py.
# Usage: scripts/teleop.sh [extra lerobot-teleoperate args, e.g. --display_data=true]
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${LEROBOT_VENV:-$HOME/lerobot/.venv}/bin/python"

eval "$("$PY" -c 'from common import hardware as h
print(f"FOLLOWER_PORT={h.FOLLOWER_PORT} FOLLOWER_ID={h.FOLLOWER_ID} LEADER_PORT={h.LEADER_PORT} LEADER_ID={h.LEADER_ID}")')"

exec "$(dirname "$PY")/lerobot-teleoperate" \
  --robot.type=so101_follower --robot.port="$FOLLOWER_PORT" --robot.id="$FOLLOWER_ID" \
  --teleop.type=so101_leader --teleop.port="$LEADER_PORT" --teleop.id="$LEADER_ID" \
  "$@"
