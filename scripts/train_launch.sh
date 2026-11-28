#!/usr/bin/env bash
# Start a training step (record | train | test) in its own terminal window, unless that step is already running.
# Used by #trainrecord, #trainmodel and #trainrun (armctl/hook.py).
step="$1"
case "$step" in
  record) title="Training: record takes" ;;
  train)  title="Training: train the model" ;;
  test)   title="Training: test the model" ;;
  *) echo "usage: train_launch.sh record|train|test"; exit 2 ;;
esac
if pgrep -f "^\S*python[0-9.]* -m train[.]session $step" >/dev/null; then echo "$title is already running in its window."; exit 0; fi
if [ "$step" != train ]; then
  if pgrep -f "^\S*python[0-9.]* -m train[.]session (record|test)" >/dev/null; then
    echo "Not started: another training step is using the arms (finish it with q in its window)."; exit 1; fi
  for p in /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC430756-if00 $([ "$step" = record ] && echo /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC432362-if00); do
    [ -e "$p" ] || { echo "Not started: $(basename "$p") is not plugged in (5CBC430756 = follower, 5CBC432362 = leader)."; exit 1; }
  done
fi
mkdir -p "$HOME/lerobot-apps/train/logs"
log="$HOME/lerobot-apps/train/logs/$step-$(date +%Y%m%d-%H%M%S).log"
DISPLAY="${DISPLAY:-:1}" setsid gnome-terminal --title="$title" --geometry=110x40 --working-directory="$HOME/lerobot-apps" -- \
  bash -c "source ~/lerobot/.venv/bin/activate; PYTHONUNBUFFERED=1 python -m train.session $step 2>&1 | tee '$log'; echo; read -n1 -s -p '(press any key to close this window)'" \
  >/dev/null 2>&1 </dev/null &
case "$step" in
  record) echo "Recording window opened. Other arm programs are stopped first, then the follower glides to the leader: hold the leader still. Follow the instructions in that window." ;;
  train)  echo "Training started in its own window (about 1.5 hours). The arms stay free to use." ;;
  test)   echo "Test window opened: the follower folds, then the model drives it on its own. Keep a hand near it." ;;
esac
