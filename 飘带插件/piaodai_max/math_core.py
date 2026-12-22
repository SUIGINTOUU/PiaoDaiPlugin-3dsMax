# -*- coding: utf-8 -*-
"""零外部依赖 3D 向量与 3x3 旋转矩阵运算库（行向量右乘约定，与 3ds Max Matrix3 保持一致）。

约定：
- 向量 v = (x, y, z)
- 3x3 矩阵 M = (row0, row1, row2)，每行为一个 3 元组
- 向量变换：v' = v @ M = (v.x*r0 + v.y*r1 + v.z*r2)
- 矩阵乘法：A @ B 表示先应用 A 再应用 B
- 右手局部标架：Row 0 = side (X), Row 1 = binormal (Y = aim x side), Row 2 = aim (Z)
"""

import math

EPS = 1e-12


def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def v_len(a):
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def v_norm(a, fallback=(0.0, 0.0, 1.0)):
    ax, ay, az = a
    l2 = ax * ax + ay * ay + az * az
    if l2 < 1e-24:
        return fallback
    inv = 1.0 / math.sqrt(l2)
    return (ax * inv, ay * inv, az * inv)


def v_lerp(a, b, t):
    u = 1.0 - t
    return (a[0] * u + b[0] * t, a[1] * u + b[1] * t, a[2] * u + b[2] * t)


def m_eye():
    return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def m_transpose(m):
    return (
        (m[0][0], m[1][0], m[2][0]),
        (m[0][1], m[1][1], m[2][1]),
        (m[0][2], m[1][2], m[2][2]),
    )


def m_mul(a, b):
    b00, b01, b02 = b[0]
    b10, b11, b12 = b[1]
    b20, b21, b22 = b[2]
    return (
        (
            a[0][0] * b00 + a[0][1] * b10 + a[0][2] * b20,
            a[0][0] * b01 + a[0][1] * b11 + a[0][2] * b21,
            a[0][0] * b02 + a[0][1] * b12 + a[0][2] * b22,
        ),
        (
            a[1][0] * b00 + a[1][1] * b10 + a[1][2] * b20,
            a[1][0] * b01 + a[1][1] * b11 + a[1][2] * b21,
            a[1][0] * b02 + a[1][1] * b12 + a[1][2] * b22,
        ),
        (
            a[2][0] * b00 + a[2][1] * b10 + a[2][2] * b20,
            a[2][0] * b01 + a[2][1] * b11 + a[2][2] * b21,
            a[2][0] * b02 + a[2][1] * b12 + a[2][2] * b22,
        ),
    )


def vm_mul(v, m):
    x, y, z = v
    r0, r1, r2 = m
    return (
        x * r0[0] + y * r1[0] + z * r2[0],
        x * r0[1] + y * r1[1] + z * r2[1],
        x * r0[2] + y * r1[2] + z * r2[2],
    )


def m_det(m):
    return v_dot(m[0], v_cross(m[1], m[2]))


def m_orthonormalize_frame(side_hint, aim_dir):
    """以 aim_dir 为第 2 行 (Z)、side_hint 投影为第 0 行 (X)，构造严格右手正交标架。"""
    z = v_norm(aim_dir, (0.0, 0.0, 1.0))
    proj = v_sub(side_hint, v_scale(z, v_dot(side_hint, z)))
    if v_len(proj) < 1e-8:
        # 挑选与 z 夹角最大的备用世界轴
        alt = (1.0, 0.0, 0.0) if abs(z[0]) < 0.8 else (0.0, 1.0, 0.0)
        proj = v_sub(alt, v_scale(z, v_dot(alt, z)))
    x = v_norm(proj, (1.0, 0.0, 0.0))
    y = v_norm(v_cross(z, x), (0.0, 1.0, 0.0))
    return (x, y, z)


def m_axis_angle(axis, angle_rad):
    """绕单位轴旋转 angle_rad（行向量右乘约定：v' = v @ R，满足右手定则）。"""
    if abs(angle_rad) < EPS:
        return m_eye()
    ax = v_norm(axis)
    x, y, z = ax
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    k = 1.0 - c
    # 列向量公式转置为行向量右乘公式（v' = v * R）：
    # 对于绕 Z 轴转 +theta: (1,0,0) -> (cos, sin, 0), (0,1,0) -> (-sin, cos, 0)
    return (
        (c + x * x * k, x * y * k + z * s, x * z * k - y * s),
        (y * x * k - z * s, c + y * y * k, y * z * k + x * s),
        (z * x * k + y * s, z * y * k - x * s, c + z * z * k),
    )


