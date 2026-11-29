# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Apps for a physical SO-101 follower + leader arm, built on LeRobot 0.7. LeRobot is a pinned uv dependency, not part of this repo.

## Arm safety

**Ask before every command that moves an arm or changes motor torque**, unless the user's message explicitly asked for that specific motion. Approval for one motion does not cover the next. This includes:

- `armctl.cli` `fold` / `leader-on` / `leader-off` / `loose`, `armctl.teleop`, `recorder.app`
- `train.session record` / `test` / `_rollout` / `stop` (stop ends by folding the arm)
- `hand_follow.follow --live`, `hand_follow.track` (live with no flag), `hand_follow.calibrate`, `hand_follow.jog_x`
- `pick.jog_server`, `pick.go`, `poses.*`, `scripts/teleop.sh`, `scripts/recording_*.sh`, `scripts/train_launch.sh record|test`
- any arm command piped into `armctl.hook`, and killing a program that holds the arm

Safe without asking: the commands under "Hardware-free checks", and `hand_follow.follow` without `--live` (dry run; still opens the wrist camera).

Test anything that changes arm state with fakes (stubbed `subprocess`, stand-in programs), never with the real command: the user may be using the arms.

## Commands

uv project (`pyproject.toml`, `uv.lock`, Python 3.12). Run everything as modules from the repo root. There is no system `python`, only a `python3` without LeRobot. There is no linter config or test suite.

```bash
uv sync                       # build .venv from the lock
uv run python -m <module>
uv add <package>              # not `uv pip install`: the next sync would remove it
```

Hardware-free checks:

```bash
uv run python -m compileall -q armctl common hand_follow pick poses recorder train
uv run python -m train.tasks list
uv run python -m hand_follow.kinematics                  # FK / x-motion sanity numbers
uv run python -m pick.ik 0.2 0 0.05                      # IK only: x y z [pitch] [roll] [gripper]
echo '{"prompt":"#tasks"}' | uv run python -m armctl.hook                                  # dispatch one # command
echo '{"prompt":"#showallcommands"}' | ARMCTL_FROM_PANEL=1 uv run python -m armctl.hook    # without opening the panel
```

Test aids (env vars): `TRAIN_TASK=<slug>` runs one command on another task. `TRAIN_SANDBOX=<dir>` redirects the dataset, videos and take times (not models). `ARMCTL_PANEL_SNAPSHOT` makes the GTK windows save a PNG of themselves.

OpenCV: LeRobot asks for `opencv-python-headless`, which breaks GUI windows. The override in `pyproject.toml` leaves it out; keep it.

Launchers and child processes use `.venv/bin/python` directly (`common/env.py`), not `uv run`, so no wrapper process sits between a signal and the app. The `yolo-world-detection` branch still uses `~/lerobot/.venv` (it needs ultralytics), so leave that environment in place.

## Architecture

### # commands
The user drives everything by typing `#...` in Claude Code. The user-level hook `~/.claude/hooks/robot_recording.sh` (outside this repo) pipes such prompts to `armctl/hook.py`, which runs the action and blocks the prompt, so Claude normally never sees them. The hook uses the repo `.venv` on branches with a `pyproject.toml`, else `~/lerobot/.venv`.

- `ACTIONS` in `armctl/hook.py` holds each action's id, default name and description. `armctl/command_names.json` overrides names (`#rename` writes it), e.g. `loose` is currently `#limp`. Refer to actions by id in code; look names up.
- `armctl/panel.py` is the clickable version and sends the same prompts through the hook.
- `run_ok` hides library chatter (`NOISE` regex) and keeps the last 25 lines. Our own `Warning: ...` messages must keep getting through: `loose` uses one to report motors still on.
- Failures exit non-zero via `sys.exit("Not done: ...")` / `"Not started: ..."` with a plain-language reason; `#runsequence` relies on the exit code.

