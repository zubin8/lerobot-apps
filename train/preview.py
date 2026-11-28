"""Live camera window shown while #trainrecord / #trainrun use the arm.

LeRobot owns the camera during recording, so frames are tapped from the follower's observations (inside the
recording process) and shown by a separate process - a slow or closed window can never disturb the recording.
The window shows whether a take is being recorded or it is reset time, with a timer. While recording, the
n / r / q (and Esc) keys work in this window too (same as in the terminal).
"""

import multiprocessing as mp
import queue
import time

import cv2
import numpy as np

TITLE = "Robot camera"


def _window(frames: mp.Queue, keys: mp.Queue, detect: bool = False):
    detector = None
    if detect:
        try:
            from common.detect import Detector
            detector = Detector()
        except Exception as e:     # noqa: BLE001 - the window must work without detection
            print(f"object detection not available: {e}", flush=True)
    cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(TITLE, 480 + 853, 640 + 60)       # wrist (480x640) + overhead scaled to 640 high
    last = img = None
    while True:
        try:
            item = frames.get(timeout=0.05)
            if item is None:
                break
            last = item
            imgs = [cv2.cvtColor(i, cv2.COLOR_RGB2BGR) for i in item[0]]     # new frame: convert + detect once
            if detector is not None:
                for i in imgs:
                    detector.draw(i)
            h = max(i.shape[0] for i in imgs)                   # side by side, scaled to the same height
            img = np.hstack([i if i.shape[0] == h else cv2.resize(i, (round(i.shape[1] * h / i.shape[0]), h))
                             for i in imgs])
        except queue.Empty:
            pass
        if last is not None:
            _, phase, secs, total, help_text = last
            bar = np.zeros((60, img.shape[1], 3), np.uint8)
            if phase == "rec":
                cv2.circle(bar, (18, 20), 9, (0, 0, 255), -1)
                txt, col = f"RECORDING  {secs:4.1f} s  - SPACE when done", (80, 80, 255)
            elif phase == "reset":
                txt, col = "RESET - put it back, SPACE = to start", (80, 220, 255)
            elif phase == "ready":
                txt, col = "AT START (held) - SPACE to record", (80, 255, 80)
            elif phase == "start":
                txt, col = "MOVING TO START - hands off the leader", (255, 200, 80)
            else:
                txt, col = f"MODEL DRIVING  {secs:4.1f} s", (120, 255, 120)
            cv2.putText(bar, txt, (34 if phase == "rec" else 8, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
            cv2.putText(bar, help_text, (8, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (200, 200, 200), 1)
            cv2.imshow(TITLE, np.vstack([img, bar]))
        k = cv2.waitKey(1) & 0xFF
        if k in (ord("n"), ord("r"), ord("q"), 27, 32):         # 27 = Esc, 32 = Space
            keys.put({27: "q", 32: "n"}.get(k, chr(k)))
        try:
            if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:    # closed by the user: reopen on next frame
                cv2.namedWindow(TITLE, cv2.WINDOW_NORMAL)
        except cv2.error:
            pass
    cv2.destroyAllWindows()


class Preview:
    def __init__(self, help_text: str, detect: bool = False):
        ctx = mp.get_context("spawn")
        self.frames, self.keys = ctx.Queue(maxsize=2), ctx.Queue()
        self.proc = ctx.Process(target=_window, args=(self.frames, self.keys, detect), daemon=True)
        self.proc.start()
        self.help = help_text
        self.phase, self.t0, self.total = "drive", time.time(), 0.0

    def set_phase(self, phase: str, total: float):
        self.phase, self.t0, self.total = phase, time.time(), float(total or 0)

    def show(self, rgb_list):
        try:
            self.frames.put_nowait((rgb_list, self.phase, time.time() - self.t0, self.total, self.help))
        except queue.Full:
            pass                      # window is behind: drop this frame

    def pressed(self) -> list[str]:
        out = []
        while True:
            try:
                out.append(self.keys.get_nowait())
            except queue.Empty:
                return out

    def close(self):
        try:
            self.frames.put(None, timeout=1)
        except Exception:     # noqa: BLE001
            pass
        self.frames.cancel_join_thread()
        self.proc.join(2)
        if self.proc.is_alive():
            self.proc.terminate()


def attach(help_text: str, record_module=None, detect: bool = False):
    """Patch LeRobot so every follower observation is shown in the camera window. With record_module
    (lerobot.scripts.lerobot_record) also show RECORDING / RESET and accept n/r/q keys in the window."""
    from lerobot.robots.so_follower import so_follower

    pv = Preview(help_text, detect)
    state = {"events": None}
    orig_obs = so_follower.SOFollower.get_observation

    def get_observation(self):
        obs = orig_obs(self)
        imgs = [obs[k] for k in ("wrist", "overhead") if obs.get(k) is not None]
        if imgs:
            pv.show(imgs)
        ev = state["events"]
        if ev is not None:
            from lerobot.utils.keyboard_input import apply_recording_control
            for k in pv.pressed():
                apply_recording_control({"n": "right", "r": "left", "q": "esc"}[k], ev)
        return obs
    so_follower.SOFollower.get_observation = get_observation

    if record_module is not None:
        orig_listener, orig_loop = record_module.init_keyboard_listener, record_module.record_loop

        def init_keyboard_listener():
            listener, events = orig_listener()
            state["events"] = events
            return listener, events

        def record_loop(*a, **kw):
            pv.set_phase("rec" if kw.get("dataset") is not None else "reset", kw.get("control_time_s"))
            return orig_loop(*a, **kw)
        record_module.init_keyboard_listener = init_keyboard_listener
        record_module.record_loop = record_loop
    return pv
