"""Cobra mode: the SO-101 follower keeps its wrist camera pointed at your hand.

Visual servoing — every camera frame, nudge the goal joints so the hand moves toward the image center:
  hand left/right of center  -> shoulder_pan
  hand above/below center    -> wrist_flex   (the "head" tilts)
  hand further / closer      -> shoulder_lift + elbow_flex MIRROR you (you lean back, it leans back)
  pinch thumb + index        -> gripper      (the "mouth")

Two loops:
  vision loop (main thread, camera rate ~30 Hz): newest frame -> MediaPipe -> One Euro filter -> update goal
  motor loop  (background thread, 100 Hz):       glide the commanded pose toward the goal, send to the arm

Run from the repo root:
  DRY RUN (default, arm never moves):   python -m hand_follow.follow
  LIVE (arm moves!):                    python -m hand_follow.follow --live

Home is the fixed HOME_POSE below (record a new one with `python -m hand_follow.record_home`).
On start the arm glides slowly to it (after you press Enter); it returns there when it loses your hand,
on quit, and on the fist gesture, and it always stays within LIMITS of it.

Gesture: hold a closed FIST ~0.7 s -> arm glides home and waits; open your hand to resume following.

Keys (click the window first):
  q      quit
  space  pause / resume following
  c      current hand distance = neutral (the arm sits at home when your hand is here)
  + / -  more / less responsive (live gain tuning)
  o      wrist_roll following on / off
  f      flip wrist_roll direction (if it twists the wrong way)
  [ / ]  weaker / stronger mirroring of your distance
  e      flip elbow_flex direction (if the elbow folds when it should reach out)
"""

import argparse
import threading
import time

import cv2

from common.hardware import FOLLOWER_ID, FOLLOWER_PORT, WRIST_CAM, WRIST_CAM_ROTATE
from hand_follow.tracker import ROTATIONS, HandTracker, LatestFrameCamera, OneEuro, draw_overlay

# ---- Tuning knobs -------------------------------------------------------------------------
# Degrees per SECOND when the error is at its max (hand at the image edge), at gain scale 1.0.
GAIN = {"shoulder_pan": 60.0, "wrist_flex": 60.0, "wrist_roll": 90.0}
SIGN = {"shoulder_pan": +1, "wrist_flex": +1,                        # verified correct
        "wrist_roll": -1,                                            # verified (f flips live)
        # reach joints: + = toward you (lean in / straighten)
        "shoulder_lift": +1, "elbow_flex": +1}                       # verified (e flips elbow live)
LIMITS = {"shoulder_pan": 60, "wrist_flex": 50, "wrist_roll": 70}    # max degrees away from home

# ---- Reach (MIRROR): you lean back -> it leans back, you come closer -> it comes closer --------
# reach is in [-1, 1]; each reach joint moves SIGN * REACH_RANGE degrees at reach = 1.
REACH_RANGE = {"shoulder_lift": 35.0, "elbow_flex": 50.0}
# Reach target = -MIRROR["gain"] * (relative change in camera->hand distance). Because the camera is on
# the arm, the arm backing off also makes your hand look further away; keeping this gain moderate
# keeps that loop stable (it settles instead of running to the limit). Bigger = stronger mirroring.
# If the arm drifts all the way to one end or bounces back and forth, lower it.
MIRROR = {"gain": 1.0}   # [ / ] keys change it live
REACH_TAU = 0.15         # seconds of smoothing on reach
DEADBAND = 0.06
# wrist_roll: twist the "head" until your hand looks upright in the image. Error = hand tilt / 90deg.
ROLL_DEADBAND = 0.12     # ~11 deg of hand tilt is ignored (roll estimate is noisy)
# One Euro filter: lower min_cutoff = smoother at rest; higher beta = less lag when moving fast.
FILTER = {"min_cutoff": 1.5, "beta": 2.0}
LOST_HOLD_S = 1.5
RETURN_SPEED = 2.0       # 1/s, how quickly it drifts home after losing the hand
GRIPPER_CLOSED, GRIPPER_OPEN = 5.0, 60.0
PINCH_CLOSED, PINCH_OPEN = 0.25, 0.9
MOTOR_HZ = 100
GLIDE_TAU = 0.04         # seconds; how quickly the command catches up with the goal (lower = snappier)
MAX_SPEED_DEG_S = 180.0  # hard cap on commanded joint speed
MAX_STEP_DEG = 8.0       # LeRobot's own per-command safety clamp

