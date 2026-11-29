"""Full hand tracking: the arm follows your hand in every direction using the calibrated wrist camera.

  hand left/right/up/down  -> shoulder_pan + wrist_flex turn to keep it centered (via camera_calib.json)
  hand closer than 25 cm    -> arm backs away (along the camera's view) until the hand is 25 cm away
  hand further than 35 cm   -> arm comes toward it until the hand is 35 cm away;  25-35 cm: distance held
  (distance is estimated from palm size: hold your hand 30 cm from the camera and press m to calibrate it)
  rotate your wrist         -> wrist_roll turns the claw to match
  PINCH thumb + index       -> claw closes in proportion: fingertips touching = closed, spread wide = open

Every command is checked with the SO-101 URDF so the tip and camera stay above the table; joint speeds capped.
Lost hand -> holds still. Keys (click the video window): q quit | space pause |
m "my hand is 30 cm from the camera now" (distance calibration) | + / - responsiveness | r re-run camera calibration

    python -m hand_follow.track --calibrate    # calibrate, then follow (moves the arm!)
    python -m hand_follow.track                # follow with the saved calibration
"""

import argparse
import math
import time

import cv2
import numpy as np

from armctl.common import connect_follower_holding
from armctl.hook import load_names
from common.hardware import WRIST_CAM, WRIST_CAM_ROTATE
from hand_follow import calibrate as calib_mod
from hand_follow.arm import HOME_POSE, HOMING_SPEED_DEG_S, MotorLoop, read_pose
from hand_follow.kinematics import PLANAR, _features, x_direction
from hand_follow.tracker import HandTracker, LatestFrameCamera, OneEuro, draw_overlay
from pick.jog_server import TABLE_Z, heights

# ---- tuning ---------------------------------------------------------------------------------
CENTER_GAIN = 3.5        # 1/s: fraction of the centering error removed per second
ROLL_GAIN = 3.0          # 1/s
NEAR_M, FAR_M = 0.25, 0.35   # keep the hand between these distances from the camera
REACH_GAIN = 1.5         # (m/s) per metre of distance error
MAX_REACH_SPEED = 0.08   # m/s
PALM_M = 0.09            # typical wrist -> middle-knuckle length, used before the m-key calibration
DEFAULT_FOCAL_PX = 480.0
CENTER_DEADBAND = 0.03   # ignore centering errors under 3% of the half-image
ROLL_DEADBAND = 2.5      # degrees
MAX_JOINT_SPEED = 60.0   # deg/s for every joint
GRIPPER_OPEN, GRIPPER_CLOSED = 60.0, 0.0
PINCH_CLOSED, PINCH_OPEN = 0.25, 1.1   # thumb-index gap / palm length: <= CLOSED -> claw shut, >= OPEN -> fully open
TIP_MIN_Z = TABLE_Z + 0.05     # tip stays >= 5 cm above the table
CAM_MIN_Z = TABLE_Z + 0.05
LIMITS = {"shoulder_pan": (-100, 100), "shoulder_lift": (-95, 60), "elbow_flex": (-90, 95),
          "wrist_flex": (-100, 100), "wrist_roll": (-150, 150), "gripper": (0, 100)}
MAX_REACH_FROM_BASE = 0.36     # m, tip horizontal distance
ROLL_REF = (WRIST_CAM_ROTATE - 270) % 360   # image angle of an upright hand at the start pose (calibrated at 270)
# ----------------------------------------------------------------------------------------------


def finger_roll(lm) -> float:
    """Image angle of 'fingers pointing up' (0 = up, + = tilted clockwise): average direction of wrist -> middle
    knuckle and of the extended middle / ring fingers (index ignored: it bends when you pinch)."""
    def unit(a, b):
        dx, dy = lm[b][0] - lm[a][0], lm[b][1] - lm[a][1]
        n = math.hypot(dx, dy) or 1.0
        return dx / n, dy / n
    vecs = [unit(0, 9)]
    for mcp, tip in ((9, 12), (13, 16)):
        if math.dist(lm[tip], lm[0]) > 1.3 * math.dist(lm[mcp], lm[0]):   # finger extended
            vecs.append(unit(mcp, tip))
    vx = sum(v[0] for v in vecs) / len(vecs)
    vy = sum(v[1] for v in vecs) / len(vecs)
    return math.degrees(math.atan2(vx, -vy))


