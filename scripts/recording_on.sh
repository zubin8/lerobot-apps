#!/usr/bin/env bash
# Start the record/replay app in its own terminal window (does nothing if it is already running).
if pgrep -f "python -m recorder[.]app" >/dev/null; then echo "Record & replay is already running."; exit 0; fi
for p in /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC430756-if00 /dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC432362-if00; do
  [ -e "$p" ] || { echo "Not started: $(basename "$p") is not plugged in (5CBC430756 = follower, 5CBC432362 = leader)."; exit 1; }
done
DISPLAY="${DISPLAY:-:1}" setsid gnome-terminal --title="Record & replay" --working-directory="$HOME/lerobot-apps" -- \
  bash -c 'source ~/lerobot/.venv/bin/activate; python -m recorder.app; echo; echo "(window closes in 5 s)"; sleep 5' \
  >/dev/null 2>&1 </dev/null &
echo "Record & replay started in its own window. Hold the leader still until it says Synced."