def m_min_rotation(v_from, v_to):
    """计算将单位向量 v_from 旋转到 v_to 的最短旋转矩阵（行向量右乘）。"""
    if v_len(v_from) < EPS or v_len(v_to) < EPS:
        return m_eye()
    a = v_norm(v_from)
    b = v_norm(v_to)
    dot = max(-1.0, min(1.0, v_dot(a, b)))
    if dot > 1.0 - 1e-12:
        return m_eye()
    if dot < -1.0 + 1e-10:
        # 180度反向：找任意垂直轴
        perp = (1.0, 0.0, 0.0) if abs(a[0]) < 0.8 else (0.0, 1.0, 0.0)
        axis = v_norm(v_cross(a, perp))
        return m_axis_angle(axis, math.pi)
    v = v_cross(a, b)
    inv = 1.0 / (1.0 + dot)
    # 与原版 endpoint_curl.py 完全一致的行向量最短旋转公式：
    # R = I - skew(v) + skew(v)^2 / (1 + dot)
    vx, vy, vz = v
    s01, s02 = -vz, vy
    s10, s12 = vz, -vx
    s20, s21 = -vy, vx
    # skew^2:
    q00 = -(vy * vy + vz * vz)
    q01 = vx * vy
    q02 = vx * vz
    q10 = vx * vy
    q11 = -(vx * vx + vz * vz)
    q12 = vy * vz
    q20 = vx * vz
    q21 = vy * vz
    q22 = -(vx * vx + vy * vy)
    return (
        (1.0 + q00 * inv, -s01 + q01 * inv, -s02 + q02 * inv),
        (-s10 + q10 * inv, 1.0 + q11 * inv, -s12 + q12 * inv),
        (-s20 + q20 * inv, -s21 + q21 * inv, 1.0 + q22 * inv),
    )


def m_from_euler_xy(rot_x_rad, rot_y_rad):
    """组合局部平面弯曲：围绕 X (前后弯) 与 Y (左右弯) 的指数映射矩阵（无万向节偏斜）。"""
    angle = math.hypot(rot_x_rad, rot_y_rad)
    if angle < EPS:
        return m_eye()
    axis = (rot_x_rad / angle, rot_y_rad / angle, 0.0)
    return m_axis_angle(axis, angle)


def transport_frames(directions, initial_side=(1.0, 0.0, 0.0)):
    """沿切线序列执行无扭转平行传输，生成连续标架列表。"""
    if not directions:
        return []
    frames = [m_orthonormalize_frame(initial_side, directions[0])]
    for i in range(1, len(directions)):
        prev_f = frames[-1]
        rot = m_min_rotation(prev_f[2], directions[i])
        new_side = vm_mul(prev_f[0], rot)
        frames.append(m_orthonormalize_frame(new_side, directions[i]))
    return frames


def m_slerp_approx(m_a, m_b, t):
    """通过最短轴角插值在两个 3x3 旋转矩阵间平滑插值。"""
    if t <= 0.0:
        return m_a
    if t >= 1.0:
        return m_b
    rel = m_mul(m_transpose(m_a), m_b)
    trace = rel[0][0] + rel[1][1] + rel[2][2]
    cos_ang = max(-1.0, min(1.0, (trace - 1.0) * 0.5))
    angle = math.acos(cos_ang)
    if angle < 1e-8:
        return m_a
    s = 2.0 * math.sin(angle)
    if abs(s) < 1e-5:
        # 接近 180 度退化情况：从对称矩阵 (rel + I) 最大模列提取精确旋转轴（与 C++ 核严格一致）
        c0 = (rel[0][0] + 1.0, rel[1][0], rel[2][0])
        c1 = (rel[0][1], rel[1][1] + 1.0, rel[2][1])
        c2 = (rel[0][2], rel[1][2], rel[2][2] + 1.0)
        best_c = max((c0, c1, c2), key=lambda c: c[0] * c[0] + c[1] * c[1] + c[2] * c[2])
        if v_len(best_c) > 1e-6:
            return m_mul(m_a, m_axis_angle(v_norm(best_c), angle * t))
        z = v_norm(v_lerp(m_a[2], m_b[2], t), m_b[2])
        x = v_lerp(m_a[0], m_b[0], t)
        return m_orthonormalize_frame(x, z)
    # 行向量右乘矩阵的旋转轴提取
    ax = (
        (rel[1][2] - rel[2][1]) / s,
        (rel[2][0] - rel[0][2]) / s,
        (rel[0][1] - rel[1][0]) / s,
    )
    step = m_axis_angle(ax, angle * t)
    return m_mul(m_a, step)
