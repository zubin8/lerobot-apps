"""IK: python -m pick.ik x y z [pitch_deg=90] [roll] [gripper]
Tip at (x,y,z) metres in the base frame, tool axis pointing `pitch` degrees below horizontal, facing outward."""
import json, math, sys
import numpy as np
from hand_follow.kinematics import fk

J = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex"]
LIM = {"shoulder_pan": 110, "shoulder_lift": 100, "elbow_flex": 95, "wrist_flex": 100}


def _f(q, heading):
    T = fk(q)
    d = T[:3, 2]
    horiz = d[0] * math.cos(heading) + d[1] * math.sin(heading)
    return np.r_[T[:3, 3], math.atan2(-d[2], horiz) * 0.1]


def solve(x, y, z, pitch, seed):
    heading = math.atan2(y, x)
    q = dict(seed); q.setdefault("wrist_roll", 0)
    tgt = np.r_[x, y, z, math.radians(pitch) * 0.1]
    for _ in range(300):
        f = _f(q, heading); e = tgt - f
        if np.abs(e).max() < 1e-5: break
        Jm = np.zeros((4, 4))
        for i, k in enumerate(J):
            q2 = dict(q); q2[k] += 0.05; Jm[:, i] = (_f(q2, heading) - f) / 0.05
        dq = np.clip(np.linalg.lstsq(Jm, e, rcond=None)[0], -4, 4)
        for i, k in enumerate(J):
            q[k] = float(np.clip(q[k] + dq[i], -LIM[k], LIM[k]))
    e = tgt - _f(q, heading)
    return q, float(np.linalg.norm(e[:3])), abs(math.degrees(e[3] * 10))


def best(x, y, z, pitch=90.0):
    pan = -math.degrees(math.atan2(y, x))
    sols = [solve(x, y, z, pitch, {"shoulder_pan": pan, "shoulder_lift": s, "elbow_flex": e, "wrist_flex": w})
            for s in (-60, -30, 0, 30) for e in (-40, 0, 40, 80) for w in (30, 70, 95)]
    return min(sols, key=lambda r: r[1] + 0.001 * r[2])


if __name__ == "__main__":
    a = sys.argv[1:]
    x, y, z = map(float, a[:3]); pitch = float(a[3]) if len(a) > 3 else 90.0
    q, err, perr = best(x, y, z, pitch)
    if len(a) > 4: q["wrist_roll"] = float(a[4])
    if len(a) > 5: q["gripper"] = float(a[5])
    print(json.dumps({k: round(v, 1) for k, v in q.items()}))
    print(f"pos err {err*1000:.1f} mm, pitch err {perr:.1f} deg", file=sys.stderr)
