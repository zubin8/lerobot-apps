"""Hardware settings shared by every app. Change them here, not in the apps.

Find your devices with:  ls /dev/serial/by-id/ /dev/v4l/by-id/
The by-id paths stay the same even if USB devices are plugged in a different order.
"""

# SO-101 arms (calibration files live in ~/.cache/huggingface/lerobot/calibration/)
FOLLOWER_PORT = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC430756-if00"
FOLLOWER_ID = "my_follower"
LEADER_PORT = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC432362-if00"
LEADER_ID = "my_leader"

# World camera: Logitech BRIO fixed overhead, always on. It must not move between recording and running a model.
WORLD_CAM = "/dev/v4l/by-id/usb-046d_BRIO_4K_Stream_Edition_FD6910A5-video-index0"
# Wrist camera on the follower (optional - each task in train/tasks.json says whether it uses it)
WRIST_CAM = "/dev/v4l/by-id/usb-Generic_USB_HD_Camera_200910120001-video-index0"
# Degrees clockwise applied to the raw image, used by EVERY app (recording, training, hand tracking...).
# Set them from the live camera window (#cameraview: Tab picks a camera, f = flip 180, r = turn 90);
# they are saved in camera_settings.json ("rotate" = wrist, "world_rotate" = world).
import json as _json
import os as _os
from pathlib import Path as _Path

CAMERA_SETTINGS = _Path(__file__).resolve().parent / "camera_settings.json"


def _load_settings() -> dict:
    try:
        return _json.loads(CAMERA_SETTINGS.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _rot(key, default):
    try:
        return int(_load_settings()[key]) % 360
    except (KeyError, ValueError, TypeError):
        return default


WRIST_CAM_ROTATE = _rot("rotate", 90)        # 90 = value before the camera window existed
WORLD_CAM_ROTATE = _rot("world_rotate", 0)

# name -> (device, settings key, default rotation). The names are the camera keys stored in the datasets.
CAMERAS = {"world": (WORLD_CAM, "world_rotate", 0), "wrist": (WRIST_CAM, "rotate", 90)}


def camera_rotate(name: str) -> int:
    _, key, default = CAMERAS[name]
    return _rot(key, default)


def save_camera_rotate(name: str, degrees: int):
    s = _load_settings()
    s[CAMERAS[name][1]] = int(degrees) % 360
    CAMERA_SETTINGS.write_text(_json.dumps(s))


def camera_present(name_or_path: str) -> bool:
    path = CAMERAS[name_or_path][0] if name_or_path in CAMERAS else name_or_path
    return _os.path.exists(path)
