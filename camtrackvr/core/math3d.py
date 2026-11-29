"""Small, dependency-light 3D math helpers.

All rotation matrices here follow the VRChat/Unity convention:

    R = Ry(yaw) @ Rx(pitch) @ Rz(roll)

i.e. Euler angles are applied in the order Z, then X, then Y.  ``euler_zxy_deg``
returns ``[x, y, z]`` in degrees (pitch, yaw, roll) to match the argument order
used by OSC tracker messages and Unity's ``Quaternion.Euler(x, y, z)``.

The helpers are deliberately pure NumPy so they can be unit tested without
MediaPipe, Qt or a camera.
"""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np

EPS = 1e-9
Z_AXIS = np.array([0.0, 0.0, 1.0])
Y_AXIS = np.array([0.0, 1.0, 0.0])
X_AXIS = np.array([1.0, 0.0, 0.0])


# ---------------------------------------------------------------------------
# Scalar helpers
# ---------------------------------------------------------------------------
def clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def wrap_deg_180(angle: float) -> float:
    """Wrap an angle in degrees to [-180, 180)."""
    return (float(angle) + 180.0) % 360.0 - 180.0


def wrap_deg_360(angle: float) -> float:
    """Wrap an angle in degrees to [0, 360)."""
    return float(angle) % 360.0


def angle_delta_deg(a: float, b: float) -> float:
    """Shortest signed angular difference ``a - b`` in degrees."""
    return wrap_deg_180(a - b)


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------
def as_vec3(value: Iterable[float] | np.ndarray) -> np.ndarray:
    return np.asarray(value, dtype=float).reshape(3)


def is_finite_vec(value: np.ndarray | Iterable[float] | None) -> bool:
    if value is None:
        return False
    try:
        arr = np.asarray(value, dtype=float)
    except (TypeError, ValueError):
        return False
    return bool(np.all(np.isfinite(arr)))


def norm(value: np.ndarray) -> float:
    return float(np.linalg.norm(value))


def normalize(value: np.ndarray, eps: float = EPS) -> np.ndarray:
    v = np.asarray(value, dtype=float)
    n = float(np.linalg.norm(v))
    if not math.isfinite(n) or n < eps:
        return np.zeros(3, dtype=float)
    return v / n


def safe_normalize(value: np.ndarray, fallback: np.ndarray | None = None, eps: float = EPS) -> np.ndarray:
    v = normalize(value, eps=eps)
    if float(np.linalg.norm(v)) < 0.5:
        if fallback is None:
            return np.array([1.0, 0.0, 0.0])
        return normalize(fallback)
    return v


def distance(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(np.asarray(a, dtype=float) - np.asarray(b, dtype=float)))


def lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    t = clamp(t, 0.0, 1.0)
    return np.asarray(a, dtype=float) * (1.0 - t) + np.asarray(b, dtype=float) * t


def project_horizontal(value: np.ndarray) -> np.ndarray:
    v = np.asarray(value, dtype=float).copy()
    v[1] = 0.0
    return v


def horizontal_angle_deg(value: np.ndarray) -> float:
    """Angle of a vector in the XZ plane, measured from +X towards +Z."""
    v = np.asarray(value, dtype=float)
    return math.degrees(math.atan2(float(v[2]), float(v[0])))


# ---------------------------------------------------------------------------
# Basic rotation matrices
# ---------------------------------------------------------------------------
def rotation_x(deg: float) -> np.ndarray:
    r = math.radians(float(deg))
    c, s = math.cos(r), math.sin(r)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=float)


def rotation_y(deg: float) -> np.ndarray:
    r = math.radians(float(deg))
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=float)


def rotation_z(deg: float) -> np.ndarray:
    r = math.radians(float(deg))
    c, s = math.cos(r), math.sin(r)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=float)


def matrix_from_euler_zxy_deg(euler_deg: Iterable[float]) -> np.ndarray:
    """Build ``R = Ry(y) @ Rx(x) @ Rz(z)`` from ``[x, y, z]`` degrees."""
    x, y, z = (float(v) for v in as_vec3(euler_deg))
    return rotation_y(y) @ rotation_x(x) @ rotation_z(z)


