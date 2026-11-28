"""Live wrist-camera window (#cameraview). Only the camera - the arms are not touched.

Keys (click the window first):
  f      flip the picture 180 degrees
  r      turn the picture 90 degrees clockwise
  q/Esc  close
Every change is saved at once (common/camera_settings.json) and used by all apps from their next start:
training recordings, model tests, hand tracking. The camera can only be used by one program at a time.
"""

import json
import sys
import time

import cv2

from common.hardware import CAMERA_SETTINGS, WRIST_CAM, WRIST_CAM_ROTATE

TITLE = "Wrist camera (live)"
ROT = {0: None, 90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
CAMERA_USERS = r"^\S*python[0-9.]* -m (train[.]session (record|test|_rollout)|hand_follow[.]|pick[.])"


def main():
    from armctl.common import pids
    if pids(CAMERA_USERS):
        sys.exit("The camera is in use by a recording / model test / hand tracking. Stop that first.")
    from hand_follow.tracker import open_camera
    cap = open_camera(WRIST_CAM)
    rotate = WRIST_CAM_ROTATE
    saved_at = 0.0
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(TITLE, 480, 640)
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                time.sleep(0.02)
                continue
            if ROT[rotate] is not None:
                frame = cv2.rotate(frame, ROT[rotate])
            h, w = frame.shape[:2]
            cv2.rectangle(frame, (0, h - 52), (w, h), (0, 0, 0), -1)
            msg = f"rotation {rotate} deg" + ("   SAVED" if time.time() - saved_at < 2 else "")
            cv2.putText(frame, msg, (8, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (80, 255, 80), 2)
            cv2.putText(frame, "f flip 180   r turn 90   q close", (8, h - 9), cv2.FONT_HERSHEY_SIMPLEX, 0.5,
                        (220, 220, 220), 1)
            cv2.imshow(TITLE, frame)
            k = cv2.waitKey(1) & 0xFF
            if k in (ord("q"), 27):
                break
            if k in (ord("f"), ord("r")):
                rotate = (rotate + (180 if k == ord("f") else 90)) % 360
                CAMERA_SETTINGS.write_text(json.dumps({"rotate": rotate}))
                saved_at = time.time()
                print(f"camera rotation saved: {rotate}", flush=True)
            if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:    # closed with the X
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
