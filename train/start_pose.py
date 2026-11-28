"""Bring BOTH arms to the start pose (= the fold pose set with #setfoldON) before each recorded take.

The follower glides there normally. The leader is moved with its own motors at low strength (it is easy to hold
back by hand), then released again, so leader and follower start every take matched and in the same pose.
Uses the buses of the LeRobot robot/teleop objects that the recording already has open.
"""

import time

SPEED_DEG_S = 30.0
HZ = 50
LEADER_TORQUE = 350          # of 1000: gentle, enough to lift the leader's own weight


def _legs(start: dict, target: dict) -> list[dict]:
    """Like armctl.common.safe_move: go via a raised pose if the straight path would dip toward the table."""
    from pick.jog_server import heights
    ha, hb = heights(start), heights(target)
    for i in range(1, 40):
        t = i / 40
        h = heights({k: start[k] + t * (target[k] - start[k]) for k in target})
        if any(h[k] < min(ha[k], hb[k]) - 0.005 for k in h):
            return [dict(start, shoulder_lift=-60.0, elbow_flex=40.0, wrist_flex=60.0), target]
    return [target]


def go_to_start(robot, teleop, should_stop=lambda: False, wait_until=None):
    """Move both arms to the start pose. If wait_until is given, keep BOTH holding there (leader stiff) until it
    returns True, then release the leader."""
    from armctl.common import load_fold
    target = load_fold()
    fb, lb = robot.bus, teleop.bus
    f = {m: float(v) for m, v in fb.sync_read("Present_Position").items()}
    ld = {m: float(v) for m, v in lb.sync_read("Present_Position").items()}
    limits = lb.sync_read("Torque_Limit", normalize=False)
    lb.sync_write("Torque_Limit", {m: LEADER_TORQUE for m in limits}, normalize=False)
    lb.sync_write("Goal_Position", ld)             # hold where it is at the moment torque comes on
    lb.enable_torque()
    try:
        for leg in _legs(f, target):
            leg = {m: leg[m] for m in f}
            dur = max(max(abs(leg[m] - f[m]) for m in f), max(abs(leg[m] - ld[m]) for m in ld)) / SPEED_DEG_S
            n = max(1, int(dur * HZ))
            f0, l0 = dict(f), dict(ld)
            for i in range(1, n + 1):
                if should_stop():
                    return
                t = i / n
                s = t * t * (3 - 2 * t)              # smooth start and stop
                f = {m: f0[m] + s * (leg[m] - f0[m]) for m in f0}
                ld = {m: l0[m] + s * (leg[m] - l0[m]) for m in l0}
                fb.sync_write("Goal_Position", f)
                lb.sync_write("Goal_Position", ld)
                time.sleep(1 / HZ)
        time.sleep(0.5)                              # let both settle
        if wait_until is not None:
            wait_until()
    finally:
        lb.disable_torque()                          # leader loose again: you drive from here
        lb.sync_write("Torque_Limit", dict(limits), normalize=False)
