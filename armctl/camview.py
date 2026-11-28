"""Live camera window (#cameraview): the wrist camera and the overhead camera side by side.
Only the cameras - the arms are not touched.

Keys (click the window first):
  d      object detection on / off (boxes with their score, see common/detect.py)
  + / -  show only surer boxes / also less sure ones (minimum score, in steps of 0.05)
  Tab    pick which camera f and r apply to (the picked one has a green frame)
  f      flip the picked camera 180 degrees
  r      turn the picked camera 90 degrees clockwise
  q/Esc  close
Every change is saved at once (common/camera_settings.json) and used by all apps from their next start.
The wrist rotation is used by training recordings, model tests and hand tracking.
A camera can only be used by one program at a time. If the overhead camera is unplugged, only the wrist shows.
"""

import json
import sys
import time

import cv2
import numpy as np

from common.hardware import CAMERA_SETTINGS, OVERHEAD_CAM, OVERHEAD_CAM_ROTATE, WRIST_CAM, WRIST_CAM_ROTATE

TITLE = "Cameras (live)"
PANE_H = 640                                     # every picture is scaled to this height
CAMERA_USERS = r"^\S*python[0-9.]* -m (train[.]session (record|test|_rollout)|hand_follow[.]|pick[.])"
GREEN, GREY, WHITE = (80, 255, 80), (90, 90, 90), (220, 220, 220)


class Cam:
    def __init__(self, label, device, rotate, key):
        from hand_follow.tracker import LatestFrameCamera
        self.label, self.device, self.rotate, self.key = label, device, rotate, key
        self.src = LatestFrameCamera(device, rotate=0)     # rotation applied here, so it can change live

    def frame(self):
        try:
            _, f = self.src.read(timeout=0.5)
        except RuntimeError:
            return None
        rot = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
        return cv2.rotate(f, rot[self.rotate]) if self.rotate in rot else f


def pane(cam, picked, saved, detector=None):
    f = cam.frame()
    if f is not None and detector is not None:
        f = f.copy()
        detector.draw(f)
    if f is None:
        f = np.zeros((PANE_H, PANE_H * 3 // 4, 3), np.uint8)
        cv2.putText(f, "no picture", (20, PANE_H // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.8, WHITE, 2)
    h, w = f.shape[:2]
    f = cv2.resize(f, (round(w * PANE_H / h), PANE_H))
    w = f.shape[1]
    cv2.rectangle(f, (0, 0), (w - 1, PANE_H - 1), GREEN if picked else GREY, 4)
    cv2.rectangle(f, (4, PANE_H - 34), (w - 5, PANE_H - 5), (0, 0, 0), -1)
    msg = f"{cam.label}   rotation {cam.rotate} deg" + ("   SAVED" if saved else "")
    cv2.putText(f, msg, (12, PANE_H - 13), cv2.FONT_HERSHEY_SIMPLEX, 0.6, GREEN if picked else WHITE, 2)
    return f


def save(cams):
    try:
        settings = json.loads(CAMERA_SETTINGS.read_text())
    except (FileNotFoundError, ValueError):
        settings = {}
    for c in cams:
        settings[c.key] = c.rotate
    CAMERA_SETTINGS.write_text(json.dumps(settings))


def main():
    from armctl.common import pids
    if pids(CAMERA_USERS):
        sys.exit("The camera is in use by a recording / model test / hand tracking. Stop that first.")
    cams = [Cam("Wrist", WRIST_CAM, WRIST_CAM_ROTATE, "rotate")]
    try:
        cams.append(Cam("Overhead", OVERHEAD_CAM, OVERHEAD_CAM_ROTATE, "overhead_rotate"))
    except RuntimeError as e:
        print(f"overhead camera not available, showing the wrist only: {e}", flush=True)
    picked, saved_at = 0, 0.0
    try:
        from common.detect import Detector
        detector = Detector()
    except Exception as e:     # noqa: BLE001 - the window must work without detection
        print(f"object detection not available: {e}", flush=True)
        detector = None
    detect_on = detector is not None
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    first = True
    try:
        while True:
            panes = [pane(c, i == picked, time.time() - saved_at < 2 and i == picked, detector if detect_on else None)
                     for i, c in enumerate(cams)]
            img = np.hstack(panes)
            bar = np.zeros((28, img.shape[1], 3), np.uint8)
            cv2.putText(bar, f"d detection {'ON' if detect_on else 'OFF'}" + (f" (min {detector.min_score:.2f}, +/-)" if detect_on else "") + "   Tab pick camera   f flip 180   r turn 90   q close", (10, 19),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, WHITE, 1)
            img = np.vstack([img, bar])
            if first:
                cv2.resizeWindow(TITLE, img.shape[1] * 3 // 4, img.shape[0] * 3 // 4)
                first = False
            cv2.imshow(TITLE, img)
            k = cv2.waitKey(30) & 0xFF                   # ~30 redraws a second, the cameras' own rate
            if k in (ord("q"), 27):
                break
            if k in (ord("+"), ord("="), ord("-")) and detector is not None:
                step = 0.05 if k != ord("-") else -0.05
                detector.min_score = round(min(0.95, max(0.05, detector.min_score + step)), 2)
            if k == ord("d") and detector is not None:
                detect_on = not detect_on
            if k == 9:                                   # Tab
                picked = (picked + 1) % len(cams)
            if k in (ord("f"), ord("r")):
                c = cams[picked]
                c.rotate = (c.rotate + (180 if k == ord("f") else 90)) % 360
                save(cams)
                saved_at = time.time()
                print(f"{c.label} camera rotation saved: {c.rotate}", flush=True)
            if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:    # closed with the X
                break
    finally:
        for c in cams:
            c.src.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
