"""Cobra, x-only: the arm keeps a constant distance to your hand by moving ONLY toward / away from you.

  hand further than neutral (looks smaller) -> arm moves toward you
  hand closer than neutral (looks bigger)   -> arm backs away
Height, pitch, pan, wrist roll and gripper stay fixed (x motion via the SO-101 URDF, see arm.py / kinematics.py).
The camera rides on the arm, so moving toward the hand makes it look bigger again: the loop settles.

  DRY RUN (arm never moves):  python -m hand_follow.follow
  LIVE:                       python -m hand_follow.follow --live

Neutral distance is set the first time your hand appears (press c to re-set it).
Lost hand -> holds 1.5 s, then drifts home. Hold a FIST ~0.7 s -> goes home and waits until you open your hand.

Keys (click the window first): q quit | space pause | c neutral = now | + / - gain | d flip direction
"""

import argparse
import math
import time

import cv2

from common.hardware import WRIST_CAM, WRIST_CAM_ROTATE
from hand_follow.arm import (HOME_POSE, HOMING_SPEED_DEG_S, MAX_SPEED_DEG_S, X_MAX, X_MIN, MotorLoop,
                             XKinematics, finish_live, start_live)
from hand_follow.tracker import ROTATIONS, HandTracker, LatestFrameCamera, OneEuro, draw_overlay

# ---- Tuning ---------------------------------------------------------------------------------
GAIN = 0.25              # m/s of arm speed per unit of log(size error); + / - change it live
MAX_X_SPEED = 0.08       # m/s
DEADBAND = 0.08          # ignore size errors under ~8%
SIZE_FILTER = {"min_cutoff": 1.0, "beta": 1.0}
LOST_HOLD_S = 1.5
RETURN_X_SPEED = 0.03    # m/s drifting home after losing the hand
FIST_HOLD_S = 0.7
# ----------------------------------------------------------------------------------------------


def is_fist(landmarks) -> bool:
    """All four fingertips are closer to the wrist than their middle (PIP) joints: works at any hand tilt."""
    wrist = landmarks[0]
    return all(math.dist(landmarks[tip], wrist) < math.dist(landmarks[pip], wrist)
               for tip, pip in ((8, 6), (12, 10), (16, 14), (20, 18)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="actually move the arm")
    ap.add_argument("--camera", default=WRIST_CAM)
    ap.add_argument("--rotate", type=int, default=WRIST_CAM_ROTATE, choices=list(ROTATIONS))
    ap.add_argument("--motor-p", type=int, default=16, help="motor stiffness (LeRobot default 16)")
    ap.add_argument("--gpu", action="store_true")
    args = ap.parse_args()

    home = dict(HOME_POSE)
    kin = XKinematics(home)
    if args.live:
        robot, motors = start_live(args.motor_p, home)
    else:
        print("DRY RUN: the arm will not move. Use --live to move it.")
        robot, motors = None, MotorLoop(None, home)
        motors.start()

    cam = LatestFrameCamera(args.camera, rotate=args.rotate)
    tracker = HandTracker(use_gpu=args.gpu)
    size_f = OneEuro(**SIZE_FILTER)

    gain, direction = GAIN, +1
    dx = 0.0               # current x offset from home, metres (+ = toward you)
    neutral = None         # hand size that means "right distance"
    size = None
    paused = homing = False
    fist_since = None
    last_seen = time.monotonic()
    seq, fps, t_prev = -1, 0.0, time.monotonic()

    try:
        while motors.running:
            seq, frame = cam.read(seq)
            frame = frame.copy()
            feat = tracker.process(frame)
            now = time.monotonic()
            dt = min(max(now - t_prev, 1e-3), 0.1)
            fps, t_prev = 0.9 * fps + 0.1 / dt, now
            status = "PAUSED" if paused else "following"
            err = 0.0

            # fist held -> home; stay there until an open hand is seen
            fist = feat is not None and is_fist(feat.landmarks)
            fist_since = (fist_since or now) if fist else None
            if not paused and not homing and fist_since and now - fist_since >= FIST_HOLD_S:
                homing, dx = True, 0.0
                motors.max_speed = HOMING_SPEED_DEG_S
                print("fist -> home (open your hand to resume)")
            if homing:
                if feat is not None and not fist and motors.at_goal():
                    homing = False
                    motors.max_speed = MAX_SPEED_DEG_S
                    size_f.reset()
                    print("hand open -> following")
                else:
                    status = "HOME (fist) - open hand to resume"

            if feat is not None:
                last_seen = now
                size = size_f(feat.size, now)
                if neutral is None:
                    neutral = size
                    print(f"neutral hand size set: {neutral:.3f} (press c to re-set)")
                err = math.log(neutral / max(size, 1e-4))  # > 0: hand looks smaller = further away
                if not paused and not homing:
                    e = 0.0 if abs(err) < DEADBAND else err - math.copysign(DEADBAND, err)
                    v = max(-MAX_X_SPEED, min(MAX_X_SPEED, direction * gain * e))
                    dx = max(X_MIN, min(X_MAX, dx + v * dt))
            else:
                size_f.reset()
                size = None
                if not paused and not homing:
                    if now - last_seen > LOST_HOLD_S:
                        status = "lost hand -> going home"
                        step = RETURN_X_SPEED * dt
                        dx = max(dx - step, 0.0) if dx > 0 else min(dx + step, 0.0)
                    else:
                        status = "lost hand -> holding"

            if not paused:
                motors.set_goal(kin.pose(dx))

            # ---- display ----
            draw_overlay(frame, feat, fps)
            h = frame.shape[0]
            lines = [
                f"{'LIVE' if robot else 'DRY RUN'} | {status} | gain {gain:.2f} | dir {direction:+d}",
                f"x {dx * 100:+5.1f} cm  [{X_MIN * 100:+.0f}..{X_MAX * 100:+.0f}]   size {size or 0:.3f}"
                f"  neutral {neutral or 0:.3f}  err {err:+.2f}",
            ]
            for i, text in enumerate(lines):
                y = h - 40 + 20 * i
                cv2.putText(frame, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
                cv2.putText(frame, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
            bar_x = int((dx - X_MIN) / (X_MAX - X_MIN) * (frame.shape[1] - 20)) + 10
            cv2.line(frame, (10, 12), (frame.shape[1] - 10, 12), (200, 200, 200), 2)
            cv2.circle(frame, (bar_x, 12), 6, (0, 255, 255), -1)
            cv2.imshow("cobra-x", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            elif key == ord(" "):
                paused = not paused
            elif key == ord("c") and size is not None:
                neutral = size
                print(f"neutral hand size set: {neutral:.3f}")
            elif key in (ord("+"), ord("=")):
                gain = min(gain * 1.25, 2.0)
                print(f"gain {gain:.2f}")
            elif key in (ord("-"), ord("_")):
                gain = max(gain / 1.25, 0.02)
                print(f"gain {gain:.2f}")
            elif key == ord("d"):
                direction = -direction
                print(f"direction flipped -> {direction:+d}")

        if motors.error is not None:
            print(f"Motor loop stopped with an error: {motors.error!r}")
    finally:
        cam.release()
        tracker.close()
        cv2.destroyAllWindows()
        if robot is not None:
            finish_live(robot, motors, home)
        else:
            motors.stop()


if __name__ == "__main__":
    main()
