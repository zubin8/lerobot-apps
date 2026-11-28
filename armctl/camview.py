"""Live camera window (#cameraview): the world camera and the wrist camera side by side, whichever are plugged in.
Only the cameras - the arms are not touched.

Keys (click the window first):
  Tab    pick which camera f / r change (it gets a green frame)
  f      flip that picture 180 degrees
  r      turn that picture 90 degrees clockwise
  q/Esc  close
Every change is saved at once (common/camera_settings.json) and used by all apps from their next start:
training recordings, model tests, hand tracking. A camera can only be used by one program at a time.
"""

import sys
import time

import cv2
import numpy as np

from common.hardware import CAMERAS, camera_present, camera_rotate, save_camera_rotate

TITLE = "Cameras (live)"
ROT = {0: None, 90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
CAMERA_USERS = r"^\S*python[0-9.]* -m (train[.]session (record|test|_rollout)|hand_follow[.]|pick[.])"
HEIGHT = 480


def main():
    from armctl.common import pids
    if pids(CAMERA_USERS):
        sys.exit("The cameras are in use by a recording / model test / hand tracking. Stop that first.")
    names = [n for n in CAMERAS if camera_present(n)]
    if not names:
        sys.exit("No camera is plugged in (world: Logitech BRIO, wrist: USB HD camera).")
    from hand_follow.tracker import open_camera
    caps = {n: open_camera(CAMERAS[n][0]) for n in names}
    rotate = {n: camera_rotate(n) for n in names}
    last = {n: np.zeros((HEIGHT, 640, 3), np.uint8) for n in names}
    sel, saved_at = 0, 0.0
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    sized = False
    try:
        while True:
            tiles = []
            for k, n in enumerate(names):
                ok, frame = caps[n].read()
                if ok:
                    if ROT[rotate[n]] is not None:
                        frame = cv2.rotate(frame, ROT[rotate[n]])
                    h, w = frame.shape[:2]
                    last[n] = cv2.resize(frame, (round(w * HEIGHT / h), HEIGHT))
                tile = last[n].copy()
                h, w = tile.shape[:2]
                cv2.rectangle(tile, (0, 0), (w, 30), (0, 0, 0), -1)
                cv2.putText(tile, f"{n}  {rotate[n]} deg", (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (80, 255, 80), 2)
                if k == sel and len(names) > 1:
                    cv2.rectangle(tile, (1, 1), (w - 2, h - 2), (0, 255, 0), 3)
                tiles.append(tile)
            img = np.hstack(tiles)
            bar = np.zeros((40, img.shape[1], 3), np.uint8)
            msg = ("Tab pick camera   " if len(names) > 1 else "") + "f flip 180   r turn 90   q close"
            if time.time() - saved_at < 2:
                msg += "      SAVED"
            cv2.putText(bar, msg, (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 1)
            img = np.vstack([img, bar])
            if not sized:
                cv2.resizeWindow(TITLE, img.shape[1], img.shape[0])
                sized = True
            cv2.imshow(TITLE, img)
            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            if k == 9:                                      # Tab
                sel = (sel + 1) % len(names)
            if k in (ord("f"), ord("r")):
                n = names[sel]
                rotate[n] = (rotate[n] + (180 if k == ord("f") else 90)) % 360
                save_camera_rotate(n, rotate[n])
                saved_at = time.time()
                print(f"{n} camera rotation saved: {rotate[n]}", flush=True)
            if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:    # closed with the X
                break
    finally:
        for c in caps.values():
            c.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
