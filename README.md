# Cobra: SO-101 arm that follows your hand

The LeRobot SO-101 follower arm watches your hand through its wrist camera and follows it, like a cobra following a snake charmer.

| Your hand | Arm |
|---|---|
| left / right | `shoulder_pan` turns to face it |
| up / down | `wrist_flex` tilts the "head" |
| tilt | `wrist_roll` twists to match |
| further / closer | `shoulder_lift` + `elbow_flex` mirror you (lean back, it leans back) |
| pinch thumb + index | `gripper` closes |

MediaPipe Hands tracks 21 hand landmarks at 30 fps. Pan, tilt and roll are visually servoed to keep the hand centered and upright in the wrist-camera image. Reach maps directly to hand distance, which keeps it stable. A 100 Hz motor thread glides the joints between camera frames.

## Setup

Inside a LeRobot environment (tested with `lerobot` 0.7.0, Python 3.12):

```bash
uv pip install mediapipe
# mediapipe pulls in a second OpenCV build; keep a single GUI-capable one:
uv pip uninstall opencv-python-headless opencv-contrib-python
uv pip install "opencv-contrib-python==4.13.0.92"

mkdir -p models
curl -L -o models/hand_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task
```

Edit `WRIST_CAM` in `tracker.py` and `FOLLOWER_PORT` in `follow.py` to match your devices
(`ls /dev/v4l/by-id/ /dev/serial/by-id/`). The follower must already be calibrated with `id=my_follower`.

## Run

```bash
python vision_test.py              # camera + hand tracking only (r = rotate image, q = quit)
python follow.py                   # dry run: shows what the arm would do, never moves it
python follow.py --live --gain-scale 0.5   # arm moves!
```

Before `--live`, pose the limp arm by hand so the camera looks toward you. That pose is home.
On quit the arm returns home, then asks you to support it before the motors are released.

### Keys (click the window first)

| Key | Action |
|---|---|
| `q` | quit |
| `space` | pause / resume |
| `c` | current hand distance = neutral |
| `+` / `-` | more / less responsive |
| `[` / `]` | weaker / stronger distance mirroring |
| `o` | wrist roll following on / off |
| `f` / `e` | flip wrist roll / elbow direction |

Other flags: `--motor-p 24` (stiffer joints), `--no-roll`, `--rotate {0,90,180,270}`, `--gpu`.
