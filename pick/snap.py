"""python -m pick.snap name -> saves an upright wrist-camera frame to the scratchpad dir given by $SNAPDIR."""
import os, sys, cv2
from common.hardware import WRIST_CAM, WRIST_CAM_ROTATE
cap = cv2.VideoCapture(WRIST_CAM, cv2.CAP_V4L2)
for _ in range(12): ok, f = cap.read()
rot = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}.get(WRIST_CAM_ROTATE)
f = cv2.rotate(f, rot) if rot is not None else f
p = os.path.join(os.environ["SNAPDIR"], sys.argv[1] + ".jpg"); cv2.imwrite(p, f); print(p)
