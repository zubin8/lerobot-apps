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
WRIST_CAM_ROTATE = 270  # degrees clockwise needed to make the image upright
