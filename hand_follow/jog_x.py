"""Kinematics check, no camera: slowly move the arm along x only (toward / away from you), one step per Enter.

Watch the gripper tip: it should slide horizontally (same height, same tilt) toward you on + and away on -.

    python -m hand_follow.jog_x
"""

import argparse
import time

from hand_follow.arm import HOME_POSE, XKinematics, finish_live, start_live

STEPS_CM = [+2, 0, -2, 0, +5, 0, -4, 0]
JOG_SPEED_M_S = 0.015   # move along the x line at 1.5 cm/s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--motor-p", type=int, default=16, help="motor stiffness (LeRobot default 16)")
    ap.add_argument("--motor-i", type=int, default=0, help="servo integral gain (LeRobot default 0)")
    ap.add_argument("--accel", type=int, default=None, help="servo Acceleration register 0-254 (LeRobot: 254)")
    ap.add_argument("--log", default=None, help="save commanded vs actual joint positions to this .json")
    args = ap.parse_args()
    print(f"motor stiffness P = {args.motor_p}")
    kin = XKinematics()
    robot, motors = start_live(args.motor_p, accel=args.accel, motor_i=args.motor_i)
    if args.log:
        motors.log = []
    x = 0.0
    try:
        for cm in STEPS_CM:
            pose = kin.pose(cm / 100)
            what = "home" if cm == 0 else f"{abs(cm)} cm {'TOWARD you' if cm > 0 else 'AWAY from you'}"
            input(f">>> Enter: move to {what}  "
                  f"(lift {pose['shoulder_lift'] - HOME_POSE['shoulder_lift']:+.0f}, "
                  f"elbow {pose['elbow_flex'] - HOME_POSE['elbow_flex']:+.0f}, "
                  f"wrist {pose['wrist_flex'] - HOME_POSE['wrist_flex']:+.0f} deg)")
            target = cm / 100
            while motors.running and abs(target - x) > 1e-6:  # walk along the line in tiny steps
                x += max(-JOG_SPEED_M_S * 0.01, min(JOG_SPEED_M_S * 0.01, target - x))
                motors.set_goal(kin.pose(x))
                time.sleep(0.01)
            if not motors.go_and_wait(pose):
                print(f"did not get there (motor error: {motors.error!r})")
                break
        print("Jog sequence done.")
    except KeyboardInterrupt:
        print()
    finally:
        if args.log and motors.log:
            import json
            log, motors.log = motors.log, None
            with open(args.log, "w") as f:
                json.dump(log, f)
            print(f"saved {args.log}")
        finish_live(robot, motors)


if __name__ == "__main__":
    main()
