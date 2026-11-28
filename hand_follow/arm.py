"""Follower arm side of Cobra: home pose, connection, a smooth 100 Hz motor loop, and x-only kinematics.

x = horizontal distance toward you, along the arm's plane. Moving in x keeps the gripper (and camera) at the
same HEIGHT and PITCH using the official SO-101 URDF (see kinematics.py); shoulder_pan, wrist_roll and the
gripper never move.
"""

import math
import threading
import time

from common.hardware import FOLLOWER_ID, FOLLOWER_PORT

# Fixed safe home pose (degrees, gripper 0-100). Record a new one with: python -m hand_follow.record_home
HOME_POSE = {"shoulder_pan": -15.9, "shoulder_lift": -68.4, "elbow_flex": 46.2, "wrist_flex": 27.4,
             "wrist_roll": -3.5, "gripper": 1.6}

X_MIN, X_MAX = -0.04, 0.06          # allowed x travel from home, metres (- = away from you)
MAX_JOINT_DELTA = 45.0             # no joint ever goes further than this from home, degrees

MOTOR_HZ = 100
GLIDE_TAU = 0.05                   # s; how quickly the command catches up with the goal
MAX_SPEED_DEG_S = 90.0             # cap while following
HOMING_SPEED_DEG_S = 30.0          # cap for every trip home
HOME_TOLERANCE_DEG = 2.0
MAX_STEP_DEG = 8.0                 # LeRobot's own per-command safety clamp


class XKinematics:
    """dx metres from home -> joint pose. Precomputes a lookup table so the vision loop stays fast."""

    def __init__(self, home: dict = HOME_POSE, step: float = 0.002):
        from hand_follow.kinematics import pose_for_x, x_direction

        u = x_direction(home)
        self.home = dict(home)
        self.xs = [X_MIN + i * step for i in range(int(round((X_MAX - X_MIN) / step)) + 1)]
        self.poses = []
        for dx in self.xs:
            pose, miss = pose_for_x(dx, home, u)
            if miss > 0.002 or any(abs(pose[k] - home[k]) > MAX_JOINT_DELTA for k in home):
                raise SystemExit(f"x range {X_MIN}..{X_MAX} m is not reachable from home (failed at {dx:+.3f} m)")
            self.poses.append({k: float(v) for k, v in pose.items()})

    def pose(self, dx: float) -> dict:
        dx = max(X_MIN, min(X_MAX, dx))
        f = (dx - X_MIN) / (self.xs[1] - self.xs[0])
        i = min(int(f), len(self.xs) - 2)
        t = f - i
        a, b = self.poses[i], self.poses[i + 1]
        return {k: a[k] + t * (b[k] - a[k]) for k in a}


def connect_robot(motor_p: int = 16, motor_i: int = 0):
    from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

    robot = SO101Follower(SO101FollowerConfig(
        port=FOLLOWER_PORT, id=FOLLOWER_ID, max_relative_target=MAX_STEP_DEG,
        disable_torque_on_disconnect=True, position_p_coefficient=motor_p,
        position_i_coefficient=motor_i))
    robot.connect(calibrate=False)
    return robot


def read_pose(robot) -> dict:
    obs = robot.get_observation()
    return {k.removesuffix(".pos"): v for k, v in obs.items() if k.endswith(".pos")}


class MotorLoop(threading.Thread):
    """Sends commands at MOTOR_HZ, gliding the command toward the latest goal (robot=None: dry run)."""

    def __init__(self, robot, start_pose: dict):
        super().__init__(daemon=True)
        self.robot = robot
        self.lock = threading.Lock()
        self.goal = dict(start_pose)
        self.cmd = dict(start_pose)
        self.max_speed = MAX_SPEED_DEG_S
        self.running = True
        self.error = None
        self.log = None  # set to a list to record (t, cmd, present) every cycle (costs a bus read)

    def set_goal(self, goal: dict):
        with self.lock:
            self.goal = dict(goal)

    def at_goal(self, tol: float = HOME_TOLERANCE_DEG) -> bool:
        with self.lock:
            return all(abs(self.goal[k] - self.cmd[k]) < tol for k in self.goal)

    def go_and_wait(self, pose: dict, speed: float = HOMING_SPEED_DEG_S, timeout: float = 15.0) -> bool:
        old, self.max_speed = self.max_speed, speed
        self.set_goal(pose)
        t_end = time.monotonic() + timeout
        try:
            while self.running and time.monotonic() < t_end:
                if self.at_goal():
                    return True
                time.sleep(0.05)
            return False
        finally:
            self.max_speed = old

    def stop(self):
        self.running = False
        self.join(timeout=1.0)

    def run(self):
        period = 1.0 / MOTOR_HZ
        a = 1.0 - math.exp(-period / GLIDE_TAU)
        next_t = time.monotonic()
        try:
            while self.running:
                with self.lock:
                    goal = dict(self.goal)
                # glide toward the goal; if any joint would exceed the speed cap, slow ALL joints by the
                # same factor so they stay in proportion (keeps the tool on its path instead of curving)
                steps = {k: a * (g - self.cmd[k]) for k, g in goal.items()}
                biggest = max((abs(v) for v in steps.values()), default=0.0)
                scale = min(1.0, self.max_speed * period / biggest) if biggest > 0 else 1.0
                for k, v in steps.items():
                    self.cmd[k] += v * scale
                if self.robot is not None:
                    self.robot.send_action({f"{k}.pos": v for k, v in self.cmd.items()})
                    if self.log is not None:
                        present = self.robot.bus.sync_read("Present_Position")
                        self.log.append((time.monotonic(), dict(self.cmd), present))
                next_t += period
                sleep = next_t - time.monotonic()
                if sleep > 0:
                    time.sleep(sleep)
                else:
                    next_t = time.monotonic()
        except Exception as e:  # e.g. serial error: stop, the main loop notices
            self.error = e
            self.running = False


def start_live(motor_p: int = 16, home: dict = HOME_POSE, accel: int | None = None,
               motor_i: int = 0) -> tuple:
    """Connect, hold the current pose, then (after Enter) glide slowly home. Returns (robot, motors).
    accel: servo-side Acceleration register (0-254; LeRobot sets 254 = no ramp). None leaves it as is."""
    print("Connecting to follower arm... (it will stiffen and hold its current pose)")
    robot = connect_robot(motor_p, motor_i)
    print(f"servo P = {motor_p}, I = {motor_i}")
    if accel is not None:
        for m in robot.bus.motors:
            robot.bus.write("Acceleration", m, accel)
        print(f"servo Acceleration = {accel}")
    start = read_pose(robot)
    motors = MotorLoop(robot, start)
    motors.start()
    far = {k: round(home[k] - start[k]) for k in home if abs(home[k] - start[k]) > HOME_TOLERANCE_DEG}
    if far:
        print(f"Arm will move SLOWLY to home. Degrees to go: {far}")
        input(">>> Clear the space around the arm, then press Enter...")
        if not motors.go_and_wait(home):
            motors.stop()
            raise SystemExit(f"Did not reach home. Motor error: {motors.error!r}")
    return robot, motors


def finish_live(robot, motors, home: dict = HOME_POSE):
    """Glide home, then release torque after Enter."""
    if motors.error is None:
        print("Returning slowly to home...")
        motors.go_and_wait(home)
    motors.stop()
    input(">>> Support the arm, then press Enter to release the motors (it goes limp)...")
    robot.disconnect()
    print("Motors released.")