**Adding a program that uses the arm or cameras** means updating several process lists that match command lines with `pgrep -f`: `ARM_PROGRAMS` in `armctl/common.py` (what `stop_all` / `#limp` kills), `PROGRAMS` in `armctl/hook.py` (what shows as running) and, for cameras, `CAMERA_USERS` in `armctl/camview.py`. Renaming a module breaks these silently. Keep the `[.]` and `^\S*python` anchoring so wrapper shells, `uv run` and editors don't match. LeRobot's own scripts run as `python .../lerobot-x`.

### Two Python interpreters
GTK windows (`armctl/panel.py`, `train/viewer.py`) run on `/usr/bin/python3`; everything else uses `.venv`. Modules that both import (`armctl/hook.py`, `train/config.py`, `train/tasks.py`, `common/env.py`) must stay stdlib-only at import time. Import lerobot, torch and cv2 inside functions there.

### Motion layer
- `hand_follow/arm.py` `MotorLoop` is the shared 100 Hz thread that glides toward a goal under a speed cap. Apps move the follower through it (exceptions: LeRobot's own scripts, and `train/start_pose.py`, which writes to both buses directly). `at_goal()` compares the goal with the *commanded* pose, not the measured one.
- Operator-independent moves (sync, fold, home, approach) run at 30 deg/s; the fast cap is enabled only after the follower has synced to the leader.
- Poses are dicts of LeRobot degrees (gripper 0-100) and map 1:1 to URDF angles. FK is in `hand_follow/kinematics.py`.
- Table clearance: `pick/jog_server.py` (`heights`, `check_path`) rejects unsafe paths; `armctl.common.safe_move` and `train/start_pose.py` detour through a raised waypoint using the same `heights`.
- `pick/go.py` talks to a running `pick.jog_server` through `pick/run/cmd.json` and `status.json`.

**Torque on connect/disconnect is the main hazard.** LeRobot's `configure()` briefly cuts torque, so a holding arm sags.
- `armctl.common.connect_follower_holding()` skips that when the motors are already on; pair it with `robot.bus.disconnect(disable_torque=False)` to leave the arm holding. Use it for new code.
- `hand_follow.arm.connect_robot()` (pick, poses, `start_live`) does not skip it, and its `disconnect()` makes the arm go limp.
- `train/session.py` `patch_no_torque_blip()` applies the same fix inside LeRobot's own scripts.

SIGTERM means "stop now, leave the motors holding", except `recorder.app`, which folds and then releases. The fold pose (`armctl/fold_pose.json`, set by `#setfoldON`) doubles as the start pose for every training take.

### Training (`train/`)
- `tasks.json` is the registry: one dataset per task (`~/.cache/huggingface/lerobot/local/<slug>`), and a dataset's cameras cannot change once recorded. `config.py` resolves the active task **at import time** and exports `TRAIN_TASK` to child processes.
- Models go to `outputs/train/<slug>_<YYYY-MM-DD_HHMM>`. Datasets and models stay local (`push_to_hub=false`).
- `session.py` wraps LeRobot's record/rollout scripts by **monkeypatching** their internals (`record_loop`, key listener, `get_observation`, `configure`), also in `preview.py`. A LeRobot upgrade can break these; re-check them first.
- `train` and `delete` instead shell out to `lerobot-train` and `lerobot-edit-dataset`.
- Takes are 1-based in the UI, episodes 0-based in LeRobot. `take_times_<slug>.json` is a list parallel to the episodes; deleting takes must keep it aligned and wipe the exported videos (positions in the source videos shift).
- `export.py` writes per-take MP4s to `~/Videos/Robot training/<task>/`, which are derived and safe to regenerate.

### Hardware config
`common/hardware.py` holds ports, cameras and IDs. Shell scripts read the ports from it (`scripts/arm_ports.sh`, `teleop.sh`); don't hardcode them. The keys of `CAMERAS` (`world`, `wrist`) are stored in datasets, so don't rename them. Camera rotation is saved in `common/camera_settings.json` by `#cameraview` and applies to every app; an empty file falls back to the defaults. The world camera must not move between recording and running a model. Only one program can open a camera at a time.

## Leftovers

`hand_follow/follow_original.py` is the superseded first version, and `COMMANDS` in `armctl/cli.py` is an unused, older command list. Don't take either as current.
