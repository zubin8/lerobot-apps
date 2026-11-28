"""Hand-eye camera calibration for the wrist camera.

Nudges shoulder_pan, wrist_flex and wrist_roll by +/-STEP degrees (one at a time, slowly) and measures how the
camera image moves (ORB features + RANSAC similarity fit on the static scene). Result: for each joint, how many
image units the scene shifts per degree, and how many degrees the image rotates per degree of wrist_roll.
Saved to hand_follow/camera_calib.json; hand_follow/track.py uses it to know which way to turn for any hand
position. Keep your hands and body still (or out of view) while it runs, ~15 s.

    python -m hand_follow.calibrate          (normally run for you by: python -m hand_follow.track --calibrate)
"""

import json
import math
import time
from pathlib import Path

import cv2
import numpy as np

CALIB_FILE = Path(__file__).resolve().parent / "camera_calib.json"
STEP = 6.0           # degrees each way
SETTLE_S = 0.8
JOINTS = ("shoulder_pan", "wrist_flex", "wrist_roll")


def _motion(f0, f1):
    """Similarity transform f0 -> f1: (shift of the image center in normalized units ex/ey, rotation deg, inliers)."""
    g0, g1 = (cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in (f0, f1))
    orb = cv2.ORB_create(1500)
    k0, d0 = orb.detectAndCompute(g0, None)
    k1, d1 = orb.detectAndCompute(g1, None)
    if d0 is None or d1 is None:
        return None
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d0, d1)
    if len(matches) < 25:
        return None
    p0 = np.float32([k0[m.queryIdx].pt for m in matches])
    p1 = np.float32([k1[m.trainIdx].pt for m in matches])
    M, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC, ransacReprojThreshold=3.0)
    if M is None or inl.sum() < 20:
        return None
    h, w = g0.shape
    c = np.array([w / 2, h / 2, 1.0])
    d = M @ c - c[:2]
    return d[0] / (w / 2), d[1] / (h / 2), math.degrees(math.atan2(M[1, 0], M[0, 0])), int(inl.sum())


def fresh_frame(cam, seq):
    time.sleep(SETTLE_S)
    seq, _ = cam.read(seq)          # drop the frame that may have been exposed during motion
    seq, f = cam.read(seq)
    return seq, f.copy()


def calibrate(motors, cam, home: dict) -> dict:
    """motors: running MotorLoop already at `home`. Returns and saves the calibration."""
    seq = -1
    result = {"home": home, "step_deg": STEP, "joints": {}}
    for j in JOINTS:
        plus, minus = dict(home), dict(home)
        plus[j] += STEP
        minus[j] -= STEP
        motors.go_and_wait(plus, speed=20)
        seq, fa = fresh_frame(cam, seq)
        motors.go_and_wait(minus, speed=20)
        seq, fb = fresh_frame(cam, seq)
        motors.go_and_wait(home, speed=20)
        m = _motion(fb, fa)          # image motion for +2*STEP degrees of this joint
        if m is None:
            raise RuntimeError(f"calibration failed for {j}: not enough texture in view / something moved")
        dx, dy, rot, n = m
        result["joints"][j] = {"dex": dx / (2 * STEP), "dey": dy / (2 * STEP), "drot": rot / (2 * STEP),
                               "inliers": n}
        print(f"  {j:13s} per degree: image shift ({dx / (2 * STEP):+.4f}, {dy / (2 * STEP):+.4f})"
              f"  rotation {rot / (2 * STEP):+.3f} deg   [{n} matched points]")
    J = np.array([[result["joints"][j]["dex"] for j in ("shoulder_pan", "wrist_flex")],
                  [result["joints"][j]["dey"] for j in ("shoulder_pan", "wrist_flex")]])
    cond = np.linalg.cond(J)
    if cond > 20:
        raise RuntimeError(f"calibration looks wrong: pan and tilt move the image the same way (cond {cond:.0f})")
    if abs(result["joints"]["wrist_roll"]["drot"]) < 0.3:
        raise RuntimeError("calibration looks wrong: wrist_roll barely rotates the image")
    result["t"] = time.time()
    from common.hardware import WRIST_CAM_ROTATE
    result["rotate"] = WRIST_CAM_ROTATE
    prev = _read()
    for keep in ("hand_k", "roll_trim"):    # user settings survive a camera re-calibration
        if prev and keep in prev:
            result[keep] = prev[keep]
    CALIB_FILE.write_text(json.dumps(result, indent=1))
    print(f"Calibration saved to {CALIB_FILE}")
    return result


def _read():
    try:
        return json.loads(CALIB_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def load():
    """The saved calibration, or None if there is none or it was made with a different image rotation."""
    from common.hardware import WRIST_CAM_ROTATE
    c = _read()
    if c is None or c.get("rotate", 270) != WRIST_CAM_ROTATE:   # files from before this field were made at 270
        return None
    return c


if __name__ == "__main__":
    from common.hardware import WRIST_CAM, WRIST_CAM_ROTATE
    from hand_follow.arm import HOME_POSE, finish_live, start_live
    from hand_follow.tracker import LatestFrameCamera

    robot, motors = start_live(home=HOME_POSE)
    cam = LatestFrameCamera(WRIST_CAM, rotate=WRIST_CAM_ROTATE)
    try:
        print("Calibrating - keep still / out of view...")
        calibrate(motors, cam, HOME_POSE)
    finally:
        cam.release()
        finish_live(robot, motors)
