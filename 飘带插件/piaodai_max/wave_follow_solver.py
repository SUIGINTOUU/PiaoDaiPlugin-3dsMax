# -*- coding: utf-8 -*-
"""波浪传导、原版级 SpringMagic 子帧跟随、紧贴初始不炸开、无缝微风、拖地外铺与多链蒙皮联合解算器 v2.2。"""

import math
from . import native_bridge
from .math_core import (
    m_axis_angle,
    m_min_rotation,
    m_mul,
    m_orthonormalize_frame,
    m_slerp_approx,
    m_transpose,
    v_add,
    v_cross,
    v_dot,
    v_len,
    v_lerp,
    v_norm,
    v_scale,
    v_sub,
    vm_mul,
)


def _quintic_smooth01(x):
    t = max(0.0, min(1.0, float(x)))
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0)


def _min_rotation_safe(u_from, u_to, fallback_axis=None):
    """防 180° 翻转奇点的最短旋转矩阵（反平行时锁定上一帧侧向轴连续旋转）。"""
    a = v_norm(u_from, (0.0, 0.0, 1.0))
    b = v_norm(u_to, a)
    d = v_dot(a, b)
    if d < -0.995:
        ax = fallback_axis if fallback_axis is not None else (1.0, 0.0, 0.0)
        proj = v_sub(ax, v_scale(a, v_dot(ax, a)))
        if v_len(proj) < 1e-4:
            alt = (0.0, 1.0, 0.0) if abs(a[0]) > 0.8 else (1.0, 0.0, 0.0)
            proj = v_sub(alt, v_scale(a, v_dot(alt, a)))
        return m_axis_angle(v_norm(proj, (1.0, 0.0, 0.0)), math.pi)
    return m_min_rotation(a, b)


def _apply_true_gravity_to_frame(frame, gravity, pin_env, joint_idx, joint_count):
    """真物理世界 -Z 重力下垂（负值可反重力上浮），带根硬尾软悬链线过渡与 180° 倒立防奇点保护。"""
    g_val = float(gravity)
    env = float(pin_env)
    if abs(g_val) <= 1e-5 or env <= 1e-5:
        return frame
    t_dir = frame[2]
    side_v = frame[0]
    if joint_count > 1:
        u = float(joint_idx) / float(joint_count - 1)
        catenary_w = 0.35 + 0.65 * (u ** 0.85)
    else:
        catenary_w = 1.0
    g_eff = abs(g_val) * env * catenary_w
    g_axis = (0.0, 0.0, -1.0) if g_val >= 0.0 else (0.0, 0.0, 1.0)
    pull_mag = g_eff * 2.4 + (g_eff * g_eff) * 3.8
    raw_g = v_add(t_dir, v_scale(g_axis, pull_mag))
    if v_len(raw_g) < 1e-3:
        raw_g = v_add(raw_g, v_scale(side_v, 0.12))
    g_dir = v_norm(raw_g, g_axis)
    rot_g = _min_rotation_safe(t_dir, g_dir, fallback_axis=side_v)
    return m_orthonormalize_frame(vm_mul(side_v, rot_g), g_dir)


def _apply_world_wind_to_frame(
    frame,
    wind_strength,
    wind_dir_deg,
    wind_gust,
    pin_env,
    joint_idx,
    joint_count,
    chain_idx=0,
    time_frame=0.0,
    loop_mode=False,
    loop_span=0.0,
):
    """世界空间无缝微风（支持风力/风向/阵风起伏；开启无缝循环时自动按整数周期对齐，闭环 0° 误差）。"""
    ws = max(0.0, float(wind_strength))
    env = float(pin_env)
    if ws <= 1e-5 or env <= 1e-5:
        return frame

    t_dir = frame[2]
    side_v = frame[0]
    if joint_count > 1:
        u = float(joint_idx) / float(joint_count - 1)
        w_env = 0.25 + 0.75 * (u ** 0.9)
    else:
        w_env = 1.0

    rad = math.radians(float(wind_dir_deg))
    wx, wy = math.cos(rad), math.sin(rad)
    w_dir = (wx, wy, 0.0)
    w_lat = (-wy, wx, 0.0)

    gust = max(0.0, min(1.0, float(wind_gust)))
    joint_lag = float(joint_idx) * 0.55 + float(chain_idx) * 0.35

    if loop_mode and loop_span > 1e-4:
        k_cycles = max(1, int(math.floor(float(loop_span) / 24.0 + 0.5)))
        base_phase = 2.0 * math.pi * (float(time_frame) / float(loop_span)) * float(k_cycles)
        omega1 = base_phase
        omega2 = base_phase * 2.0
    else:
        omega1 = float(time_frame) * (2.0 * math.pi / 26.0)
        omega2 = omega1 * 1.73

    gust_wave = 1.0 + gust * (
        0.55 * math.sin(omega1 - joint_lag)
        + 0.28 * math.sin(omega2 - joint_lag * 1.4 + 1.1)
    )
    flutter = gust * 0.22 * math.sin(omega1 * 1.0 + joint_lag * 0.95 + float(chain_idx) * 0.7)

    pull_mag = ws * env * w_env * max(0.05, gust_wave) * 1.45
    wind_vec = (
        w_dir[0] * pull_mag + w_lat[0] * (pull_mag * flutter),
        w_dir[1] * pull_mag + w_lat[1] * (pull_mag * flutter),
        0.10 * pull_mag * (0.5 + 0.5 * gust),
    )
    raw_w = v_add(t_dir, wind_vec)
    if v_len(raw_w) < 1e-3:
        raw_w = v_add(raw_w, v_scale(side_v, 0.12))
    out_dir = v_norm(raw_w, t_dir)
    rot_w = _min_rotation_safe(t_dir, out_dir, fallback_axis=side_v)
    return m_orthonormalize_frame(vm_mul(side_v, rot_w), out_dir)


STIFFNESS_PROFILE_IDS = {
    "uniform": 0,
    "root_stiff": 1,
    "tip_stiff": 2,
}


def resolve_stiffness_profile_id(profile):
    if isinstance(profile, int):
        return max(0, min(2, profile))
    return STIFFNESS_PROFILE_IDS.get(str(profile or "uniform").strip().lower(), 0)


def apply_stiffness_profile(sp_base, profile_id, k_sim, n_sim):
    """三档根尾刚度分布（0=均匀, 1=根硬尾软, 2=根软尾硬），与 C++17 核心 100% 同源。"""
    pid = int(profile_id)
    if pid == 0 or n_sim <= 1:
        return sp_base
    u = float(k_sim - 1) / float(n_sim - 1)
    sp_stiff = min(0.98, sp_base + (1.0 - sp_base) * 0.55)
    sp_soft = max(0.02, sp_base * 0.65)
    if pid == 1:
        return sp_stiff + (sp_soft - sp_stiff) * u
    if pid == 2:
        return sp_soft + (sp_stiff - sp_soft) * u
    return sp_base


def compute_relative_wind_vector(d_root, dt_frames, chain_total_len, rel_wind_strength, max_root_step=0.0):
    """根据根骨真实位移速度反推 3D 迎面相对风向量（方向 = -速度，长度 = 归一化有效风力）。
    自动按飘带链长归一化，厘米/米制场景表现一致；支持瞬移截断防起风炸飞。
    """
    rws = max(0.0, float(rel_wind_strength))
    if rws <= 1e-5:
        return (0.0, 0.0, 0.0)
    dt = max(1e-4, float(dt_frames))
    dx, dy, dz = float(d_root[0]), float(d_root[1]), float(d_root[2])
    step_len = math.sqrt(dx * dx + dy * dy + dz * dz)
    if step_len <= 1e-6:
        return (0.0, 0.0, 0.0)
    mrs = max(0.0, float(max_root_step))
    if mrs > 1e-5:
        step_cap = mrs * dt
        if step_len > step_cap:
            sc = step_cap / step_len
            dx, dy, dz = dx * sc, dy * sc, dz * sc
            step_len = step_cap
    vx, vy, vz = dx / dt, dy / dt, dz / dt
    speed = step_len / dt
    ref_speed = max(float(chain_total_len) * 0.12, 1e-4)
    speed_norm = speed / ref_speed
    eff_ws = rws * min(2.2, (speed_norm / (1.0 + 0.35 * speed_norm)) * 1.35)
    if eff_ws <= 1e-5:
        return (0.0, 0.0, 0.0)
    inv_sp = 1.0 / speed
    return (-vx * inv_sp * eff_ws, -vy * inv_sp * eff_ws, -vz * inv_sp * eff_ws)


def _apply_rel_wind_to_frame(
    frame,
    rel_wind_vec,
    wind_gust,
    pin_env,
    joint_idx,
    joint_count,
    chain_idx=0,
    time_frame=0.0,
    loop_mode=False,
    loop_span=0.0,
):
    """迎面相对风吹拂（3D 方向向量 + 轻微顺气流抖动；与 C++17 核心 apply_rel_wind_to_frame 100% 同源）。"""
    if rel_wind_vec is None:
        return frame
    ws = v_len(rel_wind_vec)
    env = float(pin_env)
    if ws <= 1e-5 or env <= 1e-5:
        return frame

    t_dir = frame[2]
    side_v = frame[0]
    if joint_count > 1:
        u = float(joint_idx) / float(joint_count - 1)
        w_env = 0.25 + 0.75 * (u ** 0.9)
    else:
        w_env = 1.0

    w_dir = v_scale(rel_wind_vec, 1.0 / ws)
    alt = (1.0, 0.0, 0.0) if abs(w_dir[0]) < 0.8 else (0.0, 1.0, 0.0)
    w_lat = v_norm(v_sub(alt, v_scale(w_dir, v_dot(alt, w_dir))), (1.0, 0.0, 0.0))

    gust = max(0.18, min(1.0, float(wind_gust) * 0.75 + 0.12))
    joint_lag = float(joint_idx) * 0.52 + float(chain_idx) * 0.37

    if loop_mode and loop_span > 1e-4:
        k_cycles = max(1, int(math.floor(float(loop_span) / 20.0 + 0.5)))
        base_phase = 2.0 * math.pi * (float(time_frame) / float(loop_span)) * float(k_cycles)
        omega1 = base_phase
        omega2 = base_phase * 2.0
    else:
        omega1 = float(time_frame) * (2.0 * math.pi / 20.0)
        omega2 = omega1 * 1.67

    gust_wave = 1.0 + gust * (
        0.32 * math.sin(omega1 - joint_lag)
        + 0.18 * math.sin(omega2 - joint_lag * 1.3 + 0.8)
    )
    flutter = gust * 0.20 * math.sin(omega1 + joint_lag * 0.9 + float(chain_idx) * 0.65)
    pull_mag = ws * env * w_env * max(0.08, gust_wave) * 1.35
    wind_vec = v_add(v_scale(w_dir, pull_mag), v_scale(w_lat, pull_mag * flutter))
    raw_w = v_add(t_dir, wind_vec)
    if v_len(raw_w) < 1e-3:
        raw_w = v_add(raw_w, v_scale(side_v, 0.12))
    out_dir = v_norm(raw_w, t_dir)
    rot_w = _min_rotation_safe(t_dir, out_dir, fallback_axis=side_v)
    return m_orthonormalize_frame(vm_mul(side_v, rot_w), out_dir)


def evaluate_pose_guide_at_frame(frame_val, pose_guides, guide_weight, radius=8.0, loop_mode=False, loop_span=0.0):
    """在指定时间帧评估「两帧定剪影引导」的目标姿态与平滑权重 (guide_chains, eff_w)。"""
    gw = max(0.0, min(1.0, float(guide_weight)))
    if not pose_guides or gw <= 1e-5:
        return None, 0.0
    r_win = max(3.0, float(radius))
    f_now = float(frame_val)
    best_list = []
    for gf_k, g_chains in pose_guides.items():
        if not g_chains:
            continue
        gf = float(gf_k)
        dist = abs(f_now - gf)
        if loop_mode and loop_span > 1e-4:
            dist = min(dist, abs(loop_span - (dist % loop_span)))
        if dist < r_win:
            w = _quintic_smooth01(1.0 - dist / r_win)
            if w > 1e-5:
                best_list.append((w, g_chains))
    if not best_list:
        return None, 0.0
    best_list.sort(key=lambda x: x[0], reverse=True)
    if len(best_list) == 1:
        return best_list[0][1], best_list[0][0] * gw
    w0, ch0 = best_list[0]
    w1, ch1 = best_list[1]
    eff_w = min(1.0, max(w0, w1)) * gw
    blend_t = w1 / max(1e-6, w0 + w1)
    if blend_t <= 1e-4 or len(ch0) != len(ch1):
        return ch0, eff_w
    blended = []
    for c_i in range(len(ch0)):
        c_a, c_b = ch0[c_i], ch1[c_i]
        if len(c_a) != len(c_b):
            blended.append(c_a)
        else:
            blended.append([m_slerp_approx(c_a[j], c_b[j], blend_t) for j in range(len(c_a))])
    return blended, eff_w


def _compute_chain_outward_dirs(root_positions_f0, base_frames_f0, lengths_list, com_xy=None):
    """计算每条飘带/裙摆链条在水平面内的朝外辐射方向（供道袍/汉服下蹲自动外铺使用）。"""
    num_c = len(root_positions_f0)
    if num_c == 0:
        return []

    if com_xy is not None:
        use_center = (float(com_xy[0]), float(com_xy[1]))
    elif num_c >= 3:
        cx = sum(p[0] for p in root_positions_f0) / float(num_c)
        cy = sum(p[1] for p in root_positions_f0) / float(num_c)
        use_center = (cx, cy)
    else:
        use_center = None

    out = []
    for c_idx in range(num_c):
        rp = root_positions_f0[c_idx]
        ox = oy = 0.0
        if use_center is not None:
            ox = rp[0] - use_center[0]
            oy = rp[1] - use_center[1]
        if math.hypot(ox, oy) < 1e-3 and c_idx < len(base_frames_f0) and base_frames_f0[c_idx]:
            # 若根部重合在质心上，改用首节/中段水平朝向作为朝外参考
            bf_c = base_frames_f0[c_idx]
            lens_c = lengths_list[c_idx] if c_idx < len(lengths_list) else []
            px, py = rp[0], rp[1]
            for j, L in enumerate(lens_c):
                if j < len(bf_c):
                    px += bf_c[j][2][0] * L
                    py += bf_c[j][2][1] * L
            if use_center is not None:
                ox = px - use_center[0]
                oy = py - use_center[1]
            else:
                ox = px - rp[0]
                oy = py - rp[1]
        h = math.hypot(ox, oy)
        if h > 1e-4:
            out.append((ox / h, oy / h, 0.0))
        else:
            out.append(None)
    return out


