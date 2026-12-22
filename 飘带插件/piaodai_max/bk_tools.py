# -*- coding: utf-8 -*-
"""飘带插件 · 烘焙后曲线精修器 (Curve Refine · v2.6.0)。

专为手 K 与烘焙后的动画曲线设计，全面支持 Bone / FK 控制器与 Biped (CS) 骨骼：
1. 默认「保原帧」三选一模式（保原帧 / 自动抽帧 / 逐帧）
2. 总幅度 + 红X / 绿Y / 蓝Z 分轴倍率 + 3D 平滑去抖（默认父骨骼局部空间，角色转身不甩炸）
3. 直观 ◄ 提前 / 滞后 ► 推拉错帧：
   - 普通 Bone / FK：非循环走 3ds Max 原生 selectKeys + moveKeys，100% 保留贝塞尔手柄
   - CS (Biped) 共用红点骨骼（如三节脊椎/尾巴/脖子）：整体错帧自动按共用轨道一次性原生平移；
     逐节阶梯错帧自动保持原红点位置不变并填入错开后的新旋转角（零报错、零新增键）
4. 完整接入底栏「▶ 开启实时预览」与「原画」A/B 对比，调参边播边看、满意后一键落键。
"""

import math

from pymxs import runtime as rt
import pymxs

from .qt_compat import QtCore, QtWidgets
from .widgets import SpinSlider
from .math_core import m_axis_angle, m_eye, m_mul, m_slerp_approx, m_transpose, v_dot, v_len
from .max_rig_adapter import (
    apply_prs_world_rot_only,
    build_max_matrix3,
    clear_biped_rot_keys_range,
    clear_prs_rot_keys_range,
    ensure_scene_redraw_enabled,
    get_biped_shared_track_key,
    get_matrix_components,
    get_node_rot_key_times,
    is_biped_node,
    is_valid_node,
    offset_node_rot_keys,
    partition_selected_chains,
    safe_animate,
    safe_redraw_off,
    set_prs_auto_tangents_range,
    unwrap_prs_euler_range,
)
from .wave_follow_solver import (
    _slerp_extrap_frame,
    build_bake_frame_list,
)
from . import anim_layer_manager


def _smoothstep(x):
    t = max(0.0, min(1.0, float(x)))
    return t * t * (3.0 - 2.0 * t)


def _feather_weight(frame_val, sf, ef, fin, fout):
    w = 1.0
    if fin > 1e-4:
        w = min(w, _smoothstep((float(frame_val) - float(sf)) / float(fin)))
    if fout > 1e-4:
        w = min(w, _smoothstep((float(ef) - float(frame_val)) / float(fout)))
    return max(0.0, min(1.0, w))


def rot_angle_rad(r_a, r_b):
    """计算两个 3x3 正交旋转矩阵之间的 3D 测地夹角（弧度，[0, pi]，全三轴无盲区）。"""
    rel = m_mul(m_transpose(r_a), r_b)
    trace = rel[0][0] + rel[1][1] + rel[2][2]
    cos_ang = max(-1.0, min(1.0, (trace - 1.0) * 0.5))
    return math.acos(cos_ang)


def _rot_mat_to_log_vec(rel):
    """将 3x3 相对旋转矩阵（行向量右乘约定）映射为轴角向量 axis * angle_rad。"""
    trace = rel[0][0] + rel[1][1] + rel[2][2]
    cos_ang = max(-1.0, min(1.0, (trace - 1.0) * 0.5))
    angle = math.acos(cos_ang)
    if angle < 1e-8:
        return (0.0, 0.0, 0.0)
    s = 2.0 * math.sin(angle)
    if abs(s) < 1e-7:
        xx = max(0.0, (rel[0][0] + 1.0) * 0.5)
        yy = max(0.0, (rel[1][1] + 1.0) * 0.5)
        zz = max(0.0, (rel[2][2] + 1.0) * 0.5)
        if xx >= yy and xx >= zz:
            ax = math.sqrt(xx)
            ay = rel[0][1] / (2.0 * ax) if ax > 1e-8 else 0.0
            az = rel[0][2] / (2.0 * ax) if ax > 1e-8 else 0.0
        elif yy >= zz:
            ay = math.sqrt(yy)
            ax = rel[0][1] / (2.0 * ay) if ay > 1e-8 else 0.0
            az = rel[1][2] / (2.0 * ay) if ay > 1e-8 else 0.0
        else:
            az = math.sqrt(zz)
            ax = rel[0][2] / (2.0 * az) if az > 1e-8 else 0.0
            ay = rel[1][2] / (2.0 * az) if az > 1e-8 else 0.0
        l_a = math.sqrt(ax * ax + ay * ay + az * az)
        if l_a < 1e-8:
            return (angle, 0.0, 0.0)
        return (ax / l_a * angle, ay / l_a * angle, az / l_a * angle)
    scale = angle / s
    return (
        (rel[1][2] - rel[2][1]) * scale,
        (rel[2][0] - rel[0][2]) * scale,
        (rel[0][1] - rel[1][0]) * scale,
    )


def rot_log_vec(r_a, r_b):
    """计算从 r_a 到 r_b 的轴角向量 (axis * angle_rad)，用于检测 3D 旋转反向极值。"""
    return _rot_mat_to_log_vec(m_mul(m_transpose(r_a), r_b))


def scale_rot_delta_xyz(r_ref, r_cur, scale_x=1.0, scale_y=1.0, scale_z=1.0, axis_in_local=True):
    """围绕基准旋转 r_ref，对 r_cur 的 X/Y/Z 旋转分量分别按独立倍率缩放（无万向锁）。"""
    sx, sy, sz = float(scale_x), float(scale_y), float(scale_z)
    if abs(sx - 1.0) < 1e-5 and abs(sy - 1.0) < 1e-5 and abs(sz - 1.0) < 1e-5:
        return r_cur
    if abs(sx - sy) < 1e-5 and abs(sy - sz) < 1e-5:
        return _slerp_extrap_frame(r_ref, r_cur, sx)

    rel = m_mul(r_cur, m_transpose(r_ref)) if axis_in_local else m_mul(m_transpose(r_ref), r_cur)
    wx, wy, wz = _rot_mat_to_log_vec(rel)
    nx, ny, nz = wx * sx, wy * sy, wz * sz
    ang = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ang < 1e-8:
        return r_ref
    d_rot = m_axis_angle((nx / ang, ny / ang, nz / ang), ang)
    return m_mul(d_rot, r_ref) if axis_in_local else m_mul(r_ref, d_rot)


def _sample_rot_at_float_frame(frames, rots_by_idx, target_f):
    """在已采样的 3D 旋转序列中按浮点帧号执行 3D SLERP 插值。"""
    n = len(frames)
    if n == 0:
        return None
    if n == 1 or target_f <= float(frames[0]):
        return rots_by_idx[0]
    if target_f >= float(frames[-1]):
        return rots_by_idx[-1]
    lo, hi = 0, n - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if float(frames[mid]) <= target_f:
            lo = mid
        else:
            hi = mid
    f0, f1 = float(frames[lo]), float(frames[hi])
    span = f1 - f0
    if span <= 1e-6:
        return rots_by_idx[lo]
    alpha = max(0.0, min(1.0, (target_f - f0) / span))
    return m_slerp_approx(rots_by_idx[lo], rots_by_idx[hi], alpha)


def refine_rot_curve_amp_smooth(
    frames,
    rots,
    amp_scale=1.0,
    rot_scale_xyz=(1.0, 1.0, 1.0),
    axis_in_local=True,
    smooth_strength=0.0,
    smooth_iters=3,
    feather_in=4.0,
    feather_out=4.0,
):
    """纯 3D 旋转空间执行总幅度 + X/Y/Z 分轴独立倍率缩放（围绕首尾 SLERP 基线）与邻帧平滑去抖，支持首尾羽化。"""
    n = len(frames)
    if n <= 2:
        return list(rots)
    sf, ef = float(frames[0]), float(frames[-1])
    span = max(1e-5, ef - sf)
    cur = list(rots)

    rx, ry, rz = rot_scale_xyz if (rot_scale_xyz and len(rot_scale_xyz) == 3) else (1.0, 1.0, 1.0)
    sx = float(amp_scale) * float(rx)
    sy = float(amp_scale) * float(ry)
    sz = float(amp_scale) * float(rz)

    if abs(sx - 1.0) > 1e-4 or abs(sy - 1.0) > 1e-4 or abs(sz - 1.0) > 1e-4:
        r_start, r_end = cur[0], cur[-1]
        scaled = [cur[0]]
        for i in range(1, n - 1):
            u = (float(frames[i]) - sf) / span
            r_ref = m_slerp_approx(r_start, r_end, u)
            scaled.append(scale_rot_delta_xyz(r_ref, cur[i], sx, sy, sz, axis_in_local=axis_in_local))
        scaled.append(cur[-1])
        cur = scaled

    sm = max(0.0, min(1.0, float(smooth_strength)))
    iters = max(1, min(20, int(smooth_iters)))
    if sm > 1e-4:
        alpha = sm * 0.65
        for _ in range(iters):
            nxt = [cur[0]]
            for i in range(1, n - 1):
                avg_nb = m_slerp_approx(cur[i - 1], cur[i + 1], 0.5)
                nxt.append(m_slerp_approx(cur[i], avg_nb, alpha))
            nxt.append(cur[-1])
            cur = nxt

    out = []
    for i in range(n):
        w = _feather_weight(frames[i], sf, ef, feather_in, feather_out)
        if w >= 0.9999:
            out.append(cur[i])
        elif w <= 1e-5:
            out.append(rots[i])
        else:
            out.append(m_slerp_approx(rots[i], cur[i], w))
    return out


def resample_rot_curve_shift(
    frames,
    rots,
    shift_frames,
    loop_wrap=False,
    feather_in=0.0,
    feather_out=0.0,
):
    """整段 3D 旋转重采样时间偏移（正值=滞后拖尾，负值=提前发力），支持无缝循环卷绕。"""
    n = len(frames)
    if n <= 1 or abs(float(shift_frames)) < 1e-5:
        return list(rots)
    sf, ef = float(frames[0]), float(frames[-1])
    span = ef - sf
    if span <= 1e-5:
        return list(rots)

    out = []
    for i, f in enumerate(frames):
        t_src = float(f) - float(shift_frames)
        if loop_wrap:
            rel = (t_src - sf) % span
            if rel < 0.0:
                rel += span
            t_src = sf + rel
        else:
            t_src = max(sf, min(ef, t_src))
        r_new = _sample_rot_at_float_frame(frames, rots, t_src)
        if not loop_wrap and (feather_in > 1e-4 or feather_out > 1e-4):
            w = _feather_weight(f, sf, ef, feather_in, feather_out)
            r_new = m_slerp_approx(rots[i], r_new, w)
        out.append(r_new)
    return out


