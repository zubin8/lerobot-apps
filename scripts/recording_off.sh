#!/usr/bin/env bash
# Stop the record/replay app: the follower folds to its rest pose, then its motors are released.
pid=$(pgrep -f '^\S*python[0-9.]* -m recorder[.]app' | head -1)
[ -z "$pid" ] && { echo "Record & replay is not running."; exit 0; }
kill -TERM "$pid"
for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || { echo "Record & replay stopped: follower folded, motors released."; exit 0; }; sleep 1; done
echo "Record & replay did not stop within 30 s (pid $pid)."; exit 1
