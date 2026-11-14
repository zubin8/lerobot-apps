# lerobot-apps

Small apps built on top of [LeRobot](https://github.com/huggingface/lerobot) for an SO-101 follower and leader arm with a wrist camera.

LeRobot itself is **not** part of this repo. The apps run inside an existing LeRobot install (here `~/lerobot/.venv`).

## Apps

| App | What it does |
|---|---|
| [`hand_follow/`](hand_follow/) | **Cobra**: the arm watches your hand through its wrist camera and follows it |
| [`scripts/teleop.sh`](scripts/teleop.sh) | Leader → follower teleoperation with this setup's ports |

## Layout

```
common/hardware.py   ports, camera, robot IDs: the one place to change hardware settings
hand_follow/         cobra hand-following app
scripts/             shell helpers
```

## Setup

```bash
source ~/lerobot/.venv/bin/activate
uv pip install mediapipe
# mediapipe adds a second OpenCV build next to LeRobot's; keep a single GUI-capable one:
uv pip uninstall opencv-python-headless opencv-contrib-python
uv pip install "opencv-contrib-python==4.13.0.92"
```

Then set your ports and camera in `common/hardware.py`, and follow each app's README.

## Running apps

Run apps as modules **from the repo root**, so `common/` can be imported:

```bash
cd ~/lerobot-apps
python -m hand_follow.follow --live
```