def select_rot_curve_keyframes(frames, chains_rots, sparsity="standard", tol_deg=None):
    """全链多骨 3D 测地旋转空间抽稀（支持多条飘带同选与任意三轴旋转，无 Z 轴盲区）。"""
    n_f = len(frames)
    if n_f <= 2:
        return list(frames)

    all_tracks = []
    for ch_tracks in (chains_rots or []):
        for tr in ch_tracks:
            if tr and len(tr) == n_f:
                all_tracks.append(tr)
    if not all_tracks:
        return [frames[0], frames[-1]]

    sp_mode = str(sparsity or "standard")
    kept = {0, n_f - 1}

    min_swing_rad = math.radians(float(tol_deg) if (tol_deg is not None and float(tol_deg) > 0.1) else 2.2)
    extremum_gap = 2.5 if sp_mode == "extremum" else (2.0 if sp_mode == "fine" else (3.0 if sp_mode == "standard" else 5.0))

    cand_scores = {}
    if n_f >= 4:
        for tr in all_tracks:
            logs = [rot_log_vec(tr[k], tr[k + 1]) for k in range(n_f - 1)]
            speeds = [0.0] * n_f
            for k in range(1, n_f - 1):
                dt = max(1e-4, float(frames[k + 1]) - float(frames[k - 1]))
                speeds[k] = rot_angle_rad(tr[k - 1], tr[k + 1]) / dt
            for k in range(1, n_f - 1):
                w_in = logs[k - 1]
                w_out = logs[k]
                lin = v_len(w_in)
                lout = v_len(w_out)
                is_rev = (lin > 1e-4 and lout > 1e-4 and v_dot(w_in, w_out) < 0.0)
                is_smin = (
                    1 < k < (n_f - 2)
                    and speeds[k] <= speeds[k - 1]
                    and speeds[k] < speeds[k + 1]
                    and max(speeds[k - 1], speeds[k + 1]) > 0.015
                )
                if not (is_rev or is_smin):
                    continue
                wl = max(0, k - 3)
                wr = min(n_f - 1, k + 3)
                swing = max(rot_angle_rad(tr[k], tr[wl]), rot_angle_rad(tr[k], tr[wr]))
                if swing < min_swing_rad:
                    continue
                score = swing * (1.35 if is_rev else 1.0)
                if score > cand_scores.get(k, 0.0):
                    cand_scores[k] = score

        for k, _sc in sorted(cand_scores.items(), key=lambda kv: kv[1], reverse=True):
            fk = float(frames[k])
            if all(abs(fk - float(frames[ex])) >= extremum_gap - 1e-5 for ex in kept):
                kept.add(k)

    if sp_mode == "extremum":
        return [frames[i] for i in sorted(kept)]

    presets = {
        "fine": (2.0, 2.0),
        "standard": (4.5, 3.0),
        "minimal": (8.0, 5.0),
    }
    base_tol_deg, min_gap_f = presets.get(sp_mode, (4.5, 3.0))
    tol_rad = math.radians(float(tol_deg) if (tol_deg is not None and float(tol_deg) > 0.1) else base_tol_deg)

    for _iter in range(n_f):
        sorted_k = sorted(kept)
        worst_idx = -1
        worst_err = tol_rad
        for seg_i in range(len(sorted_k) - 1):
            i0 = sorted_k[seg_i]
            i1 = sorted_k[seg_i + 1]
            if i1 - i0 <= 1:
                continue
            f0, f1 = float(frames[i0]), float(frames[i1])
            span_f = max(1e-5, f1 - f0)
            for k in range(i0 + 1, i1):
                fk = float(frames[k])
                if not all(abs(fk - float(frames[ex])) >= min_gap_f - 1e-5 for ex in kept):
                    continue
                alpha = (fk - f0) / span_f
                err_k = 0.0
                for tr in all_tracks:
                    r_interp = m_slerp_approx(tr[i0], tr[i1], alpha)
                    e = rot_angle_rad(tr[k], r_interp)
                    if e > err_k:
                        err_k = e
                if err_k > worst_err:
                    worst_err = err_k
                    worst_idx = k
        if worst_idx < 0:
            break
        kept.add(worst_idx)

    return [frames[i] for i in sorted(kept)]


def reconstruct_world_rots_from_local(targets_meta, frames, new_local_rots_map, orig_parent_world_rots_map):
    """按父子拓扑顺序将精修后的局部旋转重算为世界旋转（跨多链乱序亦安全，不放大角色身体转身）。"""
    parent_by_h = {int(nd.inode.handle): parent_h for nd, _j, _j_ord, _n_act, parent_h in targets_meta}
    world_out = {}
    visiting = set()
    n_f = len(frames)

    def _resolve_world(h):
        if h in world_out:
            return world_out[h]
        if h in visiting:
            return orig_parent_world_rots_map.get(h)
        visiting.add(h)
        p_h = parent_by_h.get(h)
        p_seq = _resolve_world(p_h) if (p_h is not None and p_h in new_local_rots_map) else orig_parent_world_rots_map[h]
        l_seq = new_local_rots_map[h]
        w_seq = [m_mul(l_seq[fi], p_seq[fi]) for fi in range(n_f)]
        visiting.discard(h)
        world_out[h] = w_seq
        return w_seq

    for nd, _j, _j_ord, _n_act, _parent_h in targets_meta:
        _resolve_world(int(nd.inode.handle))
    return world_out


def _order_targets_parent_first(targets_meta):
    """按父→子拓扑顺序重排目标骨骼列表，保证任何乱序选骨均先写父骨、再写子骨。"""
    by_h = {int(item[0].inode.handle): item for item in targets_meta}
    ordered = []
    visited = set()
    visiting = set()

    def _visit(item):
        h = int(item[0].inode.handle)
        if h in visited or h in visiting:
            return
        visiting.add(h)
        p_h = item[4]
        if p_h is not None and p_h in by_h:
            _visit(by_h[p_h])
        visiting.discard(h)
        visited.add(h)
        ordered.append(item)

    for it in targets_meta:
        _visit(it)
    return ordered


def plan_keep_keys_writes(frames, targets_meta, node_key_times_map, rots_map):
    """按「保原帧」模式生成父→子逐骨写入计划：
    严格先写完父骨全部原 Key，再写子骨原 Key，避免父子 Key 帧号错开时读到半更新父姿态。
    """
    ordered_meta = _order_targets_parent_first(targets_meta)
    bone_plans = []
    touched = set()
    skipped = set()
    total_writes = 0

    for item in ordered_meta:
        nd = item[0]
        h = int(nd.inode.handle)
        k_times = node_key_times_map.get(h) or []
        if not k_times:
            skipped.add(h)
            continue
        r_seq = rots_map.get(h)
        if not r_seq:
            skipped.add(h)
            continue
        entries = []
        last_tf = None
        for kt in sorted(float(x) for x in k_times):
            tf = float(kt)
            if last_tf is not None and abs(tf - last_tf) < 1e-5:
                continue
            last_tf = tf
            rot_val = _sample_rot_at_float_frame(frames, r_seq, tf)
            if rot_val is None:
                continue
            entries.append((tf, rot_val))
        if entries:
            touched.add(h)
            bone_plans.append((nd, h, entries))
            total_writes += len(entries)
        else:
            skipped.add(h)

    return bone_plans, touched, skipped, total_writes


def partition_keep_key_shift_targets(targets_meta, g_shift, c_shift, loop_wrap, is_biped_fn, biped_track_key_fn):
    """智能分流「保原帧」模式下的错帧目标：
    1. 普通 Bone/FK -> 直接走原生 selectKeys+moveKeys（循环走卷绕闭环）
    2. Biped (CS) 共用轨道（如三节脊椎/尾巴/脖子）：
       - 若同组偏移量一致且非循环 -> 每组仅对首骨执行 1 次原生平移，防止把共用红点连移多次！
       - 若同组偏移量不同（逐节阶梯）或开启循环 -> 归入 resample_keep_targets（保持原红点位置不动，写回错帧后新姿态角）。
    """
    direct_moves = []
    resample_keep_targets = []
    used_shared_dedup = False

    bip_groups = {}
    bip_order = []

    for t_item in targets_meta:
        nd, j_real = t_item[0], t_item[1]
        tot_s = float(g_shift) + float(j_real) * float(c_shift)
        if is_biped_fn(nd):
            tkey = biped_track_key_fn(nd) or ("bip_single_" + str(int(nd.inode.handle)))
            if tkey not in bip_groups:
                bip_groups[tkey] = []
                bip_order.append(tkey)
            bip_groups[tkey].append((t_item, tot_s))
        else:
            if abs(tot_s) >= 1e-4:
                direct_moves.append((nd, tot_s))

    for tkey in bip_order:
        grp = bip_groups[tkey]
        shifts = [s for _it, s in grp]
        if all(abs(s) < 1e-4 for s in shifts):
            continue
        is_uniform = (max(shifts) - min(shifts)) < 1e-4
        if (not loop_wrap) and is_uniform:
            if len(grp) > 1:
                used_shared_dedup = True
            direct_moves.append((grp[0][0][0], shifts[0]))
        else:
            for it, _s in grp:
                resample_keep_targets.append(it)

    return direct_moves, resample_keep_targets, used_shared_dedup


