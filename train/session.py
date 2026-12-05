"""Record takes, train a model, and test it - for the active desk task (train/tasks.json, see train/config.py).

    python -m train.session record      record takes with the leader (opened in its own terminal by #trainrecord)
    python -m train.session train       train an ACT model on all takes            (#trainmodel)
    python -m train.session test        let the newest model drive the follower     (#trainrun)
    python -m train.session delete N    delete take N (1-based) from the dataset    (the recordings window)

Wraps LeRobot's own lerobot-record / lerobot-train, with the same safety habits as the other # commands:
the follower glides slowly to the leader before recording starts (no jump), LeRobot's brief torque-off at connect
is skipped when the motors are already holding (no sag), and the follower folds when the session ends.
"""

import datetime
import json
import os
import signal
import subprocess
import sys
import time

from train import config as C

BIN = os.path.dirname(C.VENV_PY)


TERMINATED = False


def _term(*_):
    global TERMINATED
    TERMINATED = True            # stopped from outside (e.g. #limp): don't fold afterwards, just exit
    raise KeyboardInterrupt      # #limp / #trainstop send SIGTERM: let LeRobot close the dataset cleanly


def speak(text, wait=True):
    p = subprocess.Popen(["spd-say", "-w", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if wait:
        p.wait(timeout=8)


def say(msg):
    print(f"\n>>> {msg}", flush=True)


def total_takes() -> int:
    try:
        return json.loads((C.DATA_ROOT / "meta" / "info.json").read_text())["total_episodes"]
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        return 0


def load_times() -> list:
    try:
        return json.loads(C.TIMES_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save_times(times):
    C.TIMES_FILE.write_text(json.dumps(times, indent=1))


def camera_arg() -> str:
    from common.hardware import CAMERAS, camera_rotate
    parts = []
    for name in C.CAMERAS:
        dev, rotate = CAMERAS[name][0], camera_rotate(name)
        rot = {0: 0, 90: 90, 180: 180, 270: -90}[rotate]
        w, h = (480, 640) if rotate in (90, 270) else (640, 480)      # size AFTER rotation
        parts.append(f"{name}: {{type: opencv, index_or_path: {dev}, width: {w}, height: {h}, fps: 30, "
                     f"rotation: {rot}, fourcc: MJPG}}")                # MJPG: 2 cameras fit on one USB bus
    return "{" + ", ".join(parts) + "}"


def check_cameras():
    """Stop before anything moves if a camera this task needs is unplugged (a take without it can't be saved
    into the task's dataset, and a model trained with it can't run without it)."""
    from common.hardware import camera_present
    missing = [n for n in C.CAMERAS if not camera_present(n)]
    if missing:
        sys.exit(f"Not started: task {C.TASK_NAME} needs the {' and '.join(missing)} camera"
                 f"{'s' if len(missing) > 1 else ''}, which {'are' if len(missing) > 1 else 'is'} not plugged in.")


def robot_args() -> list[str]:
    from common.hardware import FOLLOWER_ID, FOLLOWER_PORT
    return [f"--robot.type=so101_follower", f"--robot.port={FOLLOWER_PORT}", f"--robot.id={FOLLOWER_ID}",
            "--robot.disable_torque_on_disconnect=false", "--robot.max_relative_target=8",
            f"--robot.cameras={camera_arg()}"]


def patch_no_torque_blip():
    """LeRobot's SOFollower.configure() switches torque off for a moment (the arm can sag). Skip it when the motors
    are already on and holding - their settings persist while powered (same as armctl.common.connect_follower_holding)."""
    from lerobot.robots.so_follower import so_follower
    orig = so_follower.SOFollower.configure

    def configure(self):
        if all(v == 1 for v in self.bus.sync_read("Torque_Enable").values()):
            return
        orig(self)
    so_follower.SOFollower.configure = configure


def run_lerobot_record(args: list[str]):
    from lerobot.scripts import lerobot_record
    from train.preview import attach
    patch_no_torque_blip()
    from lerobot.utils import keyboard_input
    orig_listener = keyboard_input.create_key_listener

    def create_key_listener(dispatch, **kw):         # SPACE = "next": end the take / end the reset
        return orig_listener(lambda name: dispatch("right" if name == "space" else name), **kw)
    keyboard_input.create_key_listener = create_key_listener
    orig_apply, last_next = keyboard_input.apply_recording_control, [0.0]

    def apply_recording_control(control, events):   # one Space press = one step, even if held / key-repeat
        if control == "right":
            now = time.time()
            repeat = now - last_next[0] < 0.6
            last_next[0] = now
            if repeat:
                return
        orig_apply(control, events)
    keyboard_input.apply_recording_control = apply_recording_control
    pv = attach("SPACE next   r redo   q stop", lerobot_record)     # live camera window
    if any(a.startswith("--teleop.") for a in args):
        from train.start_pose import go_to_start
        inner = lerobot_record.record_loop

        def record_loop(*a, **kw):                   # before every take: both arms to the start (fold) pose
            if kw.get("dataset") is not None and kw.get("teleop") is not None:
                ev, robot = kw["events"], kw["robot"]

                def wait_for_space():
                    ev["exit_early"] = False
                    pv.set_phase("ready", 0)
                    speak("Ready. Press space to start.")
                    say("Both arms at the start pose and held. Press SPACE to release the leader and record.")
                    while not ev["exit_early"] and not ev["stop_recording"]:
                        robot.get_observation()          # keeps the camera window live and reads its keys
                        time.sleep(1 / 30)
                    ev["exit_early"] = ev["rerecord_episode"] = False
                pv.set_phase("start", 0)
                speak("Hands off the leader. Moving to the start position.")
                go_to_start(robot, kw["teleop"], should_stop=lambda: ev["stop_recording"], wait_until=wait_for_space)
                if ev["stop_recording"]:
                    ev["rerecord_episode"] = True       # q before the take started: discard the empty take
                    return None
                speak("Go", wait=False)
                ev["exit_early"] = False               # a stray extra press must not end the take at once
                out = inner(*a, **kw)
                if not kw["dataset"].has_pending_frames() and not ev["rerecord_episode"]:
                    ev["rerecord_episode"] = True      # nothing recorded: redo instead of saving an empty take
                return out
            return inner(*a, **kw)
        lerobot_record.record_loop = record_loop
    sys.argv = ["lerobot-record", *args]
    try:
        lerobot_record.main()
    finally:
        pv.close()


def prepare_arms(sync_to_leader: bool):
    """Stop other arm programs; then glide the follower to the leader's pose (recording) or to the fold pose
    (testing), and leave it holding there."""
    from armctl.common import connect_follower_holding, load_fold, safe_move, stop_all
    from common.hardware import FOLLOWER_PORT, LEADER_ID, LEADER_PORT

    check_cameras()
    for p in (FOLLOWER_PORT,) + ((LEADER_PORT,) if sync_to_leader else ()):
        if not os.path.exists(p):
            sys.exit(f"Not started: {'leader' if p == LEADER_PORT else 'follower'} arm is not plugged in.")
    stopped = stop_all()
    if stopped:
        say("Stopped first: " + ", ".join(stopped))
    robot = connect_follower_holding()
    try:
        if not sync_to_leader:
            say("Follower folding to its start position...")
            safe_move(robot, load_fold())
            return
        from hand_follow.arm import MotorLoop, read_pose
        from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig
        leader = SO101Leader(SO101LeaderConfig(port=LEADER_PORT, id=LEADER_ID))
        leader.connect(calibrate=False)
        motors = MotorLoop(robot, read_pose(robot))
        motors.max_speed = 30.0
        motors.start()
        say("Follower gliding slowly to match the leader. Hold the leader still...")
        try:
            t_end = time.time() + 40
            while time.time() < t_end:
                motors.set_goal({k.removesuffix(".pos"): v for k, v in leader.get_action().items()})
                if motors.at_goal(3.0):
                    break
                if motors.error:
                    raise RuntimeError(f"motor error: {motors.error!r}")
                time.sleep(1 / 60)
            else:
                raise RuntimeError("follower could not reach the leader's pose within 40 s")
        finally:
            with motors.lock:
                motors.goal = dict(motors.cmd)
            time.sleep(0.1)
            motors.stop()
            leader.disconnect()
    finally:
        robot.bus.disconnect(disable_torque=False)      # keep holding; LeRobot takes over from here


def fold_after():
    if TERMINATED:
        say("Stopped from outside - not folding.")
        return
    from armctl.common import connect_follower_holding, load_fold, safe_move
    say("Folding the follower...")
    robot = connect_follower_holding()
    try:
        safe_move(robot, load_fold())
    finally:
        robot.bus.disconnect(disable_torque=False)


def open_viewer():
    env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":1"))
    subprocess.Popen(["/usr/bin/python3", "-m", "train.viewer"], cwd=C.APPS, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def record():
    from common.hardware import LEADER_ID, LEADER_PORT
    before = total_takes()
    print(f"\n{C.TASK_NAME}: you have {before} take(s) so far (aim for {C.TARGET_TAKES}).")
    print(f"""
HOW EACH TAKE WORKS  (up to {C.TAKES_PER_SESSION} takes this session)
  - Before every take BOTH arms move by themselves to the start pose (your fold pose) and STAY HELD there.
    Press SPACE when you are ready: the leader goes loose, you hear "Go", and recording starts.
  - Have the objects in their start area.
  - Do the task ("{C.TASK}"), then press SPACE: the take ends and is saved. No time limit.
  - RESET: put the objects back, slightly differently each time, then press SPACE: both arms go back to the
    start pose and wait for your next SPACE.
A "Robot camera" window shows what the cameras ({' + '.join(C.CAMERAS)}) see, whether a take is RECORDING or it is RESET time.
KEYS (in this terminal or in the camera window):
  SPACE  (or n)        at the start pose: go.   During a take: done, save it.
                       During reset: move both arms back to the start pose
  r                    that take was bad: throw it away and redo it
  q  (or Esc)          stop the session (takes already done are kept)
A voice announces each take. The follower folds when the session ends.
""", flush=True)
    prepare_arms(sync_to_leader=False)          # follower to the start pose; the leader follows before take 1
    started = datetime.datetime.now().strftime("%a %d %b, %H:%M")
    args = robot_args() + [
        "--teleop.type=so101_leader", f"--teleop.port={LEADER_PORT}", f"--teleop.id={LEADER_ID}",
        f"--dataset.repo_id={C.REPO_ID}", f"--dataset.root={C.DATA_ROOT}", f"--dataset.single_task={C.TASK}",
        f"--dataset.num_episodes={C.TAKES_PER_SESSION}", f"--dataset.episode_time_s={C.EPISODE_S}",
        f"--dataset.reset_time_s={C.RESET_S}", "--dataset.push_to_hub=false", "--dataset.no_stamp=true",
        "--display_data=false", "--play_sounds=true", f"--resume={'true' if before > 0 else 'false'}"]
    if before == 0 and C.DATA_ROOT.exists():
        import shutil
        shutil.rmtree(C.DATA_ROOT)                  # empty leftover (e.g. from a crash): start a fresh dataset
    say("Recording starts now.")
    try:
        run_lerobot_record(args)
    except KeyboardInterrupt:
        say("Stopped.")
    except Exception:          # noqa: BLE001  - still save the take list and fold below
        import traceback
        traceback.print_exc()
        say("Recording stopped with an error (above).")
    finally:
        after = total_takes()
        times = load_times()
        times = (times + [None] * before)[:before] + [started] * (after - before)
        save_times(times)
        say(f"Saved {after - before} new take(s); {after} in total (aim for {C.TARGET_TAKES}).")
    try:
        fold_after()
    except Exception as e:     # noqa: BLE001
        say(f"Could not fold: {e}")
    say("Preparing the videos...")
    subprocess.run([C.VENV_PY, "-m", "train.export"], cwd=C.APPS)
    open_viewer()


def unfinished_run():
    """(run dir, step) of the newest training run that stopped before the end, or None."""
    runs = sorted((d for d in C.MODELS_DIR.glob(C.RUN_GLOB) if d.is_dir() and not d.is_symlink()),
                  key=lambda d: d.stat().st_mtime, reverse=True)
    for run in runs:                            # newest run that has saved anything
        last = run / "checkpoints" / "last" / "pretrained_model" / "train_config.json"
        if not last.exists():
            continue
        step = int((run / "checkpoints" / "last").resolve().name)
        total = json.loads(last.read_text()).get("steps", C.TRAIN_STEPS)
        return (run, step) if step < total else None
    return None


def train():
    n = total_takes()
    if n == 0:
        sys.exit("No takes recorded yet - use #trainrecord first.")
    if n < 20:
        a = input(f"Only {n} takes so far ({C.TARGET_TAKES} recommended); the model will probably be weak. "
                  "Train anyway? [y/N] ").strip().lower()
        if a != "y":
            return
    resume = unfinished_run()
    if resume:
        run, step = resume
        a = input(f"\nContinue the unfinished training {run.name} from step {step:,} of {C.TRAIN_STEPS:,}? "
                  "[Y/n] (n = start a new one from scratch) ").strip().lower()
        if a == "n":
            resume = None
    if resume:
        out = run
        say(f"Continuing {run.name} from step {step:,}: about {(C.TRAIN_STEPS - step) / 6.6 / 60:.0f} min left on this"
            " GPU; keep the laptop plugged in. The arms are free to use meanwhile. Ctrl+C or the pause/stop buttons "
            f"(progress is saved every {C.SAVE_FREQ:,} steps).")
        cmd = [f"{BIN}/lerobot-train",
               f"--config_path={run / 'checkpoints' / 'last' / 'pretrained_model' / 'train_config.json'}",
               "--resume=true"]
    else:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M")
        out = C.MODELS_DIR / f"{C.MODEL_PREFIX}{stamp}"
        C.MODELS_DIR.mkdir(parents=True, exist_ok=True)
        say(f"Training an ACT model on {n} takes, {C.TRAIN_STEPS:,} steps. Expect about "
            f"{C.TRAIN_STEPS / 6.6 / 3600:.1f} hours on this GPU; keep the laptop plugged in. The arms are free to use "
            f"meanwhile. Ctrl+C stops (checkpoints every {C.SAVE_FREQ:,} steps are kept).")
        cmd = [f"{BIN}/lerobot-train", f"--dataset.repo_id={C.REPO_ID}", f"--dataset.root={C.DATA_ROOT}",
               "--policy.type=act", "--policy.device=cuda", "--policy.push_to_hub=false", "--trackio.enable=false",
               f"--batch_size={C.BATCH_SIZE}", f"--steps={C.TRAIN_STEPS}", f"--save_freq={C.SAVE_FREQ}",
               f"--output_dir={out}", f"--job_name={C.MODEL_PREFIX}{stamp}"]
    try:
        r = subprocess.run(cmd, cwd=C.APPS)
    except KeyboardInterrupt:
        r = None
    last = out / "checkpoints" / "last" / "pretrained_model"
    if last.exists():
        if C.LATEST_MODEL.is_symlink() or C.LATEST_MODEL.exists():
            C.LATEST_MODEL.unlink()
        C.LATEST_MODEL.symlink_to(out.name)
        done = "finished" if r is not None and r.returncode == 0 else "stopped early"
        say(f"Training {done}. Model saved in {out}. Test it with #trainrun.")
    else:
        say("Training did not produce a model (see the messages above).")


def newest_model():
    """The newest saved checkpoint of the newest training run - works while that training is still going."""
    runs = sorted((d for d in C.MODELS_DIR.glob(C.RUN_GLOB) if d.is_dir() and not d.is_symlink()),
                  key=lambda d: d.stat().st_mtime, reverse=True)
    for run in runs:
        ckpts = sorted((c for c in (run / "checkpoints").glob("[0-9]*") if (c / "pretrained_model").exists()),
                       key=lambda c: int(c.name))
        if ckpts:
            return run, ckpts[-1] / "pretrained_model"
    return None, None


def test():
    run, model = newest_model()
    if model is None:
        sys.exit(f"No trained model yet - use #trainmodel first (the first save is at step {C.SAVE_FREQ:,}).")
    print(f"\nTesting {run.name}, checkpoint step {int(model.parent.name):,}.", flush=True)
    print(f"""
The model drives the follower on its own: {C.TEST_TAKES} tries, each up to {C.TEST_EPISODE_S // 60} min.
Press SPACE (here or in the camera window) as soon as the try is over - done or clearly failed -
then answer y/n. Before each try the follower folds to its start pose; set up the objects,
then press Enter. The leader is not used. Keep your hand near the follower.
Stop the whole test:  Ctrl+C (or the limp command).
""", flush=True)
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    for k in range(1, C.TEST_TAKES + 1):
        prepare_arms(sync_to_leader=False) if k == 1 else fold_after()
        if TERMINATED:
            return
        try:
            a = input(f"\nTry {k}/{C.TEST_TAKES}: set up the objects, then press Enter (or type q + Enter to stop) ")
        except KeyboardInterrupt:
            break
        if a.strip().lower() == "q":
            break
        say(f"Try {k}: the model is driving. Press SPACE when the try is over (limit {C.TEST_EPISODE_S // 60} min)...")
        args = robot_args() + [f"--policy.path={model}", "--strategy.type=base", "--inference.type=sync",
                               f"--task={C.TASK}", f"--duration={C.TEST_EPISODE_S}", "--display_data=false",
                               "--play_sounds=false"]
        r = subprocess.run([C.VENV_PY, "-m", "train.session", "_rollout", *args], cwd=C.APPS)
        if r.returncode != 0 or TERMINATED:
            say("The model run stopped with an error (see above)." if not TERMINATED else "Stopped.")
            break
        ok = input("Did it work? [y/n] ").strip().lower()
        with open(C.LOG_DIR / "test_results.txt", "a") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M} {run.name} step {int(model.parent.name)} try {k}: "
                    f"{'success' if ok == 'y' else 'fail'}\n")
    fold_after()