def pinch_to_gripper(pinch: float) -> float:
    f = (pinch - PINCH_CLOSED) / (PINCH_OPEN - PINCH_CLOSED)
    return GRIPPER_CLOSED + max(0.0, min(1.0, f)) * (GRIPPER_OPEN - GRIPPER_CLOSED)


def safe(pose) -> bool:
    if any(not lo <= pose[k] <= hi for k, (lo, hi) in LIMITS.items() if k in pose):
        return False
    h = heights(pose)
    if h["tip"] < TIP_MIN_Z or h["camera"] < CAM_MIN_Z or h["wrist"] < CAM_MIN_Z:
        return False
    from hand_follow.kinematics import fk
    p = fk(pose)[:3, 3]
    return math.hypot(p[0], p[1]) <= MAX_REACH_FROM_BASE


def reach_step(pose, dist):
    """Move the tip `dist` metres along the tool (camera) axis within the arm plane, keeping pitch: returns pose."""
    from hand_follow.kinematics import fk
    u = x_direction(pose)
    d = fk(pose)[:3, 2]
    dn = np.array([d @ u, d[2]])
    if np.linalg.norm(dn) < 0.2:
        return pose
    dn /= np.linalg.norm(dn)
    target = _features(pose, u) + np.array([dn[0] * dist, dn[1] * dist, 0.0])
    q = dict(pose)
    for _ in range(3):
        f = _features(q, u)
        err = target - f
        Jm = np.zeros((3, 3))
        for i, k in enumerate(PLANAR):
            q2 = dict(q); q2[k] += 0.05
            Jm[:, i] = (_features(q2, u) - f) / 0.05
        dq = np.clip(np.linalg.lstsq(Jm, err, rcond=None)[0], -3, 3)
        for i, k in enumerate(PLANAR):
            q[k] += dq[i]
    return q


class Follower:
    def __init__(self, calib):
        self.set_calib(calib)

    def set_calib(self, calib):
        j = calib["joints"]
        self.J0 = np.array([[j["shoulder_pan"]["dex"], j["wrist_flex"]["dex"]],
                            [j["shoulder_pan"]["dey"], j["wrist_flex"]["dey"]]])
        self.roll_rot = j["wrist_roll"]["drot"]        # image rotation (deg) per degree of wrist_roll
        self.roll0 = calib["home"]["wrist_roll"]
        # distance = hand_k / size   (size = palm length / image height)
        self.hand_k = calib.get("hand_k") or DEFAULT_FOCAL_PX * PALM_M / 640.0
        self.hand_k_measured = "hand_k" in calib

    def image_jacobian(self, roll):
        """Pan/tilt image Jacobian at the current wrist roll (the camera rolls with the claw)."""
        phi = math.radians(self.roll_rot * (roll - self.roll0))
        R = np.array([[math.cos(phi), -math.sin(phi)], [math.sin(phi), math.cos(phi)]])
        return R @ self.J0


