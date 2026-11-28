"""Move the follower into an upright pose with the gripper pointing straight up, hold it, then return home.

Upright pose found from the SO-101 URDF (hand_follow/kinematics.py): tool tip ~0.53 m up, gripper axis vertical.

    python -m poses.upright
"""

from hand_follow.arm import HOME_POSE, finish_live, read_pose, start_live

UPRIGHT_POSE = {"shoulder_pan": 0.0, "shoulder_lift": -14.0, "elbow_flex": -74.0, "wrist_flex": -5.0,
                "wrist_roll": HOME_POSE["wrist_roll"], "gripper": HOME_POSE["gripper"]}


def main():
    robot, motors = start_live(home=UPRIGHT_POSE)
    print("Holding upright. Actual pose:", {k: round(v, 1) for k, v in read_pose(robot).items()})
    input(">>> Press Enter to glide back to the normal home pose...")
    finish_live(robot, motors, home=HOME_POSE)


if __name__ == "__main__":
    main()