# ---- Home ---------------------------------------------------------------------------------
# Fixed safe home pose in degrees (gripper 0-100). Record a new one with: python -m hand_follow.record_home
# The arm glides here slowly at start, on quit, after losing your hand, and on the fist gesture.
# LIMITS are measured from this pose, so the arm can never wander far from it.
HOME_POSE = {"shoulder_pan": -15.9, "shoulder_lift": -68.4, "elbow_flex": 46.2, "wrist_flex": 27.4,
             "wrist_roll": -3.5, "gripper": 1.6}
HOMING_SPEED_DEG_S = 30.0  # slow, for every move to home
HOME_TOLERANCE_DEG = 2.0
# Gesture: hold a closed fist this long -> arm goes home and waits there until you open your hand.
FIST_HOLD_S = 0.7
# -------------------------------------------------------------------------------------------


def is_fist(landmarks) -> bool:
    """All four fingertips are closer to the wrist than their middle (PIP) joints: works at any hand tilt."""
    import math
    wrist = landmarks[0]
    return all(math.dist(landmarks[tip], wrist) < math.dist(landmarks[pip], wrist)
               for tip, pip in ((8, 6), (12, 10), (16, 14), (20, 18)))


def deadband(e: float, band: float = DEADBAND) -> float:
    if abs(e) < band:
        return 0.0
    return (abs(e) - band) / (1 - band) * (1 if e > 0 else -1)


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def lerp_clamped(x, x0, x1, y0, y1):
    t = clamp((x - x0) / (x1 - x0), 0.0, 1.0)
    return y0 + t * (y1 - y0)


def connect_robot(motor_p: int):
    from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

    cfg = SO101FollowerConfig(
        port=FOLLOWER_PORT,
        id=FOLLOWER_ID,
        max_relative_target=MAX_STEP_DEG,
        disable_torque_on_disconnect=True,
        position_p_coefficient=motor_p,
    )
    robot = SO101Follower(cfg)
    robot.connect(calibrate=False)
    return robot