def _rollout(args):
    """One model try. SPACE (in the terminal or the camera window) ends it early, like reaching the time limit."""
    import threading
    from lerobot.scripts import lerobot_rollout
    from lerobot.utils import keyboard_input
    from train.preview import attach
    patch_no_torque_blip()
    pv = attach("SPACE ends this try   Ctrl+C stops the test")    # live camera window
    stop = {"event": None}
    orig_build = lerobot_rollout.build_rollout_context

    def build_rollout_context(cfg, shutdown_event, *a, **kw):    # keep LeRobot's stop flag: setting it ends the loop
        stop["event"] = shutdown_event
        return orig_build(cfg, shutdown_event, *a, **kw)
    lerobot_rollout.build_rollout_context = build_rollout_context

    def end_try():
        if stop["event"] is not None and not stop["event"].is_set():
            print("\nSPACE: ending this try.", flush=True)
            stop["event"].set()

    listener = keyboard_input.create_key_listener(lambda name: end_try() if name == "space" else None)
    done = threading.Event()

    def watch_window():                                        # SPACE in the camera window arrives as "n"
        while not done.wait(0.05):
            if "n" in pv.pressed():
                end_try()
    threading.Thread(target=watch_window, daemon=True).start()
    sys.argv = ["lerobot-rollout", *args]
    try:
        lerobot_rollout.main()
    finally:
        done.set()
        if listener is not None:
            listener.stop()
        pv.close()


