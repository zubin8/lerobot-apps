"""Background leader->follower teleop for #leaderON. SIGTERM (#leaderOFF) freezes the follower in place:
the program exits but leaves the follower's motors ON, holding that pose."""

import json
import signal
import sys
import time

from armctl.common import SLOW_DEG_S, TELEOP_STATUS, RUN
from common.hardware import LEADER_ID, LEADER_PORT
from armctl.common import connect_follower_holding
from hand_follow.arm import MotorLoop, read_pose

FAST_DEG_S = 360.0
HZ = 60
stop = False


def _term(*_):
    global stop
    stop = True


def main():
    signal.signal(signal.SIGTERM, _term)
    from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

    RUN.mkdir(exist_ok=True)
    leader = SO101Leader(SO101LeaderConfig(port=LEADER_PORT, id=LEADER_ID))
    leader.connect(calibrate=False)
    robot = connect_follower_holding()
    motors = MotorLoop(robot, read_pose(robot))
    motors.max_speed = SLOW_DEG_S
    motors.start()
    print("connected; follower gliding slowly to the leader's pose", flush=True)
    synced, n = False, 0
    try:
        while motors.running and not stop:
            goal = {k.removesuffix(".pos"): v for k, v in leader.get_action().items()}
            motors.set_goal(goal)
            if not synced and motors.at_goal(3.0):
                synced = True
                motors.max_speed = FAST_DEG_S
                print("synced", flush=True)
            n += 1
            if n % 6 == 0:
                with motors.lock:
                    cmd = dict(motors.cmd)
                TELEOP_STATUS.write_text(json.dumps({"t": time.time(), "synced": synced, "pose": cmd}))
            time.sleep(1 / HZ)
    finally:
        with motors.lock:
            motors.goal = dict(motors.cmd)   # freeze exactly where it is
        time.sleep(0.1)
        motors.stop()
        leader.disconnect()
        robot.bus.disconnect(disable_torque=False)
        print("frozen (motors holding)", flush=True)
        if motors.error:
            print(f"motor error: {motors.error!r}", flush=True)
            sys.exit(1)


if __name__ == "__main__":
    main()