class MotorLoop(threading.Thread):
    """Sends commands at MOTOR_HZ, gliding smoothly from the current command to the latest goal."""

    def __init__(self, robot, start_pose: dict):
        super().__init__(daemon=True)
        self.robot = robot
        self.lock = threading.Lock()
        self.goal = dict(start_pose)
        self.cmd = dict(start_pose)
        self.enabled = True
        self.running = True
        self.error = None
        self.rate = 0.0
        self.max_speed = MAX_SPEED_DEG_S  # deg/s cap on the command; lowered while homing

    def set_goal(self, goal: dict):
        with self.lock:
            self.goal = dict(goal)

    def at_goal(self, tol: float = HOME_TOLERANCE_DEG) -> bool:
        with self.lock:
            return all(abs(self.goal[k] - self.cmd[k]) < tol for k in self.goal)

    def go_home_and_wait(self, home: dict, timeout: float = 15.0) -> bool:
        """Glide slowly to home and block until there. Returns False on timeout or motor error."""
        self.max_speed = HOMING_SPEED_DEG_S
        self.set_goal(home)
        t_end = time.monotonic() + timeout
        while self.running and time.monotonic() < t_end:
            if self.at_goal():
                return True
            time.sleep(0.05)
        return False

    def run(self):
        period = 1.0 / MOTOR_HZ
        a = 1.0 - pow(2.718281828, -period / GLIDE_TAU)
        next_t = time.monotonic()
        last = next_t
        try:
            while self.running:
                with self.lock:
                    goal = dict(self.goal)
                    enabled = self.enabled
                if enabled:
                    max_step = self.max_speed * period
                    for k, g in goal.items():
                        step = clamp(a * (g - self.cmd[k]), -max_step, max_step)
                        self.cmd[k] += step
                    if self.robot is not None:
                        self.robot.send_action({f"{k}.pos": v for k, v in self.cmd.items()})
                now = time.monotonic()
                self.rate = 0.9 * self.rate + 0.1 / max(now - last, 1e-6)
                last = now
                next_t += period
                sleep = next_t - time.monotonic()
                if sleep > 0:
                    time.sleep(sleep)
                else:
                    next_t = time.monotonic()  # fell behind; don't try to catch up in a burst
        except Exception as e:  # e.g. a serial error: stop and let the main loop exit
            self.error = e
            self.running = False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="actually move the arm")
    ap.add_argument("--camera", default=WRIST_CAM)
    ap.add_argument("--rotate", type=int, default=WRIST_CAM_ROTATE, choices=list(ROTATIONS))
    ap.add_argument("--gain-scale", type=float, default=1.0, help="responsiveness; +/- keys change it live")
    ap.add_argument("--motor-p", type=int, default=16, help="motor stiffness (LeRobot default 16; try 24-32)")
    ap.add_argument("--no-roll", action="store_true", help="start with wrist_roll following off (o toggles)")
    ap.add_argument("--gpu", action="store_true")
    args = ap.parse_args()

    if HOME_POSE is None:
        raise SystemExit("HOME_POSE is not set in follow.py. Pose the limp arm safely, then run: "
                         "python -m hand_follow.record_home")
    home = dict(HOME_POSE)
    print("home pose:", home)

    robot = None
    if args.live:
        print("Connecting to follower arm... (it will stiffen and hold its current pose)")
        robot = connect_robot(args.motor_p)
        obs = robot.get_observation()
        start = {k.removesuffix(".pos"): v for k, v in obs.items() if k.endswith(".pos")}
        far = {k: round(home[k] - start[k]) for k in home if abs(home[k] - start[k]) > HOME_TOLERANCE_DEG}
        motors = MotorLoop(robot, start)
        motors.start()
        if far:
            print(f"The arm will now move SLOWLY ({HOMING_SPEED_DEG_S:.0f} deg/s) to home. Degrees to go: {far}")
            input(">>> Clear the space around the arm, then press Enter to move it home...")
            if not motors.go_home_and_wait(home):
                raise SystemExit(f"Did not reach home. Motor error: {motors.error!r}")
        motors.max_speed = MAX_SPEED_DEG_S
    else:
        print("DRY RUN: the arm will not move. Use --live to move it.")
        motors = MotorLoop(None, home)
        motors.start()

    goal = dict(home)
    cam = LatestFrameCamera(args.camera, rotate=args.rotate)
    tracker = HandTracker(use_gpu=args.gpu)
    filters = {k: OneEuro(**FILTER) for k in ("ex", "ey", "size", "pinch", "roll")}
    roll_on = not args.no_roll

    gain_scale = args.gain_scale
    target_size = None  # neutral hand distance: auto-set when your hand first appears (or press c)
    reach = 0.0
    paused = False
    last_seen = 0.0
    seq = -1
    smooth_size = None
    fist_since = None   # when the current fist started
    homing = False      # fist gesture latched: going/staying home until the hand opens
    fps, t_prev = 0.0, time.monotonic()

    try:
        while motors.running:
            seq, frame = cam.read(seq)
            frame = frame.copy()
            feat = tracker.process(frame)
            now = time.monotonic()
            dt = clamp(now - t_prev, 1e-3, 0.1)
            fps = 0.9 * fps + 0.1 / dt
            t_prev = now

            status = "PAUSED" if paused else "following"

            # ---- fist gesture: hold a fist -> go home, stay there until the hand opens ----
            fist = feat is not None and is_fist(feat.landmarks)
            fist_since = (fist_since or now) if fist else None
            if not paused and not homing and fist_since is not None and now - fist_since >= FIST_HOLD_S:
                homing = True
                print("fist -> going home (open your hand to resume)")
                motors.max_speed = HOMING_SPEED_DEG_S
                goal, reach = dict(home), 0.0
                motors.set_goal(goal)
            if homing:
                at_home = motors.at_goal()
                if feat is not None and not fist and at_home:
                    homing = False
                    motors.max_speed = MAX_SPEED_DEG_S
                    for f in filters.values():
                        f.reset()
                    print("hand open -> following again")
                else:
                    status = "HOME (fist) - open hand to resume" if at_home else "going home (fist)"

            if homing:
                last_seen = now  # goal stays at home; no tracking while homing
            elif feat is not None:
                last_seen = now
                ex = filters["ex"](feat.ex, now)
                ey = filters["ey"](feat.ey, now)
                size = smooth_size = filters["size"](feat.size, now)
                pinch = filters["pinch"](feat.pinch, now)
                roll = filters["roll"](feat.roll, now)
                if target_size is None:
                    target_size = size
                    print(f"neutral hand distance auto-set: size {target_size:.2f} (press c to re-set)")

                if not paused:
                    for joint, err in (("shoulder_pan", ex), ("wrist_flex", ey)):
                        goal[joint] += SIGN[joint] * GAIN[joint] * gain_scale * deadband(err) * dt
                    # Mirror: hand further than neutral (rel_dist > 0) -> reach < 0 (arm backs off)
                    rel_dist = target_size / max(size, 1e-3) - 1.0
                    reach_target = clamp(-MIRROR["gain"] * deadband(rel_dist), -1.0, 1.0)
                    reach += (reach_target - reach) * (1.0 - pow(2.718281828, -dt / REACH_TAU))
                    if roll_on:
                        roll_err = deadband(clamp(roll / 90.0, -1, 1), ROLL_DEADBAND)
                        goal["wrist_roll"] += SIGN["wrist_roll"] * GAIN["wrist_roll"] * gain_scale * roll_err * dt
                    goal["gripper"] = lerp_clamped(pinch, PINCH_CLOSED, PINCH_OPEN, GRIPPER_CLOSED, GRIPPER_OPEN)
            else:
                for f in filters.values():
                    f.reset()
                smooth_size = None
                if not paused and now - last_seen > LOST_HOLD_S:
                    status = "lost hand -> going home"
                    k_ret = 1.0 - pow(2.718281828, -RETURN_SPEED * dt)
                    for k in goal:
                        goal[k] += k_ret * (home[k] - goal[k])
                    reach -= k_ret * reach
                elif not paused:
                    status = "lost hand -> holding"

            for k, lim in LIMITS.items():
                goal[k] = clamp(goal[k], home[k] - lim, home[k] + lim)
            if not paused and not homing:
                for j, rng in REACH_RANGE.items():
                    goal[j] = home[j] + SIGN[j] * rng * reach
                motors.set_goal(goal)

            # ---- display ----
            draw_overlay(frame, feat, fps)
            h = frame.shape[0]
            info = [
                f"{'LIVE' if robot else 'DRY RUN'} | {status} | gain x{gain_scale:.2f} (+/-)",
                "  ".join(f"{n} {goal[k] - home[k]:+4.0f}" for n, k in
                          (("pan", "shoulder_pan"), ("tilt", "wrist_flex"), ("lift", "shoulder_lift"), ("elbow", "elbow_flex")))
                + (f"  roll {goal['wrist_roll'] - home['wrist_roll']:+4.0f}" if roll_on else "  roll OFF"),
                f"reach {reach:+.2f} mirror x{MIRROR['gain']:.1f} | neutral {target_size or 0:.2f} | gripper {goal['gripper']:.0f}"
                f" | motor {motors.rate:.0f} Hz",
            ]
            for i, text in enumerate(info):
                y = h - 60 + 20 * i
                cv2.putText(frame, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
                cv2.putText(frame, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
            cv2.imshow("cobra", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord(" "):
                paused = not paused
                if paused:  # freeze where the arm currently is
                    with motors.lock:
                        goal = dict(motors.cmd)
                        motors.goal = dict(goal)
            elif key == ord("c") and smooth_size is not None:
                target_size = smooth_size
                print(f"neutral hand distance set to {target_size:.2f}")
            elif key == ord("f"):
                SIGN["wrist_roll"] *= -1
                print(f"wrist_roll direction flipped -> SIGN = {SIGN['wrist_roll']:+d} (edit SIGN in follow.py to keep it)")
            elif key in (ord("["), ord("]")):
                MIRROR["gain"] = clamp(MIRROR["gain"] * (1.25 if key == ord("]") else 0.8), 0.2, 4.0)
                print(f"mirror strength {MIRROR['gain']:.2f}")
            elif key == ord("e"):
                SIGN["elbow_flex"] *= -1
                print(f"elbow_flex direction flipped -> SIGN = {SIGN['elbow_flex']:+d} (tell Claude to save it)")
            elif key == ord("o"):
                roll_on = not roll_on
                print(f"wrist roll following {'ON' if roll_on else 'OFF'}")
            elif key in (ord("+"), ord("=")):
                gain_scale = min(gain_scale * 1.25, 4.0)
                print(f"gain x{gain_scale:.2f}")
            elif key in (ord("-"), ord("_")):
                gain_scale = max(gain_scale / 1.25, 0.1)
                print(f"gain x{gain_scale:.2f}")

        if motors.error is not None:
            print(f"Motor loop stopped with an error: {motors.error!r}")
    finally:
        cam.release()
        tracker.close()
        cv2.destroyAllWindows()
        if robot is not None and motors.error is None:
            print("Returning slowly to home pose...")
            if not motors.go_home_and_wait(home):
                print("Did not fully reach home (timeout or motor error).")
        motors.running = False
        motors.join(timeout=1.0)
        if robot is not None:
            input(">>> Support the arm with your hand, then press Enter to release the motors (it will go limp)...")
            robot.disconnect()
            print("Motors released.")


if __name__ == "__main__":
    main()
