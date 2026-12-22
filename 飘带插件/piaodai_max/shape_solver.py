# -*- coding: utf-8 -*-
"""链条造型与端点回卷核心解算器（纯 Python 实现，零外部依赖）。

包含：
1. C 形弯（前后 / 左右）：沿弧长均匀分布曲率
2. S 形弯（前后 / 左右）：零净角正弦曲率分布，形成平滑 S 形剪影
3. 扭转分布（Twist）：支持 Linear / EaseIn / EaseOut / S-Curve 衰减曲线
4. 端点回卷（Endpoint Curl）：纯叠加渐进局部回卷解算器，适配短骨链并严格保骨长
"""

import math
from .math_core import (
    EPS,
    m_axis_angle,
    m_eye,
    m_from_euler_xy,
    m_min_rotation,
    m_mul,
    m_orthonormalize_frame,
    m_transpose,
    v_add,
    v_len,
    v_norm,
    v_scale,
    vm_mul,
)

# 与原版 endpoint_curl.py 保持一致的参数常量
CURL_DEFAULTS = dict(
    curl_a=0.0,
    curl_b=0.0,
    curl_a_plane=0.0,
    curl_b_plane=0.0,
    curl_a_range=0.3,
    curl_b_range=0.3,
)

class CurlGeometryError(ValueError):
    pass


def apply_endpoint_curl(lengths, base_frames, settings):
    """纯叠加渐进局部回卷（零迭代、零全局拉直冲突、适配 4~8 节短骨链并严格保骨长），返回 (points, frames, valid)。"""
    n = len(lengths)
    if n == 0:
        return [(0.0, 0.0, 0.0)], [], True

    p = {k: float(settings.get(k, v)) for k, v in CURL_DEFAULTS.items()}
    a_deg = p["curl_a"]
    b_deg = p["curl_b"]
    if n < 2 or (abs(a_deg) < 1e-6 and abs(b_deg) < 1e-6):
        pts = [(0.0, 0.0, 0.0)]
        for L, f in zip(lengths, base_frames):
            pts.append(v_add(pts[-1], v_scale(f[2], L)))
        return pts, list(base_frames), True

    rels = [base_frames[0]]
    for i in range(1, n):
        rels.append(m_mul(base_frames[i], m_transpose(base_frames[i - 1])))

    total = float(sum(lengths)) or 1.0
    mids = []
    acc = 0.0
    for L in lengths:
        w = L / total
        mids.append(acc + 0.5 * w)
        acc += w

    w_a = [0.0] * n
    w_b = [0.0] * n
    rng_a = max(0.05, min(1.0, p["curl_a_range"]))
    rng_b = max(0.05, min(1.0, p["curl_b_range"]))

    for i in range(n):
        da = mids[i]
        if da <= rng_a:
            u = 1.0 - da / rng_a
            w_a[i] = u * u * (3.0 - 2.0 * u)
        db = 1.0 - mids[i]
        if db <= rng_b:
            u = 1.0 - db / rng_b
            w_b[i] = u * u * (3.0 - 2.0 * u)

    if sum(w_a) < 1e-6:
        w_a[0] = 1.0
    if sum(w_b) < 1e-6:
        w_b[-1] = 1.0

    sa = sum(w_a)
    sb = sum(w_b)
    w_a = [v / sa for v in w_a]
    w_b = [v / sb for v in w_b]

    amp_a = math.radians(a_deg)
    amp_b = math.radians(b_deg)
    pl_a = math.radians(p["curl_a_plane"])
    pl_b = math.radians(p["curl_b_plane"])
    ca, sa_p = math.cos(pl_a), math.sin(pl_a)
    cb, sb_p = math.cos(pl_b), math.sin(pl_b)

    frms = []
    pts = [(0.0, 0.0, 0.0)]
    for i in range(n):
        cur_f = rels[0] if i == 0 else m_mul(rels[i], frms[i - 1])
        cur_f = m_orthonormalize_frame(cur_f[0], cur_f[2])

        da_ang = amp_a * w_a[i]
        if abs(da_ang) > 1e-7:
            axis_a = v_norm(v_add(v_scale(cur_f[0], ca), v_scale(cur_f[1], sa_p)), cur_f[0])
            rot_a = m_axis_angle(axis_a, da_ang)
            cur_f = m_orthonormalize_frame(vm_mul(cur_f[0], rot_a), vm_mul(cur_f[2], rot_a))

        db_ang = amp_b * w_b[i]
        if abs(db_ang) > 1e-7:
            axis_b = v_norm(v_add(v_scale(cur_f[0], cb), v_scale(cur_f[1], sb_p)), cur_f[0])
            rot_b = m_axis_angle(axis_b, db_ang)
            cur_f = m_orthonormalize_frame(vm_mul(cur_f[0], rot_b), vm_mul(cur_f[2], rot_b))

        frms.append(cur_f)
        pts.append(v_add(pts[-1], v_scale(cur_f[2], lengths[i])))

    return pts, frms, True


