"""Holds the follower and moves it SLOWLY to poses written to pick/run/cmd.json, after a table-clearance check.

Every path (sampled in joint space) must keep, by URDF forward kinematics:
  * the gripper tip  >= TABLE_Z + TIP_CLEAR
  * a 4.5 cm sphere around the wrist/camera block (gripper_link) >= TABLE_Z + CAM_CLEAR
  * wrist_link origin   >= TABLE_Z + CAM_CLEAR
Rejected moves are not executed. Status (pose, tip xyz, last result) goes to pick/run/status.json.
cmd.json: {"id": n, "pose": {...joint degrees...}, "speed": deg/s, "tip_clear": m}  or  {"id": n, "release": true}
"""

import json
import math
import time
from pathlib import Path

import numpy as np

from hand_follow.arm import MotorLoop, connect_robot, read_pose
from hand_follow.kinematics import _CHAIN, _axis_angle

RUN = Path(__file__).resolve().parent / "run"
TABLE_Z = -0.015      # table height in URDF base frame (folded rest pose has the tip at -0.012)
TIP_CLEAR = 0.03      # default; a grasp move may lower it explicitly (never below 0.008)
CAM_CLEAR = 0.025
CAM_RADIUS = 0.045
DEFAULT_SPEED = 20.0


def frames(pose):
    out, T = {}, np.eye(4)
    for name, origin, axis in _CHAIN:
        T = T @ origin
        if name in pose and axis is not None and axis.any():
            R = np.eye(4)
            R[:3, :3] = _axis_angle(axis, math.radians(pose[name]))
            T = T @ R
        out[name] = T.copy()
    return out


def heights(pose):
    f = frames(pose)
    return {"tip": f["gripper_frame_joint"][2, 3],
            "camera": f["gripper"][2, 3] - CAM_RADIUS if "gripper" in f else f["wrist_roll"][2, 3] - CAM_RADIUS,
            "wrist": f["wrist_flex"][2, 3]}


def check_path(a, b, tip_clear):
    """Smallest allowed-margin along the path. A part that STARTS below its limit (e.g. resting on the table)
    may stay there as long as it never gets more than 2 mm lower than where it started; the target must be clear."""
    lims = {"tip": TABLE_Z + tip_clear, "camera": TABLE_Z + CAM_CLEAR, "wrist": TABLE_Z + CAM_CLEAR}
    start = {k: z - lims[k] for k, z in heights(a).items()}
    worst = None
    for i in range(41):
        t = i / 40
        p = {k: a[k] + t * (b[k] - a[k]) for k in b}
        for k, z in heights(p).items():
            m = z - lims[k]
            allowed = 0.0 if i == 40 else min(0.0, start[k] - 0.002)
            margin = m - allowed
            if worst is None or margin < worst[0]:
                worst = (margin, k, t)
    return worst  # (smallest margin m, which part, where along path)


def write_status(motors, robot, msg, last_id):
    pose = read_pose(robot)
    tip = frames(pose)["gripper_frame_joint"][:3, 3]
    s = {"t": time.time(), "last_id": last_id, "msg": msg, "pose": {k: round(v, 1) for k, v in pose.items()},
         "tip_xyz": [round(float(v), 4) for v in tip], "heights": {k: round(float(v), 4) for k, v in heights(pose).items()},
         "moving": not motors.at_goal(1.0)}
    tmp = RUN / "status.tmp"
    tmp.write_text(json.dumps(s, indent=1))
    tmp.replace(RUN / "status.json")


def main():
    RUN.mkdir(exist_ok=True)
    (RUN / "cmd.json").unlink(missing_ok=True)
    robot = connect_robot()
    start = read_pose(robot)
    motors = MotorLoop(robot, start)
    motors.max_speed = DEFAULT_SPEED
    motors.start()
    last_id, msg = None, "ready (holding)"
    try:
        while motors.running:
            cf = RUN / "cmd.json"
            if cf.exists():
                try:
                    cmd = json.loads(cf.read_text())
                except json.JSONDecodeError:
                    cmd = None
                if cmd and cmd.get("id") != last_id:
                    last_id = cmd.get("id")
                    if cmd.get("release"):
                        msg = "released"
                        write_status(motors, robot, msg, last_id)
                        break
                    goal = dict(motors.goal)
                    goal.update(cmd["pose"])
                    tip_clear = max(0.008, float(cmd.get("tip_clear", TIP_CLEAR)))
                    with motors.lock:
                        cur = dict(motors.cmd)
                    margin, part, where = check_path(cur, goal, tip_clear)
                    if margin < 0:
                        msg = f"REJECTED: {part} would be {-margin*100:.1f} cm below its limit at {where:.0%} of the path"
                    else:
                        motors.max_speed = min(float(cmd.get("speed", DEFAULT_SPEED)), 40.0)
                        motors.set_goal(goal)
                        msg = f"moving (min clearance margin {margin*100:.1f} cm, {part})"
            write_status(motors, robot, msg, last_id)
            time.sleep(0.1)
    finally:
        motors.stop()
        robot.disconnect()


if __name__ == "__main__":
    main()
