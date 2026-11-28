"""Leader -> follower teleop that first glides the follower SLOWLY to the leader's pose (no sudden jump).

    python -m poses.teleop          # Ctrl+C to stop: the follower glides home, then Enter releases it
    python -m poses.teleop --unmirror   # left/right flipped: shoulder_pan and wrist_roll are negated
"""

import sys
import time

from common.hardware import LEADER_ID, LEADER_PORT
from hand_follow.arm import HOMING_SPEED_DEG_S, MotorLoop, connect_robot, finish_live, read_pose

TELEOP_SPEED_DEG_S = 360.0
SYNC_TOL_DEG = 3.0
HZ = 60
UNMIRROR_JOINTS = ("shoulder_pan", "wrist_roll")   # the left/right joints, flipped about their calibrated centre


def main():
    unmirror = "--unmirror" in sys.argv[1:]
    if unmirror:
        print("UNMIRRORED: shoulder_pan and wrist_roll are flipped.")
    from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

    leader = SO101Leader(SO101LeaderConfig(port=LEADER_PORT, id=LEADER_ID))
    leader.connect(calibrate=False)
    print("Connecting to follower (it stiffens and holds its pose)...")
    robot = connect_robot()
    motors = MotorLoop(robot, read_pose(robot))
    motors.max_speed = HOMING_SPEED_DEG_S
    motors.start()
    print("Follower is gliding slowly to match the leader. Hold the leader still...")
    synced = False
    try:
        while motors.running:
            goal = {k.removesuffix(".pos"): v for k, v in leader.get_action().items()}
            if unmirror:
                for j in UNMIRROR_JOINTS:
                    goal[j] = -goal[j]
            motors.set_goal(goal)
            if not synced and motors.at_goal(SYNC_TOL_DEG):
                synced = True
                motors.max_speed = TELEOP_SPEED_DEG_S
                print("Synced! Move the leader to control the follower. Ctrl+C to stop.")
            time.sleep(1 / HZ)
        print(f"Motor loop stopped: {motors.error!r}")
    except KeyboardInterrupt:
        print()
    finally:
        leader.disconnect()
        finish_live(robot, motors)


if __name__ == "__main__":
    main()