def delete(takes: list[int]):
    """Delete one or more takes (1-based numbers) in a single pass."""
    from armctl.common import pids
    if pids(r"^\S*python[0-9.]* -m train[.]session record"):
        sys.exit("Not deleted: a recording session is running.")
    n = total_takes()
    takes = sorted(set(takes))
    bad = [t for t in takes if not 1 <= t <= n]
    if bad or not takes:
        sys.exit(f"No take {', '.join(map(str, bad))} (there are {n}).")
    if len(takes) == n:
        import shutil
        shutil.rmtree(C.DATA_ROOT)
    else:
        idx = ",".join(str(t - 1) for t in takes)
        r = subprocess.run([f"{BIN}/lerobot-edit-dataset", f"--repo_id={C.REPO_ID}", f"--root={C.DATA_ROOT}",
                            f"--new_repo_id={C.REPO_ID}", f"--new_root={C.DATA_ROOT}",   # same = edit in place
                            "--operation.type=delete_episodes", f"--operation.episode_indices=[{idx}]"],
                           cwd=C.APPS, capture_output=True, text=True)
        if r.returncode != 0 or total_takes() != n - len(takes):
            sys.exit("Delete failed:\n" + (r.stdout + r.stderr)[-1500:])
    for f in list(C.VIDEOS_DIR.glob("*.mp4")) + list(C.VIDEOS_DIR.glob(".thumbs/*.jpg")) + [C.INDEX_FILE]:
        f.unlink(missing_ok=True)          # positions in the video files changed: re-export everything
    times = load_times()
    times = [t for i, t in enumerate(times) if i + 1 not in takes]
    save_times(times)
    subprocess.run([C.VENV_PY, "-m", "train.export"], cwd=C.APPS)
    word = f"take {takes[0]}" if len(takes) == 1 else f"{len(takes)} takes ({', '.join(map(str, takes))})"
    print(f"Deleted {word}. {n - len(takes)} take(s) left.")


