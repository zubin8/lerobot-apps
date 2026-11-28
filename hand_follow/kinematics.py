"""SO-101 forward kinematics from the official URDF (urdf/so101_new_calib.urdf, TheRobotStudio/SO-ARM100),
plus the x-only IK Cobra uses. LeRobot joint degrees map 1:1 to URDF joint angles (new_calib zero = mid range).

    python -m hand_follow.kinematics       # prints where the gripper is at home and a few x moves
"""

import math
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np

URDF = Path(__file__).parent / "urdf" / "so101_new_calib.urdf"
CHAIN = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper_frame_joint"]
PLANAR = ["shoulder_lift", "elbow_flex", "wrist_flex"]  # the joints x-motion uses


def _rpy(r, p, y):
    cr, sr, cp, sp, cy, sy = math.cos(r), math.sin(r), math.cos(p), math.sin(p), math.cos(y), math.sin(y)
    return np.array([[cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr],
                     [sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr],
                     [-sp, cp * sr, cp * cr]])


def _axis_angle(axis, a):
    x, y, z = axis
    c, s, C = math.cos(a), math.sin(a), 1 - math.cos(a)
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def _load():
    joints = {}
    for j in ET.parse(URDF).getroot().findall("joint"):  # top-level only (skip <transmission>)
        o = j.find("origin")
        T = np.eye(4)
        T[:3, :3] = _rpy(*map(float, o.get("rpy").split()))
        T[:3, 3] = list(map(float, o.get("xyz").split()))
        ax = j.find("axis")
        joints[j.get("name")] = (T, np.array(list(map(float, ax.get("xyz").split()))) if ax is not None else None)
    return [(n, *joints[n]) for n in CHAIN]


_CHAIN = _load()


def fk(pose_deg: dict) -> np.ndarray:
    """4x4 transform of the gripper frame (tool tip) in the base frame, for a pose in LeRobot degrees."""
    T = np.eye(4)
    for name, origin, axis in _CHAIN:
        T = T @ origin
        if name in pose_deg and axis is not None and axis.any():
            R = np.eye(4)
            R[:3, :3] = _axis_angle(axis, math.radians(pose_deg[name]))
            T = T @ R
    return T


def x_direction(home: dict) -> np.ndarray:
    """Horizontal unit vector in the arm's plane, pointing from the base out toward the gripper ("toward you")."""
    T = np.eye(4)
    for name, origin, axis in _CHAIN:  # world axis of shoulder_lift (horizontal; normal of the arm plane)
        T = T @ origin
        if name == "shoulder_lift":
            n = T[:3, :3] @ axis
            break
        if axis is not None and axis.any():
            R = np.eye(4)
            R[:3, :3] = _axis_angle(axis, math.radians(home[name]))
            T = T @ R
    u = np.cross(n, [0, 0, 1.0])
    u /= np.linalg.norm(u)
    tip = fk(home)[:3, 3]
    return u if tip @ u >= 0 else -u


def _features(pose, u):
    T = fk(pose)
    p = T[:3, 3]
    fwd = T[:3, 2]  # tool axis; keep its angle in the arm plane constant = constant camera pitch
    return np.array([p @ u, p[2], math.atan2(fwd[2], fwd @ u)])


def pose_for_x(dx: float, home: dict, u: np.ndarray | None = None) -> tuple[dict, float]:
    """Pose with the tool moved dx metres along u (same height, same pitch). Returns (pose, residual metres)."""
    u = x_direction(home) if u is None else u
    target = _features(home, u) + np.array([dx, 0.0, 0.0])
    pose = dict(home)
    for _ in range(20):
        f = _features(pose, u)
        err = target - f
        err[2] = (err[2] + math.pi) % (2 * math.pi) - math.pi
        if np.abs(err[:2]).max() < 1e-5 and abs(err[2]) < 1e-4:
            break
        J = np.zeros((3, 3))
        for i, k in enumerate(PLANAR):
            p2 = dict(pose)
            p2[k] += 0.01
            d = _features(p2, u) - f
            d[2] = (d[2] + math.pi) % (2 * math.pi) - math.pi
            J[:, i] = d / 0.01
        step = np.linalg.lstsq(J, err, rcond=None)[0]
        step = np.clip(step, -10, 10)  # degrees per iteration
        for i, k in enumerate(PLANAR):
            pose[k] += step[i]
    f = _features(pose, u)
    return pose, float(np.hypot(*(target - f)[:2]))


if __name__ == "__main__":
    from hand_follow.arm import HOME_POSE

    T = fk(HOME_POSE)
    u = x_direction(HOME_POSE)
    print("home tool position (m):", np.round(T[:3, 3], 3), " x direction:", np.round(u, 3))
    for dx in (-0.05, -0.02, 0.02, 0.05, 0.08):
        p, res = pose_for_x(dx, HOME_POSE, u)
        print(f"dx {dx:+.2f} m -> " + "  ".join(f"{k} {p[k] - HOME_POSE[k]:+6.1f}" for k in PLANAR)
              + f"   (miss {res * 1000:.1f} mm)")
