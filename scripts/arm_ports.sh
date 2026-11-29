# Sourced by the other scripts: arm serial ports from common/hardware.py, and a check that an arm is plugged in.
_repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
_ports="$(cd "$_repo" && "${LEROBOT_VENV:-$HOME/lerobot/.venv}/bin/python" -c 'import shlex
from common import hardware as h
print(f"FOLLOWER_PORT={shlex.quote(h.FOLLOWER_PORT)} LEADER_PORT={shlex.quote(h.LEADER_PORT)}")')" \
  || { echo "Not started: could not read the arm ports from common/hardware.py."; exit 1; }
eval "$_ports"

# need_arms follower [leader]: exit with a message if one of them is not plugged in
need_arms() {
  local arm port
  for arm in "$@"; do
    case "$arm" in follower) port="$FOLLOWER_PORT" ;; leader) port="$LEADER_PORT" ;; esac
    [ -e "$port" ] || { echo "Not started: the $arm arm is not plugged in ($(basename "$port"))."; exit 1; }
  done
}
