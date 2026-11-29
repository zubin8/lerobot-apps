# lerobot-apps

Small apps built on top of [LeRobot](https://github.com/huggingface/lerobot) for an SO-101 follower and leader arm, with a fixed overhead ("world") camera and an optional wrist camera.

LeRobot itself is **not** part of this repo; uv installs it as a pinned dependency.

## Apps

| App | What it does |
|---|---|
| [`armctl/`](armctl/) | The `#` commands typed in Claude Code, and a clickable panel for them: leader control, fold, go limp, camera window |
| [`train/`](train/) | Teach the arm desk tasks: record takes with the leader, review them, train a model, test it |
| [`recorder/`](recorder/) | Record the leader's movements and replay them on the follower |
| [`hand_follow/`](hand_follow/) | **Cobra**: the arm watches your hand through its wrist camera and follows it |
| [`pick/`](pick/) | Inverse kinematics and slow, table-clearance-checked moves for pick and place |
| [`poses/`](poses/) | Hold the arm upright; leader → follower teleoperation with a slow start |
| [`scripts/teleop.sh`](scripts/teleop.sh) | LeRobot's own leader → follower teleoperation with this setup's ports |

Shared settings are in [`common/hardware.py`](common/hardware.py): ports, cameras and robot IDs. It is the one place to change them.

## Setup

Install [uv](https://docs.astral.sh/uv/), then from the repo root:

```bash
uv sync
```

That builds `.venv` with the exact versions in `uv.lock`: Python 3.12, LeRobot, PyTorch, MediaPipe and a single GUI-capable OpenCV. Run things with `uv run python ...`; a plain terminal has no `python` command.

Then set your ports and cameras in `common/hardware.py`, and follow each app's README if it has one.

The panel and the recordings window run on the system Python and need GTK 3 for Python. The apps also use `ffmpeg` / `ffplay`, `gnome-terminal`, `spd-say` (voice prompts) and `jq`.

## Running apps

Run apps as modules **from the repo root**, so `common/` can be imported:

```bash
cd ~/lerobot-apps
uv run python -m hand_follow.follow              # dry run: the arm does not move
uv run python -m recorder.app                    # record & replay (the arm moves!)
uv run python -m pick.ik 0.2 0 0.05              # joint angles for a tip position (x y z in metres); no hardware needed
```

Only one program can use the arms, or a camera, at a time.

## # commands

Typing a command such as `#foldON` as a message in Claude Code runs it directly. A `UserPromptSubmit` hook in the user's Claude Code settings (not part of this repo) passes the message to `armctl/hook.py`.

| Command | What it does |
|---|---|
| `#showallcommands` | List every command, what is running, and open the clickable panel |
| `#leaderON` / `#leaderOFF` | Drive the follower with the leader / freeze it in place |
| `#foldON`, `#setfoldON` | Fold the follower / save its current position as the fold pose |
| `#limp` | Stop every arm program and make the follower limp (support it) |
| `#recordingON` / `#recordingOFF` | Open / close record & replay |
| `#cameraview` / `#cameraOFF` | Live pictures from the cameras; rotation set here applies to every app |
| `#runsequence`, `#rename` | Run several commands in a row / rename a command |

Names can be changed with `#rename`; `#showallcommands` shows the current ones.

## Teaching a task

1. `#tasknew Pen in cup | Put the pen in the cup | world+wrist` creates a task and makes it active. Choose the cameras carefully: a task's dataset cannot change cameras later. `#tasks` lists tasks and `#taskuse <name>` switches.
2. `#trainrecord`: do the task with the leader, once per take (aim for 50 takes). Both arms move to the fold pose before each take.
3. `#trainvideos`: watch the takes and delete bad ones. Videos are also in `~/Videos/Robot training`.
4. `#trainmodel`: train an ACT model, about 1.5 hours on this GPU. `#trainpause` freezes and resumes it.
5. `#trainrun`: the newest model drives the follower for 5 tries. Keep a hand near the arm.

`#trainstop` stops any of these gently. Datasets and models stay on this computer. The world camera must not move between recording and running a model.