PAUSE_FILE = C.LOG_DIR / ".training_paused"


def training_tree() -> list[int]:
    """PIDs of the running training: our wrapper, lerobot-train and its data-loader workers."""
    from armctl.common import pids
    todo, seen = pids(r"^\S*python[0-9.]* -m train[.]session train"), []
    while todo:
        p = todo.pop()
        seen.append(p)
        r = subprocess.run(["ps", "-o", "pid=", "--ppid", str(p)], capture_output=True, text=True)
        todo += [int(x) for x in r.stdout.split()]
    return seen


def pause_toggle():
    """Freeze the training exactly where it is (no progress lost, GPU free), or let it continue."""
    tree = training_tree()
    if not tree:
        PAUSE_FILE.unlink(missing_ok=True)
        print("No training is running."); return
    paused = PAUSE_FILE.exists()
    for p in tree:
        try:
            os.kill(p, signal.SIGCONT if paused else signal.SIGSTOP)
        except ProcessLookupError:
            pass
    if paused:
        PAUSE_FILE.unlink(missing_ok=True)
        print("Training resumed from where it was paused.")
    else:
        C.LOG_DIR.mkdir(parents=True, exist_ok=True)
        PAUSE_FILE.write_text(str(time.time()))
        print("Training paused (frozen in place, GPU free). Click the pause command again to continue - "
              "nothing is lost.")


