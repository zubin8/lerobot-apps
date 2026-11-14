"""Hand tracking with MediaPipe: camera frames -> a few simple hand features.

Features (all normalized so they don't depend on camera resolution):
  ex, ey : hand-center offset from the image center, in [-1, 1] (+x right, +y down)
  size   : palm size (wrist -> middle-finger knuckle) as a fraction of image height
  roll   : hand tilt in degrees (0 = fingers pointing up)
  pinch  : thumb-tip <-> index-tip distance divided by palm size (~0.1 closed, ~1+ open)
"""

import math
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions
from mediapipe.tasks.python import vision

MODEL_PATH = Path(__file__).parent / "models" / "hand_landmarker.task"

# Stable path for the wrist camera (doesn't change if USB order changes).
WRIST_CAM = "/dev/v4l/by-id/usb-Generic_USB_HD_Camera_200910120001-video-index0"

ROTATIONS = {
    0: None,
    90: cv2.ROTATE_90_CLOCKWISE,
    180: cv2.ROTATE_180,
    270: cv2.ROTATE_90_COUNTERCLOCKWISE,
}

# Landmark indices (MediaPipe hand model)
WRIST, THUMB_TIP, INDEX_MCP, INDEX_TIP, MIDDLE_MCP, PINKY_MCP = 0, 4, 5, 8, 9, 17

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),          # thumb
    (0, 5), (5, 6), (6, 7), (7, 8),          # index
    (5, 9), (9, 10), (10, 11), (11, 12),     # middle
    (9, 13), (13, 14), (14, 15), (15, 16),   # ring
    (13, 17), (17, 18), (18, 19), (19, 20),  # pinky
    (0, 17),
]


@dataclass
class HandFeatures:
    ex: float
    ey: float
    size: float
    roll: float
    pinch: float
    landmarks: list  # list of (x_px, y_px)


def open_camera(device: str = WRIST_CAM, width: int = 640, height: int = 480, fps: int = 30):
    real = os.path.realpath(device)  # by-id symlink -> /dev/videoN
    cap = cv2.VideoCapture(real, cv2.CAP_V4L2)
    if not cap.isOpened():
        raise RuntimeError(
            f"Could not open camera {device} ({real}). Is another program (e.g. vision_test.py) still using it?"
        )
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    return cap


class LatestFrameCamera:
    """Reads the camera in a background thread and only keeps the newest frame.

    Without this, if processing is slower than the camera, frames queue up in the driver
    buffer and every frame we process is already several frames old (= laggy arm).
    """

    def __init__(self, device: str = WRIST_CAM, rotate: int = 0, **kw):
        self.cap = open_camera(device, **kw)
        # No CAP_PROP_BUFFERSIZE=1: it halves the frame rate on this camera, and the
        # thread below drains frames continuously anyway, so they never go stale.
        self.rot = ROTATIONS[rotate]
        self._frame = None
        self._seq = 0
        self._cond = threading.Condition()
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self):
        while self._running:
            ok, frame = self.cap.read()
            if not ok:
                continue
            if self.rot is not None:
                frame = cv2.rotate(frame, self.rot)
            with self._cond:
                self._frame = frame
                self._seq += 1
                self._cond.notify_all()

    def read(self, last_seq: int = -1, timeout: float = 1.0):
        """Block until a frame newer than last_seq exists; return (seq, frame)."""
        with self._cond:
            ready = lambda: self._frame is not None and self._seq > last_seq  # noqa: E731
            if not self._cond.wait_for(ready, timeout=timeout):
                raise RuntimeError("camera stopped delivering frames")
            return self._seq, self._frame

    def release(self):
        self._running = False
        self._thread.join(timeout=1.0)
        self.cap.release()


class OneEuro:
    """One Euro filter: heavy smoothing when the signal is slow, little lag when it moves fast."""

    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.5, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x: float, t: float) -> float:
        if self.x is None:
            self.x, self.dx, self.t = x, 0.0, t
            return x
        dt = max(t - self.t, 1e-3)
        self.t = t
        dx = (x - self.x) / dt
        self.dx += self._alpha(self.d_cutoff, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        self.x += self._alpha(cutoff, dt) * (x - self.x)
        return self.x

    def reset(self):
        self.x = self.dx = self.t = None


class HandTracker:
    def __init__(self, use_gpu: bool = False, min_conf: float = 0.5):
        delegate = BaseOptions.Delegate.GPU if use_gpu else BaseOptions.Delegate.CPU
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(MODEL_PATH), delegate=delegate),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=1,
            min_hand_detection_confidence=min_conf,
            min_hand_presence_confidence=min_conf,
            min_tracking_confidence=min_conf,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self._t0 = time.monotonic()
        self._last_ts = -1

    def process(self, frame_bgr) -> HandFeatures | None:
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts = int((time.monotonic() - self._t0) * 1000)
        ts = max(ts, self._last_ts + 1)  # timestamps must strictly increase
        self._last_ts = ts
        result = self.landmarker.detect_for_video(image, ts)
        if not result.hand_landmarks:
            return None

        lm = result.hand_landmarks[0]
        pts = [(p.x * w, p.y * h) for p in lm]

        # Hand center = average of wrist and the knuckles (stable, ignores finger wiggle)
        idx = [WRIST, INDEX_MCP, MIDDLE_MCP, PINKY_MCP]
        cx = sum(pts[i][0] for i in idx) / len(idx)
        cy = sum(pts[i][1] for i in idx) / len(idx)
        ex = (cx - w / 2) / (w / 2)
        ey = (cy - h / 2) / (h / 2)

        palm = math.dist(pts[WRIST], pts[MIDDLE_MCP])
        size = palm / h

        dx = pts[MIDDLE_MCP][0] - pts[WRIST][0]
        dy = pts[MIDDLE_MCP][1] - pts[WRIST][1]
        roll = math.degrees(math.atan2(dx, -dy))  # 0 = pointing up, + = tilted right

        pinch = math.dist(pts[THUMB_TIP], pts[INDEX_TIP]) / max(palm, 1e-6)

        return HandFeatures(ex, ey, size, roll, pinch, pts)

    def close(self):
        self.landmarker.close()


def draw_overlay(frame, feat: HandFeatures | None, fps: float | None = None):
    h, w = frame.shape[:2]
    c = (w // 2, h // 2)
    cv2.drawMarker(frame, c, (200, 200, 200), cv2.MARKER_CROSS, 30, 1)

    if feat is not None:
        p = [(int(x), int(y)) for x, y in feat.landmarks]
        for a, b in HAND_CONNECTIONS:
            cv2.line(frame, p[a], p[b], (0, 255, 0), 2)
        for q in p:
            cv2.circle(frame, q, 3, (0, 0, 255), -1)
        hc = (int(c[0] + feat.ex * w / 2), int(c[1] + feat.ey * h / 2))
        cv2.arrowedLine(frame, c, hc, (255, 128, 0), 2, tipLength=0.1)
        lines = [
            f"ex {feat.ex:+.2f}  ey {feat.ey:+.2f}",
            f"size {feat.size:.2f}  roll {feat.roll:+.0f}deg",
            f"pinch {feat.pinch:.2f}",
        ]
    else:
        lines = ["no hand"]

    if fps is not None:
        lines.append(f"{fps:.0f} fps")
    for i, text in enumerate(lines):
        cv2.putText(frame, text, (10, 25 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 3)
        cv2.putText(frame, text, (10, 25 + 22 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    return frame
