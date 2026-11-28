"""Backend for the # commands typed in Claude Code (see ~/.claude/hooks/robot_recording.sh).

    python -m armctl.cli leader-on | leader-off | fold | setfold | commands
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from armctl.common import (FOLD_FILE, RUN, TELEOP_STATUS, load_fold, recorder_pids, safe_move, stop_teleop,
                           teleop_pids)
from common.hardware import FOLLOWER_PORT, LEADER_PORT

APPS = Path(__file__).resolve().parent.parent
LOG = RUN / "teleop.log"

COMMANDS = """Robot arm commands (type one on its own as a message):

  #leaderON        Control the follower with the leader arm. The follower first glides slowly to match
                   the leader; hold the leader still for a moment.
  #leaderOFF       Stop leader control and freeze the follower where it is (motors stay on, holding it).
  #foldON          Fold the follower slowly into its fold pose, then hold it there (motors stay on).
  #setfoldON       Save the follower's current position as the fold pose used by #foldON (and by key 4
                   in the record & replay app).
  #recordingON     Open the record & replay window. Keys: 1 record, 2 save, 3 play, 4 stop + fold,
                   5 delete, 0 live control, q quit.
  #recordingOFF    Close record & replay: the follower folds, then its motors are released (goes limp).
  #showallcommands Show this list.

Only one of leader control / record & replay can use the arms at a time."""


def need_ports(*ports):
    missing = [p for p in ports if not os.path.exists(p)]
    if missing:
        names = {FOLLOWER_PORT: "follower", LEADER_PORT: "leader"}
        sys.exit("Not done: the " + " and ".join(names[p] for p in missing) + " arm is not plugged in.")


def no_recorder():
    if recorder_pids():
        sys.exit("Not done: record & replay is using the arms. Type #recordingOFF first.")


def leader_on():
    no_recorder()
    if teleop_pids():
        print("Leader control is already on."); return
    need_ports(FOLLOWER_PORT, LEADER_PORT)
    RUN.mkdir(exist_ok=True)
    TELEOP_STATUS.unlink(missing_ok=True)
    log = open(LOG, "w")
    subprocess.Popen([sys.executable, "-m", "armctl.teleop"], cwd=APPS, stdout=log, stderr=subprocess.STDOUT,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    t_end = time.time() + 15
    while time.time() < t_end:
        text = LOG.read_text()
        if "connected" in text:
            print("Leader control ON. The follower is gliding slowly to match the leader - hold the leader "
                  "still for a moment, then move it. Type #leaderOFF to freeze the follower."); return
        if not teleop_pids():
            sys.exit("Leader control failed to start:\n" + text[-1500:])
        time.sleep(0.3)
    sys.exit("Leader control did not report in within 15 s. Log: " + str(LOG))


def leader_off():
    if not stop_teleop():
        print("Leader control was not on (nothing changed)."); return
    print("Leader control OFF. The follower is frozen in place (motors on, holding).")


def fold():
    no_recorder()
    stop_teleop()
    need_ports(FOLLOWER_PORT)
    from armctl.common import connect_follower_holding
    robot = connect_follower_holding()
    try:
        safe_move(robot, load_fold())
    finally:
        robot.bus.disconnect(disable_torque=False)
    print("Follower folded and holding its fold pose (motors on).")


def setfold():
    no_recorder()
    st = None
    if teleop_pids():
        st = json.loads(TELEOP_STATUS.read_text())["pose"] if TELEOP_STATUS.exists() else None
        if st is None:
            sys.exit("Not done: leader control has not reported a position yet; try again in a second.")
        pose = st
    else:
        need_ports(FOLLOWER_PORT)
        from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig
        from common.hardware import FOLLOWER_ID
        r = SO101Follower(SO101FollowerConfig(port=FOLLOWER_PORT, id=FOLLOWER_ID))
        r.bus.connect()
        try:
            pose = r.bus.sync_read("Present_Position")   # read only: never changes torque
        finally:
            r.bus.disconnect(disable_torque=False)
    pose = {k: round(float(v), 1) for k, v in pose.items()}
    FOLD_FILE.write_text(json.dumps(pose, indent=1))
    print("Fold pose saved: " + ", ".join(f"{k} {v}" for k, v in pose.items()))


def loose(ramp_s: float = 3.0):
    """Let the follower go limp so it can be moved by hand. Strength is eased to zero over ramp_s seconds
    (the arm settles gently instead of dropping), torque is switched off, then the strength setting is restored
    so the next command that turns the motors on gets full strength."""
    from armctl.common import connect_follower_holding, stop_all
    stopped = stop_all()                 # #limp stops EVERY program using the arms first
    need_ports(FOLLOWER_PORT)
    robot = connect_follower_holding()
    bus = robot.bus
    try:
        limits = bus.sync_read("Torque_Limit", normalize=False)
        steps = max(1, int(ramp_s * 20))
        for i in range(1, steps + 1):
            f = 1 - i / steps
            bus.sync_write("Torque_Limit", {m: int(v * f) for m, v in limits.items()}, normalize=False)
            time.sleep(ramp_s / steps)
        bus.sync_write("Torque_Enable", {m: 0 for m in limits}, normalize=False)
        time.sleep(0.05)
        bus.sync_write("Torque_Limit", dict(limits), normalize=False)   # torque is off, so this doesn't stiffen it
        state = bus.sync_read("Torque_Enable")
    finally:
        bus.disconnect(disable_torque=False)
    if any(state.values()):
        sys.exit("Warning: some motors still report torque ON: " + str(state))
    print(("Stopped: " + ", ".join(stopped) + ".\n" if stopped else "Nothing else was running.\n") +
          "Follower is LOOSE: motors off, you can move it by hand. Type a fold or leader command to stiffen it again.")


if __name__ == "__main__":
    {"loose": loose, "leader-on": leader_on, "leader-off": leader_off, "fold": fold, "setfold": setfold,
     "commands": lambda: print(__import__("armctl.hook", fromlist=["x"]).show(__import__("armctl.hook", fromlist=["x"]).load_names()))}[sys.argv[1]]()