def dead(x, band):
    return 0.0 if abs(x) < band else x - math.copysign(band, x)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibrate", action="store_true", help="re-run the camera calibration first")
    ap.add_argument("--gpu", action="store_true")
    args = ap.parse_args()

    home = dict(HOME_POSE, gripper=GRIPPER_OPEN)
    print("Connecting to the follower (it holds its current pose)...")
    robot = connect_follower_holding()
    motors = MotorLoop(robot, read_pose(robot))
    motors.max_speed = HOMING_SPEED_DEG_S
    motors.start()
    cam = LatestFrameCamera(WRIST_CAM, rotate=WRIST_CAM_ROTATE)
    tracker = None
    try:
        input(">>> The arm will move SLOWLY to its start pose (camera facing you). Clear the space, press Enter...")
        if not motors.go_and_wait(home, timeout=30):
            raise SystemExit(f"did not reach the start pose ({motors.error!r})")
        calib = None if args.calibrate else calib_mod.load()
        if calib is None:
            print("Camera calibration: the arm makes small moves for ~15 s. Keep still, hands out of view.")
            calib = calib_mod.calibrate(motors, cam, home)
        fol = Follower(calib)
        tracker = HandTracker(use_gpu=args.gpu)
        size_f, ex_f, ey_f, roll_f = (OneEuro(1.0, 1.0), OneEuro(1.5, 0.5), OneEuro(1.5, 0.5), OneEuro(1.0, 0.3))
        pinch_f = OneEuro(1.0, 0.5)
        motors.max_speed = MAX_JOINT_SPEED
        goal = dict(home)
        gain_scale = 1.0
        paused = False
        gripper = GRIPPER_OPEN
        roll_trim = float(calib.get("roll_trim", 0.0))   # [ / ] keys: fine-tune "upright"
        seq, t_prev, fps = -1, time.monotonic(), 0.0
        print("Following! Show your hand to the camera. q in the video window quits.")
        if not fol.hand_k_measured:
            print("TIP: hold your hand 30 cm from the camera and press m (in the video window) for accurate distances.")
        dist = None

        while motors.running:
            seq, frame = cam.read(seq)
            frame = frame.copy()
            feat = tracker.process(frame)
            now = time.monotonic()
            dt = min(max(now - t_prev, 1e-3), 0.1)
            t_prev, fps = now, 0.9 * fps + 0.1 / dt
            status = "PAUSED" if paused else ("following" if feat else "no hand -> holding")

            if feat is not None and not paused:
                ex, ey = ex_f(feat.ex, now), ey_f(feat.ey, now)
                size = size_f(feat.size, now)
                # hand roll relative to "upright in the world" (the image is flipped 180 deg when rotate = 90)
                rel = (finger_roll(feat.landmarks) - ROLL_REF - roll_trim + 180.0) % 360.0 - 180.0
                roll = roll_f(max(-90.0, min(90.0, rel)), now)
                dist = fol.hand_k / max(size, 1e-4)
                new = dict(goal)
                # 1) centering: solve image Jacobian for pan/tilt deltas that remove part of the error
                e = np.array([dead(ex, CENTER_DEADBAND), dead(ey, CENTER_DEADBAND)])
                Jm = fol.image_jacobian(goal["wrist_roll"])
                dq = -np.linalg.solve(Jm, e) * CENTER_GAIN * gain_scale * dt
                dq = np.clip(dq, -MAX_JOINT_SPEED * dt, MAX_JOINT_SPEED * dt)
                new["shoulder_pan"] += dq[0]
                new["wrist_flex"] += dq[1]
                # 2) wrist roll: keep the hand upright in the image -> claw turns with your wrist
                droll = -dead(roll, ROLL_DEADBAND) / fol.roll_rot * ROLL_GAIN * gain_scale * dt
                new["wrist_roll"] += max(-MAX_JOINT_SPEED * dt, min(MAX_JOINT_SPEED * dt, droll))
                # 3) distance: keep the hand between NEAR_M and FAR_M from the camera
                #    (+ = move toward the hand along the camera axis)
                err = dist - FAR_M if dist > FAR_M else (dist - NEAR_M if dist < NEAR_M else 0.0)
                v = max(-MAX_REACH_SPEED, min(MAX_REACH_SPEED, REACH_GAIN * gain_scale * err))
                if v:
                    reached = reach_step(new, v * dt)
                    if safe(reached):
                        new = reached
                    else:
                        status = "reach limit"
                # 4) gripper: how far you pinch = how far the claw closes
                gripper = pinch_to_gripper(pinch_f(feat.pinch, now))
                new["gripper"] = gripper
                for k, (lo, hi) in LIMITS.items():
                    new[k] = max(lo, min(hi, new[k]))
                if safe(new):
                    goal = new
                else:   # keep pointing at the hand even when the full move is blocked
                    status = "safety limit (table / reach)"
                    for keep in (dict(goal, shoulder_pan=new["shoulder_pan"], wrist_flex=new["wrist_flex"],
                                      wrist_roll=new["wrist_roll"], gripper=gripper),
                                 dict(goal, shoulder_pan=new["shoulder_pan"], wrist_roll=new["wrist_roll"],
                                      gripper=gripper)):
                        if safe(keep):
                            goal = keep
                            break
                motors.set_goal(goal)
            elif feat is None:
                for f in (size_f, ex_f, ey_f, roll_f, pinch_f):
                    f.reset()

            draw_overlay(frame, feat, fps)
            h = frame.shape[0]
            dtxt = f"hand {dist * 100:.0f} cm" if (dist and feat) else "hand -- cm"
            zone = ("" if not (dist and feat) else " (too close: backing off)" if dist < NEAR_M
                    else " (far: coming closer)" if dist > FAR_M else " (in 25-35 cm zone)")
            closed_pct = 100 * (GRIPPER_OPEN - gripper) / (GRIPPER_OPEN - GRIPPER_CLOSED)
            txt = [f"{dtxt}{zone}{'' if fol.hand_k_measured else ' ~estimate'} | claw {closed_pct:.0f}% closed"
                   f" | {status}",
                   f"q quit  space pause  m=hand at 30cm  +/- gain  [ ] upright trim ({roll_trim:+.0f})  r recal"]
            for i, t in enumerate(txt):
                y = h - 40 + 20 * i
                cv2.putText(frame, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
                cv2.putText(frame, t, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
            cv2.imshow("hand tracking", frame)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord(" "):
                paused = not paused
            elif key == ord("m") and feat is not None:
                fol.hand_k = 0.30 * size_f.x if size_f.x else 0.30 * feat.size
                fol.hand_k_measured = True
                calib["hand_k"] = fol.hand_k
                calib_mod.CALIB_FILE.write_text(__import__("json").dumps(calib, indent=1))
                print(f"distance calibrated: your hand at 30 cm = palm size {fol.hand_k / 0.30:.3f} (saved)")
            elif key in (ord("+"), ord("=")):
                gain_scale = min(gain_scale * 1.25, 3.0)
            elif key in (ord("-"), ord("_")):
                gain_scale = max(gain_scale / 1.25, 0.2)
            elif key in (ord("["), ord("]")):
                roll_trim += 2.0 if key == ord("]") else -2.0
                calib["roll_trim"] = roll_trim
                calib_mod.CALIB_FILE.write_text(__import__("json").dumps(calib, indent=1))
                print(f"upright trim {roll_trim:+.0f} deg (saved)")
            elif key == ord("r"):
                motors.max_speed = HOMING_SPEED_DEG_S
                motors.go_and_wait(home)
                print("Re-calibrating: keep still, hands out of view...")
                fol.set_calib(calib_mod.calibrate(motors, cam, home))
                hk = calib.get("hand_k")
                calib = calib_mod.load()
                if hk:
                    calib["hand_k"] = hk
                    calib_mod.CALIB_FILE.write_text(__import__("json").dumps(calib, indent=1))
                fol.set_calib(calib)
                goal = dict(home)
                motors.max_speed = MAX_JOINT_SPEED
        if motors.error is not None:
            print(f"Motor loop stopped: {motors.error!r}")
    finally:
        cam.release()
        if tracker:
            tracker.close()
        cv2.destroyAllWindows()
        if motors.error is None:
            print("Returning slowly to the start pose...")
            motors.max_speed = HOMING_SPEED_DEG_S
            motors.go_and_wait(home)
        motors.stop()
        robot.bus.disconnect(disable_torque=False)
        names = load_names()      # the commands can be renamed
        print("Done. The follower is holding the start pose (motors on). "
              f"Use {names['fold']} or {names['loose']} next.")


if __name__ == "__main__":
    main()
