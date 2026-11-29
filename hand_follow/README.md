# Cobra: SO-101 arm that follows your hand

The follower arm watches your hand through its wrist camera and follows it, like a cobra following a snake charmer. MediaPipe Hands tracks 21 hand landmarks, and a 100 Hz motor thread glides the joints between camera frames.

There are two apps:

| | `follow.py` | `track.py` |
|---|---|---|
| Follows | distance only: moves toward / away from you | every direction, plus wrist roll and pinch |
| Dry run | yes (the default; `--live` moves the arm) | **no, it always moves the arm** |
| Camera calibration | not needed | needed (`--calibrate`) |
| After quitting | goes home, then the motors are released when you press Enter | goes to its start pose and holds it (motors on) |

`follow_original.py` is the first version, kept for reference.

## Setup

Do the repo-level setup in the [main README](../README.md) first, then run:

```bash
hand_follow/download_model.sh
```

## Run (from the repo root)

```bash
cd ~/lerobot-apps
uv run python -m hand_follow.vision_test          # camera + tracking only (r = rotate, q = quit)
uv run python -m hand_follow.follow               # dry run: shows what the arm would do, never moves it
uv run python -m hand_follow.follow --live        # arm moves!
uv run python -m hand_follow.track --calibrate    # arm moves! calibrate the camera, then follow
uv run python -m hand_follow.track                # arm moves! follow with the saved calibration
```

When the arm moves, it first glides **slowly** to its home or start pose after you press Enter. Clear the space around it.

## `follow.py`: distance only

The arm keeps a constant distance to your hand. Height, pitch, pan, wrist roll and gripper stay fixed. The neutral distance is set the first time your hand appears.

If it loses your hand, it holds for 1.5 s and then drifts home. Hold a closed **fist** for about 0.7 s and the arm goes home and waits there until you open your hand.

| Key (click the window first) | Action |
|---|---|
| `q` | quit |
| `space` | pause / resume |
| `c` | current hand distance = neutral |
| `+` / `-` | more / less responsive |
| `d` | flip direction |

Flags: `--motor-p 24` (stiffer joints), `--camera`, `--rotate {0,90,180,270}`, `--gpu`.

## `track.py`: full tracking

| Your hand | Arm |
|---|---|
| left / right / up / down | `shoulder_pan` and `wrist_flex` turn to keep it centered |
| closer than 25 cm / further than 35 cm | backs away / comes toward you; holds its distance in between |
| wrist rotation | `wrist_roll` turns the claw to match |
| pinch thumb + index | the claw closes in proportion |

Every command is checked with the SO-101 URDF so the tip and camera stay above the table. If it loses your hand, it holds still.

| Key (click the window first) | Action |
|---|---|
| `q` | quit |
| `space` | pause / resume |
| `m` | "my hand is 30 cm from the camera now": calibrates distance |
| `+` / `-` | more / less responsive |
| `[` / `]` | fine-tune what counts as an upright hand |
| `r` | re-run the camera calibration |

Calibration makes small moves for about 15 s. Keep still, with your hands out of view. It is saved in `camera_calib.json`.

## Other files

| File | |
|---|---|
| `arm.py` | home pose, connection, the 100 Hz motor loop, x-only motion |
| `kinematics.py` | forward kinematics and x-motion IK from the URDF (prints sanity numbers when run; no hardware needed) |
| `tracker.py` | camera thread, MediaPipe hand tracking, One Euro filter, overlay drawing |
| `calibrate.py` | the camera calibration used by `track.py` |
| `jog_x.py` | steps the arm along x without a camera, to check the kinematics (**arm moves**) |
| `record_home.py` | prints the limp arm's pose (never changes torque) |
| `download_model.sh` | fetches the hand model into `models/` (not stored in git) |

To change the home pose, pose the limp arm by hand with the camera looking toward you, run `uv run python -m hand_follow.record_home`, and paste the printed line over `HOME_POSE` in `arm.py`.
