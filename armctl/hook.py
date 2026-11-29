"""Dispatcher for the robot-arm "#" commands typed in Claude Code (called by ~/.claude/hooks/robot_recording.sh).

Command names live in armctl/command_names.json and can be changed with:  #rename <old name> <new name>
Reads the hook JSON on stdin; prints {"decision":"block","reason":...} for a known command, nothing otherwise.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

APPS = Path(__file__).resolve().parent.parent
NAMES_FILE = Path(__file__).resolve().parent / "command_names.json"
# Library chatter hidden from command output: Python "SomeWarning:" lines, "WARNING ..." log lines, OpenCV "[ WARN:0]".
# Our own "Warning: ..." messages must get through (e.g. motors still on after the limp command).
NOISE = re.compile(r"\w+Warning:|^\s*warnings\.warn\(|\bWARN(ING)?\b")

# action -> (default name, description)
ACTIONS = {
    "leader-on":     ("#leaderON", "Control the follower with the leader arm (follower first glides slowly to match "
                                   "the leader - hold the leader still for a moment)."),
    "leader-off":    ("#leaderOFF", "Stop leader control and freeze the follower where it is (motors stay on, holding)."),
    "fold":          ("#foldON", "Fold the follower slowly into its fold pose, then hold it there (motors stay on)."),
    "loose":         ("#loosefollower", "STOP every running arm program, then make the follower limp so you can "
                                        "move it by hand. Support it: it eases down over 3 s, then the motors "
                                        "switch off."),
    "setfold":       ("#setfoldON", "Save the follower's current position as the fold pose (used by the fold command "
                                    "and key 4 in record & replay)."),
    "recording-on":  ("#recordingON", "Open the record & replay window. Keys: 1 record, 2 save, 3 play, "
                                      "4 stop + fold, 5 delete, 0 live control + switch mirroring, q quit."),
    "recording-off": ("#recordingOFF", "Close record & replay: the follower folds, then its motors are released."),
    "camera-view":   ("#cameraview", "Open the live world + wrist camera pictures (cameras only, the arms don't "
                                     "move). In it: Tab picks a camera, f flips 180, r turns 90 - saved for all apps."),
    "camera-off":    ("#cameraOFF", "Close the live camera window."),
    "tasks":         ("#tasks", "List the desk tasks (cameras, takes, models) and which one is active - the "
                                "TRAINING commands below work on the active task."),
    "task-new":      ("#tasknew", "Create a desk task and make it active:  {task-new} <name> | <instruction> | "
                                  "world  (or world+wrist)   e.g.  {task-new} Pen in cup | Put the pen in the cup | world"),
    "task-use":      ("#taskuse", "Switch the active task:  {task-use} <name>"),
    "train-record":  ("#trainrecord", "TRAINING 1/4 - record takes with the camera: you do the task with the leader. "
                                      "SPACE ends a take, SPACE again starts the next; r redo, q stop. "
                                      "No timers. Stops other arm programs first."),
    "train-videos":  ("#trainvideos", "TRAINING 2/4 - watch every recorded take (thumbnails, Play) and delete "
                                      "bad ones. Videos are also in ~/Videos/Robot training."),
    "train-model":   ("#trainmodel", "TRAINING 3/4 - train a model on all takes (about 1.5 h on the GPU, in its "
                                     "own window; the arms stay free)."),
    "train-pause":   ("#trainpause", "Pause the training (frozen in place, frees the GPU, nothing lost) - "
                                     "click again to continue it."),
    "train-run":     ("#trainrun", "TRAINING 4/4 - the newest model drives the follower on its own (5 tries). "
                                   "Keep a hand near it; Ctrl+C in its window or the limp command stops it."),
    "train-stop":    ("#trainstop", "Stop recording / testing / training gently (like pressing q): takes so far "
                                    "are saved and the follower folds; training keeps its checkpoints."),
    "show":          ("#showallcommands", "Show this list."),
    "sequence":      ("#runsequence", "Run several commands one after another, each waiting for the one before "
                                     "to finish; stops at the first that fails. A number like 5s waits 5 seconds. "
                                     "e.g.  {sequence} {fold} 2s {loose}"),
    "rename":        ("#rename", "Rename a command:  {rename} <old name> <new name>   e.g.  {rename} {leader-on} #drive"),
}


def norm(s: str) -> str:
    return s.strip().lower()


def load_names() -> dict:
    names = {a: d for a, (d, _) in ACTIONS.items()}
    try:
        names.update({a: n for a, n in json.loads(NAMES_FILE.read_text()).items() if a in ACTIONS})
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return names


# programs that use the arms: (pgrep pattern, action whose command started it or None, description)
PROGRAMS = [
    (r"^\S*python[0-9.]* -m armctl[.]teleop", "leader-on", None),
    (r"^\S*python[0-9.]* -m recorder[.]app", "recording-on", None),
    (r"^\S*python[0-9.]* -m armctl[.]cli fold", "fold", None),
    (r"^\S*python[0-9.]* -m armctl[.]cli loose", "loose", None),
    (r"^\S*python[0-9.]* -m armctl[.]camview", "camera-view", None),
    (r"^\S*python[0-9.]* -m train[.]session record", "train-record", None),
    (r"^\S*python[0-9.]* -m train[.]viewer", "train-videos", None),
    (r"^\S*python[0-9.]* -m train[.]session train", "train-model", None),
    (r"^\S*python[0-9.]* -m train[.]session (test|_rollout)", "train-run", None),
    (r"^\S*python[0-9.]* -m pick[.]", None, "pick-and-place controller (started by Claude)"),
    (r"^\S*python[0-9.]* -m poses[.]", None, "upright / teleop script (started by Claude)"),
    (r"^\S*python[0-9.]* -m hand_follow[.]", None, "Cobra hand-follow app"),
    (r"^(\S*python[0-9.]* )?\S*lerobot-(teleoperate|record|calibrate|replay|rollout|find-joint-limits)( |$)", None, "a LeRobot tool"),
]


def running_now():
    """-> (set of running actions, list of other running arm programs)"""
    import os
    actions, others = set(), []
    for pat, action, desc in PROGRAMS:
        r = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True)
        if any(int(p) != os.getpid() for p in r.stdout.split()):
            if action:
                actions.add(action)
            else:
                others.append(desc)
    return actions, others


def show(names) -> str:
    actions, others = running_now()
    w = max(len(n) for n in names.values()) + 2
    lines = ["Robot arm commands (type one on its own as a message):", ""]
    for a, (_, desc) in ACTIONS.items():
        desc = desc.format_map({"rename": names["rename"], "leader-on": names["leader-on"],
                                "sequence": names["sequence"], "fold": names["fold"], "loose": names["loose"],
                                "task-new": names["task-new"], "task-use": names["task-use"]})
        mark = "▶ RUNNING  " if a in actions else ""
        lines.append(f"  {names[a]:<{w}}{mark}{desc}")
    lines += ["", "Running now: " + (", ".join(names[a] for a in ACTIONS if a in actions) or "none")]
    if others:
        lines.append("Also using the arms: " + "; ".join(others))
    lines += ["", "Only one of leader control / record & replay can use the arms at a time.",
              f"Change any name with:  {names['rename']} <old name> <new name>"]
    return "\n".join(lines)


def rename(names, args) -> str:
    usage = f"Usage: {names['rename']} <old name> <new name>   e.g.  {names['rename']} {names['leader-on']} #drive"
    if len(args) != 2:
        return usage
    old, new = args
    new = new if new.startswith("#") else "#" + new
    action = next((a for a, n in names.items() if norm(n) == norm(old) or norm(n) == norm("#" + old.lstrip("#"))), None)
    if action is None:
        return f"No command called {old}. Type {names['show']} to see the current names."
    if len(new) < 2 or any(c.isspace() for c in new):
        return "The new name must be one word (no spaces)."
    clash = next((a for a, n in names.items() if norm(n) == norm(new) and a != action), None)
    if clash:
        return f"{new} is already the name of another command ({names[clash]}). Pick a different name."
    before = names[action]
    names[action] = new
    NAMES_FILE.write_text(json.dumps(names, indent=1))
    return f"Renamed {before} -> {new}.\n\n" + show(names)


def open_panel() -> str:
    """Open (or bring to front) the clickable panel. Skipped when called from the panel itself."""
    import os
    if os.environ.get("ARMCTL_FROM_PANEL"):
        return ""
    env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":1"))
    subprocess.Popen(["/usr/bin/python3", "-m", "armctl.panel"], cwd=APPS, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return "A clickable \"Robot arm commands\" window is open - click a command there to run it."


def run(action) -> str:
    return run_ok(action)[1]


def run_ok(action) -> tuple[bool, str]:
    if action == "recording-on":
        cmd = [str(APPS / "scripts/recording_on.sh")]
    elif action == "recording-off":
        cmd = [str(APPS / "scripts/recording_off.sh")]
    elif action == "tasks":
        cmd = [sys.executable, "-m", "train.tasks", "list"]
    elif action in ("train-record", "train-model", "train-run"):
        if action != "train-model":            # the cameras this task needs must be plugged in
            r = subprocess.run([sys.executable, "-c", "from train.session import check_cameras; check_cameras()"],
                               cwd=APPS, capture_output=True, text=True)
            if r.returncode != 0:
                return False, (r.stderr.strip().splitlines() or ["camera check failed"])[-1]
        cmd = [str(APPS / "scripts/train_launch.sh"), {"train-record": "record", "train-model": "train",
                                                        "train-run": "test"}[action]]
    elif action == "camera-view":
        return camera_view()
    elif action == "camera-off":
        r = subprocess.run(["pkill", "-f", r"^\S*python[0-9.]* -m armctl[.]camview"])
        return True, "Camera window closed." if r.returncode == 0 else "The camera window was not open."
    elif action == "train-pause":
        cmd = [sys.executable, "-m", "train.session", "pause"]
    elif action == "train-stop":
        cmd = [sys.executable, "-m", "train.session", "stop"]
    elif action == "train-videos":
        cmd = [sys.executable, "-c", "from train.export import export; from train.session import open_viewer; "
               "from train.config import VIDEOS_DIR; i = export(); open_viewer(); "
               "print(f'Recordings window opened: {len(i)} take(s). Videos are in {VIDEOS_DIR}')"]
    else:
        cmd = [sys.executable, "-m", "armctl.cli", action]
    r = subprocess.run(cmd, cwd=APPS, capture_output=True, text=True)
    out = (r.stdout + r.stderr).splitlines()
    out = [l for l in out if l.strip() and not NOISE.search(l)]
    return r.returncode == 0, "\n".join(out[-25:]) or "(done)"


def camera_view() -> tuple[bool, str]:
    import os
    import time as _time
    if subprocess.run(["pgrep", "-f", r"^\S*python[0-9.]* -m armctl[.]camview"], capture_output=True).returncode == 0:
        return True, "The camera window is already open."
    log = APPS / "armctl" / "run" / "camview.log"
    log.parent.mkdir(exist_ok=True)
    env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":1"))
    pr = subprocess.Popen([sys.executable, "-m", "armctl.camview"], cwd=APPS, env=env, stdin=subprocess.DEVNULL,
                          stdout=open(log, "w"), stderr=subprocess.STDOUT, start_new_session=True)
    _time.sleep(2.5)
    if pr.poll() is not None:
        lines = [l for l in log.read_text().splitlines() if l.strip() and not NOISE.search(l)]
        return False, "Camera window could not open: " + (lines[-1] if lines else "unknown error")
    return True, ("Camera window open. Click it, then: Tab = pick a camera, f = flip 180, r = turn 90 (saved right "
                  "away for recordings and all apps), q = close.")


NOT_IN_SEQUENCE = ("sequence", "rename", "show", "task-new", "task-use")
SEQUENCE_FILE = Path(__file__).resolve().parent / "last_sequence.json"


def parse_sequence(names, tokens):
    """tokens -> list of steps ("action", a) or ("wait", seconds); raises ValueError with a readable message."""
    steps = []
    for tok in tokens:
        t = tok.strip().rstrip(",")
        if not t:
            continue
        num = t[:-1] if t.lower().endswith("s") else t
        try:
            sec = float(num)
            if not 0 <= sec <= 600:
                raise ValueError(f"wait {t} is out of range (0-600 s)")
            steps.append(("wait", sec)); continue
        except ValueError as e:
            if "out of range" in str(e):
                raise
        a = next((a for a, n in names.items() if norm(n) == norm(t) or norm(n) == norm("#" + t.lstrip("#"))), None)
        if a is None:
            raise ValueError(f"no command called {t}")
        if a in NOT_IN_SEQUENCE:
            raise ValueError(f"{names[a]} can't be used inside a sequence")
        steps.append(("action", a))
    if not steps:
        raise ValueError("the sequence is empty")
    return steps


def describe(names, step):
    kind, v = step
    return f"wait {v:g}s" if kind == "wait" else names[v]


def run_sequence(names, tokens, progress=None) -> str:
    import time as _time
    usage = (f"Usage: {names['sequence']} <command> <command> ...   (a number like 5s waits)\n"
             f"e.g.  {names['sequence']} {names['fold']} 2s {names['loose']}")
    try:
        steps = parse_sequence(names, tokens)
    except ValueError as e:
        return f"Not run: {e}.\n{usage}"
    SEQUENCE_FILE.write_text(json.dumps([describe(names, s) for s in steps]))
    log = []
    for i, step in enumerate(steps, 1):
        label = f"[{i}/{len(steps)}] {describe(names, step)}"
        if progress:
            progress("\n".join(log + [label + " ... working"]))
        if step[0] == "wait":
            _time.sleep(step[1]); log.append(label + ": done"); continue
        ok, text = run_ok(step[1])
        log.append(f"{label}: {text}")
        if not ok:
            log.append(f"Stopped: step {i} failed, the remaining {len(steps) - i} step(s) were not run.")
            return "\n".join(log)
    log.append("Sequence finished.")
    return "\n".join(log)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--sequence":     # used by the panel: streams progress
        def progress(text):
            sys.stdout.write(text + "\x1e"); sys.stdout.flush()
        progress(run_sequence(load_names(), sys.argv[2:], progress))
        return
    prompt = json.load(sys.stdin).get("prompt", "") or ""
    words = prompt.split()
    if not words or not words[0].startswith("#"):
        return
    names = load_names()
    action = next((a for a, n in names.items() if norm(n) == norm(words[0])), None)
    if action is None:
        return                                   # not one of ours: let the prompt through
    if action == "rename":
        reason = rename(names, words[1:])
    elif action == "sequence":
        reason = run_sequence(names, words[1:])
    elif action in ("task-new", "task-use"):
        rest = prompt.split(None, 1)[1] if len(words) > 1 else ""
        r = subprocess.run([sys.executable, "-m", "train.tasks", "new" if action == "task-new" else "use", rest],
                           cwd=APPS, capture_output=True, text=True)
        reason = (r.stdout + r.stderr).strip() or "(done)"
    elif len(words) > 1:
        return                                   # e.g. "#foldON please explain..." -> treat as a normal message
    elif action == "show":
        reason = show(names) + "\n\n" + open_panel()
    else:
        reason = run(action)
    print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    main()