def euler_zxy_from_matrix(matrix: np.ndarray) -> np.ndarray:
    """Extract ``[x, y, z]`` degrees from ``R = Ry(y) @ Rx(x) @ Rz(z)``.

    Derivation (rows/cols are zero based):

        R[1,2] = -sin(x)
        R[1,0] =  cos(x) sin(z)
        R[1,1] =  cos(x) cos(z)
        R[0,2] =  sin(y) cos(x)
        R[2,2] =  cos(y) cos(x)

    At gimbal lock (cos(x) == 0) yaw and roll are not separable; roll is set to
    zero and yaw absorbs the remaining rotation.
    """
    R = np.asarray(matrix, dtype=float)
    if R.shape != (3, 3):
        raise ValueError(f"expected 3x3 matrix, got {R.shape}")
    sx = clamp(-float(R[1, 2]), -1.0, 1.0)
    x = math.asin(sx)
    cos_x = math.cos(x)

    if abs(cos_x) > 1e-6:
        y = math.atan2(float(R[0, 2]), float(R[2, 2]))
        z = math.atan2(float(R[1, 0]), float(R[1, 1]))
    else:
        z = 0.0
        sign = 1.0 if sx >= 0.0 else -1.0
        y = math.atan2(sign * float(R[0, 1]), float(R[0, 0]))

    return np.array([math.degrees(x), math.degrees(y), math.degrees(z)], dtype=float)


def rotate_about_y(points: np.ndarray, deg: float) -> np.ndarray:
    """Rotate (N,3) points or a (3,) point about the world Y axis."""
    p = np.asarray(points, dtype=float)
    R = rotation_y(deg)
    if p.ndim == 1:
        return R @ p
    return p @ R.T


# ---------------------------------------------------------------------------
# Orthonormal bases
# ---------------------------------------------------------------------------
def matrix_from_columns(right: np.ndarray, up: np.ndarray, forward: np.ndarray) -> np.ndarray:
    return np.column_stack((right, up, forward))


def orthonormal_basis_from_right(
    right_hint: np.ndarray, up_hint: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a right-handed-looking Unity basis from a right and an up hint.

    Unity relationship used throughout: ``cross(up, forward) == right`` and
    ``cross(forward, right) == up`` (for the identity basis).
    """
    r = safe_normalize(right_hint, fallback=X_AXIS)
    u0 = safe_normalize(up_hint, fallback=Y_AXIS)
    f = np.cross(r, u0)
    if norm(f) < 1e-6:
        # Degenerate hints: pick any axis perpendicular to right.
        f = np.cross(r, Z_AXIS)
        if norm(f) < 1e-6:
            f = np.cross(r, Y_AXIS)
    f = safe_normalize(f, fallback=Z_AXIS)
    u = safe_normalize(np.cross(f, r), fallback=Y_AXIS)
    r = safe_normalize(np.cross(u, f), fallback=X_AXIS)
    return r, u, f


def orthonormal_basis_from_forward(
    forward_hint: np.ndarray, up_hint: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f = safe_normalize(forward_hint, fallback=Z_AXIS)
    r = np.cross(up_hint, f)
    if norm(r) < 1e-6:
        r = np.cross(Y_AXIS, f)
    r = safe_normalize(r, fallback=X_AXIS)
    u = safe_normalize(np.cross(f, r), fallback=Y_AXIS)
    f = safe_normalize(np.cross(r, u), fallback=Z_AXIS)
    return r, u, f


def rotation_from_right_up(right_hint: np.ndarray, up_hint: np.ndarray) -> np.ndarray:
    return matrix_from_columns(*orthonormal_basis_from_right(right_hint, up_hint))


def rotation_from_forward_up(forward_hint: np.ndarray, up_hint: np.ndarray = Y_AXIS) -> np.ndarray:
    return matrix_from_columns(*orthonormal_basis_from_forward(forward_hint, up_hint))


def rotation_between_vectors(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Minimal rotation matrix taking direction ``a`` to direction ``b``."""
    a = safe_normalize(a, fallback=Z_AXIS)
    b = safe_normalize(b, fallback=Z_AXIS)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c < -0.999999:
        # 180 degree rotation around any perpendicular axis.
        axis = np.cross(a, X_AXIS)
        if norm(axis) < 1e-6:
            axis = np.cross(a, Y_AXIS)
        axis = normalize(axis)
        return 2.0 * np.outer(axis, axis) - np.eye(3)
    vx = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + vx + vx @ vx * (1.0 / (1.0 + c))
