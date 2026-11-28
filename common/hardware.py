"""Hardware settings shared by every app. Change them here, not in the apps.

Find your devices with:  ls /dev/serial/by-id/ /dev/v4l/by-id/
The by-id paths stay the same even if USB devices are plugged in a different order.
"""

# SO-101 arms (calibration files live in ~/.cache/huggingface/lerobot/calibration/)
FOLLOWER_PORT = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC430756-if00"
FOLLOWER_ID = "my_follower"
LEADER_PORT = "/dev/serial/by-id/usb-1a86_USB_Single_Serial_5CBC432362-if00"
LEADER_ID = "my_leader"

# Wrist camera on the follower
WRIST_CAM = "/dev/v4l/by-id/usb-Generic_USB_HD_Camera_200910120001-video-index0"
# Overhead camera: Logitech BRIO above the table, looking down at the arm, objects and box
OVERHEAD_CAM = "/dev/v4l/by-id/usb-046d_BRIO_4K_Stream_Edition_FD6910A5-video-index0"
# Degrees clockwise applied to the raw image, used by EVERY app (recording, training, hand tracking...).
# Set it from the live camera window (#cameraview: f = flip 180, r = turn 90); it is saved in camera_settings.json.
import json as _json
from pathlib import Path as _Path

CAMERA_SETTINGS = _Path(__file__).resolve().parent / "camera_settings.json"
try:
    _settings = _json.loads(CAMERA_SETTINGS.read_text())
except (FileNotFoundError, ValueError):
    _settings = {}
try:
    WRIST_CAM_ROTATE = int(_settings["rotate"]) % 360
except (KeyError, ValueError, TypeError):
    WRIST_CAM_ROTATE = 90        # value before the camera window existed
try:
    OVERHEAD_CAM_ROTATE = int(_settings["overhead_rotate"]) % 360
except (KeyError, ValueError, TypeError):
    OVERHEAD_CAM_ROTATE = 0