class BKToolsWidget(QtWidgets.QWidget):
    """挂载在主面板「曲线精修」一级页签中的烘焙后曲线精修器（支持实时预览与默认保原帧）。"""

    def __init__(self, main_win, parent=None):
        super().__init__(parent)
        self.main_win = main_win
        self._sub_range_custom = False
        self._output_mode = "keep_keys"
        self._root_parent_cache_key = None
        self._root_parent_rots_cache = {}
        self._build_ui()
        self.sync_from_main_range_if_auto()
        self.refresh_target_banner()

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(6)

        # ---- 顶部目标与区间 ----
        tgt_row = QtWidgets.QHBoxLayout()
        tgt_row.setSpacing(5)
        self.lbl_target = QtWidgets.QLabel("目标：未选中骨骼")
        self.lbl_target.setWordWrap(True)
        self.lbl_target.setToolTip("显示当前曲线精修将作用的目标骨骼：优先取视口直接选中的骨骼，未选时自动回退到顶部已绑定的飘带链。")
        self.btn_refresh_tgt = QtWidgets.QPushButton("刷新")
        self.btn_refresh_tgt.setFixedWidth(60)
        self.btn_refresh_tgt.setStyleSheet("padding: 2px 6px;")
        self.btn_refresh_tgt.setToolTip("重新检测视口当前选中的骨骼或顶部已绑定的飘带链，并刷新骨数统计。")
        self.btn_refresh_tgt.clicked.connect(self.refresh_target_banner)
        tgt_row.addWidget(self.lbl_target, 1)
        tgt_row.addWidget(self.btn_refresh_tgt)
        lay.addLayout(tgt_row)

        rng_row = QtWidgets.QHBoxLayout()
        rng_row.setSpacing(4)
        self.spn_sub_s = QtWidgets.QSpinBox()
        self.spn_sub_s.setRange(-100000, 100000)
        self.spn_sub_s.setValue(0)
        self.spn_sub_s.setMinimumWidth(68)
        self.spn_sub_s.setToolTip("曲线精修作用的起始帧（只修改该区间内的动画曲线，区间外原动画保持不动）。")
        self.spn_sub_e = QtWidgets.QSpinBox()
        self.spn_sub_e.setRange(-100000, 100000)
        self.spn_sub_e.setValue(100)
        self.spn_sub_e.setMinimumWidth(68)
        self.spn_sub_e.setToolTip("曲线精修作用的结束帧（配合首尾羽化可与区间外原动画无痕衔接）。")
        self.spn_sub_s.valueChanged.connect(self._on_sub_range_changed)
        self.spn_sub_e.valueChanged.connect(self._on_sub_range_changed)
        self.btn_sync_main = QtWidgets.QPushButton("同步主区间")
        self.btn_sync_main.setMinimumWidth(84)
        self.btn_sync_main.setStyleSheet("padding: 2px 6px;")
        self.btn_sync_main.setToolTip("把精修起止帧一键同步为主面板底栏的全局起止帧，并恢复自动跟随。")
        self.btn_center_cur = QtWidgets.QPushButton("±15f")
        self.btn_center_cur.setFixedWidth(62)
        self.btn_center_cur.setStyleSheet("padding: 2px 4px;")
        self.btn_center_cur.setToolTip("以当前时间轴帧为中心，自动截取前后各 15 帧作为局部精修区间。")
        self.btn_sync_main.clicked.connect(self.on_sync_main_range)
        self.btn_center_cur.clicked.connect(self.on_center_current_frame)
        rng_row.addWidget(QtWidgets.QLabel("区间:"))
        rng_row.addWidget(self.spn_sub_s)
        rng_row.addWidget(QtWidgets.QLabel("~"))
        rng_row.addWidget(self.spn_sub_e)
        rng_row.addWidget(self.btn_sync_main)
        rng_row.addWidget(self.btn_center_cur)
        lay.addLayout(rng_row)

        # ---- 三选一模式胶囊开关（默认选中「保原帧」） ----
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setSpacing(4)
        mode_row.addWidget(QtWidgets.QLabel("模式:"))
        self.btn_mode_keep = QtWidgets.QPushButton("● 保原帧")
        self.btn_mode_needed = QtWidgets.QPushButton("自动抽帧")
        self.btn_mode_full = QtWidgets.QPushButton("逐帧")
        self._mode_btn_group = QtWidgets.QButtonGroup(self)
        self._mode_btn_group.setExclusive(True)
        self.btn_mode_keep.setToolTip("默认：绝不增删红点，只改原有红点角度或无损平移位置（CS 脊椎完全兼容）。")
        self.btn_mode_needed.setToolTip("后台逐帧高精度解算后自动 3D 抽稀，仅保留首尾/极值/拐点红点。")
        self.btn_mode_full.setToolTip("按主面板底栏步长逐帧写满关键帧。")
        for btn, code, tip in (
            (self.btn_mode_keep, "keep_keys", "默认：绝不增删红点，只改原有红点角度或无损平移位置（CS 脊椎完全兼容）。"),
            (self.btn_mode_needed, "needed_only", "后台逐帧高精度解算后自动 3D 抽稀，仅保留首尾/极值/拐点红点。"),
            (self.btn_mode_full, "full_frame", "按主面板底栏步长逐帧写满关键帧。"),
        ):
            btn.setObjectName("modePillBtn")
            btn.setCheckable(True)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _checked=False, c=code: self._on_mode_code_selected(c))
            self._mode_btn_group.addButton(btn)
            mode_row.addWidget(btn, 1)
        self.btn_mode_keep.setChecked(True)
        lay.addLayout(mode_row)

        self.lbl_mode_hint = QtWidgets.QLabel("保原帧：绝不增删红点 · 可点底栏「开启实时预览」边播边调")
        self.lbl_mode_hint.setStyleSheet("color: #8fa5c7; font-size: 11px;")
        self.lbl_mode_hint.setWordWrap(True)
        self.lbl_mode_hint.setToolTip("当前写入模式的说明：点击上方三个模式按钮可在「保原帧 / 自动抽帧 / 逐帧」之间切换。")
        lay.addWidget(self.lbl_mode_hint)

        # ---- ① 幅度 · 分轴倍率 · 平滑 ----
        grp_amp = QtWidgets.QGroupBox("① 幅度 · 分轴倍率 · 平滑")
        amp_lay = QtWidgets.QVBoxLayout(grp_amp)
        amp_lay.setContentsMargins(8, 6, 8, 6)
        amp_lay.setSpacing(4)

        self.sl_amp = SpinSlider("总幅度", 0.0, 200.0, 100.0, step=5.0, decimals=0, suffix="%", label_min_width=72, spin_width=82)
        self.sl_amp.setToolTip("整体缩放摆动幅度（100% 不变；<100% 压稳，>100% 放大；双击名字归 100%）。")
        self.sl_rot_x = SpinSlider("X 旋转", -2.0, 2.0, 1.0, step=0.05, decimals=2, suffix="x", label_min_width=72, spin_width=82)
        self.sl_rot_y = SpinSlider("Y 旋转", -2.0, 2.0, 1.0, step=0.05, decimals=2, suffix="x", label_min_width=72, spin_width=82)
        self.sl_rot_z = SpinSlider("Z 旋转", -2.0, 2.0, 1.0, step=0.05, decimals=2, suffix="x", label_min_width=72, spin_width=82)
        self._style_axis_slider(self.sl_rot_x, "#ff5c5c", "红 X 旋转倍率（对应视口红色旋转圈：0=压平，>1=放大，<0=反向；双击归 1）")
        self._style_axis_slider(self.sl_rot_y, "#4cd964", "绿 Y 旋转倍率（对应视口绿色旋转圈：0=压平，>1=放大，<0=反向；双击归 1）")
        self._style_axis_slider(self.sl_rot_z, "#4da6ff", "蓝 Z 旋转倍率（对应视口蓝色旋转圈：0=压平，>1=放大，<0=反向；双击归 1）")

        self.sl_smooth = SpinSlider("平滑去抖", 0.0, 1.0, 0.0, step=0.05, decimals=2, label_min_width=72, spin_width=82)
        self.sl_smooth.setToolTip("消除抖动尖刺，在 3D 旋转空间滤波并锁死首尾帧。")

        for sl in (self.sl_amp, self.sl_rot_x, self.sl_rot_y, self.sl_rot_z, self.sl_smooth):
            amp_lay.addWidget(sl)
            sl.valueChanged.connect(self._on_param_live_changed)

        amp_btns = QtWidgets.QHBoxLayout()
        amp_btns.setSpacing(6)
        self.btn_reset_xyz = QtWidgets.QPushButton("重置")
        self.btn_reset_xyz.setFixedWidth(64)
        self.btn_reset_xyz.setStyleSheet("padding: 2px 6px;")
        self.btn_reset_xyz.setToolTip("将总幅度归回 100%、红X/绿Y/蓝Z 归回 1.00x、平滑去抖与末梢递进归 0。")
        self.btn_reset_xyz.clicked.connect(self.on_reset_amp_xyz)
        self.btn_apply_amp_smooth = QtWidgets.QPushButton("应用幅度/平滑")
        self.btn_apply_amp_smooth.setObjectName("primaryBtn")
        self.btn_apply_amp_smooth.setMinimumWidth(148)
        self.btn_apply_amp_smooth.setToolTip("把当前总幅度、X/Y/Z 分轴倍率与平滑去抖写入骨骼关键帧，写完自动归回默认值防误叠（支持 Ctrl+Z）。")
        self.btn_apply_amp_smooth.clicked.connect(lambda _c=False: self.on_apply_amp_smooth(_wrap_undo=True))
        amp_btns.addStretch()
        amp_btns.addWidget(self.btn_reset_xyz)
        amp_btns.addWidget(self.btn_apply_amp_smooth, 1)
        amp_lay.addLayout(amp_btns)
        lay.addWidget(grp_amp)

        # ---- ② 错帧（整体挪动 / 逐节拖尾） ----
        grp_sh = QtWidgets.QGroupBox("② 错帧（整体挪动 / 逐节拖尾）")
        sh_lay = QtWidgets.QVBoxLayout(grp_sh)
        sh_lay.setContentsMargins(8, 6, 8, 6)
        sh_lay.setSpacing(5)

        g_row = QtWidgets.QHBoxLayout()
        g_row.setSpacing(3)
        g_lbl = QtWidgets.QLabel("整体:")
        g_lbl.setFixedWidth(50)
        self.spn_global_shift = QtWidgets.QDoubleSpinBox()
        self.spn_global_shift.setRange(-60.0, 60.0)
        self.spn_global_shift.setSingleStep(0.5)
        self.spn_global_shift.setDecimals(1)
        self.spn_global_shift.setSuffix("f")
        self.spn_global_shift.setValue(0.0)
        self.spn_global_shift.setFixedWidth(82)
        self.spn_global_shift.setAlignment(QtCore.Qt.AlignCenter)
        self.spn_global_shift.setToolTip("整段动作统一提前（负值）或滞后（正值）的帧数，调完后点「应用错帧」写入。")
        self.spn_global_shift.valueChanged.connect(self._on_param_live_changed)

        g_row.addWidget(g_lbl)
        for txt, delta in (("◄-2", -2.0), ("◄-1", -1.0)):
            b = QtWidgets.QPushButton(txt)
            b.setMinimumWidth(46)
            b.setStyleSheet("padding: 3px 4px;")
            b.setToolTip("将整段曲线整体提前 {:.1f} 帧（向左挪动关键帧，提前发力）。".format(abs(delta)))
            b.clicked.connect(lambda _c=False, d=delta: self._nudge_spin(self.spn_global_shift, d))
            g_row.addWidget(b, 1)
        g_row.addWidget(self.spn_global_shift)
        for txt, delta in (("+1►", 1.0), ("+2►", 2.0)):
            b = QtWidgets.QPushButton(txt)
            b.setMinimumWidth(46)
            b.setStyleSheet("padding: 3px 4px;")
            b.setToolTip("将整段曲线整体滞后 {:.1f} 帧（向右挪动关键帧，延后拖尾）。".format(abs(delta)))
            b.clicked.connect(lambda _c=False, d=delta: self._nudge_spin(self.spn_global_shift, d))
            g_row.addWidget(b, 1)
        btn_g0 = QtWidgets.QPushButton("0")
        btn_g0.setFixedWidth(36)
        btn_g0.setStyleSheet("padding: 2px 2px;")
        btn_g0.setToolTip("将整体错帧数值一键归零（不影响已经写好的骨骼关键帧）。")
        btn_g0.clicked.connect(lambda _c=False: self.spn_global_shift.setValue(0.0))
        g_row.addWidget(btn_g0)
        sh_lay.addLayout(g_row)

        c_row = QtWidgets.QHBoxLayout()
        c_row.setSpacing(3)
        c_lbl = QtWidgets.QLabel("逐节:")
        c_lbl.setFixedWidth(50)
        self.spn_cascade_shift = QtWidgets.QDoubleSpinBox()
        self.spn_cascade_shift.setRange(-20.0, 20.0)
        self.spn_cascade_shift.setSingleStep(0.25)
        self.spn_cascade_shift.setDecimals(2)
        self.spn_cascade_shift.setSuffix("f")
        self.spn_cascade_shift.setValue(0.0)
        self.spn_cascade_shift.setFixedWidth(86)
        self.spn_cascade_shift.setAlignment(QtCore.Qt.AlignCenter)
        self.spn_cascade_shift.setToolTip("逐节累加错帧步长：正值让越靠尾梢的骨骼越滞后拖尾，负值逐节提前。")
        self.spn_cascade_shift.valueChanged.connect(self._on_param_live_changed)

        c_row.addWidget(c_lbl)
        for txt, delta in (("◄-1", -1.0), ("◄-.5", -0.5)):
            b = QtWidgets.QPushButton(txt)
            b.setMinimumWidth(46)
            b.setStyleSheet("padding: 3px 4px;")
            b.setToolTip("按父→子顺序每节递减提前 {:.2f} 帧（尾梢动作领先于根部）。".format(abs(delta)))
            b.clicked.connect(lambda _c=False, d=delta: self._nudge_spin(self.spn_cascade_shift, d))
            c_row.addWidget(b, 1)
        c_row.addWidget(self.spn_cascade_shift)
        for txt, delta in (("+.5►", 0.5), ("+1►", 1.0)):
            b = QtWidgets.QPushButton(txt)
            b.setMinimumWidth(46)
            b.setStyleSheet("padding: 3px 4px;")
            b.setToolTip("按父→子顺序每节累加滞后 {:.2f} 帧（制造自然波浪拖尾感）。".format(abs(delta)))
            b.clicked.connect(lambda _c=False, d=delta: self._nudge_spin(self.spn_cascade_shift, d))
            c_row.addWidget(b, 1)
        btn_c0 = QtWidgets.QPushButton("0")
        btn_c0.setFixedWidth(36)
        btn_c0.setStyleSheet("padding: 2px 2px;")
        btn_c0.setToolTip("将逐节阶梯错帧数值一键归零（不影响已经写好的骨骼关键帧）。")
        btn_c0.clicked.connect(lambda _c=False: self.spn_cascade_shift.setValue(0.0))
        c_row.addWidget(btn_c0)
        sh_lay.addLayout(c_row)

        sh_r2 = QtWidgets.QHBoxLayout()
        sh_r2.setSpacing(6)
        self.chk_loop_wrap = QtWidgets.QCheckBox("无缝循环")
        self.chk_loop_wrap.setChecked(False)
        self.chk_loop_wrap.setToolTip("走跑循环勾上后，超出尾帧的姿态自动绕回首帧无缝闭环。")
        self.chk_loop_wrap.toggled.connect(self._on_param_live_changed)
        self.btn_reset_shift = QtWidgets.QPushButton("重置")
        self.btn_reset_shift.setFixedWidth(64)
        self.btn_reset_shift.setStyleSheet("padding: 2px 6px;")
        self.btn_reset_shift.setToolTip("把整体偏移和逐节错帧全部归 0。")
        self.btn_reset_shift.clicked.connect(self.on_reset_shift)
        self.btn_apply_shift = QtWidgets.QPushButton("应用错帧")
        self.btn_apply_shift.setObjectName("primaryBtn")
        self.btn_apply_shift.setMinimumWidth(148)
        self.btn_apply_shift.setToolTip("按上方所选模式（保原帧/自动抽帧/逐帧）把整体与逐节错帧写入骨骼关键帧，写完自动归 0（支持 Ctrl+Z）。")
        self.btn_apply_shift.clicked.connect(lambda _c=False: self.on_apply_resample_shift(_wrap_undo=True))
        sh_r2.addWidget(self.chk_loop_wrap)
        sh_r2.addStretch()
        sh_r2.addWidget(self.btn_reset_shift)
        sh_r2.addWidget(self.btn_apply_shift, 1)
        sh_lay.addLayout(sh_r2)
        lay.addWidget(grp_sh)

        # ---- ③ 快速中间帧 (Breakdown · Bone / Biped 通用) ----
        grp_bd = QtWidgets.QGroupBox("③ 快速中间帧 (Breakdown · Bone / Biped 通用)")
        bd_lay = QtWidgets.QVBoxLayout(grp_bd)
        bd_lay.setContentsMargins(8, 6, 8, 6)
        bd_lay.setSpacing(4)

        bd_r1 = QtWidgets.QHBoxLayout()
        bd_r1.setSpacing(4)
        lbl_bd_l = QtWidgets.QLabel("◄上一帧")
        lbl_bd_l.setToolTip("滑块往左拉，当前帧姿态更偏向左侧前一个关键帧。")
        self.sld_bk_bd = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sld_bk_bd.setRange(-20, 120)
        self.sld_bk_bd.setValue(50)
        self.sld_bk_bd.setSingleStep(5)
        self.sld_bk_bd.setPageStep(10)
        self.sld_bk_bd.setToolTip(
            "拖住实时预览当前帧在前后两个关键帧之间的过渡姿态（0%=上一帧，50%=正中，100%=下一帧，支持微过冲），松手自动落旋转关键帧并合并为单次 Ctrl+Z。"
        )
        lbl_bd_r = QtWidgets.QLabel("下一帧►")
        lbl_bd_r.setToolTip("滑块往右拉，当前帧姿态更偏向右侧后一个关键帧。")
        self.lbl_bk_bd_val = QtWidgets.QLabel("50%")
        self.lbl_bk_bd_val.setFixedWidth(48)
        self.lbl_bk_bd_val.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
        self.lbl_bk_bd_val.setToolTip("当前中间帧偏向比例（0%=上一帧，50%=正中间，100%=下一帧）。")
        self.sld_bk_bd.sliderPressed.connect(self._on_breakdown_slider_pressed)
        self.sld_bk_bd.valueChanged.connect(self._on_breakdown_slider_changed)
        self.sld_bk_bd.sliderReleased.connect(self._on_breakdown_slider_released)
        bd_r1.addWidget(lbl_bd_l)
        bd_r1.addWidget(self.sld_bk_bd, 1)
        bd_r1.addWidget(lbl_bd_r)
        bd_r1.addWidget(self.lbl_bk_bd_val)
        bd_lay.addLayout(bd_r1)

        bd_r2 = QtWidgets.QHBoxLayout()
        bd_r2.setSpacing(4)
        self._bd_quick_btns = []
        for pct in (25, 50, 75):
            b_q = QtWidgets.QPushButton("{}%".format(pct))
            b_q.setMinimumWidth(52)
            b_q.setStyleSheet("padding: 2px 6px;")
            b_q.setToolTip("一键将当前帧设为前后关键帧的 {}% 中间姿态并打旋转关键帧（Bone / Biped 通用，支持 Ctrl+Z）。".format(pct))
            b_q.clicked.connect(lambda _c=False, p=pct: self.on_apply_breakdown_pct(p))
            bd_r2.addWidget(b_q, 1)
            self._bd_quick_btns.append(b_q)
        self.btn_bd_apply = QtWidgets.QPushButton("写入当前比例")
        self.btn_bd_apply.setMinimumWidth(104)
        self.btn_bd_apply.setStyleSheet("padding: 2px 8px;")
        self.btn_bd_apply.setToolTip("按上方滑块当前百分比把中间帧姿态写入当前时间轴帧（仅改旋转轨道，支持 Ctrl+Z）。")
        self.btn_bd_apply.clicked.connect(lambda _c=False: self.on_apply_breakdown_pct(self.sld_bk_bd.value()))
        bd_r2.addWidget(self.btn_bd_apply, 1)
        bd_lay.addLayout(bd_r2)
        lay.addWidget(grp_bd)
        self._bd_drag_cache = None

        # ---- 抽稀快捷条（仅在切到「自动抽帧」或展开高级设置时显示） ----
        self.decimate_bar = QtWidgets.QWidget()
        dec_lay = QtWidgets.QHBoxLayout(self.decimate_bar)
        dec_lay.setContentsMargins(2, 0, 2, 0)
        dec_lay.setSpacing(5)
        self.cmb_decimate = QtWidgets.QComboBox()
        self.cmb_decimate.addItem("标准稀疏", "standard")
        self.cmb_decimate.addItem("精细稀疏", "fine")
        self.cmb_decimate.addItem("极简稀疏", "minimal")
        self.cmb_decimate.addItem("仅留极值点", "extremum")
        self.cmb_decimate.setToolTip("控制「自动抽帧」及「仅抽稀手K」的关键帧保留档位。")
        self.btn_decimate = QtWidgets.QPushButton("仅抽稀手K")
        self.btn_decimate.setMinimumWidth(88)
        self.btn_decimate.setToolTip("不改幅度与错帧，直接把当前区间内的满帧曲线抽稀为稀疏手 K 关键帧（PRS 骨骼）。")
        self.btn_decimate.clicked.connect(self.on_decimate_to_sparse)
        dec_lay.addWidget(QtWidgets.QLabel("抽稀档位:"))
        dec_lay.addWidget(self.cmb_decimate, 1)
        dec_lay.addWidget(self.btn_decimate)
        self.decimate_bar.setVisible(False)
        lay.addWidget(self.decimate_bar)

        # ---- ▸ 高级设置（默认折叠） ----
        self.btn_adv_toggle = QtWidgets.QPushButton("▸ 高级设置（羽化 / 空间 / 末梢递进 / 含根骨）")
        self.btn_adv_toggle.setCheckable(True)
        self.btn_adv_toggle.setChecked(False)
        self.btn_adv_toggle.setStyleSheet("text-align: left; padding-left: 8px;")
        self.btn_adv_toggle.setToolTip("展开/收起首尾羽化、运算坐标系、末梢递进、平滑滤波次数和是否包含首节根骨。")
        self.btn_adv_toggle.toggled.connect(self._on_toggle_adv)
        lay.addWidget(self.btn_adv_toggle)

        self.grp_adv = QtWidgets.QGroupBox("高级设置")
        adv_lay = QtWidgets.QVBoxLayout(self.grp_adv)
        adv_lay.setContentsMargins(8, 6, 8, 6)
        adv_lay.setSpacing(5)

        adv_r1 = QtWidgets.QHBoxLayout()
        adv_r1.setSpacing(5)
        self.spn_fin = QtWidgets.QSpinBox()
        self.spn_fin.setRange(0, 60)
        self.spn_fin.setValue(4)
        self.spn_fin.setSuffix("f")
        self.spn_fin.setToolTip("起始羽化帧数：从精修区间首帧平滑过渡到满效果，避免突变跳帧。")
        self.spn_fin.valueChanged.connect(self._on_param_live_changed)
        self.spn_fout = QtWidgets.QSpinBox()
        self.spn_fout.setRange(0, 60)
        self.spn_fout.setValue(4)
        self.spn_fout.setSuffix("f")
        self.spn_fout.setToolTip("结束羽化帧数：临近精修区间尾帧时平滑淡出，无损衔接区间外原动画。")
        self.spn_fout.valueChanged.connect(self._on_param_live_changed)
        self.cmb_space = QtWidgets.QComboBox()
        self.cmb_space.addItem("局部空间 (跟转身)", "local")
        self.cmb_space.addItem("世界空间", "world")
        self.cmb_space.setToolTip(
            "局部空间（推荐）：在父骨骼局部坐标系内按骨骼自身 X/Y/Z 轴精修，角色大幅转身/弯腰时不会甩炸；\n"
            "世界空间：直接在世界坐标系内按世界 X/Y/Z 轴缩放、平滑或偏移。"
        )
        self.cmb_space.currentIndexChanged.connect(self._on_param_live_changed)
        adv_r1.addWidget(QtWidgets.QLabel("羽化:"))
        adv_r1.addWidget(self.spn_fin)
        adv_r1.addWidget(QtWidgets.QLabel("/"))
        adv_r1.addWidget(self.spn_fout)
        adv_r1.addWidget(QtWidgets.QLabel("空间:"))
        adv_r1.addWidget(self.cmb_space, 1)
        adv_lay.addLayout(adv_r1)

        self.sl_tip_gain = SpinSlider("末梢递进", -1.0, 1.0, 0.0, step=0.05, decimals=2, label_min_width=72, spin_width=82)
        self.sl_tip_gain.setToolTip("正值只加强尾梢摆幅、负值压低尾梢保留根部（多节链生效）。")
        self.sl_tip_gain.valueChanged.connect(self._on_param_live_changed)
        adv_lay.addWidget(self.sl_tip_gain)

        adv_r2 = QtWidgets.QHBoxLayout()
        adv_r2.setSpacing(6)
        self.spn_smooth_iters = QtWidgets.QSpinBox()
        self.spn_smooth_iters.setRange(1, 15)
        self.spn_smooth_iters.setValue(3)
        self.spn_smooth_iters.setSuffix(" 次")
        self.spn_smooth_iters.setToolTip("3D 平滑去抖的迭代滤波次数（次数越多曲线越柔和，建议 2~5 次）。")
        self.spn_smooth_iters.valueChanged.connect(self._on_param_live_changed)
        self.chk_inc_root = QtWidgets.QCheckBox("含第1节根骨")
        self.chk_inc_root.setChecked(True)
        self.chk_inc_root.setToolTip("默认勾上：选中的整串骨骼（如 CS 三节脊椎）全部参与精修；取消则跳过第 1 节根骨。")
        self.chk_inc_root.toggled.connect(self._on_inc_root_toggled)
        adv_r2.addWidget(QtWidgets.QLabel("平滑滤波:"))
        adv_r2.addWidget(self.spn_smooth_iters)
        adv_r2.addStretch()
        adv_r2.addWidget(self.chk_inc_root)
        adv_lay.addLayout(adv_r2)

        self.grp_adv.setVisible(False)
        lay.addWidget(self.grp_adv)
        lay.addStretch()
        self._refresh_mode_visuals()

    @staticmethod
    def _style_axis_slider(sl, hex_color, tip):
        sl.setToolTip(tip)
        sl.label.setStyleSheet(
            "border-left: 4px solid {}; padding-left: 5px; font-weight: bold; color: {};".format(hex_color, hex_color)
        )

    def _nudge_spin(self, spin_box, delta):
        nv = round(float(spin_box.value()) + float(delta), 3)
        nv = max(spin_box.minimum(), min(spin_box.maximum(), nv))
        spin_box.setValue(nv)

    def _on_toggle_adv(self, checked):
        self.grp_adv.setVisible(bool(checked))
        self.btn_adv_toggle.setText(
            "▾ 高级设置（羽化 / 空间 / 末梢递进 / 含根骨）" if checked else "▸ 高级设置（羽化 / 空间 / 末梢递进 / 含根骨）"
        )
        self._refresh_decimate_bar_visibility()

    def _refresh_decimate_bar_visibility(self):
        show = (self._output_mode == "needed_only") or bool(self.btn_adv_toggle.isChecked())
        self.decimate_bar.setVisible(show)

    def _on_mode_code_selected(self, code):
        self._output_mode = str(code or "keep_keys")
        self._refresh_mode_visuals()
        self._on_param_live_changed()

    def _refresh_mode_visuals(self):
        mode = self._output_mode
        labels = {
            "keep_keys": (self.btn_mode_keep, "保原帧"),
            "needed_only": (self.btn_mode_needed, "自动抽帧"),
            "full_frame": (self.btn_mode_full, "逐帧"),
        }
        for code, (btn, base_txt) in labels.items():
            is_sel = (code == mode)
            btn.setText(("● " + base_txt) if is_sel else base_txt)
            if btn.isChecked() != is_sel:
                btn.blockSignals(True)
                btn.setChecked(is_sel)
                btn.blockSignals(False)
        if mode == "keep_keys":
            self.lbl_mode_hint.setText("保原帧：绝不增删红点 · 可点底栏「开启实时预览」边播边调")
            self.btn_apply_shift.setText("应用错帧 (保原帧)")
        elif mode == "needed_only":
            self.lbl_mode_hint.setText("自动抽帧：后台逐帧高精度解算，写入时自动 3D 抽稀只留拐点红点")
            self.btn_apply_shift.setText("应用错帧 (自动抽帧)")
        else:
            self.lbl_mode_hint.setText("逐帧：按底栏步长在精修区间内逐帧写满关键帧")
            self.btn_apply_shift.setText("应用错帧 (逐帧)")
        self._refresh_decimate_bar_visibility()

    def _current_output_mode(self):
        return self._output_mode or "keep_keys"

    def _on_inc_root_toggled(self, *_args):
        self.refresh_target_banner()
        self._on_param_live_changed()

    def _on_sub_range_changed(self, *_args):
        self._sub_range_custom = True
        self._on_param_live_changed()

    def _on_param_live_changed(self, *_args):
        if self.main_win is not None and self.main_win.live.active:
            self.main_win._schedule_live_recompute()

    def _has_amp_changes(self):
        return not (
            abs(float(self.sl_amp.value()) - 100.0) < 0.1
            and abs(float(self.sl_rot_x.value()) - 1.0) < 1e-3
            and abs(float(self.sl_rot_y.value()) - 1.0) < 1e-3
            and abs(float(self.sl_rot_z.value()) - 1.0) < 1e-3
            and abs(float(self.sl_tip_gain.value())) < 1e-3
            and float(self.sl_smooth.value()) < 1e-3
        )

    def _has_shift_changes(self):
        return abs(float(self.spn_global_shift.value())) >= 1e-4 or abs(float(self.spn_cascade_shift.value())) >= 1e-4

    def _reset_amp_controls_silent(self):
        self.sl_amp.set_value(100.0, emit=False)
        self.sl_rot_x.set_value(1.0, emit=False)
        self.sl_rot_y.set_value(1.0, emit=False)
        self.sl_rot_z.set_value(1.0, emit=False)
        self.sl_tip_gain.set_value(0.0, emit=False)
        self.sl_smooth.set_value(0.0, emit=False)

    def _reset_shift_controls_silent(self):
        self.spn_global_shift.blockSignals(True)
        self.spn_cascade_shift.blockSignals(True)
        self.spn_global_shift.setValue(0.0)
        self.spn_cascade_shift.setValue(0.0)
        self.spn_global_shift.blockSignals(False)
        self.spn_cascade_shift.blockSignals(False)

    def on_reset_amp_xyz(self):
        self._reset_amp_controls_silent()
        self._on_param_live_changed()
        self.main_win._set_status("已重置总幅度(100%)、X/Y/Z 旋转倍率(1.0)、平滑与末梢递进。")

    def on_reset_shift(self):
        self._reset_shift_controls_silent()
        self._on_param_live_changed()
        self.main_win._set_status("已将整体与逐节错帧归 0。")

    def sync_from_main_range_if_auto(self):
        if self._sub_range_custom:
            return
        if not hasattr(self.main_win, "spn_start") or not hasattr(self.main_win, "spn_end"):
            return
        sf = self.main_win.spn_start.value()
        ef = self.main_win.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        self.spn_sub_s.blockSignals(True)
        self.spn_sub_e.blockSignals(True)
        self.spn_sub_s.setValue(sf)
        self.spn_sub_e.setValue(ef)
        self.spn_sub_s.blockSignals(False)
        self.spn_sub_e.blockSignals(False)

    def on_tab_activated(self):
        """切入「曲线精修」页签时自动同步主区间（若用户未手动改过）并刷新目标提示。"""
        self.sync_from_main_range_if_auto()
        self.refresh_target_banner()

    def _resolve_target_chains_nodes(self):
        """优先取视口选中骨骼（自动按父子分链），未选时回退至已绑定飘带链。"""
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if sel:
            chains = partition_selected_chains(sel)
            if chains:
                return chains, "视口所选"
        mw = self.main_win
        if mw.session is not None and mw.session.is_valid():
            return [list(ch.nodes) for ch in mw.session.chains], "绑定链"
        return [], ""

    def refresh_target_banner(self):
        chains, src = self._resolve_target_chains_nodes()
        if not chains:
            self.lbl_target.setText("目标：未选中骨骼（视口选骨或顶部绑定链即可直接生效）")
            return
        total = sum(len(c) for c in chains)
        active_cnt = len(self._collect_active_targets(chains))
        has_bip = any(is_biped_node(n) for c in chains for n in c)
        kind = "Biped CS" if has_bip else "Bone / FK"
        root_note = "全选" if active_cnt == total else "修后{}骨".format(active_cnt)
        self.lbl_target.setText("目标：{} {} 链 {} 骨 [{} · {}]".format(src, len(chains), total, kind, root_note))

    def on_sync_main_range(self):
        self._sub_range_custom = False
        self.sync_from_main_range_if_auto()
        self._on_param_live_changed()

    def on_center_current_frame(self):
        cur_f = int(round(float(rt.currentTime.frame)))
        sf = self.main_win.spn_start.value()
        ef = self.main_win.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        self.spn_sub_s.blockSignals(True)
        self.spn_sub_e.blockSignals(True)
        self.spn_sub_s.setValue(max(sf, cur_f - 15))
        self.spn_sub_e.setValue(min(ef, cur_f + 15))
        self.spn_sub_s.blockSignals(False)
        self.spn_sub_e.blockSignals(False)
        self._sub_range_custom = True
        self._on_param_live_changed()

    def _get_sub_range(self):
        sf, ef = self.spn_sub_s.value(), self.spn_sub_e.value()
        if ef < sf:
            sf, ef = ef, sf
        return sf, ef

    def _collect_active_targets(self, chains):
        """按父子顺序收集目标骨骼，返回列表元素为 (node, chain_idx_j, j_ord, n_act, parent_handle_or_None)。"""
        inc_root = bool(self.chk_inc_root.isChecked())
        out = []
        seen = set()
        for ch in chains:
            start_j = 0 if (inc_root or len(ch) == 1) else 1
            n_act = max(1, len(ch) - start_j)
            for j in range(start_j, len(ch)):
                nd = ch[j]
                if not is_valid_node(nd):
                    continue
                h = int(nd.inode.handle)
                if h in seen:
                    continue
                seen.add(h)
                p_nd = None
                try:
                    p_nd = nd.parent
                except Exception:
                    p_nd = None
                p_h = int(p_nd.inode.handle) if (p_nd is not None and is_valid_node(p_nd)) else None
                out.append((nd, j, j - start_j, n_act, p_h))
        return out

    def invalidate_live_parent_cache(self):
        self._root_parent_cache_key = None
        self._root_parent_rots_cache = {}

    def _get_external_parents_rots_cached(self, session, frames):
        """轻缓存全部链外真实父骨（含 CS Pelvis 及链间跳级 Dummy）在 frames 上的世界旋转，供局部空间实时预览精确计算。"""
        in_session_h = {
            int(nd.inode.handle)
            for ch in session.chains
            for nd in ch.nodes
            if is_valid_node(nd)
        }
        ext_nodes = {}
        for ch in session.chains:
            for nd in ch.nodes:
                if not is_valid_node(nd):
                    continue
                p_nd = None
                try:
                    p_nd = nd.parent
                except Exception:
                    p_nd = None
                if p_nd is not None and is_valid_node(p_nd):
                    ph = int(p_nd.inode.handle)
                    if ph not in in_session_h and ph not in ext_nodes:
                        ext_nodes[ph] = p_nd
        key_handles = tuple(sorted(ext_nodes.keys()))
        cache_key = (key_handles, frames[0], frames[-1], len(frames))
        if self._root_parent_cache_key == cache_key and self._root_parent_rots_cache is not None:
            return self._root_parent_rots_cache

        out = {ph: [] for ph in key_handles}
        if key_handles:
            with safe_redraw_off():
                for f in frames:
                    with pymxs.attime(f):
                        for ph in key_handles:
                            p_nd = ext_nodes[ph]
                            if is_valid_node(p_nd):
                                r_p, _sc, _pos = get_matrix_components(p_nd.transform)
                                out[ph].append(r_p)
                            else:
                                out[ph].append(m_eye())
        self._root_parent_cache_key = cache_key
        self._root_parent_rots_cache = out
        return out

    def compute_live_preview_world_frames(self, frames, bindings_by_frame):
        """基于 live.base_bindings 在内存中实时算出曲线精修后的全段世界旋转帧（按真实 nd.parent 局部空间解算，支持多链与跳级 Dummy）。"""
        mw = self.main_win
        if mw.session is None or not mw.session.is_valid() or not frames:
            return {}

        num_c = mw.session.chain_count
        sub_s, sub_e = self._get_sub_range()
        sub_indices = [i for i, f in enumerate(frames) if (sub_s - 1e-4) <= float(f) <= (sub_e + 1e-4)]
        has_amp = self._has_amp_changes()
        has_sh = self._has_shift_changes()

        solved_world = {
            f: [list(bindings_by_frame[f][c_i]["base_world_frames"]) for c_i in range(num_c)]
            for f in frames
        }
        if len(sub_indices) < 2 or (not has_amp and not has_sh):
            return solved_world

        sub_frames = [frames[i] for i in sub_indices]
        n_sub = len(sub_frames)
        use_local = (self.cmb_space.currentData() or "local") == "local"
        inc_root = bool(self.chk_inc_root.isChecked())
        amp_pct = float(self.sl_amp.value())
        rx = float(self.sl_rot_x.value())
        ry = float(self.sl_rot_y.value())
        rz = float(self.sl_rot_z.value())
        tip_gain = float(self.sl_tip_gain.value())
        smooth_v = float(self.sl_smooth.value())
        iters = int(self.spn_smooth_iters.value())
        fin = float(self.spn_fin.value())
        fout = float(self.spn_fout.value())
        g_shift = float(self.spn_global_shift.value())
        c_shift = float(self.spn_cascade_shift.value())
        loop_w = bool(self.chk_loop_wrap.isChecked())

        eye_sub = [m_eye()] * n_sub
        ext_parents_all = self._get_external_parents_rots_cached(mw.session, frames) if use_local else {}

        # 收集所有链的原始世界旋转与真实父子句柄映射（不读取冻结护盾）
        handle_to_cj = {}
        w_tracks_all = {}
        parent_h_map = {}
        for c_i in range(num_c):
            ch = mw.session.chains[c_i]
            for j, nd in enumerate(ch.nodes):
                if not is_valid_node(nd):
                    continue
                h = int(nd.inode.handle)
                handle_to_cj[h] = (c_i, j)
                w_tracks_all[(c_i, j)] = [bindings_by_frame[f][c_i]["rots"][j] for f in sub_frames]
                p_nd = None
                try:
                    p_nd = nd.parent
                except Exception:
                    p_nd = None
                parent_h_map[(c_i, j)] = int(p_nd.inode.handle) if (p_nd is not None and is_valid_node(p_nd)) else None

        def _orig_parent_sub(cj_key):
            ph = parent_h_map.get(cj_key)
            if ph is None:
                return eye_sub
            if ph in handle_to_cj:
                return w_tracks_all[handle_to_cj[ph]]
            seq_full = ext_parents_all.get(ph)
            if seq_full is not None:
                return [seq_full[idx] for idx in sub_indices]
            return eye_sub

        # 逐节计算精修后的局部/世界旋转
        refined_tracks = {}
        active_flag = {}
        for c_i in range(num_c):
            ch = mw.session.chains[c_i]
            n_j = len(ch.nodes)
            start_j = 0 if (inc_root or n_j == 1) else 1
            n_act = max(1, n_j - start_j)
            for j in range(n_j):
                cj_key = (c_i, j)
                if cj_key not in w_tracks_all:
                    continue
                w_tr = w_tracks_all[cj_key]
                if j < start_j:
                    active_flag[cj_key] = False
                    refined_tracks[cj_key] = w_tr
                    continue
                active_flag[cj_key] = True
                if use_local:
                    p_seq = _orig_parent_sub(cj_key)
                    tr = [m_mul(w_tr[k], m_transpose(p_seq[k])) for k in range(n_sub)]
                else:
                    tr = list(w_tr)

                if has_amp:
                    j_ord = j - start_j
                    u_j = (float(j_ord) / float(max(1, n_act - 1))) if n_act > 1 else 1.0
                    eff_scale = (amp_pct / 100.0) * max(0.0, 1.0 + tip_gain * u_j)
                    tr = refine_rot_curve_amp_smooth(
                        sub_frames,
                        tr,
                        amp_scale=eff_scale,
                        rot_scale_xyz=(rx, ry, rz),
                        axis_in_local=use_local,
                        smooth_strength=smooth_v,
                        smooth_iters=iters,
                        feather_in=fin,
                        feather_out=fout,
                    )
                if has_sh:
                    tot_s = g_shift + float(j) * c_shift
                    if abs(tot_s) >= 1e-4:
                        is_rigid_native = (
                            self._current_output_mode() == "keep_keys"
                            and (not loop_w)
                            and ((not ch.biped_flags[j]) or abs(c_shift) < 1e-4)
                        )
                        sh_fin = 0.0 if (loop_w or is_rigid_native) else fin
                        sh_fout = 0.0 if (loop_w or is_rigid_native) else fout
                        tr = resample_rot_curve_shift(
                            sub_frames,
                            tr,
                            shift_frames=tot_s,
                            loop_wrap=loop_w,
                            feather_in=sh_fin,
                            feather_out=sh_fout,
                        )
                refined_tracks[cj_key] = tr

        # 拓扑父优先重建最终世界旋转
        out_w_cache = {}
        visiting = set()

        def _resolve_out_w(cj_key):
            if cj_key in out_w_cache:
                return out_w_cache[cj_key]
            if not active_flag.get(cj_key, False) or not use_local:
                out_w_cache[cj_key] = refined_tracks[cj_key]
                return out_w_cache[cj_key]
            if cj_key in visiting:
                return w_tracks_all[cj_key]
            visiting.add(cj_key)
            ph = parent_h_map.get(cj_key)
            if ph is not None and ph in handle_to_cj:
                p_out = _resolve_out_w(handle_to_cj[ph])
            else:
                p_out = _orig_parent_sub(cj_key)
            l_tr = refined_tracks[cj_key]
            res = [m_mul(l_tr[k], p_out[k]) for k in range(n_sub)]
            visiting.discard(cj_key)
            out_w_cache[cj_key] = res
            return res

        for c_i in range(num_c):
            ch = mw.session.chains[c_i]
            n_j = len(ch.nodes)
            start_j = 0 if (inc_root or n_j == 1) else 1
            for j in range(start_j, n_j):
                out_seq = _resolve_out_w((c_i, j))
                for k, f in enumerate(sub_frames):
                    offsets_f = bindings_by_frame[f][c_i]["offsets"]
                    solved_world[f][c_i][j] = m_mul(m_transpose(offsets_f[j]), out_seq[k])

        return solved_world

    def _sample_targets_transforms(self, targets, frames):
        """在 frames 上采样全部目标骨骼的世界旋转、局部旋转、父级世界旋转与缩放。"""
        world_rots = {int(nd.inode.handle): [] for nd, *_ in targets}
        local_rots = {int(nd.inode.handle): [] for nd, *_ in targets}
        parent_rots = {int(nd.inode.handle): [] for nd, *_ in targets}
        scales_map = {int(nd.inode.handle): [] for nd, *_ in targets}
        eye_m = m_eye()
        with safe_redraw_off():
            for f in frames:
                with pymxs.attime(f):
                    for nd, _j, _jo, _na, _ph in targets:
                        h = int(nd.inode.handle)
                        r_w, sc, _p = get_matrix_components(nd.transform)
                        p_nd = None
                        try:
                            p_nd = nd.parent
                        except Exception:
                            p_nd = None
                        if p_nd is not None and is_valid_node(p_nd):
                            r_p, _ps, _pp = get_matrix_components(p_nd.transform)
                        else:
                            r_p = eye_m
                        r_l = m_mul(r_w, m_transpose(r_p))
                        world_rots[h].append(r_w)
                        local_rots[h].append(r_l)
                        parent_rots[h].append(r_p)
                        scales_map[h].append(sc)
        return world_rots, local_rots, parent_rots, scales_map

    def _build_chains_rots_for_decimate(self, chains, targets, rots_map):
        valid_h = {int(nd.inode.handle) for nd, *_ in targets}
        chains_rots = []
        for ch in chains:
            ch_tracks = []
            for nd in ch:
                if is_valid_node(nd):
                    h = int(nd.inode.handle)
                    if h in valid_h and h in rots_map:
                        ch_tracks.append(rots_map[h])
            if ch_tracks:
                chains_rots.append(ch_tracks)
        return chains_rots

    def _select_write_indices(self, frames, chains, targets, eval_rots_map, needed_only):
        if not needed_only or len(frames) <= 2:
            return list(range(len(frames)))
        chains_rots = self._build_chains_rots_for_decimate(chains, targets, eval_rots_map)
        sparsity = self.cmb_decimate.currentData() or "standard"
        keep_frames = select_rot_curve_keyframes(frames, chains_rots, sparsity=sparsity)
        frame_to_idx = {f: i for i, f in enumerate(frames)}
        return [frame_to_idx[kf] for kf in keep_frames if kf in frame_to_idx]

    def _write_targets_world_rots(
        self,
        targets,
        frames,
        new_rots_map,
        scales_map,
        undo_label,
        write_indices=None,
        sparse_clean_prs=False,
        wrap_undo=True,
    ):
        cur_t = rt.currentTime
        indices = list(range(len(frames))) if write_indices is None else list(write_indices)
        ordered_targets = _order_targets_parent_first(targets)
        prs_nodes = []
        biped_nodes = []
        seen_p = set()
        seen_b = set()
        for nd, *_ in ordered_targets:
            if not is_valid_node(nd):
                continue
            h = int(nd.inode.handle)
            if is_biped_node(nd):
                if h not in seen_b:
                    seen_b.add(h)
                    biped_nodes.append(nd)
            else:
                if h not in seen_p:
                    seen_p.add(h)
                    prs_nodes.append(nd)

        def _do_write_all():
            if sparse_clean_prs:
                if prs_nodes:
                    clear_prs_rot_keys_range(prs_nodes, frames[0], frames[-1])
                if biped_nodes:
                    clear_biped_rot_keys_range(biped_nodes, frames[0], frames[-1])
            for fi in indices:
                f = frames[fi]
                rt.sliderTime = f
                for nd, *_ in ordered_targets:
                    if not is_valid_node(nd):
                        continue
                    h = int(nd.inode.handle)
                    rot_3x3 = new_rots_map[h][fi]
                    sc_3 = scales_map[h][fi]
                    if is_biped_node(nd):
                        tm = build_max_matrix3(rot_3x3, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                        with safe_animate(True):
                            rt.biped.setTransform(nd, rt.Name("rotation"), tm.rotationPart, True)
                    else:
                        if not apply_prs_world_rot_only(nd, rot_3x3, scale_3=sc_3, set_key=True):
                            cur_tm = nd.transform
                            cur_pos = (float(cur_tm.row4.x), float(cur_tm.row4.y), float(cur_tm.row4.z))
                            with safe_animate(True):
                                nd.transform = build_max_matrix3(rot_3x3, sc_3, cur_pos)
            if prs_nodes:
                unwrap_prs_euler_range(prs_nodes, frames[0], frames[-1])
                if sparse_clean_prs:
                    set_prs_auto_tangents_range(prs_nodes, frames[0], frames[-1])

        suspended = False
        try:
            try:
                rt.suspendEditing()
                suspended = True
            except Exception:
                suspended = False

            if wrap_undo:
                with safe_redraw_off(), pymxs.undo(True, undo_label):
                    _do_write_all()
            else:
                with safe_redraw_off():
                    _do_write_all()
        finally:
            if suspended:
                try:
                    rt.resumeEditing()
                except Exception:
                    pass
            rt.sliderTime = cur_t
            ensure_scene_redraw_enabled(redraw_views=True)
        return len(indices)

    def _write_targets_keep_existing_keys(
        self, targets, frames, rots_map, node_key_times_map, undo_label, is_local=False, wrap_undo=True
    ):
        """保原帧写入：按父→子拓扑顺序逐骨写完原 Key（绝不清空旧键、绝不新增键、保留原切线）。"""
        bone_plans, touched_h, skipped_h, total_writes = plan_keep_keys_writes(
            frames, targets, node_key_times_map, rots_map
        )
        if not bone_plans:
            return 0, 0, len(skipped_h)

        cur_t = rt.currentTime
        eye_m = m_eye()
        suspended = False
        try:
            try:
                rt.suspendEditing()
                suspended = True
            except Exception:
                suspended = False

            def _do_keep_writes():
                for nd, _h, key_entries in bone_plans:
                    if not is_valid_node(nd):
                        continue
                    is_bip = is_biped_node(nd)
                    for tf, rot_3x3 in key_entries:
                        rt.sliderTime = tf
                        if is_local:
                            p_nd = None
                            try:
                                p_nd = nd.parent
                            except Exception:
                                p_nd = None
                            if p_nd is not None and is_valid_node(p_nd):
                                r_p_cur, _ps, _pp = get_matrix_components(p_nd.transform)
                            else:
                                r_p_cur = eye_m
                            target_w = m_mul(rot_3x3, r_p_cur)
                        else:
                            target_w = rot_3x3

                        if is_bip:
                            tm = build_max_matrix3(target_w, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                            with safe_animate(True):
                                rt.biped.setTransform(nd, rt.Name("rotation"), tm.rotationPart, True)
                        else:
                            _r_cur, sc_cur, pos_cur = get_matrix_components(nd.transform)
                            if not apply_prs_world_rot_only(nd, target_w, scale_3=sc_cur, set_key=True):
                                with safe_animate(True):
                                    nd.transform = build_max_matrix3(target_w, sc_cur, pos_cur)
                    if not is_bip:
                        unwrap_prs_euler_range([nd], frames[0], frames[-1])

            if wrap_undo:
                with safe_redraw_off(), pymxs.undo(True, undo_label):
                    _do_keep_writes()
            else:
                with safe_redraw_off():
                    _do_keep_writes()
        finally:
            if suspended:
                try:
                    rt.resumeEditing()
                except Exception:
                    pass
            rt.sliderTime = cur_t
            ensure_scene_redraw_enabled(redraw_views=True)
        return total_writes, len(touched_h), len(skipped_h)

    def on_apply_all(self):
        """底栏主按钮：一键按顺序落键所有非默认的曲线精修项（合并为单次 3ds Max Undo 事务）。"""
        has_amp = self._has_amp_changes()
        has_sh = self._has_shift_changes()
        if not has_amp and not has_sh:
            self.main_win._set_status("所有精修参数均为默认值；拖动幅度/XYZ/平滑或点 ◄ ► 错帧后再点应用。")
            return
        if has_amp and has_sh:
            # 先在 Undo 事务外安全关闭实时预览并卸盾，避免预览护盾拆装混入撤销块
            self.main_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
            try:
                with pymxs.undo(True, "PiaoDai Curve Refine All"):
                    if not self.on_apply_amp_smooth(_wrap_undo=False):
                        return
                    self.on_apply_resample_shift(_wrap_undo=False)
            finally:
                ensure_scene_redraw_enabled(redraw_views=True)
            return
        if has_amp:
            self.on_apply_amp_smooth(_wrap_undo=True)
        elif has_sh:
            self.on_apply_resample_shift(_wrap_undo=True)

    def on_apply_amp_smooth(self, _wrap_undo=True):
        self.refresh_target_banner()
        chains, src = self._resolve_target_chains_nodes()
        if not chains:
            self.main_win._set_status("请先在视口选中要精修的骨骼，或先在顶部绑定飘带链。")
            return False
        if not self._has_amp_changes():
            self.main_win._set_status("幅度/XYZ/平滑均为默认值；若只需抽稀请展开高级设置点「仅抽稀手K」。")
            return False

        sf, ef = self._get_sub_range()
        if ef <= sf + 1:
            self.main_win._set_status("精修区间至少需要跨越 3 帧（例如 F0 ~ F20）。")
            return False

        self.main_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        self.invalidate_live_parent_cache()

        targets = self._collect_active_targets(chains)
        if not targets:
            self.main_win._set_status("没有有效的目标骨骼可供精修。")
            return False
        nodes_only = [nd for nd, *_ in targets]
        if not self.main_win._confirm_anim_layer_before_write("曲线精修", target_nodes=nodes_only):
            return False
        anim_layer_manager.ensure_active_layer_unmuted(nodes_only)

        out_mode = self._current_output_mode()
        node_key_times_map = None
        if out_mode == "keep_keys":
            node_key_times_map = {
                int(nd.inode.handle): get_node_rot_key_times(nd, sf, ef) for nd, *_ in targets
            }
            if not any(node_key_times_map.values()):
                self.main_win._set_status(
                    "保原帧模式：区间 F{}~F{} 内选中骨骼没有任何旋转关键帧，未做修改（零新增键）。".format(sf, ef)
                )
                return False

        before_s = self.main_win._capture_plugin_state(
            include_scene=True, custom_nodes=nodes_only, frame_range=(sf, ef)
        )

        amp_pct = float(self.sl_amp.value())
        rx = float(self.sl_rot_x.value())
        ry = float(self.sl_rot_y.value())
        rz = float(self.sl_rot_z.value())
        tip_gain = float(self.sl_tip_gain.value())
        smooth_v = float(self.sl_smooth.value())

        has_bip = any(is_biped_node(nd) for nd in nodes_only)
        step = 1.0 if (has_bip or out_mode in ("needed_only", "keep_keys")) else self.main_win._current_bake_step()
        frames = build_bake_frame_list(sf, ef, step=step)
        world_rots, local_rots, parent_rots, scales_map = self._sample_targets_transforms(targets, frames)

        use_local = (self.cmb_space.currentData() or "local") == "local"
        src_rots = local_rots if use_local else world_rots
        fin = float(self.spn_fin.value())
        fout = float(self.spn_fout.value())
        iters = int(self.spn_smooth_iters.value())

        refined_map = {}
        for nd, _j, j_ord, n_act, _ph in targets:
            h = int(nd.inode.handle)
            u_j = (float(j_ord) / float(max(1, n_act - 1))) if n_act > 1 else 1.0
            eff_scale = (amp_pct / 100.0) * max(0.0, 1.0 + tip_gain * u_j)
            refined_map[h] = refine_rot_curve_amp_smooth(
                frames,
                src_rots[h],
                amp_scale=eff_scale,
                rot_scale_xyz=(rx, ry, rz),
                axis_in_local=use_local,
                smooth_strength=smooth_v,
                smooth_iters=iters,
                feather_in=fin,
                feather_out=fout,
            )

        if use_local:
            new_world_map = reconstruct_world_rots_from_local(targets, frames, refined_map, parent_rots)
        else:
            new_world_map = refined_map

        sp_cn = "局部" if use_local else "世界"
        if out_mode == "keep_keys":
            n_keys, n_bones, n_skip = self._write_targets_keep_existing_keys(
                targets,
                frames,
                refined_map if use_local else new_world_map,
                node_key_times_map,
                "PiaoDai Curve KeepKeys AmpXYZ",
                is_local=use_local,
                wrap_undo=_wrap_undo,
            )
            skip_tag = " · 跳过 {} 无键骨".format(n_skip) if n_skip > 0 else ""
            out_tag = "保原帧（更新 {} 骨共 {} Key{}，零新增）".format(n_bones, n_keys, skip_tag)
        else:
            needed_only = (out_mode == "needed_only")
            write_idx = self._select_write_indices(frames, chains, targets, refined_map, needed_only)
            n_w = self._write_targets_world_rots(
                targets,
                frames,
                new_world_map,
                scales_map,
                "PiaoDai Curve Amp XYZ Smooth",
                write_indices=write_idx,
                sparse_clean_prs=needed_only,
                wrap_undo=_wrap_undo,
            )
            out_tag = "自动抽帧 {}/{}f".format(n_w, len(frames)) if needed_only else "逐帧 {}f".format(n_w)

        self._reset_amp_controls_silent()
        self.main_win._record_history_step(
            "曲线精修 F{}~F{}".format(sf, ef),
            before_state=before_s,
            include_scene=True,
            custom_nodes=nodes_only,
            frame_range=(sf, ef),
        )
        self.main_win._refresh_detected_keys_banner()
        self.main_win._set_status(
            "幅度/平滑已落键并归零（{} · {} {} 骨 · F{}~F{} · XYZ({:.2f},{:.2f},{:.2f}) · {}）。".format(
                sp_cn, src, len(targets), sf, ef, rx, ry, rz, out_tag
            )
        )
        return True

    def on_apply_resample_shift(self, _wrap_undo=True):
        self.refresh_target_banner()
        chains, src = self._resolve_target_chains_nodes()
        if not chains:
            self.main_win._set_status("请先在视口选中要错帧的骨骼，或先在顶部绑定飘带链。")
            return
        g_shift = float(self.spn_global_shift.value())
        c_shift = float(self.spn_cascade_shift.value())
        if not self._has_shift_changes():
            self.main_win._set_status("整体与逐节错帧均为 0，请先点击 ◄ / ► 设定错帧量。")
            return

        sf, ef = self._get_sub_range()
        if ef <= sf:
            self.main_win._set_status("错帧区间结束帧必须大于开始帧。")
            return

        self.main_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        self.invalidate_live_parent_cache()

        targets = self._collect_active_targets(chains)
        if not targets:
            self.main_win._set_status("没有有效的目标骨骼可供错帧。")
            return
        nodes_only = [nd for nd, *_ in targets]
        if not self.main_win._confirm_anim_layer_before_write("错帧精修", target_nodes=nodes_only):
            return
        anim_layer_manager.ensure_active_layer_unmuted(nodes_only)

        out_mode = self._current_output_mode()
        loop_w = bool(self.chk_loop_wrap.isChecked())

        # ---- 分支 A：保原帧 -> 原生 selectKeys+moveKeys 无损平移 + CS 共用轨道智能分流 ----
        if out_mode == "keep_keys":
            shifts_all = [g_shift + float(j_real) * c_shift for _nd, j_real, *_ in targets]
            snap_sf = sf if loop_w else min(sf, int(math.floor(sf + min(0.0, min(shifts_all)))))
            snap_ef = ef if loop_w else max(ef, int(math.ceil(ef + max(0.0, max(shifts_all)))))
            before_s = self.main_win._capture_plugin_state(
                include_scene=True, custom_nodes=nodes_only, frame_range=(snap_sf, snap_ef)
            )

            direct_moves, resample_keep_targets, used_shared_dedup = partition_keep_key_shift_targets(
                targets, g_shift, c_shift, loop_w, is_biped_node, get_biped_shared_track_key
            )

            # 预先完成重采样备选目标的采样（包含全部 Biped 目标，保证原生移键与重采样写回合并在单次 Undo 中）
            use_local = (self.cmb_space.currentData() or "local") == "local"
            all_bip_targets = [t for t in targets if is_biped_node(t[0])]
            pre_b_frames = None
            pre_ref_b = {}
            pre_b_key_map = {}
            if resample_keep_targets or any(is_biped_node(nd) for nd, _s in direct_moves):
                pre_targets = list({int(t[0].inode.handle): t for t in (list(resample_keep_targets) + all_bip_targets)}.values())
                pre_b_key_map = {int(nd.inode.handle): get_node_rot_key_times(nd, sf, ef) for nd, *_ in pre_targets}
                if any(pre_b_key_map.values()):
                    pre_b_frames = build_bake_frame_list(sf, ef, step=1.0)
                    w_r, l_r, _p_r, _sc = self._sample_targets_transforms(pre_targets, pre_b_frames)
                    src_r = l_r if use_local else w_r
                    fin = 0.0 if loop_w else float(self.spn_fin.value())
                    fout = 0.0 if loop_w else float(self.spn_fout.value())
                    for nd, j_real, *_ in pre_targets:
                        h = int(nd.inode.handle)
                        pre_ref_b[h] = resample_rot_curve_shift(
                            pre_b_frames,
                            src_r[h],
                            shift_frames=(g_shift + float(j_real) * c_shift),
                            loop_wrap=loop_w,
                            feather_in=fin,
                            feather_out=fout,
                        )

            nodes_moved = 0
            keys_moved = 0
            bip_keys_written = 0

            def _exec_keep_shift():
                nonlocal nodes_moved, keys_moved, bip_keys_written
                failed_bip_handles = set()
                for nd, tot_s in direct_moves:
                    cnt = offset_node_rot_keys(nd, tot_s, sf, ef, loop_wrap=loop_w)
                    if cnt > 0:
                        nodes_moved += 1
                        keys_moved += cnt
                    elif is_biped_node(nd):
                        failed_bip_handles.add(int(nd.inode.handle))

                eff_resample = list(resample_keep_targets)
                if failed_bip_handles:
                    existing_r_h = {int(t[0].inode.handle) for t in eff_resample}
                    failed_tkeys = {
                        get_biped_shared_track_key(t[0]) or ("bip_h_" + str(int(t[0].inode.handle)))
                        for t in targets
                        if int(t[0].inode.handle) in failed_bip_handles
                    }
                    for t in targets:
                        if is_biped_node(t[0]):
                            tk = get_biped_shared_track_key(t[0]) or ("bip_h_" + str(int(t[0].inode.handle)))
                            if tk in failed_tkeys and int(t[0].inode.handle) not in existing_r_h:
                                eff_resample.append(t)
                                existing_r_h.add(int(t[0].inode.handle))

                if eff_resample and pre_b_frames is not None:
                    bw, bn, _bsk = self._write_targets_keep_existing_keys(
                        eff_resample,
                        pre_b_frames,
                        pre_ref_b,
                        pre_b_key_map,
                        "PiaoDai Biped KeepKeys Shift",
                        is_local=use_local,
                        wrap_undo=False,
                    )
                    bip_keys_written = bw
                    nodes_moved += bn
                    keys_moved += bw

            if _wrap_undo:
                with safe_redraw_off(), pymxs.undo(True, "PiaoDai KeepKeys Shift"):
                    _exec_keep_shift()
            else:
                with safe_redraw_off():
                    _exec_keep_shift()
            ensure_scene_redraw_enabled(redraw_views=True)

            self._reset_shift_controls_silent()
            self.main_win._record_history_step(
                "保原帧错帧 F{}~F{}".format(sf, ef),
                before_state=before_s,
                include_scene=True,
                custom_nodes=nodes_only,
                frame_range=(snap_sf, snap_ef),
            )
            self.main_win._refresh_detected_keys_banner()
            if keys_moved > 0:
                loop_tag = " · 循环" if loop_w else ""
                if bip_keys_written > 0:
                    extra_note = "（CS 共用红点已按原红点改角度 {}K；如需补过渡帧请切「自动抽帧」）".format(bip_keys_written)
                elif used_shared_dedup:
                    extra_note = "（已识别 CS 共用轨道整体无损平移）"
                else:
                    extra_note = "（原生平移，保留原手柄切线）"
                self.main_win._set_status(
                    "保原帧错帧完成并归零（{} · 整体 {:+.1f}f · 阶梯 {:+.2f}f{} · 处理 {} Key{}）。".format(
                        src, g_shift, c_shift, loop_tag, keys_moved, extra_note
                    )
                )
            else:
                self.main_win._set_status("区间 F{}~F{} 内未检测到旋转关键帧（未新增任何键）。".format(sf, ef))
            return

        # ---- 分支 B：自动抽帧 / 逐帧 -> 3D 重采样错帧 ----
        before_s = self.main_win._capture_plugin_state(
            include_scene=True, custom_nodes=nodes_only, frame_range=(sf, ef)
        )

        needed_only = (out_mode == "needed_only")
        has_bip = any(is_biped_node(nd) for nd in nodes_only)
        step = 1.0 if (has_bip or needed_only) else self.main_win._current_bake_step()
        frames = build_bake_frame_list(sf, ef, step=step)
        world_rots, local_rots, parent_rots, scales_map = self._sample_targets_transforms(targets, frames)

        use_local = (self.cmb_space.currentData() or "local") == "local"
        src_rots = local_rots if use_local else world_rots
        fin = 0.0 if loop_w else float(self.spn_fin.value())
        fout = 0.0 if loop_w else float(self.spn_fout.value())

        refined_map = {}
        for nd, j_real, _j_ord, _n_act, _ph in targets:
            h = int(nd.inode.handle)
            tot_shift = g_shift + float(j_real) * c_shift
            refined_map[h] = resample_rot_curve_shift(
                frames,
                src_rots[h],
                shift_frames=tot_shift,
                loop_wrap=loop_w,
                feather_in=fin,
                feather_out=fout,
            )

        if use_local:
            new_world_map = reconstruct_world_rots_from_local(targets, frames, refined_map, parent_rots)
        else:
            new_world_map = refined_map

        write_idx = self._select_write_indices(frames, chains, targets, refined_map, needed_only)
        n_w = self._write_targets_world_rots(
            targets,
            frames,
            new_world_map,
            scales_map,
            "PiaoDai Resample Shift",
            write_indices=write_idx,
            sparse_clean_prs=needed_only,
            wrap_undo=_wrap_undo,
        )
        self._reset_shift_controls_silent()
        self.main_win._record_history_step(
            "重采样错帧 F{}~F{}".format(sf, ef),
            before_state=before_s,
            include_scene=True,
            custom_nodes=nodes_only,
            frame_range=(sf, ef),
        )
        self.main_win._refresh_detected_keys_banner()
        sp_cn = "局部" if use_local else "世界"
        loop_tag = " · 循环" if loop_w else ""
        out_tag = "自动抽帧 {}/{}f".format(n_w, len(frames)) if needed_only else "逐帧 {}f".format(n_w)
        self.main_win._set_status(
            "错帧完成并归零（{} · {} {} 骨 · F{}~F{} · 整体 {:+.1f}f · 阶梯 {:+.2f}f{} · {}）。".format(
                sp_cn, src, len(targets), sf, ef, g_shift, c_shift, loop_tag, out_tag
            )
        )

    def on_decimate_to_sparse(self):
        self.refresh_target_banner()
        chains, src = self._resolve_target_chains_nodes()
        if not chains:
            self.main_win._set_status("请先在视口选中要抽稀的骨骼，或先在顶部绑定飘带链。")
            return
        sf, ef = self._get_sub_range()
        if ef <= sf + 1:
            self.main_win._set_status("抽稀区间至少需要跨越 3 帧。")
            return

        self.main_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        self.invalidate_live_parent_cache()
        raw_targets = self._collect_active_targets(chains)
        targets = [t for t in raw_targets if not is_biped_node(t[0])]
        if not targets:
            self.main_win._set_status("满帧抽稀仅支持普通 PRS Bone / FK 控制器（Biped 轨道不支持按需删键）。")
            return
        nodes_only = [nd for nd, *_ in targets]
        if not self.main_win._confirm_anim_layer_before_write("满帧抽稀", target_nodes=nodes_only):
            return
        anim_layer_manager.ensure_active_layer_unmuted(nodes_only)

        before_s = self.main_win._capture_plugin_state(
            include_scene=True, custom_nodes=nodes_only, frame_range=(sf, ef)
        )

        frames = build_bake_frame_list(sf, ef, step=1.0)
        world_rots, local_rots, _parent_rots, scales_map = self._sample_targets_transforms(targets, frames)
        write_idx = self._select_write_indices(frames, chains, targets, local_rots, needed_only=True)
        n_w = self._write_targets_world_rots(
            targets,
            frames,
            world_rots,
            scales_map,
            "PiaoDai Decimate Curve",
            write_indices=write_idx,
            sparse_clean_prs=True,
        )
        self.main_win._record_history_step(
            "满帧抽稀 F{}~F{}".format(sf, ef),
            before_state=before_s,
            include_scene=True,
            custom_nodes=nodes_only,
            frame_range=(sf, ef),
        )
        self.main_win._refresh_detected_keys_banner()
        self.main_win._set_status(
            "全链 3D 抽稀完成（{} {} 骨 · F{}~F{} · 保留 {}/{} 关键帧并设平滑切线）。".format(
                src, len(targets), sf, ef, n_w, len(frames)
            )
        )

    # ---- ③ 快速中间帧 (Breakdown · Bone / Biped 通用) ----
    def _build_breakdown_cache_at_current_frame(self):
        """在当前时间轴帧收集所有目标骨骼的前/后相邻关键帧局部旋转，供拖拽预览或一键写入使用。"""
        chains, _src = self._resolve_target_chains_nodes()
        if not chains:
            self.main_win._set_status("快速中间帧：请先在视口选中骨骼或在顶部绑定飘带链。")
            return None
        targets = _order_targets_parent_first(self._collect_active_targets(chains))
        if not targets:
            self.main_win._set_status("快速中间帧：没有可操作的目标骨骼。")
            return None
        self.main_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)

        _cf_raw = float(rt.currentTime.frame)
        cur_f = int(round(_cf_raw)) if abs(_cf_raw - round(_cf_raw)) < 1e-4 else round(_cf_raw, 4)
        sf_sub, ef_sub = self._get_sub_range()
        try:
            ar_s = float(rt.animationRange.start.frame)
            ar_e = float(rt.animationRange.end.frame)
        except Exception:
            ar_s, ar_e = float(sf_sub), float(ef_sub)
        scan_s = min(float(sf_sub), ar_s, float(cur_f) - 1.0)
        scan_e = max(float(ef_sub), ar_e, float(cur_f) + 1.0)

        entries = []
        sample_frames = {cur_f}
        for nd, *_ in targets:
            if not is_valid_node(nd):
                continue
            k_times = get_node_rot_key_times(nd, scan_s, scan_e)
            prev_k = None
            next_k = None
            for kt in k_times:
                if kt < float(cur_f) - 1e-4:
                    prev_k = kt
                elif kt > float(cur_f) + 1e-4:
                    next_k = kt
                    break
            if prev_k is not None and next_k is not None:
                entries.append((nd, prev_k, next_k))
                sample_frames.add(prev_k)
                sample_frames.add(next_k)

        if not entries:
            self.main_win._set_status(
                "当前帧 F{} 前后缺少相邻关键帧，请把时间轴停在两个关键帧红点之间再调中间帧。".format(cur_f)
            )
            return None

        eye_m = m_eye()
        sampled = {}
        with safe_redraw_off():
            for f_val in sorted(sample_frames):
                f_map = {}
                with pymxs.attime(f_val):
                    for nd, _pk, _nk in entries:
                        h = int(nd.inode.handle)
                        if h in f_map:
                            continue
                        r_w, sc, _p = get_matrix_components(nd.transform)
                        p_nd = None
                        try:
                            p_nd = nd.parent
                        except Exception:
                            p_nd = None
                        if p_nd is not None and is_valid_node(p_nd):
                            r_p, _ps, _pp = get_matrix_components(p_nd.transform)
                        else:
                            r_p = eye_m
                        r_l = m_mul(r_w, m_transpose(r_p))
                        f_map[h] = (r_w, r_l, r_p, sc)
                sampled[f_val] = f_map

        items = []
        for nd, pk, nk in entries:
            h = int(nd.inode.handle)
            orig_w, orig_l, cur_p, cur_sc = sampled[cur_f][h]
            _pw, prev_l, _pp, _psc = sampled[pk][h]
            _nw, next_l, _np, _nsc = sampled[nk][h]
            items.append({
                "node": nd,
                "handle": h,
                "is_biped": is_biped_node(nd),
                "prev_f": pk,
                "next_f": nk,
                "prev_l": prev_l,
                "next_l": next_l,
                "orig_w": orig_w,
                "orig_l": orig_l,
                "cur_p": cur_p,
                "cur_sc": cur_sc,
            })
        return {"cur_f": cur_f, "items": items}

    def _apply_breakdown_cache_pose(self, cache, pct, set_key=False, use_orig=False):
        if not cache or not cache.get("items"):
            return
        t = float(pct) / 100.0
        eye_m = m_eye()
        written_world = {}
        for it in cache["items"]:
            nd = it["node"]
            if not is_valid_node(nd):
                continue
            h = it["handle"]
            if use_orig:
                rot_w = it["orig_w"]
            else:
                p_rot = it["cur_p"]
                try:
                    p_nd = nd.parent
                    if p_nd is not None and is_valid_node(p_nd):
                        ph = int(p_nd.inode.handle)
                        if ph in written_world:
                            p_rot = written_world[ph]
                except Exception:
                    pass
                rot_l = _slerp_extrap_frame(it["prev_l"], it["next_l"], t)
                rot_w = m_mul(rot_l, p_rot) if p_rot is not eye_m else rot_l
            written_world[h] = rot_w
            sc_3 = it["cur_sc"]
            if it["is_biped"]:
                tm = build_max_matrix3(rot_w, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                if set_key:
                    with safe_animate(True):
                        rt.biped.setTransform(nd, rt.Name("rotation"), tm.rotationPart, True)
                else:
                    with safe_animate(False):
                        rt.biped.setTransform(nd, rt.Name("rotation"), tm.rotationPart, False)
            else:
                if not apply_prs_world_rot_only(nd, rot_w, scale_3=sc_3, set_key=set_key):
                    cur_tm = nd.transform
                    cur_pos = (float(cur_tm.row4.x), float(cur_tm.row4.y), float(cur_tm.row4.z))
                    with safe_animate(set_key):
                        nd.transform = build_max_matrix3(rot_w, sc_3, cur_pos)

    def _on_breakdown_slider_pressed(self):
        self._bd_drag_cache = self._build_breakdown_cache_at_current_frame()
        if self._bd_drag_cache is not None:
            pct = int(self.sld_bk_bd.value())
            self.lbl_bk_bd_val.setText("{}%".format(pct))
            with safe_redraw_off(), pymxs.undo(False):
                self._apply_breakdown_cache_pose(self._bd_drag_cache, pct, set_key=False)
            rt.redrawViews()

    def _on_breakdown_slider_changed(self, val):
        pct = int(val)
        self.lbl_bk_bd_val.setText("{}%".format(pct))
        if self._bd_drag_cache is not None:
            with safe_redraw_off(), pymxs.undo(False):
                self._apply_breakdown_cache_pose(self._bd_drag_cache, pct, set_key=False)
            rt.redrawViews()

    def _on_breakdown_slider_released(self):
        cache = self._bd_drag_cache
        self._bd_drag_cache = None
        if cache is None:
            return
        pct = int(self.sld_bk_bd.value())
        prs_nodes = [it["node"] for it in cache["items"] if (not it["is_biped"]) and is_valid_node(it["node"])]
        with safe_redraw_off(), pymxs.undo(False):
            self._apply_breakdown_cache_pose(cache, pct, set_key=False, use_orig=True)
        if prs_nodes and not self.main_win._confirm_anim_layer_before_write("快速中间帧", target_nodes=prs_nodes):
            rt.redrawViews()
            return
        with safe_redraw_off(), pymxs.undo(True, "PiaoDai Breakdown {}%".format(pct)):
            self._apply_breakdown_cache_pose(cache, pct, set_key=True)
        rt.redrawViews()
        self.main_win._set_status(
            "快速中间帧已写入 F{}（比例 {}%，共 {} 根骨骼，支持 Ctrl+Z）。".format(
                cache["cur_f"], pct, len(cache["items"])
            )
        )

    def on_apply_breakdown_pct(self, pct):
        pct_i = max(-20, min(120, int(round(float(pct)))))
        self.sld_bk_bd.blockSignals(True)
        self.sld_bk_bd.setValue(pct_i)
        self.sld_bk_bd.blockSignals(False)
        self.lbl_bk_bd_val.setText("{}%".format(pct_i))
        cache = self._build_breakdown_cache_at_current_frame()
        if cache is None:
            return
        prs_nodes = [it["node"] for it in cache["items"] if (not it["is_biped"]) and is_valid_node(it["node"])]
        if prs_nodes and not self.main_win._confirm_anim_layer_before_write("快速中间帧", target_nodes=prs_nodes):
            return
        with safe_redraw_off(), pymxs.undo(True, "PiaoDai Breakdown {}%".format(pct_i)):
            self._apply_breakdown_cache_pose(cache, pct_i, set_key=True)
        rt.redrawViews()
        self.main_win._set_status(
            "快速中间帧已写入 F{}（比例 {}%，共 {} 根骨骼，支持 Ctrl+Z）。".format(
                cache["cur_f"], pct_i, len(cache["items"])
            )
        )