def stop():
    """Stop every training step the gentle way (same as q / Ctrl+C): takes so far are saved, the follower folds,
    training keeps its checkpoints."""
    from armctl.common import pids
    pat = r"^\S*python[0-9.]* -m train[.]session (record|test|_rollout|train)"
    found = pids(pat)
    if not found:
        print("No training step is running."); return
    if PAUSE_FILE.exists():                     # a frozen training can't react to Ctrl+C: wake it first
        for p in training_tree():
            try:
                os.kill(p, signal.SIGCONT)
            except ProcessLookupError:
                pass
        PAUSE_FILE.unlink(missing_ok=True)
    for p in found:
        try:
            os.kill(p, signal.SIGINT)
        except ProcessLookupError:
            pass
    t_end = time.time() + 60
    while pids(pat) and time.time() < t_end:
        time.sleep(0.5)
    if pids(pat):
        print("Still finishing (saving or folding) - check its window.")
    else:
        print("Stopped. Takes recorded so far are kept; the follower folded.")


def main():
    signal.signal(signal.SIGTERM, _term)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "record":
        record()
    elif cmd == "train":
        train()
    elif cmd == "test":
        test()
    elif cmd == "stop":
        stop()
    elif cmd == "pause":
        pause_toggle()
    elif cmd == "_rollout":
        _rollout(sys.argv[2:])
    elif cmd == "delete" and len(sys.argv) >= 3:
        delete([int(x) for x in sys.argv[2:]])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
