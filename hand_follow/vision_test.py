"""Step 1: camera + hand tracking only. The robot is NOT touched.

Run from the repo root:  python -m hand_follow.vision_test [--rotate 90] [--gpu]
Keys: q = quit, r = cycle image rotation (pick the one where "up" in the image is up in the world)
"""

import argparse
import time

import cv2

from common.hardware import WRIST_CAM, WRIST_CAM_ROTATE
from hand_follow.follow import is_fist
from hand_follow.tracker import ROTATIONS, HandTracker, draw_overlay, open_camera


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", default=WRIST_CAM)
    ap.add_argument("--rotate", type=int, default=WRIST_CAM_ROTATE, choices=list(ROTATIONS))
    ap.add_argument("--gpu", action="store_true", help="try the MediaPipe GPU delegate")
    args = ap.parse_args()

    cap = open_camera(args.camera)
    tracker = HandTracker(use_gpu=args.gpu)
    rot_keys = list(ROTATIONS)
    rotate = args.rotate
    fps, t_prev = 0.0, time.monotonic()

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("camera read failed")
                break
            if ROTATIONS[rotate] is not None:
                frame = cv2.rotate(frame, ROTATIONS[rotate])

            feat = tracker.process(frame)

            now = time.monotonic()
            fps = 0.9 * fps + 0.1 * (1.0 / max(now - t_prev, 1e-6))
            t_prev = now

            draw_overlay(frame, feat, fps)
            if feat is not None:
                fist = is_fist(feat.landmarks)
                cv2.putText(frame, "FIST" if fist else "open hand", (frame.shape[1] - 140, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255) if fist else (0, 255, 0), 2)
            cv2.putText(frame, f"rotate {rotate}  (r to change, q to quit)", (10, frame.shape[0] - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 0), 1)
            cv2.imshow("hand follow - vision test", frame)

            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("r"):
                rotate = rot_keys[(rot_keys.index(rotate) + 1) % len(rot_keys)]
                print(f"rotate = {rotate}")
    finally:
        print(f"final rotate setting: --rotate {rotate}")
        cap.release()
        tracker.close()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
