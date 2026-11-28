"""Teleop + record/replay. The follower copies the leader live; number keys control recording and replay.

    python -m recorder.app

Keys (press in this terminal, no Enter needed):
  1  start recording the leader's movements (follower keeps copying the leader live)
  2  stop recording and save it to recordings/sequence.json
  3  play the saved sequence on the follower (it first glides slowly to the start pose)
  4  stop playback and fold the follower into its safe rest pose
  5  delete the recording (memory and file)
  0  live control AND switch mirroring: each press toggles between un-mirrored (base turn and wrist roll
     reversed, so the follower moves to the same side as you; this is how it starts) and mirrored (exact
     joint-for-joint copy). The follower glides slowly to match the leader first.
  q  quit: follower folds, then Enter releases the motors
"""

import json
import select
import signal
import sys
import termios
import time
import tty
from pathlib import Path

from common.hardware import LEADER_ID, LEADER_PORT
from armctl.common import connect_follower_holding
from hand_follow.arm import HOMING_SPEED_DEG_S, MotorLoop, read_pose

from armctl.common import load_fold

FOLDED_POSE = load_fold()  # set with #setfoldON
FILE = Path(__file__).resolve().parent.parent / "recordings" / "sequence.json"
HZ = 60
FAST_DEG_S = 360.0   # live control and playback
SLOW_DEG_S = HOMING_SPEED_DEG_S  # every move that is not following the operator (sync, approach, fold)
SYNC_TOL_DEG = 3.0

HELP = ("\r\n  1 record   2 save   3 play   4 stop + fold   5 delete   0 live control + switch mirroring   q quit\r\n")
# Live control is UN-mirrored: the left/right joints are reversed, so when the leader and follower face each other,
# moving the leader to YOUR left moves the follower to your left too (like a reflection you can steer).
MIRROR_FLIP = ("shoulder_pan", "wrist_roll")


def say(msg):
    sys.stdout.write(msg + "\r\n")
    sys.stdout.flush()


def key():
    if select.select([sys.stdin], [], [], 0)[0]:
        return sys.stdin.read(1)
    return None


def load():
    if FILE.exists():
        return json.loads(FILE.read_text())["frames"]
    return None


class Stop(Exception):
    """Raised by SIGTERM (scripts/recording_off.sh): fold and release without asking."""


def _on_term(signum, frame):
    raise Stop


def main():
    signal.signal(signal.SIGTERM, _on_term)
    from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

    leader = SO101Leader(SO101LeaderConfig(port=LEADER_PORT, id=LEADER_ID))
    leader.connect(calibrate=False)
    print("Connecting to follower (it stiffens and holds its pose)...")
    robot = connect_follower_holding()
    motors = MotorLoop(robot, read_pose(robot))
    motors.start()

    saved = load()
    recording = None        # list of [t, pose] while recording
    rec_t0 = 0.0
    mode, synced = "live", False
    unmirror = True         # starts un-mirrored; every 0 press toggles
    play_t0, play_i = 0.0, 0
    motors.max_speed = SLOW_DEG_S

    print(__doc__.split("Keys")[1].split("\n", 1)[1])
    print(f"Saved recording: {'yes, %d frames' % len(saved) if saved else 'none'}")
    print("Follower is gliding slowly to match the leader. Hold the leader still...")

    remote_stop = False
    old = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    try:
        while motors.running:
            k = key()
            now = time.monotonic()

            if k == "1":
                if mode != "live" or not synced:
                    say("Can't record yet: press 0 for live control and wait for 'Synced'.")
                else:
                    recording, rec_t0 = [], now
                    say("● RECORDING... move the leader. Press 2 to save.")
            elif k == "2":
                if recording is None:
                    say("Nothing is being recorded (press 1 first).")
                elif len(recording) < 2:
                    say("Recording too short, not saved.")
                    recording = None
                else:
                    saved, recording = recording, None
                    FILE.write_text(json.dumps({"hz": HZ, "frames": saved}))
                    say(f"Saved {len(saved)} frames ({saved[-1][0]:.1f} s) to {FILE}")
            elif k == "3":
                if recording is not None:
                    say("Still recording: press 2 to save first.")
                elif not saved:
                    say("No saved recording to play.")
                else:
                    mode, play_i = "approach", 0
                    motors.max_speed = SLOW_DEG_S
                    motors.set_goal(saved[0][1])
                    say("▶ Gliding slowly to the start pose, then playing...")
            elif k == "4":
                recording = None
                mode = "fold"
                motors.max_speed = SLOW_DEG_S
                motors.set_goal(FOLDED_POSE)
                say("■ Stopped. Folding the follower to its rest pose. Press 0 to resume live control.")
            elif k == "5":
                recording, saved = None, None
                FILE.unlink(missing_ok=True)
                if mode in ("approach", "play"):
                    mode = "hold"
                    say("Recording deleted (playback stopped; follower holding). ")
                else:
                    say("Recording deleted.")
            elif k == "0":
                if recording is not None:
                    say("Recording in progress: press 2 to save it first (0 would change the mirroring mid-recording).")
                else:
                    unmirror = not unmirror          # 0 = live control AND toggle mirroring
                    mode, synced = "live", False
                    motors.max_speed = SLOW_DEG_S
                    say(f"Live control, mirroring {'OFF (un-mirrored: left/right reversed)' if unmirror else 'ON (joint-for-joint copy)'}."
                        " Follower gliding slowly to match the leader. Hold the leader still...")
            elif k in ("q", "Q"):
                break
            elif k is not None:
                say(HELP.strip())

            if mode == "live":
                goal = {m.removesuffix(".pos"): v for m, v in leader.get_action().items()}
                if unmirror:
                    for j in MIRROR_FLIP:
                        goal[j] = -goal[j]
                motors.set_goal(goal)
                if not synced and motors.at_goal(SYNC_TOL_DEG):
                    synced = True
                    motors.max_speed = FAST_DEG_S
                    say("Synced! The follower copies the leader." + HELP)
                if recording is not None:
                    recording.append([round(now - rec_t0, 4), {m: round(v, 2) for m, v in goal.items()}])
            elif mode == "approach" and motors.at_goal(SYNC_TOL_DEG):
                mode, play_t0, play_i = "play", now, 0
                motors.max_speed = FAST_DEG_S
            elif mode == "play":
                t = now - play_t0
                while play_i < len(saved) - 1 and saved[play_i + 1][0] <= t:
                    play_i += 1
                motors.set_goal(saved[play_i][1])
                if play_i == len(saved) - 1:
                    mode = "hold"
                    motors.max_speed = SLOW_DEG_S
                    say("Playback finished; follower holding the last pose. 3 replay, 4 fold, 0 live.")
            elif mode == "fold" and motors.at_goal(1.0):
                mode = "hold"
                say("Folded.")

            time.sleep(1 / HZ)
        if motors.error:
            say(f"Motor loop stopped: {motors.error!r}")
    except KeyboardInterrupt:
        pass
    except Stop:
        remote_stop = True
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # don't let a second stop interrupt the fold
        leader.disconnect()
        if motors.error is None:
            print("\nFolding the follower to its rest pose...")
            motors.go_and_wait(FOLDED_POSE, timeout=20)
        motors.stop()
        if not remote_stop:
            input(">>> Press Enter to release the follower's motors (it rests folded)...")
        robot.bus.disconnect(disable_torque=True)
        print("Motors released.")


if __name__ == "__main__":
    main()
