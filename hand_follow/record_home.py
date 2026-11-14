"""Print the follower arm's current joint pose, to paste into HOME_POSE in follow.py.

Reads positions only: it never turns torque on or off, so a limp arm stays limp.
Pose the limp arm by hand in a safe home pose (camera looking toward where you stand), then run:

    python -m hand_follow.record_home
"""

from common.hardware import FOLLOWER_ID, FOLLOWER_PORT


def main():
    from lerobot.robots.so_follower import SO101Follower, SO101FollowerConfig

    robot = SO101Follower(SO101FollowerConfig(port=FOLLOWER_PORT, id=FOLLOWER_ID))
    robot.bus.connect()
    try:
        pos = robot.bus.sync_read("Present_Position")
    finally:
        robot.bus.disconnect(disable_torque=False)
    print("HOME_POSE = {" + ", ".join(f'"{k}": {v:.1f}' for k, v in pos.items()) + "}")


if __name__ == "__main__":
    main()
