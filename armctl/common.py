"""Shared bits for the # commands: fold pose file, process checks, safe slow moves."""

import json
import os
import signal
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUN = ROOT / "run"
FOLD_FILE = ROOT / "fold_pose.json"
TELEOP_STATUS = RUN / "teleop_status.json"
DEFAULT_FOLD = {"shoulder_pan": 0.0, "shoulder_lift": -100.0, "elbow_flex": 97.0, "wrist_flex": 74.0,
                "wrist_roll": -3.5, "gripper": 1.6}
SLOW_DEG_S = 30.0


def load_fold() -> dict:
    try:
        return json.loads(FOLD_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return dict(DEFAULT_FOLD)


def pids(pattern: str) -> list[int]:
    r = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True)
    return [int(p) for p in r.stdout.split() if int(p) != os.getpid()]


def teleop_pids():
    return pids(r"^\S*python[0-9.]* -m armctl[.]teleop")


def recorder_pids():
    return pids(r"^\S*python[0-9.]* -m recorder[.]app")


def stop_teleop(timeout=10.0) -> bool:
    """Ask teleop to freeze (it exits with the motors still holding). True if one was running."""
    ps = teleop_pids()
    for p in ps:
        os.kill(p, signal.SIGTERM)
    t_end = time.time() + timeout
    while teleop_pids() and time.time() < t_end:
        time.sleep(0.2)
    return bool(ps)


def safe_move(robot, target: dict, speed: float = SLOW_DEG_S):
    """Glide slowly to target. If the straight joint path would bring the tip or the wrist/camera lower than
    both its start and end height, go via a raised waypoint first (same pan, arm lifted)."""
    from hand_follow.arm import MotorLoop, read_pose
    from pick.jog_server import heights

    start = read_pose(robot)

    def dips(a, b):
        ha, hb = heights(a), heights(b)
        for i in range(1, 40):
            t = i / 40
            h = heights({k: a[k] + t * (b[k] - a[k]) for k in b})
            if any(h[k] < min(ha[k], hb[k]) - 0.005 for k in h):
                return True
        return False

    legs = [target]
    if dips(start, target):
        up = dict(start, shoulder_lift=-60.0, elbow_flex=40.0, wrist_flex=60.0)
        legs = [up, target]
    motors = MotorLoop(robot, start)
    motors.start()
    try:
        for leg in legs:
            if not motors.go_and_wait(leg, speed=speed, timeout=30):
                raise RuntimeError(f"did not reach pose (motor error: {motors.error!r})")
    finally:
        motors.stop()


def connect_follower_holding():
    """Connect to the follower WITHOUT the brief torque-off that LeRobot's configure() does, when the motors are
    already on and holding (settings persist while powered). If they are off (limp arm), configure normally."""
    from common.hardware import FOLLOWER_ID, FOLLOWER_PORT
    from hand_follow.arm import MAX_STEP_DEG
    from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

    robot = SO101Follower(SO101FollowerConfig(port=FOLLOWER_PORT, id=FOLLOWER_ID, max_relative_target=MAX_STEP_DEG,
                                              disable_torque_on_disconnect=False, position_p_coefficient=16))
    robot.bus.connect()
    torque = robot.bus.sync_read("Torque_Enable")
    if not all(v == 1 for v in torque.values()):
        robot.configure()           # limp arm: safe to configure (it re-enables torque)
    return robot


# Every program that can hold the arms (anchored to real python processes, so shells/editors never match)
ARM_PROGRAMS = {
    "leader control": r"^\S*python[0-9.]* -m armctl[.]teleop",
    "record & replay": r"^\S*python[0-9.]* -m recorder[.]app",
    "fold": r"^\S*python[0-9.]* -m armctl[.]cli fold",
    "hand tracking / Cobra": r"^\S*python[0-9.]* -m hand_follow[.]",
    "pick-and-place controller": r"^\S*python[0-9.]* -m pick[.]",
    "upright / teleop script": r"^\S*python[0-9.]* -m poses[.]",
    "LeRobot tool": r"^(\S*python[0-9.]* )?\S*lerobot-(teleoperate|record|calibrate|replay|rollout|find-joint-limits)( |$)",      # these scripts run as "python .../lerobot-x"
    "training: record takes": r"^\S*python[0-9.]* -m train[.]session record",
    "training: test the model": r"^\S*python[0-9.]* -m train[.]session (test|_rollout)",
    "camera window": r"^\S*python[0-9.]* -m armctl[.]camview",     # holds the cameras recording needs
}


def stop_all(timeout=35.0) -> list[str]:
    """SIGTERM every arm program and wait until they have all exited. Returns the names of those stopped.
    (record & replay folds before exiting, which can take a while; the others stop at once and leave the
    follower's motors holding where it is.)"""
    found = {name: pids(pat) for name, pat in ARM_PROGRAMS.items()}
    found = {n: p for n, p in found.items() if p}
    for ps in found.values():
        for p in ps:
            try:
                os.kill(p, signal.SIGTERM)
            except ProcessLookupError:
                pass
    t_end = time.time() + timeout
    while time.time() < t_end and any(pids(ARM_PROGRAMS[n]) for n in found):
        time.sleep(0.2)
    left = [n for n in found if pids(ARM_PROGRAMS[n])]
    for n in left:                       # still alive: force it (motors keep holding their last command)
        for p in pids(ARM_PROGRAMS[n]):
            os.kill(p, signal.SIGKILL)
    time.sleep(0.3)
    return list(found)
