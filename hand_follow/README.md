# Cobra: SO-101 arm that follows your hand

The follower arm watches your hand through its wrist camera and follows it, like a cobra following a snake charmer.

| Your hand | Arm |
|---|---|
| left / right | `shoulder_pan` turns to face it |
| up / down | `wrist_flex` tilts the "head" |
| tilt | `wrist_roll` twists to match |
| further / closer | `shoulder_lift` + `elbow_flex` mirror you (lean back, it leans back) |
| pinch thumb + index | `gripper` closes |

MediaPipe Hands tracks 21 hand landmarks at 30 fps. Pan, tilt and roll are visually servoed to keep the hand centered and upright in the wrist-camera image. Reach maps directly to hand distance, which keeps it stable. A 100 Hz motor thread glides the joints between camera frames.

## Files

| File | |
|---|---|
| `tracker.py` | camera thread, MediaPipe hand tracking, One Euro filter, overlay drawing |
| `follow.py` | the app: control loops, tuning knobs at the top |
| `vision_test.py` | camera + tracking only, for checking the camera |
| `download_model.sh` | fetches the hand model into `models/` (not stored in git) |

## Setup

Do the repo-level setup in the [main README](../README.md) first, then run:

```bash
hand_follow/download_model.sh
```

## Run (from the repo root)

```bash
cd ~/lerobot-apps && source ~/lerobot/.venv/bin/activate
python -m hand_follow.vision_test                    # camera + tracking only (r = rotate, q = quit)
python -m hand_follow.follow                         # dry run: shows what the arm would do, never moves it
python -m hand_follow.follow --live --gain-scale 0.5 # arm moves!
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