# -----------------------------------------------------------------------------
# 二、链条综合造型解算器（C弯 + S弯 + 端点回卷 + 扭转分布）
# -----------------------------------------------------------------------------

def twist_profile(u, mode="linear"):
    """计算归一化位置 u in [0, 1] 上的扭转权重。"""
    u = max(0.0, min(1.0, u))
    if mode == "ease_in":
        return u * u
    if mode == "ease_out":
        return 1.0 - (1.0 - u) * (1.0 - u)
    if mode == "smooth":
        return u * u * (3.0 - 2.0 * u)
    return u


def _arc_parameters(lengths):
    """返回每段骨节的归一化权重、中点位置与起点位置。"""
    total = float(sum(lengths))
    if total < EPS:
        n = len(lengths)
        w = [1.0 / max(1, n)] * n
    else:
        w = [L / total for L in lengths]
    mids = []
    starts = []
    acc = 0.0
    for wi in w:
        starts.append(acc)
        mids.append(acc + 0.5 * wi)
        acc += wi
    return w, starts, mids


def solve_chain_shape(
    lengths,
    base_frames=None,
    bend_fb=0.0,
    bend_side=0.0,
    s_fb=0.0,
    s_side=0.0,
    twist=0.0,
    twist_mode="linear",
    bend_bias=0.0,
    curl_settings=None,
    extra_local_deltas=None,
    additive=True,
):
    """解算整条链在链参考系下的各节正交标架与点坐标。

    参数说明：
    - lengths: 各节骨长列表 [L_0, ..., L_{n-1}]
    - base_frames: 基准标架列表（additive=True 时从当前基准形态增量叠加；否则从笔直 Z 轴重建）
    - bend_fb / bend_side: C 形总弯曲角度（度），前后(绕X)/左右(绕Y)
    - s_fb / s_side: S 形弯曲幅度（度），前半段与后半段反向平滑弯折
    - twist: 总扭转角度（度），绕各自切线轴 Z 顺滑分布
    - bend_bias: 弯曲重心偏移 [-1, +1]（<0 偏向根部，>0 偏向尖端）
    - curl_settings: 端点回卷字典（curl_a, curl_b, curl_a_plane, curl_b_plane, curl_a_range, curl_b_range）
    - extra_local_deltas: 可选额外逐节增量旋转 [(rx_rad, ry_rad, rz_rad), ...]（用于波浪/动态叠加）
    """
    n = len(lengths)
    if n == 0:
        return {"points": [(0.0, 0.0, 0.0)], "frames": [], "curl_valid": True}

    if additive and base_frames is not None and len(base_frames) == n:
        init_frames = list(base_frames)
    else:
        init_frames = [m_eye() for _ in range(n)]

    # 提取基准相邻骨节的相对局部旋转（保证全 0 参数时严格恒等还原 base_frames！）
    rel_base = [init_frames[0]]
    for i in range(1, n):
        rel_base.append(m_mul(init_frames[i], m_transpose(init_frames[i - 1])))

    weights, _starts, mids = _arc_parameters(lengths)

    # 重心权重分布（bend_bias in [-1, 1]）
    bias = max(-0.95, min(0.95, float(bend_bias)))
    raw_c_w = []
    for i in range(n):
        u = mids[i]
        factor = max(0.05, 1.0 + bias * (2.0 * u - 1.0))
        raw_c_w.append(weights[i] * factor)
    sum_cw = sum(raw_c_w) or 1.0
    c_weights = [w / sum_cw for w in raw_c_w]

    # S 弯余弦权重（支持弯曲重心 bend_bias 偏移拐点位置，同时保持零净角正负抵消）
    gamma_s = math.pow(2.0, -bias * 1.35)
    raw_s = [math.cos(math.pi * math.pow(max(0.0, min(1.0, mids[i])), gamma_s)) * weights[i] for i in range(n)]
    if n >= 2:
        total_w = sum(weights) or 1.0
        weighted_mean = sum(raw_s) / total_w
        raw_s = [raw_s[i] - weighted_mean * weights[i] for i in range(n)]
        pos_sum = sum(abs(v) for v in raw_s) * 0.5
        s_weights = [v / pos_sum if pos_sum > EPS else 0.0 for v in raw_s]
    else:
        s_weights = [0.0]

    bend_fb_rad = math.radians(bend_fb)
    bend_side_rad = math.radians(bend_side)
    s_fb_rad = math.radians(s_fb)
    s_side_rad = math.radians(s_side)

    # 逐节累积施加 C 弯、S 弯及额外波浪角增量（统一按本节局部轴左乘 delta_m）
    frames = []
    for i in range(n):
        rx = bend_fb_rad * c_weights[i] + s_fb_rad * s_weights[i]
        ry = bend_side_rad * c_weights[i] + s_side_rad * s_weights[i]
        rz = 0.0
        if extra_local_deltas is not None and i < len(extra_local_deltas):
            erx, ery, erz = extra_local_deltas[i]
            rx += erx
            ry += ery
            rz += erz

        delta_m = m_from_euler_xy(rx, ry)
        if abs(rz) > EPS:
            delta_m = m_mul(m_axis_angle((0.0, 0.0, 1.0), rz), delta_m)

        if i == 0:
            # 根节点：按根骨自身局部轴施加根段曲率（行向量左乘）
            frame_i = m_mul(delta_m, init_frames[0])
        else:
            # 先沿父骨姿态还原原始相对朝向，再按本节局部轴施加增量弯曲
            frame_i = m_mul(delta_m, m_mul(rel_base[i], frames[i - 1]))
        # 严格正交化防止浮点漂移
        frame_i = m_orthonormalize_frame(frame_i[0], frame_i[2])
        frames.append(frame_i)

    # 固定长度端点回卷（在 C/S 造型之后保持整体弦向平衡）
    curl_valid = True
    if curl_settings:
        has_curl = (
            abs(float(curl_settings.get("curl_a", 0.0))) > 1e-6
            or abs(float(curl_settings.get("curl_b", 0.0))) > 1e-6
        )
        if has_curl and n >= 2:
            try:
                _c_pts, frames, curl_valid = apply_endpoint_curl(lengths, frames, curl_settings)
            except CurlGeometryError:
                curl_valid = False

    # 沿各节自身切线轴施加扭转分布（不影响骨节指向与端点位置）
    twist_rad = math.radians(twist)
    if abs(twist_rad) > EPS:
        twisted = []
        for i in range(n):
            u = float(i) / float(max(1, n - 1)) if n > 1 else 1.0
            ang = twist_rad * twist_profile(u, twist_mode)
            f = frames[i]
            rot_tw = m_axis_angle(f[2], ang)
            nf = m_mul(f, rot_tw)
            twisted.append(m_orthonormalize_frame(nf[0], nf[2]))
        frames = twisted

    # 累加固定骨长得到 3D 点坐标（用于轮廓预览与游离控制器驱动）
    points = [(0.0, 0.0, 0.0)]
    for i in range(n):
        points.append(v_add(points[-1], v_scale(frames[i][2], lengths[i])))

    return {
        "points": points,
        "frames": frames,
        "curl_valid": curl_valid,
    }