def _build_chain_neighbor_map(root_positions_f0, base_frames_f0, lengths_list):
    """为环形宽摆（>=3 链）预计算相邻链条邻接关系，用于单子步内柔和周向连带防尖顶。"""
    num_c = len(root_positions_f0)
    if num_c < 3:
        return [[] for _ in range(num_c)]

    mids = []
    avg_len = 0.0
    for c_idx in range(num_c):
        p = root_positions_f0[c_idx]
        bf_c = base_frames_f0[c_idx]
        lens_c = lengths_list[c_idx]
        tot_l = sum(lens_c)
        avg_len += tot_l
        half_j = max(0, len(lens_c) // 2)
        for j in range(half_j):
            if j < len(bf_c):
                p = v_add(p, v_scale(bf_c[j][2], lens_c[j]))
        mids.append(p)
    avg_len = max(1.0, avg_len / float(num_c))
    max_dist = avg_len * 1.15

    nb_map = [[] for _ in range(num_c)]
    for i in range(num_c):
        cand = []
        for j in range(num_c):
            if i == j:
                continue
            d = v_len(v_sub(mids[i], mids[j]))
            if d <= max_dist:
                cand.append((d, j))
        cand.sort(key=lambda x: x[0])
        for d, j in cand[:2]:
            w = max(0.35, 1.0 - (d / max(max_dist, 1e-4)) * 0.55)
            nb_map[i].append((j, w))
    return nb_map


def compute_wave_envelope(
    frame,
    start_frame=0.0,
    end_frame=100.0,
    wave_mode="fade_in_mid",
    fade_in_frames=8.0,
    fade_out_end=False,
    mid_key_frames=None,
    mid_ramp_frames=4.0,
):
    if wave_mode == "constant":
        return 1.0

    f = float(frame)
    sf = float(start_frame)
    ef = float(end_frame)
    if ef < sf:
        sf, ef = ef, sf

    fi = max(0.0, float(fade_in_frames))
    mr = max(1.0, float(mid_ramp_frames))

    anchors = [sf]
    if wave_mode == "fade_in_mid" and mid_key_frames:
        for kf in mid_key_frames:
            kfv = float(kf)
            if sf < kfv < ef:
                anchors.append(kfv)
    if fade_out_end and ef > sf:
        anchors.append(ef)
    anchors = sorted(set(anchors))

    if f <= sf:
        return 0.0 if fi > 1e-5 or wave_mode == "fade_in_mid" else 1.0
    if fade_out_end and ef > sf and f >= ef:
        return 0.0

    for a in anchors:
        if abs(f - a) < 1e-6:
            return 0.0

    left_candidates = [a for a in anchors if a < f]
    right_candidates = [a for a in anchors if a > f]
    left_a = max(left_candidates) if left_candidates else None
    right_a = min(right_candidates) if right_candidates else None
    seg_span = (right_a - left_a) if (left_a is not None and right_a is not None) else None

    w_left = 1.0
    if left_a is not None:
        raw_rl = fi if abs(left_a - sf) < 1e-6 else mr
        if raw_rl > 1e-5:
            eff_rl = min(raw_rl, seg_span * 0.5) if seg_span is not None else raw_rl
            w_left = _quintic_smooth01((f - left_a) / max(1e-4, eff_rl))

    w_right = 1.0
    if right_a is not None:
        raw_rr = fi if (fade_out_end and abs(right_a - ef) < 1e-6) else mr
        if raw_rr > 1e-5:
            eff_rr = min(raw_rr, seg_span * 0.5) if seg_span is not None else raw_rr
            w_right = _quintic_smooth01((right_a - f) / max(1e-4, eff_rr))

    return w_left * w_right


def compute_wave_deltas(
    lengths,
    frame,
    start_frame=0.0,
    end_frame=100.0,
    amp_fb=15.0,
    amp_side=0.0,
    twist_amp=0.0,
    period=24.0,
    wavelength=1.0,
    phase_deg=0.0,
    twist_phase_deg=90.0,
    direction=1.0,
    taper_root=0.25,
    taper_tip=1.2,
    wave_mode="fade_in_mid",
    fade_in_frames=8.0,
    fade_out_end=False,
    mid_key_frames=None,
    mid_ramp_frames=4.0,
):
    n = len(lengths)
    if n == 0:
        return []

    sf_val = min(float(start_frame), float(end_frame))
    if wave_mode != "constant" and (abs(float(frame) - sf_val) < 1e-6 or float(frame) < sf_val):
        return [(0.0, 0.0, 0.0) for _ in range(n)]

    eff_fade_in = max(1.0, float(fade_in_frames)) if wave_mode == "fade_in_only" else float(fade_in_frames)
    env_time = compute_wave_envelope(
        frame=frame,
        start_frame=start_frame,
        end_frame=end_frame,
        wave_mode=wave_mode,
        fade_in_frames=eff_fade_in,
        fade_out_end=fade_out_end,
        mid_key_frames=mid_key_frames,
        mid_ramp_frames=mid_ramp_frames,
    )
    if env_time <= 1e-9:
        return [(0.0, 0.0, 0.0) for _ in range(n)]

    period = max(1.0, float(period))
    total = float(sum(lengths)) or 1.0
    mids = []
    acc = 0.0
    for L in lengths:
        w = L / total
        mids.append(acc + 0.5 * w)
        acc += w

    phase0 = math.radians(phase_deg)
    tw_phase = math.radians(twist_phase_deg)
    a_fb = math.radians(amp_fb) * env_time
    a_side = math.radians(amp_side) * env_time
    a_tw = math.radians(twist_amp) * env_time
    dir_sign = 1.0 if direction >= 0 else -1.0
    norm_scale = 1.0 / max(1.0, math.sqrt(float(n) * 0.5))

    deltas = []
    for i in range(n):
        u = float(i) / float(max(1, n - 1)) if n > 1 else 1.0
        env = taper_root + (taper_tip - taper_root) * u
        theta = 2.0 * math.pi * ((float(frame) - float(start_frame)) / period - dir_sign * mids[i] * wavelength) + phase0
        s_val = math.sin(theta) * env * norm_scale
        tw_val = math.sin(theta + tw_phase) * env * norm_scale
        deltas.append((a_fb * s_val, a_side * s_val, a_tw * tw_val))
    return deltas


def _compute_anchor_envelope(idx, num_frames, follow_mode, key_indices, ramp_frames, end_ramp_frames, loop_mode=False, frame_list=None, pin_start_end=(True, True)):
    """v2.6.2：Pass 1 始终保持 100% 纯粹自然物理（pin_env=1.0, approach_r=0.0），
    绝不中途变硬或骤关重力/微风，也绝不在临近尾帧猛冲；
    所有锚点精确 0.0° 贴合与循环闭环过线全部交由 Pass 2 升余弦逐节错峰平滑补差完成。
    """
    return 1.0, 0.0


def _apply_soft_anchor_residual_matching(
    frame_list,
    solved_by_frame,
    base_world_frames_list,
    root_positions_list,
    lengths_list,
    rel_base_list,
    follow_mode,
    loop_mode=False,
    key_indices=None,
    ramp_frames=6.0,
    end_ramp_frames=8.0,
    pin_start_end=(True, True),
    max_bend_deg=0.0,
    col_enabled=False,
    colliders_by_frame=None,
    collision_cfg=None,
    outward_dirs=None,
    com_xy=None,
    native_scene=None,
    side_memory=None,
    rest_clearances=None,
    hit_frames_out=None,
    cloth_samples=None,
    weft_pairs=None,
    weft_strength=0.90,
):
    """v2.6.2 柔顺锚点 Pass 2：最小加加速度 (C2) 逐节错峰平滑补差 + 连续碰撞防穿保护。
    - 保留物理本体全部波浪、延迟与重力弧度，只在区间过渡窗内平滑分摊残余角度差；
    - 根先入弧、尾尖滞后收尾（C2 零一/二阶导数无缝衔接），到达锚点精准 0.0° 贴合；
    - 无缝循环 + 仅首尾/趋近K帧时，首尾统一按 F0 原姿态对称过线，首尾 0.0000° 严格闭环；
    - 开碰撞时按「防穿优先」做连续投影：未穿帮处 0.0° 严格锁定原 Pose，穿帮处沿表面丝滑滑开、零闪跳。
    """
    num_frames = len(frame_list)
    num_c = len(lengths_list)
    if follow_mode == "free" or num_frames <= 1 or num_c == 0:
        return

    f_first = frame_list[0]
    f_last = frame_list[-1]
    ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    # 1. 构建排序锚点表：每项为 (idx, target_frame_key)
    anchor_map = {}
    if loop_mode:
        anchor_map[0] = f_first
        anchor_map[num_frames - 1] = f_first  # 循环模式下首尾统一以 F0 原姿态为准，确保 0° 无缝闭环
        if follow_mode == "guide_keys" and key_indices:
            for k in key_indices:
                ki = int(k)
                if 0 < ki < (num_frames - 1):
                    anchor_map[ki] = frame_list[ki]
    else:
        pin_s = bool(pin_start_end[0]) if pin_start_end else True
        pin_e = bool(pin_start_end[1]) if (pin_start_end and len(pin_start_end) > 1) else True
        if pin_s:
            anchor_map[0] = f_first
        if pin_e:
            anchor_map[num_frames - 1] = f_last
        if follow_mode == "guide_keys" and key_indices:
            for k in key_indices:
                ki = int(k)
                if 0 <= ki < num_frames:
                    anchor_map[ki] = frame_list[ki]

    if not anchor_map:
        return

    anchor_indices = sorted(anchor_map.keys())

    # 2. 计算每个锚点处各链各关节的世界空间残余旋转（行向量约定：sol * R_world = tgt => R_world = sol^T * tgt）
    res_rots_by_anchor = {}
    for a_idx in anchor_indices:
        f_a = frame_list[a_idx]
        tgt_f = anchor_map[a_idx]
        per_c = []
        for c_idx in range(num_c):
            sol_c = solved_by_frame[f_a][c_idx]
            tgt_c = base_world_frames_list[c_idx][tgt_f]
            per_c.append([m_mul(m_transpose(sol_c[j]), tgt_c[j]) for j in range(len(sol_c))])
        res_rots_by_anchor[a_idx] = per_c

    # 3. 逐帧计算 C2 逐节错峰平滑补差并写回（同一区间内左右锚点宽度互斥，绝不互相打架）
    r_out_base = max(2.0, float(ramp_frames))
    r_end_base = max(2.0, float(end_ramp_frames))
    max_bd = float(max_bend_deg)
    apply_bend = (max_bd > 1e-4 and max_bd < 179.5)
    bend_fn = None
    if apply_bend:
        from .collision_solver import apply_max_bend_angle_limit
        bend_fn = apply_max_bend_angle_limit

    modified_frames = []
    for idx, f in enumerate(frame_list):
        if idx in anchor_map:
            tgt_f = anchor_map[idx]
            new_all = []
            for c_idx in range(num_c):
                new_all.append([tuple(row for row in frm) for frm in base_world_frames_list[c_idx][tgt_f]])
            solved_by_frame[f] = new_all
            modified_frames.append(idx)
            continue

        left_cands = [a for a in anchor_indices if a < idx]
        right_cands = [a for a in anchor_indices if a > idx]
        left_a = max(left_cands) if left_cands else None
        right_a = min(right_cands) if right_cands else None

        t_cur = float(f)
        if loop_mode:
            seam_w = max(r_out_base, r_end_base)
            raw_wl = (seam_w if left_a == 0 else max(r_out_base, 5.0)) if left_a is not None else 0.0
            raw_wr = (seam_w if right_a == num_frames - 1 else max(r_out_base, 5.0)) if right_a is not None else 0.0
        else:
            raw_wl = r_out_base if left_a is not None else 0.0
            raw_wr = (r_end_base if (right_a == num_frames - 1) else max(r_out_base, 5.0)) if right_a is not None else 0.0

        if left_a is not None and right_a is not None:
            seg_span = max(1e-4, float(frame_list[right_a]) - float(frame_list[left_a]))
            # 若仅有单段大区间（如纯首尾），允许过渡窗适度舒展到半段以内，显著降低峰值加速度
            if loop_mode and left_a == 0 and right_a == num_frames - 1:
                min_spread = seg_span * 0.42
                raw_wl = max(raw_wl, min_spread)
                raw_wr = max(raw_wr, min_spread)
            if raw_wl + raw_wr > seg_span and (raw_wl + raw_wr) > 1e-5:
                sc = seg_span / (raw_wl + raw_wr)
                eff_wl = max(0.25, raw_wl * sc)
                eff_wr = max(0.25, raw_wr * sc)
            else:
                eff_wl = raw_wl
                eff_wr = raw_wr
        else:
            eff_wl = raw_wl
            eff_wr = raw_wr

        u_l_lin = 0.0
        if left_a is not None and eff_wl > 1e-5:
            d_l = t_cur - float(frame_list[left_a])
            if 0.0 < d_l < eff_wl:
                u_l_lin = 1.0 - (d_l / eff_wl)

        u_r_lin = 0.0
        if right_a is not None and eff_wr > 1e-5:
            d_r = float(frame_list[right_a]) - t_cur
            if 0.0 < d_r < eff_wr:
                u_r_lin = 1.0 - (d_r / eff_wr)

        if u_l_lin <= 1e-6 and u_r_lin <= 1e-6:
            continue

        # 选择当前起作用的那个锚点（由于 eff_wl + eff_wr <= seg_span，左右两侧天然互斥无重叠干扰）
        use_left = (u_l_lin >= u_r_lin)
        a_use = left_a if use_left else right_a
        u_lin = u_l_lin if use_left else u_r_lin
        # 升余弦钟形包络：零首尾斜率且峰值加速度比五次幂低 35%，落地与过线丝滑无突冲
        q_base = 0.5 * (1.0 - math.cos(math.pi * u_lin))
        if q_base <= 1e-6:
            continue

        is_loop_seam = bool(loop_mode and a_use in (0, num_frames - 1))
        is_pass_through = bool(is_loop_seam or (0 < a_use < (num_frames - 1)))
        # 非循环尾帧收尾采用直达当前基准姿态的柔和缓停（加速度最低、自然落定）；
        # 循环交界与中间手K锚点采用世界残余右乘旋转（保留物理惯性波浪丝滑穿过锚点，不断速度）
        use_direct_settle = bool((not loop_mode) and (a_use == num_frames - 1))
        res_c_all = res_rots_by_anchor[a_use]
        cur_all = solved_by_frame[f]
        new_all = []
        for c_idx in range(num_c):
            fc = cur_all[c_idx]
            rc = res_c_all[c_idx]
            bf_cur = base_world_frames_list[c_idx][f]
            nc = len(fc)
            rels_c = rel_base_list[c_idx][f]
            out_c = []
            for j in range(nc):
                u_j = (float(j) / float(max(1, nc - 1))) if nc > 1 else 0.0
                if is_pass_through:
                    # 循环交界与中间手K均需丝滑穿过锚点，左右对称温和错峰指数确保过线零折角
                    p_exp = 0.92 + 0.24 * u_j
                else:
                    # 非循环首帧放开 / 尾帧落定：根先入弧 (p=0.86)，尾尖滞后柔顺收尾 (p=1.22)
                    p_exp = (1.22 - 0.36 * u_j) if use_left else (0.86 + 0.36 * u_j)
                w_j = q_base ** p_exp
                if w_j <= 1e-6:
                    cf = fc[j]
                elif use_direct_settle:
                    cf = m_slerp_approx(fc[j], bf_cur[j], w_j)
                else:
                    corr = m_slerp_approx(ident, rc[j], w_j)
                    cf = m_mul(fc[j], corr)
                    cf = m_orthonormalize_frame(cf[0], cf[2])
                if apply_bend and bend_fn is not None and j > 0:
                    kin_c = m_mul(rels_c[j], out_c[j - 1])
                    kin_c = m_orthonormalize_frame(kin_c[0], kin_c[2])
                    nd_l, ns_l, was_lim = bend_fn(kin_c[2], cf[2], cf[0], max_bend_deg=max_bd)
                    if was_lim:
                        cf = m_orthonormalize_frame(ns_l, nd_l)
                out_c.append(cf)
            new_all.append(out_c)
        solved_by_frame[f] = new_all
        modified_frames.append(idx)

    # 4. 策略 A（防穿优先）连续碰撞安全保护：仅推开真正穿进碰撞体/地面的骨节，未穿帮处保持 0.0° 精确原 Pose，彻底消灭 !hit 闪跳
    if col_enabled and modified_frames and isinstance(collision_cfg, dict):
        col_floor_en = bool(collision_cfg.get("floor_enabled", False))
        has_cols = bool(colliders_by_frame)
        if col_floor_en or has_cols:
            col_floor_z = float(collision_cfg.get("floor_z", 0.0))
            col_floor_off = float(collision_cfg.get("floor_layer_offset", 0.0))
            col_floor_spr = bool(collision_cfg.get("floor_spread", True))
            col_margin = float(collision_cfg.get("margin", 0.5))
            col_fric = float(collision_cfg.get("friction", 0.25))
            col_soft = float(collision_cfg.get("softness", 0.55)) * 0.5
            col_sj = int(collision_cfg.get("start_joint", 1))
            col_fit = bool(collision_cfg.get("fit_rest_pose", False))
            from .collision_solver import resolve_segment_collision_ex
            cloth_resolve_fn = None
            if cloth_samples:
                from .collision_solver import resolve_cloth_samples_on_chains
                cloth_resolve_fn = resolve_cloth_samples_on_chains
            pass2_col_cfg = dict(collision_cfg)
            pass2_col_cfg["softness"] = col_soft
            w_str_val = float(weft_strength) if weft_strength is not None else 0.90

            use_nat = bool(native_scene is not None and getattr(native_scene, "valid", False))
            for idx in modified_frames:
                if loop_mode and idx == num_frames - 1:
                    continue  # 尾帧最后直接镜像首帧，保证首尾 0.0000° 严格一致
                f = frame_list[idx]
                cols_f = (colliders_by_frame.get(f) or []) if has_cols else []
                if (not cols_f) and (not col_floor_en):
                    continue
                can_nat_f = use_nat and native_bridge.can_use_native_for_colliders(cols_f)
                if can_nat_f:
                    native_scene.sync_colliders(cols_f)
                cur_all = solved_by_frame[f]
                f_hit = False
                for c_idx in range(num_c):
                    fc = list(cur_all[c_idx])
                    lens = lengths_list[c_idx]
                    jp = root_positions_list[c_idx][f]
                    out_d = outward_dirs[c_idx] if (outward_dirs is not None and c_idx < len(outward_dirs)) else None
                    rels_c = rel_base_list[c_idx][f]
                    for j in range(len(fc)):
                        L = lens[j]
                        if j >= col_sj:
                            cur_dir = fc[j][2]
                            cur_side = fc[j][0]
                            cur_tip = v_add(jp, v_scale(cur_dir, L))
                            if can_nat_f:
                                nr = native_scene.resolve_segment_ex(
                                    jp, cur_tip, L, (0.0, 0.0, 0.0),
                                    floor_enabled=col_floor_en, floor_z=col_floor_z,
                                    margin=col_margin, friction=col_fric,
                                    side_hint=cur_side, softness=col_soft,
                                    seg_id=(c_idx, j), floor_layer_offset=col_floor_off,
                                    floor_spread=col_floor_spr, outward_dir=out_d,
                                    fit_rest_pose=col_fit, com_xy=com_xy, allow_relax_rest=False,
                                )
                                col_tip, _v, hit = nr[0], nr[1], nr[2]
                            else:
                                col_tip, _v, hit, _p = resolve_segment_collision_ex(
                                    jp, cur_tip, L, (0.0, 0.0, 0.0), cols_f,
                                    floor_enabled=col_floor_en, floor_z=col_floor_z,
                                    margin=col_margin, friction=col_fric,
                                    side_hint=cur_side, softness=col_soft,
                                    side_memory=side_memory, seg_id=(c_idx, j),
                                    floor_layer_offset=col_floor_off, floor_spread=col_floor_spr,
                                    outward_dir=out_d, rest_clearances=rest_clearances,
                                    fit_rest_pose=col_fit, com_xy=com_xy, allow_relax_rest=False,
                                )
                            if hit:
                                f_hit = True
                                c_dir = v_norm(v_sub(col_tip, jp), cur_dir)
                                rot_c = _min_rotation_safe(cur_dir, c_dir, fallback_axis=cur_side)
                                n_side = v_norm(vm_mul(cur_side, rot_c), cur_side)
                                fc[j] = m_orthonormalize_frame(n_side, c_dir)
                                if apply_bend and bend_fn is not None and j > 0:
                                    kin_c = m_mul(rels_c[j], fc[j - 1])
                                    kin_c = m_orthonormalize_frame(kin_c[0], kin_c[2])
                                    nd_l, ns_l, was_lim = bend_fn(kin_c[2], fc[j][2], fc[j][0], max_bend_deg=max_bd)
                                    if was_lim:
                                        fc[j] = m_orthonormalize_frame(ns_l, nd_l)
                        jp = v_add(jp, v_scale(fc[j][2], L))
                    cur_all[c_idx] = fc
                if f_hit and hit_frames_out is not None:
                    hit_frames_out.add(f)
                roots_f = [root_positions_list[c_idx][f] for c_idx in range(num_c)]
                if weft_pairs and w_str_val > 1e-4 and (cols_f or col_floor_en):
                    if _apply_python_weft_bridges(
                        cur_all, roots_f, lengths_list, None, weft_pairs, cols_f,
                        pass2_col_cfg, side_memory=side_memory, rest_clearances=rest_clearances,
                        com_xy=com_xy, allow_relax_rest=False, weft_strength=w_str_val,
                    ):
                        f_hit = True
                        if hit_frames_out is not None:
                            hit_frames_out.add(f)
                        if apply_bend and bend_fn is not None:
                            for c_idx in range(num_c):
                                fc_b = cur_all[c_idx]
                                rels_c = rel_base_list[c_idx][f]
                                for j in range(1, len(fc_b)):
                                    kin_c = m_mul(rels_c[j], fc_b[j - 1])
                                    kin_c = m_orthonormalize_frame(kin_c[0], kin_c[2])
                                    nd_l, ns_l, was_lim = bend_fn(kin_c[2], fc_b[j][2], fc_b[j][0], max_bend_deg=max_bd)
                                    if was_lim:
                                        fc_b[j] = m_orthonormalize_frame(ns_l, nd_l)
                if cloth_resolve_fn is not None and (cols_f or col_floor_en):
                    cur_all, cloth_hit, _touched = cloth_resolve_fn(
                        cur_all, roots_f, lengths_list, cloth_samples, cols_f,
                        floor_enabled=col_floor_en, floor_z=col_floor_z,
                        margin=col_margin, softness=col_soft, start_joint=col_sj,
                        side_memory=side_memory, passes=3,
                        floor_layer_offset=col_floor_off, floor_spread=col_floor_spr,
                        outward_dirs=outward_dirs, rest_clearances=rest_clearances,
                        fit_rest_pose=col_fit, com_xy=com_xy, allow_relax_rest=False,
                        native_scene=(native_scene if can_nat_f else None),
                    )
                    solved_by_frame[f] = cur_all
                    if cloth_hit:
                        f_hit = True
                        if hit_frames_out is not None:
                            hit_frames_out.add(f)
                        if apply_bend and bend_fn is not None:
                            for c_idx in range(num_c):
                                fc_b = cur_all[c_idx]
                                rels_c = rel_base_list[c_idx][f]
                                for j in range(1, len(fc_b)):
                                    kin_c = m_mul(rels_c[j], fc_b[j - 1])
                                    kin_c = m_orthonormalize_frame(kin_c[0], kin_c[2])
                                    nd_l, ns_l, was_lim = bend_fn(kin_c[2], fc_b[j][2], fc_b[j][0], max_bend_deg=max_bd)
                                    if was_lim:
                                        fc_b[j] = m_orthonormalize_frame(ns_l, nd_l)
            if loop_mode:
                solved_by_frame[f_last] = [list(c_f) for c_f in solved_by_frame[f_first]]


def solve_dynamic_follow(
    frame_list,
    lengths,
    base_world_positions,
    base_world_frames,
    delay_frames=1.5,
    follow_weight=0.75,
    stiffness=0.45,
    damping=0.65,
    tip_scale=1.25,
    gravity=0.0,
    loop_mode=False,
    affect_root=False,
    spring_mode=True,
    follow_mode="guide_keys",
    mid_key_frames=None,
    ramp_frames=6.0,
    end_ramp_frames=12.0,
    z_amp=1.0,
    z_trans=1.0,
    collision_cfg=None,
    colliders_by_frame=None,
    return_meta=False,
    inertia_scale=1.0,
    max_root_step=0.0,
    max_bend_deg=0.0,
    stiffness_profile="uniform",
    rel_wind_strength=0.0,
    wind_gust=0.35,
    pose_guides=None,
    pose_guide_weight=0.75,
    chain_idx_for_guide=0,
):
    n = len(lengths)
    num_frames = len(frame_list)
    if n == 0 or num_frames == 0:
        return ({}, {}, set()) if return_meta else {}

    in_sc = max(0.0, min(1.0, float(inertia_scale)))
    max_rs = max(0.0, float(max_root_step))
    max_bd = max(0.0, min(179.0, float(max_bend_deg)))
    stiff_pid = resolve_stiffness_profile_id(stiffness_profile)
    rw_str = max(0.0, float(rel_wind_strength))
    rw_gust = max(0.0, min(1.0, float(wind_gust)))
    chain_total_len = max(1e-3, sum(float(L) for L in lengths))
    loop_span_cl = float(frame_list[-1] - frame_list[0]) if num_frames > 1 else 0.0
    guide_rad_cl = max(5.0, min(12.0, float(ramp_frames) * 1.5)) if ramp_frames else 8.0
    use_classic_carry = (in_sc < 0.9999 or max_rs > 1e-6)
    _classic_carry_fn = None
    if use_classic_carry:
        from .collision_solver import compute_damped_carry_root as _classic_carry_fn

    key_indices = []
    if follow_mode == "guide_keys" and mid_key_frames:
        for kf in mid_key_frames:
            ki = _find_frame_index_approx(frame_list, kf)
            if ki >= 0:
                key_indices.append(ki)

    seg_collide_fn = None
    col_start_joint = 1
    col_floor_en = False
    col_floor_z = 0.0
    col_floor_layer_offset = 0.0
    col_floor_spread = True
    col_margin = 0.5
    col_friction = 0.25
    col_softness = 0.55
    col_fit_rest = False
    col_com_xy = None
    rest_clear_fn = None
    side_memory = {}
    if collision_cfg and collision_cfg.get("enabled"):
        col_start_joint = max(0, int(collision_cfg.get("start_joint", 1)))
        col_floor_en = bool(collision_cfg.get("floor_enabled", False))
        col_floor_z = float(collision_cfg.get("floor_z", 0.0))
        col_floor_layer_offset = float(collision_cfg.get("floor_layer_offset", 0.0))
        col_floor_spread = bool(collision_cfg.get("floor_spread", True))
        col_margin = float(collision_cfg.get("margin", 0.5))
        col_friction = float(collision_cfg.get("friction", 0.25))
        col_softness = float(collision_cfg.get("softness", 0.55))
        col_fit_rest = bool(collision_cfg.get("fit_rest_pose", False))
        col_com_xy = collision_cfg.get("com_xy")
        try:
            from .collision_solver import compute_rest_clearances, resolve_segment_collision_ex
            seg_collide_fn = resolve_segment_collision_ex
            rest_clear_fn = compute_rest_clearances
        except ImportError:
            seg_collide_fn = None
            rest_clear_fn = None

    rel_base_by_frame = {}
    for f in frame_list:
        bf = base_world_frames[f]
        rels = [bf[0]]
        for i in range(1, n):
            rels.append(m_mul(bf[i], m_transpose(bf[i - 1])))
        rel_base_by_frame[f] = rels

    if loop_mode and num_frames > 1:
        cycle_frames = frame_list[:-1]
        sim_sequence = cycle_frames + cycle_frames + cycle_frames + list(frame_list)
        record_start_idx = len(cycle_frames) * 3
    else:
        sim_sequence = list(frame_list)
        record_start_idx = 0

    f0 = sim_sequence[0]
    root_p0 = base_world_positions[f0]
    cur_frames = list(base_world_frames[f0])
    tip_pos = []
    p_acc = root_p0
    for i in range(n):
        p_acc = v_add(p_acc, v_scale(cur_frames[i][2], lengths[i]))
        tip_pos.append(p_acc)
    tip_vel = [(0.0, 0.0, 0.0) for _ in range(n)]
    z_lat_smooth = [0.0 for _ in range(n)]

    delay_val = max(0.0, float(delay_frames))
    stiff_base = max(0.02, min(1.0, float(stiffness)))
    damp_base = max(0.05, min(1.0, float(damping)))
    weight_global = max(0.0, min(1.0, float(follow_weight)))
    z_amp_val = max(0.0, min(2.5, float(z_amp)))
    z_trans_val = max(0.05, min(1.0, float(z_trans)))
    use_z_ctrl = (abs(z_amp_val - 1.0) > 1e-4) or (z_trans_val < 0.9999)

    rest_clearances = None
    allow_relax_cl = not bool(loop_mode)
    if seg_collide_fn is not None and col_fit_rest and rest_clear_fn is not None and colliders_by_frame:
        cols_f0_cl = colliders_by_frame.get(f0) or []
        if cols_f0_cl:
            raw_rc = rest_clear_fn(
                [root_p0],
                [cur_frames],
                [lengths],
                cols_f0_cl,
                cloth_samples=None,
                margin=col_margin,
                start_joint=col_start_joint,
                side_memory=None,
                com_xy=col_com_xy,
            )
            mapped_rc = {}
            for (ck_r, sid_r), val_r in raw_rc.items():
                if isinstance(sid_r, tuple) and len(sid_r) == 2 and isinstance(sid_r[0], tuple) and len(sid_r[0]) == 2:
                    mapped_rc[(ck_r, (("cl", sid_r[0][1]), sid_r[1]))] = val_r
                else:
                    mapped_rc[(ck_r, sid_r)] = val_r
            rest_clearances = mapped_rc

    results = {}
    push_vecs_by_frame = {}
    hit_frames = set()
    prev_root_cl = base_world_positions[sim_sequence[0]]
    cycle_len_cl = max(1, num_frames - 1)

    for step_idx, f in enumerate(sim_sequence):
        root_p = base_world_positions[f]
        bf = base_world_frames[f]
        rels = rel_base_by_frame[f]

        if use_classic_carry and _classic_carry_fn is not None and step_idx > 0:
            d_raw_cl = v_sub(root_p, prev_root_cl)
            carry_cl = _classic_carry_fn(d_raw_cl, (1.0, 1.0, 1.0), max_root_step=max_rs, inertia_scale=in_sc)
            if v_len(carry_cl) > 1e-8:
                for _ti in range(n):
                    tip_pos[_ti] = v_add(tip_pos[_ti], carry_cl)
        prev_root_cl = root_p

        if step_idx >= record_start_idx:
            rec_idx = step_idx - record_start_idx
            pin_env, approach_r = _compute_anchor_envelope(
                rec_idx, num_frames, follow_mode, key_indices, ramp_frames, end_ramp_frames, loop_mode=loop_mode, frame_list=frame_list
            )
        elif loop_mode and follow_mode in ("guide_keys", "pin_ends"):
            warm_idx = step_idx % cycle_len_cl
            pin_env, approach_r = _compute_anchor_envelope(
                warm_idx, num_frames, follow_mode, key_indices, ramp_frames, end_ramp_frames, loop_mode=True, frame_list=frame_list
            )
        else:
            pin_env, approach_r = 1.0, 0.0

        if pin_env <= 1e-6:
            p_reset = root_p
            for i in range(n):
                p_reset = v_add(p_reset, v_scale(bf[i][2], lengths[i]))
                tip_pos[i] = p_reset
                tip_vel[i] = (0.0, 0.0, 0.0)
                z_lat_smooth[i] = 0.0

        eff_weight = weight_global * pin_env
        frame_cols = colliders_by_frame.get(f, []) if colliders_by_frame else []

        new_frames = []
        frame_pushes = []
        joint_pos = root_p

        cl_guide_chains, cl_guide_w = evaluate_pose_guide_at_frame(
            f, pose_guides, pose_guide_weight, radius=guide_rad_cl, loop_mode=loop_mode, loop_span=loop_span_cl
        )
        if cl_guide_chains is not None and cl_guide_w > 1e-4 and chain_idx_for_guide < len(cl_guide_chains):
            g_ch_f = cl_guide_chains[chain_idx_for_guide]
            if len(g_ch_f) == n:
                bf = [m_slerp_approx(bf[j], g_ch_f[j], cl_guide_w) for j in range(n)]
                rels = [bf[0]] + [m_mul(bf[j], m_transpose(bf[j - 1])) for j in range(1, n)]

        cl_rw_vec = None
        if rw_str > 1e-5 and step_idx > 0:
            cl_dt = max(0.05, abs(float(f) - float(sim_sequence[step_idx - 1])))
            cl_dr = v_sub(root_p, base_world_positions[sim_sequence[step_idx - 1]])
            cl_rw_vec = compute_relative_wind_vector(cl_dr, cl_dt, chain_total_len, rw_str, max_root_step=max_rs)

        for i in range(n):
            L = lengths[i]
            if i == 0:
                kin_frame = bf[0]
            else:
                kin_frame = m_mul(rels[i], new_frames[i - 1])
                kin_frame = m_orthonormalize_frame(kin_frame[0], kin_frame[2])

            target_frame = kin_frame
            target_dir = target_frame[2]
            if abs(gravity) > 1e-5 and pin_env > 1e-5:
                target_frame = _apply_true_gravity_to_frame(target_frame, gravity, pin_env, i, n)
                target_dir = target_frame[2]
            if cl_rw_vec is not None and pin_env > 1e-5:
                target_frame = _apply_rel_wind_to_frame(
                    target_frame, cl_rw_vec, rw_gust, pin_env, i, n,
                    chain_idx=chain_idx_for_guide, time_frame=float(f) - float(frame_list[0]),
                    loop_mode=loop_mode, loop_span=loop_span_cl,
                )
                target_dir = target_frame[2]

            target_tip = v_add(joint_pos, v_scale(target_dir, L))
            joint_push = (0.0, 0.0, 0.0)

            if pin_env <= 1e-6:
                solved_frame = bf[i]
                tip_pos[i] = v_add(joint_pos, v_scale(solved_frame[2], L))
                tip_vel[i] = (0.0, 0.0, 0.0)
                z_lat_smooth[i] = 0.0
            elif (i == 0 and not affect_root) or eff_weight <= 1e-6 or delay_val <= 1e-5:
                solved_frame = target_frame
                cur_tip = target_tip
                cur_v = (0.0, 0.0, 0.0)
                if seg_collide_fn is not None and i >= col_start_joint:
                    cur_tip, cur_v, hit, joint_push = seg_collide_fn(
                        joint_pos, cur_tip, L, cur_v, frame_cols,
                        floor_enabled=col_floor_en,
                        floor_z=col_floor_z,
                        margin=col_margin,
                        friction=col_friction,
                        side_hint=target_frame[0],
                        softness=col_softness,
                        side_memory=side_memory,
                        seg_id=("cl", i),
                        floor_layer_offset=col_floor_layer_offset,
                        floor_spread=col_floor_spread,
                        rest_clearances=rest_clearances,
                        fit_rest_pose=col_fit_rest,
                        com_xy=col_com_xy,
                        allow_relax_rest=allow_relax_cl,
                    )
                    if hit:
                        if step_idx >= record_start_idx:
                            hit_frames.add(f)
                        c_dir = v_norm(v_sub(cur_tip, joint_pos), target_dir)
                        solved_frame = m_orthonormalize_frame(
                            vm_mul(target_frame[0], m_min_rotation(target_dir, c_dir)), c_dir
                        )
                tip_pos[i] = cur_tip
                tip_vel[i] = cur_v
                z_lat_smooth[i] = 0.0
            else:
                u = float(i) / float(max(1, n - 1)) if n > 1 else 1.0
                flex = 1.0 + (tip_scale - 1.0) * u
                eff_delay = max(0.05, delay_val * flex)
                alpha = 1.0 / (1.0 + eff_delay)

                r_stag_cl = max(0.0, (approach_r - 0.16 * u) / max(0.25, 1.0 - 0.16 * u)) if (approach_r > 1e-4 and follow_mode in ("guide_keys", "pin_ends")) else 0.0
                steer_cl = _quintic_smooth01(r_stag_cl) if r_stag_cl > 1e-4 else 0.0
                if steer_cl > 1e-5:
                    target_frame = m_slerp_approx(target_frame, bf[i], steer_cl * 0.42)
                    target_dir = target_frame[2]
                    target_tip = v_add(joint_pos, v_scale(target_dir, L))
                stiff_j = apply_stiffness_profile(stiff_base, stiff_pid, i + 1, n)
                eff_stiff = min(0.95, stiff_j + (0.88 - stiff_j) * steer_cl * 0.18)
                if cl_guide_w > 1e-4:
                    eff_stiff = min(0.98, eff_stiff + (0.98 - eff_stiff) * (cl_guide_w ** 1.35) * 0.70)
                eff_damp = min(0.96, damp_base + (0.94 - damp_base) * steer_cl * 0.22)

                if spring_mode:
                    k_spring = min(0.95, eff_stiff * alpha * 1.45)
                    c_damp = max(0.05, min(0.98, eff_damp))
                    disp = v_sub(target_tip, tip_pos[i])
                    vel = v_add(v_scale(tip_vel[i], 1.0 - c_damp * 0.72), v_scale(disp, k_spring))
                    if abs(gravity) > 1e-5 and pin_env > 1e-5:
                        g_imp = -float(gravity) * L * 0.08 * pin_env * (0.35 + 0.65 * u)
                        vel = (vel[0], vel[1], vel[2] + g_imp)
                    max_speed = max(L * 1.8, 0.01)
                    sp = v_len(vel)
                    if sp > max_speed:
                        vel = v_scale(vel, max_speed / sp)
                    sim_tip = v_add(tip_pos[i], vel)
                    sim_dir = v_norm(v_sub(sim_tip, joint_pos), target_dir)
                    sim_tip_clamped = v_add(joint_pos, v_scale(sim_dir, L))
                    cur_v = v_scale(v_sub(sim_tip_clamped, tip_pos[i]), 0.85)
                    cur_tip = sim_tip_clamped
                else:
                    blend_rate = min(1.0, alpha * (0.4 + 0.6 * eff_stiff))
                    sim_tip = v_lerp(tip_pos[i], target_tip, blend_rate)
                    sim_dir = v_norm(v_sub(sim_tip, joint_pos), target_dir)
                    cur_tip = v_add(joint_pos, v_scale(sim_dir, L))
                    cur_v = (0.0, 0.0, 0.0)

                if use_z_ctrl:
                    lat_axis = target_frame[0]
                    raw_delta = v_sub(cur_tip, target_tip)
                    raw_lat = v_dot(raw_delta, lat_axis)
                    z_lat_smooth[i] += (raw_lat - z_lat_smooth[i]) * z_trans_val
                    adj_lat = z_lat_smooth[i] * z_amp_val
                    perp_delta = v_sub(raw_delta, v_scale(lat_axis, raw_lat))
                    adj_tip = v_add(target_tip, v_add(perp_delta, v_scale(lat_axis, adj_lat)))
                    sim_dir = v_norm(v_sub(adj_tip, joint_pos), target_dir)
                    cur_tip = v_add(joint_pos, v_scale(sim_dir, L))

                if seg_collide_fn is not None and i >= col_start_joint:
                    cur_tip, cur_v, hit1, push1 = seg_collide_fn(
                        joint_pos, cur_tip, L, cur_v, frame_cols,
                        floor_enabled=col_floor_en,
                        floor_z=col_floor_z,
                        margin=col_margin,
                        friction=col_friction,
                        side_hint=target_frame[0],
                        softness=col_softness,
                        side_memory=side_memory,
                        seg_id=("cl", i),
                        floor_layer_offset=col_floor_layer_offset,
                        floor_spread=col_floor_spread,
                        rest_clearances=rest_clearances,
                        fit_rest_pose=col_fit_rest,
                        com_xy=col_com_xy,
                        allow_relax_rest=allow_relax_cl,
                    )
                    if hit1:
                        joint_push = push1
                        if step_idx >= record_start_idx:
                            hit_frames.add(f)
                    sim_dir = v_norm(v_sub(cur_tip, joint_pos), target_dir)

                tip_pos[i] = cur_tip
                tip_vel[i] = cur_v

                rot_dyn = m_min_rotation(target_dir, sim_dir)
                dyn_frame = m_orthonormalize_frame(vm_mul(target_frame[0], rot_dyn), sim_dir)
                if eff_weight < 0.9999:
                    solved_frame = m_slerp_approx(bf[i], dyn_frame, eff_weight)
                else:
                    solved_frame = dyn_frame

                if steer_cl > 1e-4:
                    pull = steer_cl * steer_cl * 0.20
                    exact_tip = v_add(joint_pos, v_scale(bf[i][2], L))
                    tip_pos[i] = v_lerp(tip_pos[i], exact_tip, pull)
                    tip_vel[i] = v_scale(tip_vel[i], max(0.0, 1.0 - pull * 0.45))
                    z_lat_smooth[i] *= max(0.0, 1.0 - pull * 0.45)

                if seg_collide_fn is not None and i >= col_start_joint and pin_env > 1e-4:
                    blended_tip = v_add(joint_pos, v_scale(solved_frame[2], L))
                    fixed_tip, _, hit2, push2 = seg_collide_fn(
                        joint_pos, blended_tip, L, tip_vel[i], frame_cols,
                        floor_enabled=col_floor_en,
                        floor_z=col_floor_z,
                        margin=col_margin,
                        friction=col_friction,
                        side_hint=solved_frame[0],
                        softness=col_softness,
                        side_memory=side_memory,
                        seg_id=("cl", i),
                        floor_layer_offset=col_floor_layer_offset,
                        floor_spread=col_floor_spread,
                        rest_clearances=rest_clearances,
                        fit_rest_pose=col_fit_rest,
                        com_xy=col_com_xy,
                        allow_relax_rest=allow_relax_cl,
                    )
                    if hit2:
                        if step_idx >= record_start_idx:
                            hit_frames.add(f)
                        if v_len(push2) > v_len(joint_push):
                            joint_push = push2
                        f_dir = v_norm(v_sub(fixed_tip, joint_pos), solved_frame[2])
                        col_frame = m_orthonormalize_frame(
                            vm_mul(solved_frame[0], m_min_rotation(solved_frame[2], f_dir)), f_dir
                        )
                        if pin_env < 0.999:
                            solved_frame = m_slerp_approx(solved_frame, col_frame, min(1.0, pin_env * 1.4))
                        else:
                            solved_frame = col_frame
                        tip_pos[i] = v_add(joint_pos, v_scale(solved_frame[2], L))

            new_frames.append(solved_frame)
            frame_pushes.append(joint_push)
            joint_pos = v_add(joint_pos, v_scale(solved_frame[2], L))

        cur_frames = new_frames
        if step_idx >= record_start_idx:
            results[f] = new_frames
            push_vecs_by_frame[f] = frame_pushes

    if loop_mode and num_frames > 2:
        f_first = frame_list[0]
        f_last = frame_list[-1]
        frms_first = results[f_first]
        frms_last = results[f_last]
        res_rots = [m_mul(m_transpose(frms_last[i]), frms_first[i]) for i in range(n)]
        ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        span_time = max(1e-4, float(f_last) - float(f_first))
        for idx, f in enumerate(frame_list):
            if idx == 0:
                continue
            p_env_l, _ = _compute_anchor_envelope(
                idx, num_frames, follow_mode, key_indices, ramp_frames, end_ramp_frames, loop_mode=True, frame_list=frame_list
            )
            s_norm = (float(f) - float(f_first)) / span_time
            u = _quintic_smooth01(s_norm) * max(p_env_l, s_norm * s_norm)
            closed_f = []
            for i in range(n):
                if idx == num_frames - 1:
                    closed_f.append(frms_first[i])
                elif u <= 1e-6:
                    closed_f.append(results[f][i])
                else:
                    corr = m_slerp_approx(ident, res_rots[i], u)
                    cf = m_mul(results[f][i], corr)
                    closed_f.append(m_orthonormalize_frame(cf[0], cf[2]))
            results[f] = closed_f

    if follow_mode in ("guide_keys", "pin_ends") and num_frames > 1:
        wrapped_res = {fk: [results[fk]] for fk in frame_list}
        _apply_soft_anchor_residual_matching(
            frame_list=frame_list,
            solved_by_frame=wrapped_res,
            base_world_frames_list=[base_world_frames],
            root_positions_list=[base_world_positions],
            lengths_list=[lengths],
            rel_base_list=[rel_base_by_frame],
            follow_mode=follow_mode,
            loop_mode=loop_mode,
            key_indices=key_indices,
            ramp_frames=ramp_frames,
            end_ramp_frames=end_ramp_frames,
            pin_start_end=(True, True),
            max_bend_deg=max_bd,
            col_enabled=bool(seg_collide_fn is not None),
            colliders_by_frame=colliders_by_frame,
            collision_cfg=collision_cfg,
            outward_dirs=None,
            com_xy=col_com_xy,
            native_scene=None,
            side_memory=side_memory,
            rest_clearances=rest_clearances,
            hit_frames_out=hit_frames,
        )
        for fk in frame_list:
            results[fk] = wrapped_res[fk][0]

    if max_bd > 1e-4 and n >= 2:
        from .collision_solver import apply_max_bend_angle_limit
        for f_k in frame_list:
            if f_k in results:
                frms = list(results[f_k])
                rels_f = rel_base_by_frame[f_k]
                for ji in range(1, len(frms)):
                    kin_f = m_mul(rels_f[ji], frms[ji - 1])
                    kin_f = m_orthonormalize_frame(kin_f[0], kin_f[2])
                    nd, ns, was_lim = apply_max_bend_angle_limit(kin_f[2], frms[ji][2], frms[ji][0], max_bend_deg=max_bd)
                    if was_lim:
                        frms[ji] = m_orthonormalize_frame(ns, nd)
                results[f_k] = frms

    if return_meta:
        return results, push_vecs_by_frame, hit_frames
    return results


def step_dynamic_follow_single(
    lengths,
    root_pos,
    target_world_frames,
    prev_tip_pos,
    prev_tip_vel,
    delay_frames=1.5,
    follow_weight=0.75,
    stiffness=0.45,
    damping=0.65,
    tip_scale=1.25,
    gravity=0.0,
    affect_root=False,
    spring_mode=True,
    z_amp=1.0,
    z_trans=1.0,
    collision_cfg=None,
    live_colliders=None,
    return_pushes=False,
):
    n = len(lengths)
    if n == 0:
        return ([], [], [], 0.0, []) if return_pushes else ([], [], [], 0.0)

    seg_collide_fn = None
    col_start_joint = 1
    if collision_cfg and collision_cfg.get("enabled"):
        col_start_joint = max(0, int(collision_cfg.get("start_joint", 1)))
        try:
            from .collision_solver import resolve_segment_collision_ex
            seg_collide_fn = resolve_segment_collision_ex
        except ImportError:
            seg_collide_fn = None

    rels = [target_world_frames[0]]
    for i in range(1, n):
        rels.append(m_mul(target_world_frames[i], m_transpose(target_world_frames[i - 1])))

    delay_val = max(0.0, float(delay_frames))
    stiff_base = max(0.02, min(1.0, float(stiffness)))
    damp_base = max(0.05, min(1.0, float(damping)))
    weight_global = max(0.0, min(1.0, float(follow_weight)))
    z_amp_val = max(0.0, min(2.5, float(z_amp)))
    z_trans_val = max(0.05, min(1.0, float(z_trans)))
    use_z_ctrl = (abs(z_amp_val - 1.0) > 1e-4) or (z_trans_val < 0.9999)

    new_frames = []
    new_tip_pos = []
    new_tip_vel = []
    new_pushes = []
    joint_pos = root_pos
    max_speed_out = 0.0

    for i in range(n):
        L = lengths[i]
        if i == 0:
            t_frame = target_world_frames[0]
        else:
            t_frame = m_mul(rels[i], new_frames[i - 1])
            t_frame = m_orthonormalize_frame(t_frame[0], t_frame[2])

        t_dir = t_frame[2]
        if abs(gravity) > 1e-5:
            t_frame = _apply_true_gravity_to_frame(t_frame, gravity, 1.0, i, n)
            t_dir = t_frame[2]

        t_tip = v_add(joint_pos, v_scale(t_dir, L))
        j_push = (0.0, 0.0, 0.0)

        if (i == 0 and not affect_root) or weight_global <= 1e-5 or delay_val <= 1e-5:
            solved_f = t_frame
            cur_p = t_tip
            cur_v = (0.0, 0.0, 0.0)
            if seg_collide_fn is not None and i >= col_start_joint:
                cur_p, cur_v, _hit0, j_push = seg_collide_fn(
                    joint_pos, cur_p, L, cur_v, live_colliders or [],
                    floor_enabled=collision_cfg.get("floor_enabled", False),
                    floor_z=collision_cfg.get("floor_z", 0.0),
                    margin=collision_cfg.get("margin", 0.5),
                    friction=collision_cfg.get("friction", 0.25),
                    side_hint=t_frame[0],
                    softness=collision_cfg.get("softness", 0.55),
                    floor_layer_offset=collision_cfg.get("floor_layer_offset", 0.0),
                    floor_spread=collision_cfg.get("floor_spread", True),
                )
                if _hit0:
                    c_dir0 = v_norm(v_sub(cur_p, joint_pos), t_dir)
                    solved_f = m_orthonormalize_frame(vm_mul(t_frame[0], m_min_rotation(t_dir, c_dir0)), c_dir0)
        else:
            u = float(i) / float(max(1, n - 1)) if n > 1 else 1.0
            flex = 1.0 + (tip_scale - 1.0) * u
            eff_delay = max(0.05, delay_val * flex)
            alpha = 1.0 / (1.0 + eff_delay)

            p_prev = prev_tip_pos[i] if i < len(prev_tip_pos) else t_tip
            v_prev = prev_tip_vel[i] if i < len(prev_tip_vel) else (0.0, 0.0, 0.0)

            if spring_mode:
                k_spring = min(0.95, stiff_base * alpha * 1.45)
                c_damp = max(0.05, min(0.98, damp_base))
                disp = v_sub(t_tip, p_prev)
                vel = v_add(v_scale(v_prev, 1.0 - c_damp * 0.72), v_scale(disp, k_spring))
                max_sp = max(L * 1.8, 0.01)
                sp = v_len(vel)
                if sp > max_sp:
                    vel = v_scale(vel, max_sp / sp)
                sim_tip = v_add(p_prev, vel)
                sim_dir = v_norm(v_sub(sim_tip, joint_pos), t_dir)
                cur_p = v_add(joint_pos, v_scale(sim_dir, L))
                cur_v = v_scale(v_sub(cur_p, p_prev), 0.85)
                sp_now = v_len(cur_v) + v_len(v_sub(t_tip, cur_p)) * 0.25
                if sp_now > max_speed_out:
                    max_speed_out = sp_now
            else:
                blend_rate = min(1.0, alpha * (0.4 + 0.6 * stiff_base))
                sim_tip = v_lerp(p_prev, t_tip, blend_rate)
                sim_dir = v_norm(v_sub(sim_tip, joint_pos), t_dir)
                cur_p = v_add(joint_pos, v_scale(sim_dir, L))
                cur_v = (0.0, 0.0, 0.0)
                disp_err = v_len(v_sub(t_tip, cur_p))
                if disp_err > max_speed_out:
                    max_speed_out = disp_err

            if use_z_ctrl:
                lat_axis = t_frame[0]
                prev_lat = v_dot(v_sub(p_prev, t_tip), lat_axis)
                raw_delta = v_sub(cur_p, t_tip)
                raw_lat = v_dot(raw_delta, lat_axis)
                eff_lat = (prev_lat + (raw_lat - prev_lat) * z_trans_val) * z_amp_val
                perp_delta = v_sub(raw_delta, v_scale(lat_axis, raw_lat))
                adj_p = v_add(t_tip, v_add(perp_delta, v_scale(lat_axis, eff_lat)))
                sim_dir = v_norm(v_sub(adj_p, joint_pos), t_dir)
                cur_p = v_add(joint_pos, v_scale(sim_dir, L))

            if seg_collide_fn is not None and i >= col_start_joint:
                cur_p, cur_v, _hit, j_push = seg_collide_fn(
                    joint_pos, cur_p, L, cur_v, live_colliders or [],
                    floor_enabled=collision_cfg.get("floor_enabled", False),
                    floor_z=collision_cfg.get("floor_z", 0.0),
                    margin=collision_cfg.get("margin", 0.5),
                    friction=collision_cfg.get("friction", 0.25),
                    side_hint=t_frame[0],
                    softness=collision_cfg.get("softness", 0.55),
                    floor_layer_offset=collision_cfg.get("floor_layer_offset", 0.0),
                    floor_spread=collision_cfg.get("floor_spread", True),
                )
                sim_dir = v_norm(v_sub(cur_p, joint_pos), t_dir)

            rot_dyn = m_min_rotation(t_dir, sim_dir)
            dyn_f = m_orthonormalize_frame(vm_mul(t_frame[0], rot_dyn), sim_dir)
            solved_f = m_slerp_approx(t_frame, dyn_f, weight_global) if weight_global < 0.999 else dyn_f

        new_frames.append(solved_f)
        new_tip_pos.append(cur_p)
        new_tip_vel.append(cur_v)
        new_pushes.append(j_push)
        joint_pos = v_add(joint_pos, v_scale(solved_f[2], L))

    if return_pushes:
        return new_frames, new_tip_pos, new_tip_vel, max_speed_out, new_pushes
    return new_frames, new_tip_pos, new_tip_vel, max_speed_out


def _hermite_vec(p0, p1, m0, m1, t):
    t2 = t * t
    t3 = t2 * t
    h00 = 2.0 * t3 - 3.0 * t2 + 1.0
    h10 = t3 - 2.0 * t2 + t
    h01 = -2.0 * t3 + 3.0 * t2
    h11 = t3 - t2
    return (
        h00 * p0[0] + h10 * m0[0] + h01 * p1[0] + h11 * m1[0],
        h00 * p0[1] + h10 * m0[1] + h01 * p1[1] + h11 * m1[1],
        h00 * p0[2] + h10 * m0[2] + h01 * p1[2] + h11 * m1[2],
    )


def build_bake_frame_list(start_frame, end_frame, step=1.0):
    """生成烘焙采样帧序列，支持整数步长 (1, 2, 3...) 与非整数亚帧步长 (0.25, 0.5...)。
    当起止为整数且 step==1.0 时严格返回 int 列表以 100% 兼容旧逻辑；
    非整数步长使用整数计数器生成避免浮点累加漂移，并始终精确包含首尾帧。
    """
    sf = float(start_frame)
    ef = float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    st = max(0.05, float(step))

    sf_is_int = abs(sf - round(sf)) < 1e-6
    ef_is_int = abs(ef - round(ef)) < 1e-6
    st_is_int = abs(st - round(st)) < 1e-6

    if sf_is_int and ef_is_int and st_is_int:
        si, ei, sti = int(round(sf)), int(round(ef)), max(1, int(round(st)))
        out = list(range(si, ei + 1, sti))
        if not out or out[-1] != ei:
            out.append(ei)
        return out

    span = ef - sf
    if span <= 1e-6:
        v = int(round(sf)) if sf_is_int else round(sf, 4)
        return [v]

    n_steps = int(math.floor(span / st + 1e-9))
    out = []
    for k in range(n_steps + 1):
        val = round(sf + k * st, 4)
        if val > ef + 1e-6:
            break
        if abs(val - round(val)) < 1e-6:
            val = float(int(round(val)))
        if not out or abs(val - out[-1]) > 1e-5:
            out.append(val)
    end_clean = float(int(round(ef))) if ef_is_int else round(ef, 4)
    if not out or abs(out[-1] - end_clean) > 1e-4:
        out.append(end_clean)
    return out


def _extract_chain_frames_for_keying(raw_entry):
    out = []
    for item in (raw_entry or ()):
        out.append(item.get("frames", []) if isinstance(item, dict) else item)
    return out


def _find_frame_index_approx(frame_list, target_f, tol=1e-3):
    tf = float(target_f)
    best_i = -1
    best_d = tol + 1.0
    for i, f in enumerate(frame_list):
        d = abs(float(f) - tf)
        if d <= tol and d < best_d:
            best_d = d
            best_i = i
    return best_i


def select_extremum_frames(
    frame_list,
    solved_chains_by_frame,
    anchor_frames=None,
    collision_hit_frames=None,
    min_gap_frames=2.0,
    min_swing_deg=2.0,
):
    """「仅极值」稀疏抽稀：只保留首尾帧、锚点帧、碰撞进出点以及各链条中段/末端的摆动波峰与波谷极值帧。
    不插入中间插值补点，输出最精简、最便于动画师二次手修的关键帧骨架。
    """
    n_f = len(frame_list)
    if n_f <= 2:
        return list(frame_list)

    frames_data = [_extract_chain_frames_for_keying(solved_chains_by_frame.get(f, [])) for f in frame_list]
    sample_dirs = []
    for d in frames_data:
        row = []
        for ch_f in d:
            if not ch_f:
                row.append((0.0, 0.0, -1.0))
            elif len(ch_f) >= 3:
                row.append(ch_f[-1][2])
                row.append(ch_f[len(ch_f) // 2][2])
            else:
                row.append(ch_f[-1][2])
        sample_dirs.append(row)
    n_s = len(sample_dirs[0]) if sample_dirs else 0

    kept = {0, n_f - 1}
    if anchor_frames:
        for af in anchor_frames:
            idx = _find_frame_index_approx(frame_list, af)
            if idx >= 0:
                kept.add(idx)

    if collision_hit_frames:
        hit_idx = set()
        for hf in collision_hit_frames:
            idx = _find_frame_index_approx(frame_list, hf)
            if idx >= 0:
                hit_idx.add(idx)
        for idx in sorted(hit_idx):
            if (idx - 1) not in hit_idx or (idx + 1) not in hit_idx:
                kept.add(idx)

    if n_s == 0 or n_f < 4:
        return [frame_list[i] for i in sorted(kept)]

    min_gap_f = max(0.5, float(min_gap_frames))
    min_swing_rad = math.radians(max(0.2, float(min_swing_deg)))

    cand_scores = {}
    for s_i in range(n_s):
        speeds = [0.0] * n_f
        for k in range(1, n_f - 1):
            dt = max(1e-4, float(frame_list[k + 1]) - float(frame_list[k - 1]))
            dv = v_scale(v_sub(sample_dirs[k + 1][s_i], sample_dirs[k - 1][s_i]), 1.0 / dt)
            speeds[k] = v_len(dv)

        for k in range(1, n_f - 1):
            v_in = v_sub(sample_dirs[k][s_i], sample_dirs[k - 1][s_i])
            v_out = v_sub(sample_dirs[k + 1][s_i], sample_dirs[k][s_i])
            lin = v_len(v_in)
            lout = v_len(v_out)
            is_reversal = (lin > 1e-4 and lout > 1e-4 and v_dot(v_in, v_out) < 0.0)
            is_speed_min = (
                1 < k < (n_f - 2)
                and speeds[k] <= speeds[k - 1]
                and speeds[k] < speeds[k + 1]
                and max(speeds[k - 1], speeds[k + 1]) > 0.012
            )
            if not (is_reversal or is_speed_min):
                continue

            w_l = max(0, k - 3)
            w_r = min(n_f - 1, k + 3)
            ang_l = math.acos(max(-1.0, min(1.0, v_dot(sample_dirs[k][s_i], sample_dirs[w_l][s_i]))))
            ang_r = math.acos(max(-1.0, min(1.0, v_dot(sample_dirs[k][s_i], sample_dirs[w_r][s_i]))))
            swing = max(ang_l, ang_r)
            if swing < min_swing_rad:
                continue
            score = swing * (1.35 if is_reversal else 1.0)
            if score > cand_scores.get(k, 0.0):
                cand_scores[k] = score

    for k, _sc in sorted(cand_scores.items(), key=lambda kv: kv[1], reverse=True):
        fk = float(frame_list[k])
        if all(abs(fk - float(frame_list[ex])) >= min_gap_f - 1e-5 for ex in kept):
            kept.add(k)

    return [frame_list[i] for i in sorted(kept)]


def select_keyframe_frames(
    frame_list,
    solved_chains_by_frame,
    anchor_frames=None,
    tol_deg=None,
    sparsity="standard",
    collision_hit_frames=None,
):
    n_f = len(frame_list)
    if n_f <= 2:
        return list(frame_list)

    sp_mode = str(sparsity or "standard")
    if sp_mode == "extremum":
        min_sw = float(tol_deg) if (tol_deg is not None and float(tol_deg) > 0.1) else 2.2
        return select_extremum_frames(
            frame_list,
            solved_chains_by_frame,
            anchor_frames=anchor_frames,
            collision_hit_frames=collision_hit_frames,
            min_gap_frames=2.5,
            min_swing_deg=min_sw,
        )

    presets = {
        "fine":     (2.2, 2.0),
        "standard": (4.5, 3.0),
        "minimal":  (8.0, 5.0),
    }
    base_tol, min_gap_f = presets.get(sp_mode, (4.5, 3.0))
    tol = float(tol_deg) if (tol_deg is not None and float(tol_deg) > 0.1) else base_tol

    frames_data = [_extract_chain_frames_for_keying(solved_chains_by_frame.get(f, [])) for f in frame_list]
    tip_dirs = []
    for d in frames_data:
        row = []
        for ch_f in d:
            row.append(ch_f[-1][2] if ch_f else (0.0, 0.0, -1.0))
        tip_dirs.append(row)
    n_c = len(tip_dirs[0]) if tip_dirs else 0

    kept = {0, n_f - 1}
    if anchor_frames:
        for af in anchor_frames:
            idx = _find_frame_index_approx(frame_list, af)
            if idx >= 0:
                kept.add(idx)

    if collision_hit_frames:
        hit_idx = set()
        for hf in collision_hit_frames:
            idx = _find_frame_index_approx(frame_list, hf)
            if idx >= 0:
                hit_idx.add(idx)
        for idx in sorted(hit_idx):
            if (idx - 1) not in hit_idx or (idx + 1) not in hit_idx:
                kept.add(idx)

    if n_c > 0 and n_f >= 5:
        speeds = [0.0] * n_f
        for k in range(1, n_f - 1):
            dt = max(1e-4, float(frame_list[k + 1]) - float(frame_list[k - 1]))
            sp = 0.0
            for c_i in range(n_c):
                d_prev = tip_dirs[k - 1][c_i]
                d_next = tip_dirs[k + 1][c_i]
                sp = max(sp, v_len(v_sub(d_next, d_prev)) / dt)
            speeds[k] = sp
        for k in range(2, n_f - 2):
            if speeds[k] <= speeds[k - 1] and speeds[k] < speeds[k + 1] and max(speeds[k - 1], speeds[k + 1]) > 0.015:
                fk = float(frame_list[k])
                if all(abs(fk - float(frame_list[ex])) >= min_gap_f - 1e-5 for ex in kept):
                    kept.add(k)

    for _iter in range(n_f):
        sorted_k = sorted(kept)
        m_keys = len(sorted_k)
        tangents = []
        for ki, idx in enumerate(sorted_k):
            t_row = []
            i_prev = sorted_k[max(0, ki - 1)]
            i_next = sorted_k[min(m_keys - 1, ki + 1)]
            span_t = max(1e-4, float(frame_list[i_next]) - float(frame_list[i_prev]))
            for c_i in range(n_c):
                p_prev = tip_dirs[i_prev][c_i]
                p_next = tip_dirs[i_next][c_i]
                t_row.append(v_scale(v_sub(p_next, p_prev), 1.0 / span_t))
            tangents.append(t_row)

        worst_err = 0.0
        worst_idx = -1

        for seg in range(m_keys - 1):
            i0 = sorted_k[seg]
            i1 = sorted_k[seg + 1]
            f0_s = float(frame_list[i0])
            f1_s = float(frame_list[i1])
            span_f = f1_s - f0_s
            if span_f < max(1.0, min_gap_f * 1.8):
                continue
            for k in range(i0 + 1, i1):
                fk = float(frame_list[k])
                if (fk - f0_s) < min_gap_f - 1e-5 or (f1_s - fk) < min_gap_f - 1e-5:
                    continue
                t = (fk - f0_s) / max(1e-4, span_f)
                err_k = 0.0
                for c_i in range(n_c):
                    pred = _hermite_vec(
                        tip_dirs[i0][c_i],
                        tip_dirs[i1][c_i],
                        v_scale(tangents[seg][c_i], span_f),
                        v_scale(tangents[seg + 1][c_i], span_f),
                        t,
                    )
                    pred_n = v_norm(pred, tip_dirs[k][c_i])
                    dot_v = max(-1.0, min(1.0, v_dot(pred_n, tip_dirs[k][c_i])))
                    ang = math.degrees(math.acos(dot_v))
                    if ang > err_k:
                        err_k = ang
                if err_k > worst_err:
                    worst_err = err_k
                    worst_idx = k

        if worst_idx >= 0 and worst_err > tol:
            kept.add(worst_idx)
        else:
            break

    return [frame_list[i] for i in sorted(kept)]


# =============================================================================
# BK（Breakdown）关键帧细化核心（纯 3D 旋转空间，支持 4 种动画师预设）
# =============================================================================

BK_PRESETS = {
    "drag_lag": {
        "label": "拖尾滞后 (S形传递)",
        "lag": 0.42,
        "overshoot": 0.0,
        "bias": 0.0,
        "arc_lift": 0.0,
    },
    "overshoot": {
        "label": "过冲回弹 (弹性收尾)",
        "lag": 0.20,
        "overshoot": 0.28,
        "bias": 0.05,
        "arc_lift": 0.0,
    },
    "snap_accent": {
        "label": "快进慢出 (发力顿挫)",
        "lag": 0.26,
        "overshoot": 0.14,
        "bias": 0.35,
        "arc_lift": 0.0,
    },
    "arc_cushion": {
        "label": "弧线缓冲 (中段外展)",
        "lag": 0.30,
        "overshoot": 0.08,
        "bias": 0.0,
        "arc_lift": 0.18,
    },
}


def _slerp_extrap_frame(m_a, m_b, t):
    """支持 t < 0 或 t > 1 的 3D 标架球面外推（用于 BK 过冲回弹与预备动作，防欧拉万向锁）。"""
    tf = float(t)
    if 0.0 <= tf <= 1.0:
        return m_slerp_approx(m_a, m_b, tf)
    rel = m_mul(m_transpose(m_a), m_b)
    trace = rel[0][0] + rel[1][1] + rel[2][2]
    cos_ang = max(-1.0, min(1.0, (trace - 1.0) * 0.5))
    angle = math.acos(cos_ang)
    if angle < 1e-7:
        return m_a
    s = 2.0 * math.sin(angle)
    if abs(s) < 1e-7:
        return m_b if tf > 1.0 else m_a
    ax = ((rel[1][2] - rel[2][1]) / s, (rel[2][0] - rel[0][2]) / s, (rel[0][1] - rel[1][0]) / s)
    ext_ang = max(-math.pi * 0.92, min(math.pi * 0.92, angle * tf))
    out = m_mul(m_a, m_axis_angle(ax, ext_ang))
    return m_orthonormalize_frame(out[0], out[2])


def _sample_chain_frame_at_float_idx(frame_list, solved_by_frame, c_idx, j_idx, f_pos):
    """按连续帧坐标 f_pos 在已解算序列中做平滑标架采样。"""
    n_f = len(frame_list)
    if f_pos <= float(frame_list[0]):
        return solved_by_frame[frame_list[0]][c_idx][j_idx]
    if f_pos >= float(frame_list[-1]):
        return solved_by_frame[frame_list[-1]][c_idx][j_idx]
    lo, hi = 0, n_f - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if float(frame_list[mid]) <= f_pos:
            lo = mid
        else:
            hi = mid
    f0 = float(frame_list[lo])
    f1 = float(frame_list[hi])
    span = max(1e-6, f1 - f0)
    u = max(0.0, min(1.0, (f_pos - f0) / span))
    return m_slerp_approx(
        solved_by_frame[frame_list[lo]][c_idx][j_idx],
        solved_by_frame[frame_list[hi]][c_idx][j_idx],
        u,
    )


def apply_bk_refinement(
    frame_list,
    solved_chains_by_frame,
    key_frames=None,
    preset="drag_lag",
    strength=0.45,
    cascade_delay=None,
    overshoot=None,
    arc_lift=None,
    affect_root=False,
    preserve_anchors=True,
):
    """对解算后的骨骼世界标架序列执行动画师级 Breakdown (BK) 细化。
    - 在相邻关键帧区间 [f_a, f_b] 内，按根→尾权重梯度 u_j 施加逐节拖尾延迟、弹性过冲、发力偏置与弧线抬升；
    - preserve_anchors=True 时保证全部关键帧 0.0° 严格锁定，区间两端 C2 平滑无突变；
    - 返回新的 {frame: [chain_frames, ...]}（不破坏原输入字典）。
    """
    fl = list(frame_list)
    n_f = len(fl)
    if n_f <= 2 or not solved_chains_by_frame:
        return {f: [list(ch) for ch in solved_chains_by_frame[f]] for f in fl if f in solved_chains_by_frame}

    st_val = max(0.0, min(1.5, float(strength)))
    if st_val <= 1e-5:
        return {f: [list(ch) for ch in solved_chains_by_frame[f]] for f in fl if f in solved_chains_by_frame}

    cfg = BK_PRESETS.get(str(preset or "drag_lag"), BK_PRESETS["drag_lag"])
    lag_amt = float(cfg["lag"] if cascade_delay is None else cascade_delay) * st_val
    ovs_amt = float(cfg["overshoot"] if overshoot is None else overshoot) * st_val
    bias_amt = float(cfg["bias"]) * st_val
    lift_amt = float(cfg["arc_lift"] if arc_lift is None else arc_lift) * st_val

    anchor_indices = {0, n_f - 1}
    if key_frames:
        for kf in key_frames:
            idx = _find_frame_index_approx(fl, kf)
            if idx >= 0:
                anchor_indices.add(idx)
    else:
        auto_kfs = select_extremum_frames(fl, solved_chains_by_frame)
        for kf in auto_kfs:
            idx = _find_frame_index_approx(fl, kf)
            if idx >= 0:
                anchor_indices.add(idx)
    sorted_anc = sorted(anchor_indices)

    seg_of = {}
    for s_i in range(len(sorted_anc) - 1):
        ia, ib = sorted_anc[s_i], sorted_anc[s_i + 1]
        for k in range(ia, ib + 1):
            seg_of[k] = (ia, ib)

    num_c = len(solved_chains_by_frame[fl[0]])
    start_j = 0 if affect_root else 1
    out = {}

    for k, f in enumerate(fl):
        cur_chains = solved_chains_by_frame[f]
        if preserve_anchors and k in anchor_indices:
            out[f] = [list(ch) for ch in cur_chains]
            continue

        ia, ib = seg_of.get(k, (0, n_f - 1))
        fa = float(fl[ia])
        fb = float(fl[ib])
        span = max(1e-4, fb - fa)
        t_norm = max(0.0, min(1.0, (float(f) - fa) / span))
        env_mid = math.sin(math.pi * t_norm) ** 2
        ovs_wave = (math.sin(math.pi * t_norm) ** 2) * (math.sin(math.pi * max(0.0, t_norm - 0.35) / 0.65) if t_norm > 0.35 else 0.0)

        new_chains = []
        for c_idx in range(num_c):
            ch_cur = cur_chains[c_idx]
            n_j = len(ch_cur)
            new_ch = []
            for j in range(n_j):
                if j < start_j:
                    new_ch.append(ch_cur[j])
                    continue
                u_j = float(j - start_j + 1) / float(max(1, n_j - start_j))
                t_shift = (-lag_amt * u_j * env_mid * 0.42) + (bias_amt * (0.4 + 0.6 * u_j) * env_mid * 0.25)
                f_sample = max(fa, min(fb, float(f) + t_shift * span))
                wf = _sample_chain_frame_at_float_idx(fl, solved_chains_by_frame, c_idx, j, f_sample)

                if abs(ovs_amt) > 1e-5 and ovs_wave > 1e-5:
                    wf_a = solved_chains_by_frame[fl[ia]][c_idx][j]
                    wf_b = solved_chains_by_frame[fl[ib]][c_idx][j]
                    ext_t = 1.0 + ovs_amt * u_j * ovs_wave * 0.45
                    wf_ovs = _slerp_extrap_frame(wf_a, wf_b, ext_t)
                    wf = m_slerp_approx(wf, wf_ovs, min(0.75, ovs_wave * u_j * 0.85))

                if abs(lift_amt) > 1e-5 and env_mid > 1e-5:
                    d_a = solved_chains_by_frame[fl[ia]][c_idx][j][2]
                    d_b = solved_chains_by_frame[fl[ib]][c_idx][j][2]
                    chord = v_sub(d_b, d_a)
                    if v_len(chord) > 1e-3:
                        up_ref = (0.0, 0.0, 1.0)
                        lift_dir = v_sub(up_ref, v_scale(wf[2], v_dot(up_ref, wf[2])))
                        if v_len(lift_dir) < 1e-4:
                            lift_dir = wf[0]
                        lift_n = v_norm(lift_dir, wf[0])
                        lift_rad = lift_amt * u_j * env_mid * min(0.45, v_len(chord) * 0.55)
                        new_dir = v_norm(v_add(wf[2], v_scale(lift_n, lift_rad)), wf[2])
                        rot_l = _min_rotation_safe(wf[2], new_dir, fallback_axis=wf[0])
                        wf = m_orthonormalize_frame(vm_mul(wf[0], rot_l), new_dir)

                new_ch.append(wf)
            new_chains.append(new_ch)
        out[f] = new_chains

    return out


def _substep_rate(rate_per_frame, subs, min_rate=0.002):
    """将单帧跟踪硬度换算为等手感子帧步进率：保证切换 Subs(1~8) 与小步长时整体软硬度完全一致。"""
    r = max(float(min_rate), min(1.0, float(rate_per_frame)))
    if subs <= 1 or r >= 0.9999:
        return r
    return 1.0 - ((1.0 - r) ** (1.0 / float(subs)))


def _spring_magic_twist_first(prev_dir, prev_side, target_dir, target_side, xsp_sub):
    """对齐原版 SpringMagic Twist-X：先平行对齐至目标轴，再按 xsp_sub 追向目标自转方向，避免翻面拧麻花。"""
    rot_align = _min_rotation_safe(prev_dir, target_dir, fallback_axis=prev_side)
    aligned_side = v_norm(vm_mul(prev_side, rot_align), target_side)
    aligned_side = v_norm(v_sub(aligned_side, v_scale(target_dir, v_dot(aligned_side, target_dir))), target_side)

    xs = max(0.02, min(1.0, float(xsp_sub)))
    if xs >= 0.999:
        return target_side

    cos_a = max(-1.0, min(1.0, v_dot(aligned_side, target_side)))
    sin_v = v_cross(aligned_side, target_side)
    sin_a = v_dot(sin_v, target_dir)
    ang = math.atan2(sin_a, cos_a)
    if abs(ang) < 1e-6:
        return aligned_side
    rot_tw = m_axis_angle(target_dir, ang * xs)
    return v_norm(vm_mul(aligned_side, rot_tw), aligned_side)


def _spring_magic_step_single_chain(
    chain_idx,
    lengths,
    root_p,
    bf,
    rels,
    state,
    carry_root,
    sp_base,
    xsp_base,
    sc_motion,
    gravity,
    affect_root,
    subs,
    pin_env=1.0,
    approach_r=0.0,
    follow_mode="free",
    collision_cfg=None,
    sub_cols=None,
    side_memory=None,
    wind_strength=0.0,
    wind_dir_deg=0.0,
    wind_gust=0.35,
    time_frame=0.0,
    loop_mode=False,
    loop_span=0.0,
    outward_dir=None,
    rest_clearances=None,
    com_xy=None,
    allow_relax_rest=True,
    seg_collide_fn=None,
    max_bend_deg=0.0,
    stiffness_profile_id=0,
    rel_wind_vec=None,
    guide_pull=0.0,
):
    """单条链执行 1 个原版级 SpringMagic 子帧步进（球面转角 + Twist-X 根硬尾软 + 切向滑落延续 + 紧贴初始不炸开软碰撞）。"""
    n = len(lengths)
    first_sim_idx = 0 if affect_root else (1 if n > 1 else 0)
    n_sim = max(1, n - first_sim_idx)

    col_enabled = bool(collision_cfg and collision_cfg.get("enabled", False))
    col_floor_en = bool(collision_cfg.get("floor_enabled", False)) if col_enabled else False
    col_floor_z = float(collision_cfg.get("floor_z", 0.0)) if col_enabled else 0.0
    col_floor_layer_offset = float(collision_cfg.get("floor_layer_offset", 0.0)) if col_enabled else 0.0
    col_floor_spread = bool(collision_cfg.get("floor_spread", True)) if col_enabled else True
    col_floor_drag = max(0.0, min(1.0, float(collision_cfg.get("floor_drag", 0.55)))) if col_enabled else 0.0
    col_margin = float(collision_cfg.get("margin", 0.5)) if col_enabled else 0.5
    col_friction = float(collision_cfg.get("friction", 0.25)) if col_enabled else 0.25
    col_softness = float(collision_cfg.get("softness", 0.55)) if col_enabled else 0.55
    col_start_joint = int(collision_cfg.get("start_joint", 1)) if col_enabled else 1
    col_fit_rest = bool(collision_cfg.get("fit_rest_pose", False)) if col_enabled else False
    if col_enabled and seg_collide_fn is None:
        from .collision_solver import resolve_segment_collision_ex
        seg_collide_fn = resolve_segment_collision_ex

    tip_mem = state["tips"]
    prev_dirs = state["dirs"]
    prev_sides = state["sides"]
    prev_vels = state.get("vels")
    if not prev_vels or len(prev_vels) != n:
        prev_vels = [(0.0, 0.0, 0.0)] * n

    new_frames = []
    new_tips = []
    new_dirs = []
    new_sides = []
    new_vels = []
    frame_pushes = []
    any_hit = False
    max_disp = 0.0
    joint_pos = root_p

    for i in range(n):
        L = lengths[i]
        if i == 0:
            kin_frame = bf[0]
        else:
            kin_frame = m_mul(rels[i], new_frames[i - 1])
            kin_frame = m_orthonormalize_frame(kin_frame[0], kin_frame[2])

        target_frame = kin_frame
        if abs(gravity) > 1e-5 and pin_env > 1e-5:
            target_frame = _apply_true_gravity_to_frame(target_frame, gravity, pin_env, i, n)
        if wind_strength > 1e-5 and pin_env > 1e-5:
            target_frame = _apply_world_wind_to_frame(
                target_frame,
                wind_strength=wind_strength,
                wind_dir_deg=wind_dir_deg,
                wind_gust=wind_gust,
                pin_env=pin_env,
                joint_idx=i,
                joint_count=n,
                chain_idx=chain_idx,
                time_frame=time_frame,
                loop_mode=loop_mode,
                loop_span=loop_span,
            )
        if rel_wind_vec is not None and pin_env > 1e-5:
            target_frame = _apply_rel_wind_to_frame(
                target_frame,
                rel_wind_vec=rel_wind_vec,
                wind_gust=wind_gust,
                pin_env=pin_env,
                joint_idx=i,
                joint_count=n,
                chain_idx=chain_idx,
                time_frame=time_frame,
                loop_mode=loop_mode,
                loop_span=loop_span,
            )
        target_dir = target_frame[2]
        target_side = target_frame[0]
        target_tip = v_add(joint_pos, v_scale(target_dir, L))
        joint_push = (0.0, 0.0, 0.0)
        joint_vel = (0.0, 0.0, 0.0)
        hit = False

        if pin_env <= 1e-6:
            solved_frame = bf[i]
            mem_tip = v_add(joint_pos, v_scale(solved_frame[2], L))
        elif i == 0 and not affect_root:
            solved_frame = target_frame
            cur_tip = target_tip
            if seg_collide_fn is not None and i >= col_start_joint:
                cur_tip, _v, hit, joint_push = seg_collide_fn(
                    joint_pos, cur_tip, L, (0.0, 0.0, 0.0), sub_cols or [],
                    floor_enabled=col_floor_en,
                    floor_z=col_floor_z,
                    margin=col_margin,
                    friction=col_friction,
                    side_hint=target_side,
                    softness=col_softness,
                    side_memory=side_memory,
                    seg_id=(chain_idx, i),
                    floor_layer_offset=col_floor_layer_offset,
                    floor_spread=col_floor_spread,
                    outward_dir=outward_dir,
                    rest_clearances=rest_clearances,
                    fit_rest_pose=col_fit_rest,
                    com_xy=com_xy,
                    allow_relax_rest=allow_relax_rest,
                )
                if hit:
                    any_hit = True
                    c_dir = v_norm(v_sub(cur_tip, joint_pos), target_dir)
                    rot_c = _min_rotation_safe(target_dir, c_dir, fallback_axis=target_side)
                    solved_frame = m_orthonormalize_frame(vm_mul(target_side, rot_c), c_dir)
            mem_tip = cur_tip
        else:
            # 1. Twist-X 根硬尾软自然渐变（对齐原版 SpringMagic upSpring 梯度）
            k_sim = (i - first_sim_idx) + 1
            xsp_grad = xsp_base + (float(n_sim - k_sim) / float(n_sim)) * (1.0 - xsp_base)
            xsp_sub = _substep_rate(min(1.0, xsp_grad), subs)
            rolled_side = _spring_magic_twist_first(
                prev_dirs[i], prev_sides[i], target_dir, target_side, xsp_sub
            )

            # 2. 球面夹角追踪（angle * (1 - sp_sub)）+ 切向滑落动量延续 + 拖地摩擦软化 + 首节幅度双轨隔离
            pv_i = prev_vels[i]
            pv_mag = v_len(pv_i)
            glide_off = v_scale(pv_i, min(0.32 / float(max(1, subs)), (L * 0.18) / max(pv_mag, 1e-5))) if pv_mag > 1e-4 else (0.0, 0.0, 0.0)
            lagged_tip = v_add(v_add(tip_mem[i], carry_root), glide_off)
            joint_vel = v_scale(pv_i, 0.62 ** (1.0 / float(max(1, subs)))) if pv_mag > 1e-4 else (0.0, 0.0, 0.0)
            sp_prof = apply_stiffness_profile(sp_base, stiffness_profile_id, k_sim, n_sim)
            eff_sp = min(1.0, sp_prof)
            gp_val = max(0.0, min(1.0, float(guide_pull)))
            if gp_val > 1e-4:
                eff_sp = min(1.0, eff_sp + (1.0 - eff_sp) * (gp_val ** 1.35) * 0.72)
            if col_floor_en and col_floor_drag > 1e-4 and i >= col_start_joint:
                eff_floor_z = col_floor_z + col_floor_layer_offset
                m_fl_pos = max(0.0, col_margin)
                min_fl_z = eff_floor_z + m_fl_pos
                floor_band = max(m_fl_pos * 2.5, L * 0.45, 0.02)
                dist_fl = lagged_tip[2] - min_fl_z
                if dist_fl < floor_band:
                    fl_w = _quintic_smooth01(1.0 - max(0.0, dist_fl) / floor_band)
                    eff_sp = max(0.002, eff_sp * (1.0 - col_floor_drag * 0.72 * fl_w))
            sp_sub = _substep_rate(eff_sp, subs)

            c_dir = v_norm(v_sub(lagged_tip, joint_pos), target_dir)
            dot_ct = max(-1.0, min(1.0, v_dot(target_dir, c_dir)))
            full_ang = math.acos(dot_ct)

            if full_ang < 1e-6:
                unscaled_dir = target_dir
                out_dir = target_dir
                out_side = rolled_side
            else:
                if dot_ct < -0.995:
                    ax_raw = v_sub(rolled_side, v_scale(target_dir, v_dot(rolled_side, target_dir)))
                    if v_len(ax_raw) < 1e-4:
                        alt = (0.0, 1.0, 0.0) if abs(target_dir[0]) > 0.8 else (1.0, 0.0, 0.0)
                        ax_raw = v_sub(alt, v_scale(target_dir, v_dot(alt, target_dir)))
                    rot_axis = v_norm(ax_raw, (1.0, 0.0, 0.0))
                else:
                    rot_axis = v_norm(v_cross(target_dir, c_dir), rolled_side)

                lag_ang = full_ang * (1.0 - sp_sub)
                # 内部记忆轨（不乘 Scale Motion，杜绝调大摆幅时的非线性漂移）
                rot_unscaled = m_axis_angle(rot_axis, lag_ang)
                unscaled_dir = v_norm(vm_mul(target_dir, rot_unscaled), target_dir)

                # 外在视觉/传导轨（仅对首节参与解算骨应用 Scale Motion）
                if i == first_sim_idx and abs(sc_motion - 1.0) > 1e-4:
                    out_ang = min(math.pi * 0.95, lag_ang * sc_motion)
                else:
                    out_ang = lag_ang
                rot_out = m_axis_angle(rot_axis, out_ang)
                out_dir = v_norm(vm_mul(target_dir, rot_out), target_dir)
                out_side = v_norm(vm_mul(rolled_side, rot_out), rolled_side)

            unscaled_tip = v_add(joint_pos, v_scale(unscaled_dir, L))
            cur_tip = v_add(joint_pos, v_scale(out_dir, L))

            if gp_val > 1e-4:
                guide_tip = v_add(joint_pos, v_scale(bf[i][2], L))
                gpull = _substep_rate(min(0.95, gp_val * 0.65), subs)
                cur_tip = v_lerp(cur_tip, guide_tip, gpull)
                g_dir2 = v_norm(v_sub(cur_tip, joint_pos), target_dir)
                out_side = v_norm(vm_mul(out_side, _min_rotation_safe(out_dir, g_dir2, fallback_axis=out_side)), out_side)
                out_dir = g_dir2
                cur_tip = v_add(joint_pos, v_scale(out_dir, L))
                unscaled_tip = v_lerp(unscaled_tip, guide_tip, gpull)

            # 3. 软硬双区碰撞投影（写回内部记忆轨 + 保留切向滑移速度，防离开碰撞体时生硬泄力）
            if seg_collide_fn is not None and i >= col_start_joint:
                col_tip, slide_v, hit, joint_push = seg_collide_fn(
                    joint_pos, cur_tip, L, v_sub(cur_tip, lagged_tip), sub_cols or [],
                    floor_enabled=col_floor_en,
                    floor_z=col_floor_z,
                    margin=col_margin,
                    friction=col_friction,
                    side_hint=out_side,
                    softness=col_softness,
                    side_memory=side_memory,
                    seg_id=(chain_idx, i),
                    floor_layer_offset=col_floor_layer_offset,
                    floor_spread=col_floor_spread,
                    outward_dir=outward_dir,
                    rest_clearances=rest_clearances,
                    fit_rest_pose=col_fit_rest,
                    com_xy=com_xy,
                    allow_relax_rest=allow_relax_rest,
                )
                if hit:
                    any_hit = True
                    c_dir = v_norm(v_sub(col_tip, joint_pos), out_dir)
                    rot_col = _min_rotation_safe(out_dir, c_dir, fallback_axis=out_side)
                    out_side = v_norm(vm_mul(out_side, rot_col), out_side)
                    out_dir = c_dir
                    cur_tip = col_tip
                    joint_vel = v_scale(slide_v, 0.45)

            if max_bend_deg > 1e-4 and max_bend_deg < 179.5 and i > 0:
                from .collision_solver import apply_max_bend_angle_limit
                out_dir, out_side, was_lim = apply_max_bend_angle_limit(
                    kin_frame[2], out_dir, out_side, max_bend_deg=max_bend_deg
                )
                if was_lim:
                    cur_tip = v_add(joint_pos, v_scale(out_dir, L))
                    unscaled_tip = cur_tip
            solved_frame = m_orthonormalize_frame(out_side, out_dir)
            if pin_env < 0.9999 and not hit:
                solved_frame = m_slerp_approx(bf[i], solved_frame, pin_env)
                cur_tip = v_add(joint_pos, v_scale(solved_frame[2], L))
                mem_tip = cur_tip
            else:
                mem_tip = cur_tip if hit else unscaled_tip

            disp_err = v_len(v_sub(target_tip, cur_tip))
            if disp_err > max_disp:
                max_disp = disp_err

        new_frames.append(solved_frame)
        new_tips.append(mem_tip)
        new_dirs.append(solved_frame[2])
        new_sides.append(solved_frame[0])
        new_vels.append(joint_vel)
        frame_pushes.append(joint_push)
        joint_pos = v_add(joint_pos, v_scale(solved_frame[2], L))

    next_state = {"root": root_p, "tips": new_tips, "dirs": new_dirs, "sides": new_sides, "vels": new_vels}
    return new_frames, next_state, max_disp, any_hit, frame_pushes


def _sync_states_from_cloth_deflection(states, chain_frames, chain_roots, chain_lengths, touched, prev_jpos_all=None):
    """布面防穿修正后，把受影响骨节写回内部状态，并同步平移下游未撞骨节的记忆点，彻底消除尾节甩跳。"""
    if not touched:
        return
    touched_chains = {c for (c, _j) in touched}
    for ci in touched_chains:
        frms = chain_frames[ci]
        lens = chain_lengths[ci]
        st = states[ci]
        jp = chain_roots[ci]
        old_jpos = prev_jpos_all[ci] if (prev_jpos_all is not None and ci < len(prev_jpos_all)) else None
        for j in range(len(frms)):
            tip = v_add(jp, v_scale(frms[j][2], lens[j]))
            if (ci, j) in touched:
                st["tips"][j] = tip
                st["dirs"][j] = frms[j][2]
                st["sides"][j] = frms[j][0]
            elif old_jpos is not None and j < len(old_jpos):
                delta_jp = v_sub(jp, old_jpos[j])
                if v_len(delta_jp) > 1e-5:
                    st["tips"][j] = v_add(st["tips"][j], delta_jp)
            jp = tip


def _apply_circumferential_cohesion(
    chain_frames,
    chain_roots,
    chain_lengths,
    pushes_all,
    neighbor_map,
    states,
    start_joint=1,
    n_sub=1,
    cohesion_strength=0.22,
):
    """环形宽摆（道袍/汉服）周向邻链连带：当某条链被腿/膝盖顶起时，在子步内柔和带动紧邻链条形成圆弧起伏，避免单链顶出尖帐篷。"""
    num_c = len(chain_frames)
    if num_c < 3 or not neighbor_map or not pushes_all:
        return False

    has_push = False
    for pvs in pushes_all:
        for pv in pvs:
            if v_len(pv) > 1e-4:
                has_push = True
                break
        if has_push:
            break
    if not has_push:
        return False

    sj = max(0, int(start_joint))
    gain = _substep_rate(max(0.02, min(0.5, float(cohesion_strength))), max(1, int(n_sub)))

    prev_jpos_all = []
    for ci in range(num_c):
        pts_p = []
        acc_p = chain_roots[ci]
        for j_i, L_i in enumerate(chain_lengths[ci]):
            pts_p.append(acc_p)
            acc_p = v_add(acc_p, v_scale(chain_frames[ci][j_i][2], L_i))
        prev_jpos_all.append(pts_p)

    touched = set()
    for dst in range(num_c):
        nbs = neighbor_map[dst]
        if not nbs:
            continue
        frms = chain_frames[dst]
        lens = chain_lengths[dst]
        dst_pvs = pushes_all[dst]
        for j in range(sj, len(frms)):
            own_mag = v_len(dst_pvs[j]) if j < len(dst_pvs) else 0.0
            pull = (0.0, 0.0, 0.0)
            w_sum = 0.0
            for src, nb_w in nbs:
                src_pvs = pushes_all[src]
                if j < len(src_pvs):
                    spv = src_pvs[j]
                    if v_len(spv) > 1e-4:
                        pull = v_add(pull, v_scale(spv, nb_w))
                        w_sum += nb_w
            if w_sum <= 1e-5:
                continue
            avg_pull = v_scale(pull, 1.0 / max(1.0, w_sum))
            p_mag = v_len(avg_pull)
            # 若自身已被碰撞推得比邻链更猛，则尊重自身碰撞结果
            if p_mag <= own_mag * 1.05 or p_mag <= 1e-4:
                continue
            L = max(1e-4, lens[j])
            eff_pull = v_scale(avg_pull, gain)
            em = v_len(eff_pull)
            max_step = L * 0.24
            if em > max_step:
                eff_pull = v_scale(eff_pull, max_step / em)
            old_dir = frms[j][2]
            new_dir = v_norm(v_add(v_scale(old_dir, L), eff_pull), old_dir)
            rot_c = _min_rotation_safe(old_dir, new_dir, fallback_axis=frms[j][0])
            frms[j] = m_orthonormalize_frame(vm_mul(frms[j][0], rot_c), new_dir)
            touched.add((dst, j))

    if touched:
        _sync_states_from_cloth_deflection(
            states, chain_frames, chain_roots, chain_lengths, touched, prev_jpos_all=prev_jpos_all
        )
        return True
    return False


def _apply_python_weft_bridges(
    sub_frames_all,
    sub_roots_all,
    lengths_list,
    states,
    weft_pairs,
    sub_cols,
    collision_cfg,
    side_memory=None,
    rest_clearances=None,
    com_xy=None,
    allow_relax_rest=True,
    weft_strength=0.90,
):
    """纯 Python 兼容核的自动链间纬线防穿（与 C++17 极速核行为完全一致，取最深穿入点主导推力）。"""
    col_floor_en = bool(collision_cfg.get("floor_enabled", False)) if collision_cfg else False
    if not weft_pairs or weft_strength <= 1e-4 or (not sub_cols and not col_floor_en):
        return False
    from .collision_solver import resolve_point_collision_soft

    ccfg = collision_cfg or {}
    num_c = len(lengths_list)
    col_start_joint = int(ccfg.get("start_joint", 1))
    col_floor_z = float(ccfg.get("floor_z", 0.0)) + float(ccfg.get("floor_layer_offset", 0.0))
    col_margin = float(ccfg.get("margin", 0.5))
    col_softness = float(ccfg.get("softness", 0.55))
    col_fit_rest = bool(ccfg.get("fit_rest_pose", False))
    w_str = max(0.0, min(1.5, float(weft_strength)))

    # FK joint & tip positions
    tpos = []
    prev_jpos = []
    for c in range(num_c):
        cur = sub_roots_all[c]
        ct = []
        cj = []
        for j, L in enumerate(lengths_list[c]):
            cj.append(cur)
            cur = v_add(cur, v_scale(sub_frames_all[c][j][2], L))
            ct.append(cur)
        tpos.append(ct)
        prev_jpos.append(cj)

    acc_push = [[(0.0, 0.0, 0.0)] * len(lengths_list[c]) for c in range(num_c)]
    acc_w = [[0.0] * len(lengths_list[c]) for c in range(num_c)]
    any_hit = False

    for pi, (ca, cb) in enumerate(weft_pairs):
        if ca < 0 or ca >= num_c or cb < 0 or cb >= num_c or ca == cb:
            continue
        n_common = min(len(lengths_list[ca]), len(lengths_list[cb]))
        for j in range(col_start_joint, n_common):
            pa, pb = tpos[ca][j], tpos[cb][j]
            ref_L = 0.5 * (lengths_list[ca][j] + lengths_list[cb][j])
            d2s = [0.0, 0.0, 0.0]
            deltas = [(0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)]
            max_d2 = 0.0
            t_samples = (0.25, 0.50, 0.75)
            for si, t in enumerate(t_samples):
                pt = v_lerp(pa, pb, t)
                p_fix, hn, pen, soft_h, _rep = resolve_point_collision_soft(
                    pt, sub_cols or [], floor_enabled=col_floor_en, floor_z=col_floor_z,
                    margin=col_margin, softness=col_softness, ref_scale=ref_L,
                    side_memory=side_memory, sample_id=("weft", pi, j, si),
                    rest_clearances=rest_clearances, fit_rest_pose=col_fit_rest,
                    com_xy=com_xy, allow_relax_rest=allow_relax_rest,
                )
                if (hn is not None and pen > 1e-5) or soft_h:
                    delta = v_scale(v_sub(p_fix, pt), w_str)
                    d2 = v_dot(delta, delta)
                    d2s[si] = d2
                    deltas[si] = delta
                    if d2 > max_d2:
                        max_d2 = d2
            if max_d2 > 1e-10:
                any_hit = True
                w_sum = 0.0
                t_acc = 0.0
                d_acc = (0.0, 0.0, 0.0)
                for si in range(3):
                    if d2s[si] > 1e-10:
                        r = d2s[si] / max_d2
                        wk = r * r
                        wk = wk * wk
                        d_acc = v_add(d_acc, v_scale(deltas[si], wk))
                        t_acc += t_samples[si] * wk
                        w_sum += wk
                eff_delta = v_scale(d_acc, 1.0 / w_sum)
                eff_t = t_acc / w_sum
                wa, wb = 1.0 - eff_t, eff_t
                acc_push[ca][j] = v_add(acc_push[ca][j], v_scale(eff_delta, wa))
                acc_w[ca][j] += wa
                acc_push[cb][j] = v_add(acc_push[cb][j], v_scale(eff_delta, wb))
                acc_w[cb][j] += wb

    if not any_hit:
        return False

    for c in range(num_c):
        if not any(w > 1e-6 for w in acc_w[c]):
            continue
        cur_j = sub_roots_all[c]
        for j, L in enumerate(lengths_list[c]):
            old_dir = sub_frames_all[c][j][2]
            old_side = sub_frames_all[c][j][0]
            if acc_w[c][j] > 1e-6:
                push = v_scale(acc_push[c][j], 1.0 / max(1e-6, acc_w[c][j]))
                new_tip = v_add(tpos[c][j], push)
                new_dir = v_norm(v_sub(new_tip, cur_j), old_dir)
                rot_w = _min_rotation_safe(old_dir, new_dir, fallback_axis=old_side)
                new_side = v_norm(vm_mul(old_side, rot_w), old_side)
                nf = m_orthonormalize_frame(new_side, new_dir)
                sub_frames_all[c][j] = nf
                if states is not None:
                    states[c]["dirs"][j] = nf[2]
                    states[c]["sides"][j] = nf[0]
                    states[c]["tips"][j] = v_add(cur_j, v_scale(nf[2], L))
            else:
                if states is not None:
                    delta_jp = v_sub(cur_j, prev_jpos[c][j])
                    if v_len(delta_jp) > 1e-5:
                        states[c]["tips"][j] = v_add(states[c]["tips"][j], delta_jp)
            cur_j = v_add(cur_j, v_scale(sub_frames_all[c][j][2], L))
    return True


def solve_spring_magic_coupled(
    frames,
    lengths_list,
    root_positions_list,
    base_world_frames_list,
    spring=0.35,
    xspring=0.30,
    scale_motion=1.0,
    root_loc_w=(1.0, 1.0, 1.0),
    gravity=0.0,
    subs=2,
    stagger=0.0,
    affect_root=False,
    loop_mode=False,
    follow_mode="free",
    mid_key_frames=None,
    ramp_frames=6.0,
    end_ramp_frames=12.0,
    collision_cfg=None,
    colliders_by_frame=None,
    cloth_samples=None,
    hit_frames_out=None,
    wind_strength=0.0,
    wind_dir_deg=0.0,
    wind_gust=0.35,
    inertia_scale=1.0,
    max_root_step=0.0,
    max_bend_deg=0.0,
    self_col_radius=0.0,
    initial_states=None,
    return_final_states_out=None,
    time_origin=None,
    pin_start_end=(True, True),
    rest_reference_frame=None,
    prev_anchor_frame=None,
    stiffness_profile="uniform",
    rel_wind_strength=0.0,
    pose_guides=None,
    pose_guide_weight=0.75,
):
    """多链同步子帧 SpringMagic 解算器（真子帧细分 + 无缝微风/迎面相对风 + 刚度分布 + 剪影引导 + 拖地外铺分层 + 蒙皮布面联合防穿）。
    返回: {frame: [chain0_frames, chain1_frames, ...]}
    """
    frame_list = list(frames)
    num_frames = len(frame_list)
    num_c = len(lengths_list)
    if num_frames == 0 or num_c == 0:
        return {}

    sp_base = max(0.02, min(1.0, float(spring)))
    xsp_base = max(0.02, min(1.0, float(xspring)))
    stiff_pid = resolve_stiffness_profile_id(stiffness_profile)
    rw_str = max(0.0, float(rel_wind_strength))
    chain_total_lens = [max(1e-3, sum(float(L) for L in ls)) for ls in lengths_list]
    guide_rad_sm = max(5.0, min(12.0, float(ramp_frames) * 1.5)) if ramp_frames else 8.0
    sc_motion = max(0.0, min(2.0, float(scale_motion)))
    wx = max(0.0, min(1.0, float(root_loc_w[0])))
    wy = max(0.0, min(1.0, float(root_loc_w[1])))
    wz = max(0.0, min(1.0, float(root_loc_w[2])))
    subs_val = max(1, min(8, int(round(float(subs)))))
    stag = max(0.0, float(stagger))
    w_str = max(0.0, float(wind_strength))
    w_dir = float(wind_dir_deg)
    w_gust = max(0.0, min(1.0, float(wind_gust)))
    loop_span = float(frame_list[-1] - frame_list[0]) if num_frames > 1 else 0.0

    col_enabled = bool(collision_cfg and collision_cfg.get("enabled", False))
    col_floor_en = bool(collision_cfg.get("floor_enabled", False)) if col_enabled else False
    col_floor_z = float(collision_cfg.get("floor_z", 0.0)) if col_enabled else 0.0
    col_floor_layer_offset = float(collision_cfg.get("floor_layer_offset", 0.0)) if col_enabled else 0.0
    col_margin = float(collision_cfg.get("margin", 0.5)) if col_enabled else 0.5
    col_softness = float(collision_cfg.get("softness", 0.55)) if col_enabled else 0.55
    col_start_joint = int(collision_cfg.get("start_joint", 1)) if col_enabled else 1
    col_fit_rest = bool(collision_cfg.get("fit_rest_pose", False)) if col_enabled else False
    use_cloth_samples = bool(col_enabled and cloth_samples)

    interp_cols_fn = None
    cloth_resolve_fn = None
    rest_clear_fn = None
    seg_col_fn = None
    from .collision_solver import (
        compute_chain_self_rest_dists,
        compute_damped_carry_root,
        resolve_chain_self_collision,
    )
    if col_enabled:
        from .collision_solver import (
            compute_rest_clearances,
            interpolate_colliders,
            resolve_cloth_samples_on_chains,
            resolve_segment_collision_ex,
        )
        interp_cols_fn = interpolate_colliders
        cloth_resolve_fn = resolve_cloth_samples_on_chains
        rest_clear_fn = compute_rest_clearances
        seg_col_fn = resolve_segment_collision_ex

    # 预计算每条链每帧的父子相对旋转
    rel_base_list = []
    for c_idx in range(num_c):
        n = len(lengths_list[c_idx])
        rb = {}
        bwf_c = base_world_frames_list[c_idx]
        extra_f = [prev_anchor_frame] if (prev_anchor_frame is not None and prev_anchor_frame in bwf_c and prev_anchor_frame not in frame_list) else []
        for f in list(frame_list) + extra_f:
            bf = bwf_c[f]
            rels = [bf[0]]
            for i in range(1, n):
                rels.append(m_mul(bf[i], m_transpose(bf[i - 1])))
            rb[f] = rels
        rel_base_list.append(rb)

    key_indices = []
    if mid_key_frames:
        for kf in mid_key_frames:
            ki = _find_frame_index_approx(frame_list, kf)
            if ki >= 0:
                key_indices.append(ki)
    key_indices = sorted(set(key_indices))

    # 循环预热：对齐原版 loopsv>=2（极软参数多预热一轮保证完美收敛）
    if loop_mode and num_frames > 1:
        warmup_cycles = 3 if sp_base < 0.22 else 2
        cycle_frames = frame_list[:-1]
        sim_sequence = cycle_frames * warmup_cycles + list(frame_list)
        record_start_idx = len(cycle_frames) * warmup_cycles
    else:
        sim_sequence = list(frame_list)
        record_start_idx = 0

    # 初始化每条链的内部记忆状态、朝外辐射方向与环形邻接关系
    f0 = sim_sequence[0]
    f_ref = rest_reference_frame if (
        rest_reference_frame is not None
        and all(rest_reference_frame in root_positions_list[c_i] and rest_reference_frame in base_world_frames_list[c_i] for c_i in range(num_c))
    ) else f0
    roots_f0 = [root_positions_list[c_idx][f_ref] for c_idx in range(num_c)]
    frames_f0 = [base_world_frames_list[c_idx][f_ref] for c_idx in range(num_c)]
    cfg_com_xy = collision_cfg.get("com_xy") if isinstance(collision_cfg, dict) else None
    if cfg_com_xy is not None:
        com_xy = (float(cfg_com_xy[0]), float(cfg_com_xy[1]))
    elif num_c >= 3:
        com_xy = (
            sum(r[0] for r in roots_f0) / float(num_c),
            sum(r[1] for r in roots_f0) / float(num_c),
        )
    else:
        com_xy = None
    outward_dirs = _compute_chain_outward_dirs(roots_f0, frames_f0, lengths_list, com_xy=com_xy)
    neighbor_map = _build_chain_neighbor_map(roots_f0, frames_f0, lengths_list) if (col_enabled and num_c >= 3) else []
    weft_enabled = bool(col_enabled and isinstance(collision_cfg, dict) and collision_cfg.get("weft_bridge_enabled", True) and num_c >= 2)
    weft_strength = float(collision_cfg.get("weft_bridge_strength", 0.90)) if isinstance(collision_cfg, dict) else 0.90
    weft_pairs = native_bridge.build_weft_pairs(roots_f0, lengths_list) if weft_enabled else []

    has_initial_states = bool(initial_states and len(initial_states) == num_c)
    states = []
    for c_idx in range(num_c):
        n_c_len = len(lengths_list[c_idx])
        if has_initial_states and initial_states[c_idx] is not None and len(initial_states[c_idx].get("tips", [])) == n_c_len:
            st0 = initial_states[c_idx]
            vels0 = st0.get("vels")
            states.append({
                "root": tuple(st0["root"]),
                "tips": [tuple(x) for x in st0["tips"]],
                "dirs": [tuple(x) for x in st0["dirs"]],
                "sides": [tuple(x) for x in st0["sides"]],
                "vels": [tuple(x) for x in vels0] if (vels0 and len(vels0) == n_c_len) else [(0.0, 0.0, 0.0)] * n_c_len,
            })
        else:
            bf0 = base_world_frames_list[c_idx][f0]
            p_cur = root_positions_list[c_idx][f0]
            tips, dirs, sides = [], [], []
            for i, L in enumerate(lengths_list[c_idx]):
                d_i = bf0[i][2]
                s_i = bf0[i][0]
                p_cur = v_add(p_cur, v_scale(d_i, L))
                tips.append(p_cur)
                dirs.append(d_i)
                sides.append(s_i)
            states.append({"root": root_positions_list[c_idx][f0], "tips": tips, "dirs": dirs, "sides": sides})

    side_memory = {}
    rest_clearances = None
    self_col_r = max(0.0, float(self_col_radius))
    self_rest_dists = (
        compute_chain_self_rest_dists(roots_f0, frames_f0, lengths_list, self_col_r, start_joint=col_start_joint)
        if (self_col_r > 1e-5 and num_c >= 2) else None
    )
    if col_enabled and col_fit_rest and rest_clear_fn is not None and colliders_by_frame:
        cols_f0 = colliders_by_frame.get(f_ref) or colliders_by_frame.get(f0) or []
        if cols_f0:
            # 绝不将主解算 side_memory 传给初始间隙量测，防止首帧未抬高地面/未展开前反向污染单面片同侧记忆
            rest_clearances = rest_clear_fn(
                roots_f0,
                frames_f0,
                lengths_list,
                cols_f0,
                cloth_samples=cloth_samples if use_cloth_samples else None,
                margin=col_margin,
                start_joint=col_start_joint,
                side_memory=None,
                com_xy=com_xy,
                weft_pairs=weft_pairs if weft_pairs else None,
            )
    solved = {}
    hit_frames = set()
    prev_f = prev_anchor_frame if (has_initial_states and prev_anchor_frame is not None and all(prev_anchor_frame in base_world_frames_list[c_i] for c_i in range(num_c))) else f0
    native_scene = None
    native_rest_uploaded = False
    if stag <= 1e-4 and native_bridge.is_native_available():
        _ns = native_bridge.NativeCollisionScene()
        if _ns.valid:
            native_scene = _ns
            if self_rest_dists:
                native_scene.upload_self_rest_dists(self_rest_dists)

    # 每条链对应的独立硬度（支持多链错开）
    chain_springs = []
    for c_idx in range(num_c):
        sp_c = sp_base
        if stag > 1e-5 and num_c > 1:
            sp_c = max(0.02, sp_base / (1.0 + c_idx * stag * 0.25))
        chain_springs.append(sp_c)

    cycle_len_sm = max(1, num_frames - 1)
    for step_idx, f in enumerate(sim_sequence):
        if step_idx >= record_start_idx:
            rec_idx = step_idx - record_start_idx
            pin_env, approach_r = _compute_anchor_envelope(
                idx=rec_idx,
                num_frames=num_frames,
                follow_mode=follow_mode,
                key_indices=key_indices,
                ramp_frames=ramp_frames,
                end_ramp_frames=end_ramp_frames,
                loop_mode=loop_mode,
                frame_list=frame_list,
                pin_start_end=pin_start_end,
            )
        elif loop_mode and follow_mode in ("guide_keys", "pin_ends"):
            warm_idx = step_idx % cycle_len_sm
            pin_env, approach_r = _compute_anchor_envelope(
                idx=warm_idx,
                num_frames=num_frames,
                follow_mode=follow_mode,
                key_indices=key_indices,
                ramp_frames=ramp_frames,
                end_ramp_frames=end_ramp_frames,
                loop_mode=True,
                frame_list=frame_list,
                pin_start_end=pin_start_end,
            )
        else:
            pin_env, approach_r = 1.0, 0.0

        cols_prev = (colliders_by_frame.get(prev_f) or []) if (col_enabled and colliders_by_frame) else []
        cols_cur = (colliders_by_frame.get(f) or []) if (col_enabled and colliders_by_frame) else []

        # 首步直接单步评估（含碰撞防穿初始化；若传入局部续烘 initial_states 则正常按真实 dt 推进）
        n_sub = 1 if (step_idx == 0 and not has_initial_states) else subs_val
        dt_step = abs(float(f) - float(prev_f)) if (step_idx > 0 or (has_initial_states and prev_f != f)) else (
            abs(float(frame_list[1]) - float(frame_list[0])) if (has_initial_states and num_frames > 1) else 1.0
        )
        if dt_step <= 1e-5 or (loop_mode and step_idx > 0 and f == frame_list[0] and prev_f != f):
            dt_step = abs(float(frame_list[1]) - float(frame_list[0])) if num_frames > 1 else 1.0
        dt_eff = max(0.05, min(4.0, dt_step))
        sp_step_base = sp_base if abs(dt_eff - 1.0) < 1e-4 else (1.0 - ((1.0 - sp_base) ** dt_eff))
        xsp_step_base = xsp_base if abs(dt_eff - 1.0) < 1e-4 else (1.0 - ((1.0 - xsp_base) ** dt_eff))
        step_hit = False
        cur_chain_frames = None

        t0_origin = float(frame_list[0]) if time_origin is None else float(time_origin)
        prev_t_rel = float(prev_f) - t0_origin
        cur_t_rel = float(f) - t0_origin
        is_loop_wrap = (loop_mode and step_idx > 0 and f == frame_list[0] and prev_f != f)
        step0_init_roots = [states[c_idx]["root"] for c_idx in range(num_c)] if (step_idx == 0 and has_initial_states) else None

        for s_idx in range(1, n_sub + 1):
            t_sub = float(s_idx) / float(n_sub)
            if step_idx == 0:
                t_wind = (cur_t_rel - dt_eff * (1.0 - t_sub)) if has_initial_states else cur_t_rel
            elif is_loop_wrap:
                t_wind = prev_t_rel + (loop_span - prev_t_rel) * t_sub
            else:
                t_wind = prev_t_rel + (cur_t_rel - prev_t_rel) * t_sub

            if col_enabled and interp_cols_fn is not None and n_sub > 1 and s_idx < n_sub:
                sub_cols = interp_cols_fn(cols_prev, cols_cur, t_sub)
            else:
                sub_cols = cols_cur

            sub_frames_all = []
            sub_roots_all = []
            sub_pushes_all = []
            for c_idx in range(num_c):
                rp_prev = step0_init_roots[c_idx] if step0_init_roots is not None else root_positions_list[c_idx][prev_f]
                rp_cur = root_positions_list[c_idx][f]
                rp_sub = v_lerp(rp_prev, rp_cur, t_sub) if (n_sub > 1 and s_idx < n_sub) else rp_cur
                sub_roots_all.append(rp_sub)

            if cfg_com_xy is not None:
                sub_com_xy = (
                    float(cfg_com_xy[0]) + (sub_roots_all[0][0] - roots_f0[0][0]),
                    float(cfg_com_xy[1]) + (sub_roots_all[0][1] - roots_f0[0][1]),
                )
            elif num_c >= 3:
                sub_com_xy = (
                    sum(r[0] for r in sub_roots_all) / float(num_c),
                    sum(r[1] for r in sub_roots_all) / float(num_c),
                )
            else:
                sub_com_xy = None

            # 若 C++17 极速核可用且无 stagger 差异（或单链）且无 mesh_ray，整批一次送入 C++17 热循环
            use_native_step = (
                stag <= 1e-4
                and native_bridge.can_use_native_for_colliders(sub_cols if col_enabled else [])
            )
            dt_sub = dt_eff / float(max(1, n_sub))
            sub_f_eval = float(prev_f) + (float(f) - float(prev_f)) * t_sub if (n_sub > 1 and s_idx < n_sub and not is_loop_wrap) else float(f)
            g_chains_sub, g_pull_sub = evaluate_pose_guide_at_frame(
                sub_f_eval, pose_guides, pose_guide_weight,
                radius=guide_rad_sm, loop_mode=loop_mode, loop_span=loop_span,
            )
            bf_all_sub = []
            rels_all_sub = []
            carry_all_sub = []
            rel_wind_all_sub = []
            has_rel_wind_sub = False
            for c_idx in range(num_c):
                rp_sub = sub_roots_all[c_idx]
                bf_prev = base_world_frames_list[c_idx][prev_f]
                bf_cur = base_world_frames_list[c_idx][f]
                rb_prev = rel_base_list[c_idx][prev_f]
                rb_cur = rel_base_list[c_idx][f]
                if n_sub > 1 and s_idx < n_sub:
                    bf_sub = [m_slerp_approx(bf_prev[j], bf_cur[j], t_sub) for j in range(len(bf_cur))]
                    rels_sub = [bf_sub[0]]
                    for j in range(1, len(bf_sub)):
                        rels_sub.append(m_slerp_approx(rb_prev[j], rb_cur[j], t_sub))
                else:
                    bf_sub = bf_cur
                    rels_sub = rb_cur
                if g_chains_sub is not None and g_pull_sub > 1e-4 and c_idx < len(g_chains_sub):
                    g_ch = g_chains_sub[c_idx]
                    if len(g_ch) == len(bf_sub):
                        bf_sub = [m_slerp_approx(bf_sub[j], g_ch[j], g_pull_sub) for j in range(len(bf_sub))]
                        rels_sub = [bf_sub[0]] + [m_mul(bf_sub[j], m_transpose(bf_sub[j - 1])) for j in range(1, len(bf_sub))]
                bf_all_sub.append(bf_sub)
                rels_all_sub.append(rels_sub)
                d_root = v_sub(rp_sub, states[c_idx]["root"])
                carry_all_sub.append(compute_damped_carry_root(d_root, (wx, wy, wz), max_root_step=(float(max_root_step) * dt_eff / float(n_sub) if max_root_step > 1e-5 else 0.0), inertia_scale=inertia_scale))
                if rw_str > 1e-5:
                    rw_v = compute_relative_wind_vector(d_root, dt_sub, chain_total_lens[c_idx], rw_str, max_root_step=max_root_step)
                    if (rw_v[0] * rw_v[0] + rw_v[1] * rw_v[1] + rw_v[2] * rw_v[2]) > 1e-10:
                        has_rel_wind_sub = True
                    rel_wind_all_sub.append(rw_v)
                else:
                    rel_wind_all_sub.append(None)

            native_done = False
            if use_native_step:
                if native_scene is not None and native_scene.valid:
                    if col_enabled and sub_cols:
                        native_scene.sync_colliders(sub_cols)
                        if (not native_rest_uploaded) and rest_clearances:
                            native_scene.upload_rest_clearances(rest_clearances)
                            native_rest_uploaded = True
                    else:
                        native_scene.sync_colliders([])
                    n_res = native_scene.step_coupled(
                            lengths_list, sub_roots_all, bf_all_sub, rels_all_sub, carry_all_sub, states,
                            {
                                "sp_base": sp_step_base, "xsp_base": xsp_step_base, "sc_motion": sc_motion,
                                "gravity": gravity, "affect_root": affect_root, "subs": n_sub,
                                "pin_env": pin_env, "approach_r": approach_r, "follow_mode": follow_mode,
                                "wind_strength": w_str, "wind_dir_deg": w_dir, "wind_gust": w_gust,
                                "time_frame": t_wind, "loop_mode": loop_mode, "loop_span": loop_span,
                                "col_enabled": col_enabled, "col_floor_en": col_floor_en,
                                "col_floor_z": col_floor_z, "col_floor_layer_offset": col_floor_layer_offset,
                                "col_floor_spread": bool(collision_cfg.get("floor_spread", True)) if isinstance(collision_cfg, dict) else True,
                                "col_floor_drag": float(collision_cfg.get("floor_drag", 0.55)) if isinstance(collision_cfg, dict) else 0.55,
                                "col_margin": col_margin, "col_friction": float(collision_cfg.get("friction", 0.25)) if isinstance(collision_cfg, dict) else 0.25,
                                "col_softness": col_softness, "col_start_joint": col_start_joint,
                                "col_fit_rest": col_fit_rest, "com_xy": sub_com_xy, "allow_relax_rest": (not loop_mode),
                                "inertia_scale": inertia_scale, "max_root_step": max_root_step,
                                "max_bend_deg": max_bend_deg, "self_col_radius": self_col_r,
                                "stiffness_profile_id": stiff_pid, "guide_pull": g_pull_sub,
                            },
                        outward_dirs=outward_dirs if len(outward_dirs) == num_c else None,
                        rel_wind_vecs=rel_wind_all_sub if has_rel_wind_sub else None,
                        weft_pairs=weft_pairs if (col_enabled and pin_env > 1e-4) else None,
                        weft_strength=weft_strength if (col_enabled and pin_env > 1e-4) else 0.0,
                        return_pushes=bool(col_enabled and neighbor_map),
                    )
                    if n_res is not None:
                        if col_enabled and neighbor_map:
                            sub_frames_all, states, _md, c_hit, sub_pushes_all = n_res
                        else:
                            sub_frames_all, states, _md, c_hit = n_res
                            sub_pushes_all = [[(0.0, 0.0, 0.0)] * len(lengths_list[c_i]) for c_i in range(num_c)]
                        if c_hit:
                            step_hit = True
                        native_done = True

            if not native_done:
                for c_idx in range(num_c):
                    rp_sub = sub_roots_all[c_idx]
                    bf_sub = bf_all_sub[c_idx]
                    rels_sub = rels_all_sub[c_idx]
                    carry_root = carry_all_sub[c_idx]

                    c_frms, next_st, _md, c_hit, c_pushes = _spring_magic_step_single_chain(
                        chain_idx=c_idx,
                        lengths=lengths_list[c_idx],
                        root_p=rp_sub,
                        bf=bf_sub,
                        rels=rels_sub,
                        state=states[c_idx],
                        carry_root=carry_root,
                        sp_base=(chain_springs[c_idx] if abs(dt_eff - 1.0) < 1e-4 else (1.0 - ((1.0 - chain_springs[c_idx]) ** dt_eff))),
                        xsp_base=xsp_step_base,
                        sc_motion=sc_motion,
                        gravity=gravity,
                        affect_root=affect_root,
                        subs=n_sub,
                        pin_env=pin_env,
                        approach_r=approach_r,
                        follow_mode=follow_mode,
                        collision_cfg=collision_cfg,
                        sub_cols=sub_cols,
                        side_memory=side_memory,
                        wind_strength=w_str,
                        wind_dir_deg=w_dir,
                        wind_gust=w_gust,
                        time_frame=t_wind,
                        loop_mode=loop_mode,
                        loop_span=loop_span,
                        outward_dir=outward_dirs[c_idx] if c_idx < len(outward_dirs) else None,
                        rest_clearances=rest_clearances,
                        com_xy=sub_com_xy,
                        allow_relax_rest=(not loop_mode),
                        seg_collide_fn=seg_col_fn,
                        max_bend_deg=max_bend_deg,
                        stiffness_profile_id=stiff_pid,
                        rel_wind_vec=rel_wind_all_sub[c_idx] if has_rel_wind_sub else None,
                        guide_pull=g_pull_sub,
                    )
                    states[c_idx] = next_st
                    sub_frames_all.append(c_frms)
                    sub_pushes_all.append(c_pushes)
                    if c_hit:
                        step_hit = True

                # 纯 Python 兼容核自动链间纬线防穿（与 C++17 核保持 100% 功能一致）
                if col_enabled and weft_pairs and pin_env > 1e-4 and (sub_cols or col_floor_en):
                    if _apply_python_weft_bridges(
                        sub_frames_all, sub_roots_all, lengths_list, states, weft_pairs, sub_cols,
                        collision_cfg, side_memory=side_memory, rest_clearances=rest_clearances,
                        com_xy=sub_com_xy, allow_relax_rest=(not loop_mode), weft_strength=weft_strength,
                    ):
                        step_hit = True

            # 链间轻量互斥（自碰撞）：防双马尾/多缕长发互相穿插打结（C++ 核已内联执行时跳过）
            if self_col_r > 1e-5 and num_c >= 2 and pin_env > 1e-4 and not native_done:
                prev_jpos_sc = []
                for c_idx in range(num_c):
                    pts_p = []
                    acc_p = sub_roots_all[c_idx]
                    for j_i, L_i in enumerate(lengths_list[c_idx]):
                        pts_p.append(acc_p)
                        acc_p = v_add(acc_p, v_scale(sub_frames_all[c_idx][j_i][2], L_i))
                    prev_jpos_sc.append(pts_p)
                sc_hit, sc_touched = resolve_chain_self_collision(
                    sub_frames_all, sub_roots_all, lengths_list,
                    self_radius=self_col_r, start_joint=col_start_joint,
                    rest_pair_dists=self_rest_dists, passes=2,
                )
                if sc_hit:
                    _sync_states_from_cloth_deflection(
                        states, sub_frames_all, sub_roots_all, lengths_list, sc_touched, prev_jpos_all=prev_jpos_sc
                    )

            # 环形宽摆周向邻链柔和连带（在子步内执行，防膝盖/腿部单链顶出尖帐篷，零跳帧）
            if col_enabled and neighbor_map and pin_env > 1e-4:
                _apply_circumferential_cohesion(
                    sub_frames_all,
                    sub_roots_all,
                    lengths_list,
                    sub_pushes_all,
                    neighbor_map,
                    states,
                    start_joint=col_start_joint,
                    n_sub=n_sub,
                )

            # 蒙皮布面采样点 / 双链桥接点联合碰撞（融合在每个子步内，彻底消除双链间穿帮与跳帧！）
            if use_cloth_samples and cloth_resolve_fn is not None and pin_env > 1e-4:
                prev_jpos_all = []
                for c_idx in range(num_c):
                    pts_p = []
                    acc_p = sub_roots_all[c_idx]
                    for j_i, L_i in enumerate(lengths_list[c_idx]):
                        pts_p.append(acc_p)
                        acc_p = v_add(acc_p, v_scale(sub_frames_all[c_idx][j_i][2], L_i))
                    prev_jpos_all.append(pts_p)
                sub_frames_all, cloth_hit, touched = cloth_resolve_fn(
                    sub_frames_all,
                    sub_roots_all,
                    lengths_list,
                    cloth_samples,
                    sub_cols,
                    floor_enabled=col_floor_en,
                    floor_z=col_floor_z,
                    margin=col_margin,
                    softness=col_softness,
                    start_joint=col_start_joint,
                    side_memory=side_memory,
                    passes=3,
                    floor_layer_offset=col_floor_layer_offset,
                    floor_spread=bool(collision_cfg.get("floor_spread", True)),
                    outward_dirs=outward_dirs,
                    rest_clearances=rest_clearances,
                    fit_rest_pose=col_fit_rest,
                    com_xy=sub_com_xy,
                    allow_relax_rest=(not loop_mode),
                    native_scene=(native_scene if native_done else None),
                )
                if cloth_hit:
                    step_hit = True
                    _sync_states_from_cloth_deflection(
                        states, sub_frames_all, sub_roots_all, lengths_list, touched, prev_jpos_all=prev_jpos_all
                    )

            cur_chain_frames = sub_frames_all

        if step_idx >= record_start_idx:
            solved[f] = cur_chain_frames
            if step_hit:
                hit_frames.add(f)

        prev_f = f

    # 无缝循环平滑闭环（首尾 0.0° 严格对齐，同时保留中间手动锚点）
    if loop_mode and num_frames > 2:
        f_first = frame_list[0]
        f_last = frame_list[-1]
        ident = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        span_time = max(1e-4, float(f_last) - float(f_first))
        res_rots_all = []
        for c_idx in range(num_c):
            ff = solved[f_first][c_idx]
            fl = solved[f_last][c_idx]
            res_rots_all.append([m_mul(m_transpose(fl[i]), ff[i]) for i in range(len(ff))])
        for idx, f in enumerate(frame_list):
            if idx == 0:
                continue
            p_env_l, _ = _compute_anchor_envelope(
                idx, num_frames, follow_mode, key_indices, ramp_frames, end_ramp_frames, loop_mode=True, frame_list=frame_list
            )
            s_norm = (float(f) - float(f_first)) / span_time
            u = _quintic_smooth01(s_norm) * max(p_env_l, s_norm * s_norm)
            new_chains = []
            for c_idx in range(num_c):
                ff = solved[f_first][c_idx]
                fc = solved[f][c_idx]
                if idx == num_frames - 1:
                    new_chains.append(list(ff))
                elif u <= 1e-6:
                    new_chains.append(list(fc))
                else:
                    closed_c = []
                    rels_c = rel_base_list[c_idx][f]
                    for i in range(len(fc)):
                        corr = m_slerp_approx(ident, res_rots_all[c_idx][i], u)
                        cf = m_mul(fc[i], corr)
                        cf = m_orthonormalize_frame(cf[0], cf[2])
                        if i > 0 and float(max_bend_deg) > 1e-4 and float(max_bend_deg) < 179.5:
                            from .collision_solver import apply_max_bend_angle_limit
                            kin_c = m_mul(rels_c[i], closed_c[i - 1])
                            kin_c = m_orthonormalize_frame(kin_c[0], kin_c[2])
                            nd_l, ns_l, was_lim = apply_max_bend_angle_limit(kin_c[2], cf[2], cf[0], max_bend_deg=float(max_bend_deg))
                            if was_lim:
                                cf = m_orthonormalize_frame(ns_l, nd_l)
                        closed_c.append(cf)
                    new_chains.append(closed_c)
            solved[f] = new_chains

    # v2.6.2 柔顺锚点 Pass 2：最小加加速度 C2 逐节错峰平滑补差 + 连续碰撞防穿保护（同时原生支持 仅首尾/趋近K帧 + 无缝循环 共存）
    if follow_mode in ("guide_keys", "pin_ends") and num_frames > 1:
        _apply_soft_anchor_residual_matching(
            frame_list=frame_list,
            solved_by_frame=solved,
            base_world_frames_list=base_world_frames_list,
            root_positions_list=root_positions_list,
            lengths_list=lengths_list,
            rel_base_list=rel_base_list,
            follow_mode=follow_mode,
            loop_mode=loop_mode,
            key_indices=key_indices,
            ramp_frames=ramp_frames,
            end_ramp_frames=end_ramp_frames,
            pin_start_end=pin_start_end,
            max_bend_deg=max_bend_deg,
            col_enabled=col_enabled,
            colliders_by_frame=colliders_by_frame,
            collision_cfg=collision_cfg,
            outward_dirs=outward_dirs if len(outward_dirs) == num_c else None,
            com_xy=com_xy,
            native_scene=native_scene,
            side_memory=side_memory,
            rest_clearances=rest_clearances,
            hit_frames_out=hit_frames,
            cloth_samples=(cloth_samples if use_cloth_samples else None),
            weft_pairs=(weft_pairs if weft_pairs else None),
            weft_strength=weft_strength,
        )

    if native_scene is not None:
        native_scene.close()
    if hit_frames_out is not None:
        hit_frames_out.update(hit_frames)
    if return_final_states_out is not None:
        return_final_states_out.clear()
        return_final_states_out.extend(states)
    return solved


def build_initial_states_from_solved_frame(
    prev_frames_all,
    prev_roots_all,
    lengths_list,
    prev2_frames_all=None,
    prev2_roots_all=None,
    dt_prev=1.0,
):
    """从已有解算结果构造局部续烘所需的物理初始态（含端点位置与有限差分初速度）。"""
    num_c = len(lengths_list)
    inv_dt = 1.0 / max(1e-4, float(dt_prev))
    out = []
    for c_idx in range(num_c):
        frms = prev_frames_all[c_idx]
        lens = lengths_list[c_idx]
        rp = prev_roots_all[c_idx]
        tips, dirs, sides = [], [], []
        p_cur = rp
        for j, L in enumerate(lens):
            p_cur = v_add(p_cur, v_scale(frms[j][2], L))
            tips.append(p_cur)
            dirs.append(frms[j][2])
            sides.append(frms[j][0])
        vels = [(0.0, 0.0, 0.0)] * len(lens)
        if prev2_frames_all is not None and prev2_roots_all is not None and c_idx < len(prev2_frames_all):
            frms2 = prev2_frames_all[c_idx]
            p2 = prev2_roots_all[c_idx]
            for j, L in enumerate(lens):
                p2 = v_add(p2, v_scale(frms2[j][2], L))
                dv = v_scale(v_sub(tips[j], p2), 0.35 * inv_dt)
                dm = v_len(dv)
                max_v = L * 0.45
                if dm > max_v:
                    dv = v_scale(dv, max_v / dm)
                vels[j] = dv
        out.append({"root": rp, "tips": tips, "dirs": dirs, "sides": sides, "vels": vels})
    return out


def solve_spring_magic_partial_continuation(
    full_frames,
    sub_start,
    sub_end,
    existing_solved_by_frame,
    lengths_list,
    root_positions_list,
    base_world_frames_list,
    blend_in_frames=2.0,
    blend_out_frames=4.0,
    **solver_kwargs,
):
    """局部区间无缝续烘：
    - 仅重解 [sub_start, sub_end] 区间，区间外帧 100% 保留 existing_solved_by_frame；
    - 自动从 sub_start 前一帧承接真实骨骼姿态与端点速度作为 initial_states，实现零断层物理续烘；
    - 区间起点与终点分别按 blend_in_frames / blend_out_frames 做五次平滑衔接，彻底消除拼接跳帧。
    """
    fl = list(full_frames)
    if not fl:
        return {}
    ss = float(sub_start)
    se = float(sub_end)
    if se < ss:
        ss, se = se, ss

    sub_frames = [f for f in fl if (ss - 1e-5) <= float(f) <= (se + 1e-5)]
    if not sub_frames:
        return dict(existing_solved_by_frame or {})

    existing = existing_solved_by_frame or {}
    first_sub = sub_frames[0]
    first_idx = _find_frame_index_approx(fl, first_sub)

    init_states = None
    prev_anchor_f = None
    if first_idx > 0 and fl[first_idx - 1] in existing:
        f_prev = fl[first_idx - 1]
        prev_anchor_f = f_prev
        p_roots = [root_positions_list[c][f_prev] for c in range(len(lengths_list))]
        f_prev2 = fl[first_idx - 2] if (first_idx >= 2 and fl[first_idx - 2] in existing) else None
        p2_frames = existing[f_prev2] if f_prev2 is not None else None
        p2_roots = [root_positions_list[c][f_prev2] for c in range(len(lengths_list))] if f_prev2 is not None else None
        dt_p = abs(float(f_prev) - float(f_prev2)) if f_prev2 is not None else 1.0
        init_states = build_initial_states_from_solved_frame(
            existing[f_prev], p_roots, lengths_list,
            prev2_frames_all=p2_frames, prev2_roots_all=p2_roots, dt_prev=dt_p,
        )

    last_sub = sub_frames[-1]
    last_idx = _find_frame_index_approx(fl, last_sub)
    pin_start = (first_idx == 0)
    pin_end = (last_idx == len(fl) - 1)

    sub_kwargs = dict(solver_kwargs)
    sub_kwargs["loop_mode"] = False
    sub_kwargs["initial_states"] = init_states
    sub_kwargs["pin_start_end"] = (pin_start, pin_end)
    sub_kwargs["rest_reference_frame"] = fl[0]
    sub_kwargs["prev_anchor_frame"] = prev_anchor_f
    sub_kwargs.setdefault("time_origin", float(fl[0]))
    sub_solved = solve_spring_magic_coupled(
        frames=sub_frames,
        lengths_list=lengths_list,
        root_positions_list=root_positions_list,
        base_world_frames_list=base_world_frames_list,
        **sub_kwargs,
    )

    merged = {f: [list(ch) for ch in chs] for f, chs in existing.items()}
    bi = max(0.0, float(blend_in_frames))
    bo = max(0.0, float(blend_out_frames))
    has_after_existing = (last_idx >= 0 and last_idx < (len(fl) - 1) and fl[last_idx + 1] in existing)

    for f in sub_frames:
        new_chs = sub_solved[f]
        if f in existing:
            old_chs = existing[f]
            w_new = 1.0
            if prev_anchor_f is not None and bi > 1e-4:
                df_in = max(0.0, float(f) - float(prev_anchor_f))
                if df_in < bi:
                    w_new = min(w_new, _quintic_smooth01(df_in / bi))
            if has_after_existing and bo > 1e-4:
                df_out = float(last_sub) - float(f)
                if df_out < bo:
                    w_new = min(w_new, _quintic_smooth01(df_out / bo))
            if w_new < 0.9999:
                blended_chs = []
                for c_idx in range(len(new_chs)):
                    blended_chs.append([
                        m_slerp_approx(old_chs[c_idx][j], new_chs[c_idx][j], w_new)
                        for j in range(len(new_chs[c_idx]))
                    ])
                merged[f] = blended_chs
                continue
        merged[f] = [list(ch) for ch in new_chs]

    return merged


def blend_partial_solved_frames(
    full_frames,
    sub_start,
    sub_end,
    existing_solved_by_frame,
    sub_solved_by_frame,
    blend_in_frames=2.0,
    blend_out_frames=4.0,
):
    """通用局部区间无缝拼接：将 sub_solved_by_frame 按五次平滑权重融合回 existing_solved_by_frame（Classic/SpringMagic 通用）。"""
    fl = list(full_frames)
    if not fl:
        return dict(existing_solved_by_frame or {})
    ss, se = float(sub_start), float(sub_end)
    if se < ss:
        ss, se = se, ss
    sub_frames = [f for f in fl if (ss - 1e-5) <= float(f) <= (se + 1e-5)]
    if not sub_frames:
        return dict(existing_solved_by_frame or {})
    existing = existing_solved_by_frame or {}
    merged = {f: [list(ch) for ch in chs] for f, chs in existing.items()}
    bi = max(0.0, float(blend_in_frames))
    bo = max(0.0, float(blend_out_frames))
    first_sub, last_sub = sub_frames[0], sub_frames[-1]
    first_idx = _find_frame_index_approx(fl, first_sub)
    last_idx = _find_frame_index_approx(fl, last_sub)
    has_before = (first_idx > 0 and fl[first_idx - 1] in existing)
    has_after = (last_idx >= 0 and last_idx < (len(fl) - 1) and fl[last_idx + 1] in existing)
    for f in sub_frames:
        if f not in sub_solved_by_frame:
            continue
        new_chs = sub_solved_by_frame[f]
        if f in existing:
            old_chs = existing[f]
            w_new = 1.0
            if has_before and bi > 1e-4:
                df_in = float(f) - float(first_sub)
                if df_in < bi:
                    w_new = min(w_new, _quintic_smooth01((df_in + 1e-4) / bi))
            if has_after and bo > 1e-4:
                df_out = float(last_sub) - float(f)
                if df_out < bo:
                    w_new = min(w_new, _quintic_smooth01(df_out / bo))
            if w_new < 0.9999:
                merged[f] = [
                    [m_slerp_approx(old_chs[c_i][j], new_chs[c_i][j], w_new) for j in range(len(new_chs[c_i]))]
                    for c_i in range(len(new_chs))
                ]
                continue
        merged[f] = [list(ch) for ch in new_chs]
    return merged


def solve_spring_magic_follow(
    frames,
    lengths,
    root_positions,
    base_world_frames,
    spring=0.35,
    xspring=0.30,
    scale_motion=1.0,
    root_loc_w=(1.0, 1.0, 1.0),
    follow_weight=1.0,
    tip_scale=1.0,
    gravity=0.0,
    subs=2,
    affect_root=False,
    loop_mode=False,
    follow_mode="free",
    mid_key_frames=None,
    ramp_frames=6.0,
    end_ramp_frames=12.0,
    collision_cfg=None,
    colliders_by_frame=None,
    hit_frames_out=None,
    chain_pushes_out=None,
    wind_strength=0.0,
    wind_dir_deg=0.0,
    wind_gust=0.35,
    stiffness_profile="uniform",
    rel_wind_strength=0.0,
    pose_guides=None,
    pose_guide_weight=0.75,
):
    """单链兼容入口：直接委托至原版级 SpringMagic 联合解算器。"""
    merged = solve_spring_magic_coupled(
        frames=frames,
        lengths_list=[lengths],
        root_positions_list=[root_positions],
        base_world_frames_list=[base_world_frames],
        spring=spring,
        xspring=xspring,
        scale_motion=scale_motion,
        root_loc_w=root_loc_w,
        gravity=gravity,
        subs=subs,
        stagger=0.0,
        affect_root=affect_root,
        loop_mode=loop_mode,
        follow_mode=follow_mode,
        mid_key_frames=mid_key_frames,
        ramp_frames=ramp_frames,
        end_ramp_frames=end_ramp_frames,
        collision_cfg=collision_cfg,
        colliders_by_frame=colliders_by_frame,
        cloth_samples=None,
        hit_frames_out=hit_frames_out,
        wind_strength=wind_strength,
        wind_dir_deg=wind_dir_deg,
        wind_gust=wind_gust,
        stiffness_profile=stiffness_profile,
        rel_wind_strength=rel_wind_strength,
        pose_guides=pose_guides,
        pose_guide_weight=pose_guide_weight,
    )
    out = {}
    for f, chains_f in merged.items():
        out[f] = chains_f[0] if chains_f else []
        if chain_pushes_out is not None:
            chain_pushes_out[f] = [(0.0, 0.0, 0.0)] * len(lengths)
    return out


def step_spring_magic_coupled_single(
    lengths_list,
    root_positions_list,
    target_world_frames_list,
    prev_states,
    spring=0.35,
    xspring=0.30,
    scale_motion=1.0,
    root_loc_w=(1.0, 1.0, 1.0),
    gravity=0.0,
    stagger=0.0,
    affect_root=False,
    collision_cfg=None,
    live_colliders=None,
    cloth_samples=None,
    side_memory=None,
    wind_strength=0.0,
    wind_dir_deg=0.0,
    wind_gust=0.35,
    time_frame=0.0,
    rest_clearances=None,
    inertia_scale=1.0,
    max_root_step=0.0,
    max_bend_deg=0.0,
    self_col_radius=0.0,
    self_rest_dists=None,
    stiffness_profile="uniform",
    rel_wind_strength=0.0,
):
    """静帧交互拖拽单步：与批量解算完全同源的原版级 SpringMagic + 无缝微风/迎面相对风 + 刚度分布 + 拖地外铺 + 蒙皮布面软碰撞。"""
    num_c = len(lengths_list)
    if num_c == 0:
        return [], [], 0.0

    sp_base = max(0.02, min(1.0, float(spring)))
    xsp_base = max(0.02, min(1.0, float(xspring)))
    stiff_pid = resolve_stiffness_profile_id(stiffness_profile)
    rw_str = max(0.0, float(rel_wind_strength))
    sc_motion = max(0.0, min(2.0, float(scale_motion)))
    wx = max(0.0, min(1.0, float(root_loc_w[0])))
    wy = max(0.0, min(1.0, float(root_loc_w[1])))
    wz = max(0.0, min(1.0, float(root_loc_w[2])))
    stag = max(0.0, float(stagger))
    w_str = max(0.0, float(wind_strength))
    w_dir = float(wind_dir_deg)
    w_gust = max(0.0, min(1.0, float(wind_gust)))
    cfg_com_s = collision_cfg.get("com_xy") if isinstance(collision_cfg, dict) else None
    if cfg_com_s is not None:
        com_xy = (float(cfg_com_s[0]), float(cfg_com_s[1]))
    elif num_c >= 3:
        com_xy = (
            sum(r[0] for r in root_positions_list) / float(num_c),
            sum(r[1] for r in root_positions_list) / float(num_c),
        )
    else:
        com_xy = None
    outward_dirs = _compute_chain_outward_dirs(
        root_positions_list, target_world_frames_list, lengths_list, com_xy=com_xy
    )
    col_enabled = bool(collision_cfg and collision_cfg.get("enabled", False))
    neighbor_map = _build_chain_neighbor_map(
        root_positions_list, target_world_frames_list, lengths_list
    ) if (col_enabled and num_c >= 3) else []

    states = []
    for c_idx in range(num_c):
        st = prev_states[c_idx] if (prev_states and c_idx < len(prev_states)) else None
        lens = lengths_list[c_idx]
        twf = target_world_frames_list[c_idx]
        rp = root_positions_list[c_idx]
        if st is None or len(st.get("tips", [])) != len(lens):
            p_cur = rp
            tips, dirs, sides = [], [], []
            for j, L in enumerate(lens):
                p_cur = v_add(p_cur, v_scale(twf[j][2], L))
                tips.append(p_cur)
                dirs.append(twf[j][2])
                sides.append(twf[j][0])
            st = {"root": rp, "tips": tips, "dirs": dirs, "sides": sides}
        states.append(st)

    frames_all = []
    new_states = []
    pushes_all = []
    max_disp_all = 0.0
    for c_idx in range(num_c):
        lens = lengths_list[c_idx]
        twf = target_world_frames_list[c_idx]
        rp = root_positions_list[c_idx]
        rels = [twf[0]]
        for j in range(1, len(lens)):
            rels.append(m_mul(twf[j], m_transpose(twf[j - 1])))
        d_root = v_sub(rp, states[c_idx]["root"])
        from .collision_solver import compute_damped_carry_root
        carry_root = compute_damped_carry_root(d_root, (wx, wy, wz), max_root_step=max_root_step, inertia_scale=inertia_scale)
        sp_c = max(0.02, sp_base / (1.0 + c_idx * stag * 0.25)) if (stag > 1e-5 and num_c > 1) else sp_base
        rw_v_s = (
            compute_relative_wind_vector(d_root, 1.0, max(1e-3, sum(float(L) for L in lens)), rw_str, max_root_step=max_root_step)
            if rw_str > 1e-5 else None
        )

        c_frms, next_st, c_disp, _hit, c_pushes = _spring_magic_step_single_chain(
            chain_idx=c_idx,
            lengths=lens,
            root_p=rp,
            bf=twf,
            rels=rels,
            state=states[c_idx],
            carry_root=carry_root,
            sp_base=sp_c,
            xsp_base=xsp_base,
            sc_motion=sc_motion,
            gravity=gravity,
            affect_root=affect_root,
            subs=1,
            pin_env=1.0,
            approach_r=0.0,
            follow_mode="free",
            collision_cfg=collision_cfg,
            sub_cols=live_colliders or [],
            side_memory=side_memory,
            wind_strength=w_str,
            wind_dir_deg=w_dir,
            wind_gust=w_gust,
            time_frame=float(time_frame),
            loop_mode=False,
            loop_span=0.0,
            outward_dir=outward_dirs[c_idx] if c_idx < len(outward_dirs) else None,
            rest_clearances=rest_clearances,
            com_xy=com_xy,
            max_bend_deg=max_bend_deg,
            stiffness_profile_id=stiff_pid,
            rel_wind_vec=rw_v_s,
        )
        frames_all.append(c_frms)
        new_states.append(next_st)
        pushes_all.append(c_pushes)
        if c_disp > max_disp_all:
            max_disp_all = c_disp

    if float(self_col_radius) > 1e-5 and num_c >= 2:
        from .collision_solver import resolve_chain_self_collision
        prev_jpos_sc = []
        for c_idx in range(num_c):
            pts_p = []
            acc_p = root_positions_list[c_idx]
            for j_i, L_i in enumerate(lengths_list[c_idx]):
                pts_p.append(acc_p)
                acc_p = v_add(acc_p, v_scale(frames_all[c_idx][j_i][2], L_i))
            prev_jpos_sc.append(pts_p)
        sc_sj = int(collision_cfg.get("start_joint", 1)) if isinstance(collision_cfg, dict) else 1
        sc_hit, sc_touched = resolve_chain_self_collision(
            frames_all, root_positions_list, lengths_list,
            self_radius=float(self_col_radius), start_joint=sc_sj,
            rest_pair_dists=self_rest_dists, passes=2,
        )
        if sc_hit:
            _sync_states_from_cloth_deflection(
                new_states, frames_all, root_positions_list, lengths_list, sc_touched, prev_jpos_all=prev_jpos_sc
            )

    if col_enabled and num_c >= 2 and isinstance(collision_cfg, dict) and collision_cfg.get("weft_bridge_enabled", True):
        from . import native_bridge as _nb_s
        wp_s = _nb_s.build_weft_pairs(root_positions_list, lengths_list)
        if wp_s and (live_colliders or collision_cfg.get("floor_enabled", False)):
            _apply_python_weft_bridges(
                frames_all, root_positions_list, lengths_list, new_states, wp_s,
                live_colliders or [], collision_cfg, side_memory=side_memory,
                rest_clearances=rest_clearances, com_xy=com_xy, allow_relax_rest=True,
                weft_strength=float(collision_cfg.get("weft_bridge_strength", 0.90)),
            )

    if col_enabled and neighbor_map:
        _apply_circumferential_cohesion(
            frames_all,
            root_positions_list,
            lengths_list,
            pushes_all,
            neighbor_map,
            new_states,
            start_joint=int(collision_cfg.get("start_joint", 1)),
            n_sub=1,
        )

    if col_enabled and cloth_samples:
        from .collision_solver import resolve_cloth_samples_on_chains
        prev_jpos_all = []
        for c_idx in range(num_c):
            pts_p = []
            acc_p = root_positions_list[c_idx]
            for j_i, L_i in enumerate(lengths_list[c_idx]):
                pts_p.append(acc_p)
                acc_p = v_add(acc_p, v_scale(frames_all[c_idx][j_i][2], L_i))
            prev_jpos_all.append(pts_p)
        frames_all, cloth_hit, touched = resolve_cloth_samples_on_chains(
            frames_all,
            root_positions_list,
            lengths_list,
            cloth_samples,
            live_colliders or [],
            floor_enabled=bool(collision_cfg.get("floor_enabled", False)),
            floor_z=float(collision_cfg.get("floor_z", 0.0)),
            margin=float(collision_cfg.get("margin", 0.5)),
            softness=float(collision_cfg.get("softness", 0.55)),
            start_joint=int(collision_cfg.get("start_joint", 1)),
            side_memory=side_memory,
            passes=3,
            floor_layer_offset=float(collision_cfg.get("floor_layer_offset", 0.0)),
            floor_spread=bool(collision_cfg.get("floor_spread", True)),
            outward_dirs=outward_dirs,
            rest_clearances=rest_clearances,
            fit_rest_pose=bool(collision_cfg.get("fit_rest_pose", False)),
            com_xy=com_xy,
        )
        if cloth_hit:
            _sync_states_from_cloth_deflection(
                new_states, frames_all, root_positions_list, lengths_list, touched, prev_jpos_all=prev_jpos_all
            )

    return frames_all, new_states, max_disp_all


def step_spring_magic_single(
    lengths,
    root_pos,
    target_world_frames,
    prev_state,
    spring=0.35,
    xspring=0.30,
    scale_motion=1.0,
    root_loc_w=(1.0, 1.0, 1.0),
    follow_weight=1.0,
    tip_scale=1.0,
    gravity=0.0,
    affect_root=False,
    collision_cfg=None,
    live_colliders=None,
):
    """单链静帧交互兼容包装。"""
    frms_all, st_all, max_disp = step_spring_magic_coupled_single(
        lengths_list=[lengths],
        root_positions_list=[root_pos],
        target_world_frames_list=[target_world_frames],
        prev_states=[prev_state] if prev_state is not None else [None],
        spring=spring,
        xspring=xspring,
        scale_motion=scale_motion,
        root_loc_w=root_loc_w,
        gravity=gravity,
        stagger=0.0,
        affect_root=affect_root,
        collision_cfg=collision_cfg,
        live_colliders=live_colliders,
        cloth_samples=None,
        side_memory=None,
    )
    if not frms_all:
        return [], {"root": root_pos, "tips": [], "dirs": [], "sides": []}, 0.0, []
    return frms_all[0], st_all[0], max_disp, [(0.0, 0.0, 0.0)] * len(lengths)


def select_subs_bake_frames(all_frames, subs=1, anchor_frames=None, collision_hit_frames=None):
    """兼容保留（新版 Subs 为真子帧步进，不再抽帧跳帧，烘焙默认输出全帧或配合仅K关键帧）。"""
    return list(all_frames) if all_frames else []
# =============================================================================
# BK 3A 精修核心：3D 旋转空间级联 Breakdown 推杆 & 稀疏自动插 BK（无万向锁）
# =============================================================================

BK_SPARSE_MODES = {
    "drag_arc": {
        "label": "拖尾弧线 (S形滞后)",
        "weight_pct": -55.0,
        "cascade_grad": 0.65,
    },
    "overshoot": {
        "label": "过冲回弹 (弹性越界)",
        "weight_pct": 115.0,
        "cascade_grad": 0.45,
    },
    "snap_lead": {
        "label": "发力提前 (快进慢出)",
        "weight_pct": 60.0,
        "cascade_grad": 0.50,
    },
    "anticipation": {
        "label": "预备缓冲 (反向蓄力)",
        "weight_pct": -110.0,
        "cascade_grad": 0.40,
    },
}


def compute_cascade_breakdown_t(weight_pct, joint_order, total_active_joints, cascade_grad=0.35):
    """将 Breakdown 推杆权重 (-125% ~ +125%) 与逐节级联梯度 (0.0 ~ 1.0) 映射为 3D SLERP/外推参数 t。"""
    wp = max(-125.0, min(125.0, float(weight_pct)))
    t_base = 0.5 + (wp / 200.0)
    cg = max(0.0, min(1.0, float(cascade_grad)))
    n_act = max(1, int(total_active_joints))
    if n_act <= 1 or cg <= 1e-5:
        return max(-0.35, min(1.35, t_base))
    u = float(max(0, min(n_act - 1, int(joint_order)))) / float(n_act - 1)
    t_j = t_base + cg * 0.40 * (0.5 - u)
    return max(-0.35, min(1.35, t_j))


def compute_cascade_breakdown_rot(prev_rot, next_rot, weight_pct, joint_order, total_active_joints, cascade_grad=0.35):
    """计算单根骨在 3D 旋转空间中的级联 Breakdown 目标世界旋转矩阵（支持 SLERP 与球面外推，绝无欧拉万向锁）。"""
    t_j = compute_cascade_breakdown_t(weight_pct, joint_order, total_active_joints, cascade_grad=cascade_grad)
    return _slerp_extrap_frame(prev_rot, next_rot, t_j)


def plan_sparse_bk_midpoints(key_times, min_span=2.0):
    """从升序原始关键帧时刻列表中提取需要插入稀疏 BK 的相邻区间 (f_prev, f_mid, f_next)。"""
    if not key_times or len(key_times) < 2:
        return []
    ts = sorted(float(t) for t in key_times)
    out = []
    min_sp = max(0.5, float(min_span))
    for i in range(len(ts) - 1):
        fa, fb = ts[i], ts[i + 1]
        span = fb - fa
        if span < min_sp - 1e-4:
            continue
        mid_raw = 0.5 * (fa + fb)
        if span >= 2.0 - 1e-4:
            fm = float(int(round(mid_raw)))
            if fm <= fa + 1e-4:
                fm = fa + 1.0
            if fm >= fb - 1e-4:
                fm = round(mid_raw, 2)
        else:
            fm = round(mid_raw, 2)
        if fa + 1e-4 < fm < fb - 1e-4:
            out.append((fa, fm, fb))
    return out
