# -*- coding: utf-8 -*-
"""飘带插件 · 姿态与动画库核心模块 (v2.5.4)。
支持：
- 静态姿态与动画片段（Studio Library 风格缩略图）
- 动画片段「仅原始关键帧 (按单骨独立扫帧不串帧 + PRS 切线保留)」与「逐帧采样 (可选导入时极值抽稀)」双模式
- 左右骨骼命名自动镜像映射 (_L/_R, .L/.R, L_/R_, Left/Right, Biped L/R)
- 混合滑块实时交互预览与时间倍速缩放
"""

import math
import re
from pathlib import Path
from pymxs import runtime as rt
import pymxs

from .math_core import m_mul, m_slerp_approx, m_transpose, v_lerp
from .max_rig_adapter import (
    apply_prs_world_rot_only,
    build_max_matrix3,
    get_matrix_components,
    get_node_rot_key_times,
    is_biped_node,
    is_valid_node,
    safe_animate,
    safe_redraw_off,
    unwrap_prs_euler_range,
)


def _mirror_matrix_rot(rot_3x3, axis):
    """沿世界 X/Y/Z 对称面镜像 3x3 旋转矩阵，翻转副轴恢复严格右手正交系 (det = +1.0)，杜绝 180° 炸骨。"""
    if axis == "x":
        n = (1.0, 0.0, 0.0)
    elif axis == "y":
        n = (0.0, 1.0, 0.0)
    elif axis == "z":
        n = (0.0, 0.0, 1.0)
    else:
        return rot_3x3
    r0 = _normalize3(_reflect_vec_across_normal(rot_3x3[0], n), (1.0, 0.0, 0.0))
    r2 = _normalize3(_reflect_vec_across_normal(rot_3x3[2], n), (0.0, 0.0, 1.0))
    r1 = _normalize3((r2[1] * r0[2] - r2[2] * r0[1], r2[2] * r0[0] - r2[0] * r0[2], r2[0] * r0[1] - r2[1] * r0[0]), (0.0, 1.0, 0.0))
    r2 = _normalize3((r0[1] * r1[2] - r0[2] * r1[1], r0[2] * r1[0] - r0[0] * r1[2], r0[0] * r1[1] - r0[1] * r1[0]), (0.0, 0.0, 1.0))
    return (r0, r1, r2)


def _mirror_point(pt, axis):
    if axis == "x":
        return (-pt[0], pt[1], pt[2])
    if axis == "y":
        return (pt[0], -pt[1], pt[2])
    if axis == "z":
        return (pt[0], pt[1], -pt[2])
    return pt


def _normalize3(v, fallback=(1.0, 0.0, 0.0)):
    L = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if L < 1e-8:
        return fallback
    return (v[0] / L, v[1] / L, v[2] / L)


def _reflect_vec_across_normal(v, n):
    d = 2.0 * (v[0] * n[0] + v[1] * n[1] + v[2] * n[2])
    return (v[0] - d * n[0], v[1] - d * n[1], v[2] - d * n[2])


def mirror_rot_and_pos_about_plane(rot_3x3, pos_3, plane_origin, plane_normal):
    """围绕任意对称平面 (plane_origin, plane_normal) 镜像 3D 位置与 3x3 旋转矩阵（保持右手系 det=+1）。
    翻转副轴 Y (r1) 恢复右手系，同时严格保持 3ds Max Bone/Biped 骨长主轴 (+X) 与飘带/世界竖轴 (+Z) 指向准确镜像。
    """
    n = _normalize3(plane_normal, (1.0, 0.0, 0.0))
    rel = (pos_3[0] - plane_origin[0], pos_3[1] - plane_origin[1], pos_3[2] - plane_origin[2])
    rel_m = _reflect_vec_across_normal(rel, n)
    out_pos = (plane_origin[0] + rel_m[0], plane_origin[1] + rel_m[1], plane_origin[2] + rel_m[2])
    r0 = _normalize3(_reflect_vec_across_normal(rot_3x3[0], n), (1.0, 0.0, 0.0))
    r2 = _normalize3(_reflect_vec_across_normal(rot_3x3[2], n), (0.0, 0.0, 1.0))
    # r0 x r1 = r2 -> r1 = r2 x r0 (等价于翻转反射后的 r1，同时保证严格正交且 det = +1)
    r1 = _normalize3((r2[1] * r0[2] - r2[2] * r0[1], r2[2] * r0[0] - r2[0] * r0[2], r2[0] * r0[1] - r2[1] * r0[0]), (0.0, 1.0, 0.0))
    r2 = _normalize3((r0[1] * r1[2] - r0[2] * r1[1], r0[2] * r1[0] - r0[0] * r1[2], r0[0] * r1[1] - r0[1] * r1[0]), (0.0, 0.0, 1.0))
    return (r0, r1, r2), out_pos


def find_character_mirror_plane(target_nodes=None):
    """自动寻找角色质心 (Biped COM) 或最顶层 Root 骨骼的对称平面 (origin, right_normal)。"""
    candidates = [n for n in (target_nodes or []) if is_valid_node(n)]
    com_node = None
    for n in candidates:
        cur = n
        depth = 0
        while cur is not None and is_valid_node(cur) and depth < 32:
            try:
                if str(rt.classOf(cur.controller)) == "Vertical_Horizontal_Turn":
                    com_node = cur
                    break
            except Exception:
                pass
            p = cur.parent
            if p is None or not is_valid_node(p):
                if com_node is None:
                    com_node = cur
                break
            cur = p
            depth += 1
        if com_node is not None:
            try:
                if str(rt.classOf(com_node.controller)) == "Vertical_Horizontal_Turn":
                    break
            except Exception:
                pass
    if com_node is None or not is_valid_node(com_node):
        return (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)
    try:
        rot, _sc, pos = get_matrix_components(com_node.transform)
        best_n = (rot[0][0], rot[0][1], 0.0)
        if math.hypot(best_n[0], best_n[1]) < 0.25:
            best_n = (rot[1][0], rot[1][1], 0.0)
        return pos, _normalize3(best_n, (1.0, 0.0, 0.0))
    except Exception:
        return (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)


_MIRROR_NAME_PATTERNS = (
    (re.compile(r"(\s)L(\s)"), r"\1R\2", re.compile(r"(\s)R(\s)"), r"\1L\2"),
    (re.compile(r"Left"), "Right", re.compile(r"Right"), "Left"),
    (re.compile(r"LEFT"), "RIGHT", re.compile(r"RIGHT"), "LEFT"),
    (re.compile(r"left"), "right", re.compile(r"right"), "left"),
    (re.compile(r"([._-])L(\d*)$"), r"\1R\2", re.compile(r"([._-])R(\d*)$"), r"\1L\2"),
    (re.compile(r"([._-])l(\d*)$"), r"\1r\2", re.compile(r"([._-])r(\d*)$"), r"\1l\2"),
    (re.compile(r"([._-])L([._-])"), r"\1R\2", re.compile(r"([._-])R([._-])"), r"\1L\2"),
    (re.compile(r"([._-])l([._-])"), r"\1r\2", re.compile(r"([._-])r([._-])"), r"\1l\2"),
    (re.compile(r"^L([._-])"), r"R\1", re.compile(r"^R([._-])"), r"L\1"),
    (re.compile(r"^l([._-])"), r"r\1", re.compile(r"^r([._-])"), r"l\1"),
)


def map_mirror_node_name(name):
    """将常见左右对称骨骼名互转（如 Skirt_L_01 <-> Skirt_R_01, Bip001 L Forearm <-> Bip001 R Forearm）。"""
    s = str(name or "")
    if not s:
        return s
    for pat_l, rep_r, pat_r, rep_l in _MIRROR_NAME_PATTERNS:
        if pat_l.search(s):
            return pat_l.sub(rep_r, s, count=1)
        if pat_r.search(s):
            return pat_r.sub(rep_l, s, count=1)
    return s


def capture_viewport_thumbnail(save_path, size=(160, 120)):
    """抓取当前 3ds Max 激活视口画面并裁切缩放为 4:3 PNG 缩略图（失败静默返回 False）。"""
    try:
        save_p = Path(save_path)
        save_p.parent.mkdir(parents=True, exist_ok=True)
        dib = rt.gw.getViewportDib()
        if dib is None:
            return False
        tmp_p = save_p.with_suffix(".tmp.png")
        dib.filename = str(tmp_p)
        try:
            rt.save(dib)
        finally:
            try:
                rt.close(dib)
            except Exception:
                pass
        if not tmp_p.is_file():
            return False
        try:
            from .qt_compat import QtCore, QtGui
            img = QtGui.QImage(str(tmp_p))
            if not img.isNull():
                tw, th = int(size[0]), int(size[1])
                scaled = img.scaled(tw, th, QtCore.Qt.KeepAspectRatioByExpanding, QtCore.Qt.SmoothTransformation)
                ox = max(0, (scaled.width() - tw) // 2)
                oy = max(0, (scaled.height() - th) // 2)
                cropped = scaled.copy(ox, oy, min(tw, scaled.width()), min(th, scaled.height()))
                ok = cropped.save(str(save_p), "PNG")
                try:
                    tmp_p.unlink()
                except OSError:
                    pass
                return bool(ok and save_p.is_file())
        except Exception:
            pass
        try:
            if save_p.is_file():
                save_p.unlink()
            tmp_p.replace(save_p)
            return save_p.is_file()
        except OSError:
            return False
    except Exception:
        return False


def _capture_single_node_item(n):
    tm = n.transform
    w_rot, w_scale, w_pos = get_matrix_components(tm)
    is_bip = is_biped_node(n)
    bip_q = None
    if is_bip:
        try:
            bip_q = rt.biped.getTransform(n, rt.Name("rotation"))
        except Exception:
            bip_q = None

    if n.parent is not None and is_valid_node(n.parent):
        p_rot, _p_sc, p_pos = get_matrix_components(n.parent.transform)
        l_rot = m_mul(w_rot, m_transpose(p_rot))
        dp = (w_pos[0] - p_pos[0], w_pos[1] - p_pos[1], w_pos[2] - p_pos[2])
        l_pos = (
            dp[0] * p_rot[0][0] + dp[1] * p_rot[0][1] + dp[2] * p_rot[0][2],
            dp[0] * p_rot[1][0] + dp[1] * p_rot[1][1] + dp[2] * p_rot[1][2],
            dp[0] * p_rot[2][0] + dp[1] * p_rot[2][1] + dp[2] * p_rot[2][2],
        )
    else:
        l_rot = w_rot
        l_pos = w_pos

    return {
        "name": str(n.name),
        "handle": int(n.inode.handle),
        "is_biped": is_bip,
        "world_rot": w_rot,
        "world_pos": w_pos,
        "world_scale": w_scale,
        "local_rot": l_rot,
        "local_pos": l_pos,
        "bip_quat": bip_q,
    }


def _capture_items_at_current_time(ordered_nodes):
    items = []
    for n in ordered_nodes:
        if not is_valid_node(n):
            continue
        items.append(_capture_single_node_item(n))
    return items


_MXS_POSE_KEY_OPS_READY = False

_MXS_POSE_KEY_OPS_SCRIPT = r"""
fn g_pd_pp_resolve_track_ctrl nd kind =
(
    if not (isValidNode nd) do return undefined
    try (
        local ctrl = if kind == "rot" then nd.rotation.controller else nd.position.controller
        if ctrl == undefined do return undefined
        for depth = 1 to 8 do (
            if ctrl == undefined do exit
            local c = classOf ctrl
            if c == Rotation_Layer or c == Position_Layer then (
                local actLocal = try (ctrl.active) catch (0)
                local locIdx = 0
                if actLocal >= 1 and actLocal <= ctrl.count then (
                    locIdx = actLocal
                ) else (
                    local arr = #(nd)
                    local actIds = try (AnimLayerManager.getActiveLayersNodes arr) catch (undefined)
                    if actIds != undefined and actIds.count > 0 do (
                        local actNm = try (AnimLayerManager.getLayerName actIds[1]) catch ("")
                        if actNm != "" do (
                            for k = ctrl.count to 1 by -1 do (
                                if (try (ctrl.getLayerName k) catch ("")) == actNm do (locIdx = k; exit)
                            )
                        )
                        if locIdx == 0 do (
                            local lyrIds = try (AnimLayerManager.getNodesLayers arr) catch (undefined)
                            if lyrIds != undefined do locIdx = findItem lyrIds actIds[1]
                        )
                    )
                )
                if locIdx >= 1 and locIdx <= ctrl.count then (
                    ctrl = ctrl[locIdx].controller
                ) else exit
            ) else if c == Rotation_List or c == Position_List then (
                local act = try (ctrl.active) catch (0)
                if act >= 1 and act <= ctrl.count then (
                    ctrl = ctrl[act].controller
                ) else exit
            ) else exit
        )
        return ctrl
    ) catch (
        return undefined
    )
)

fn g_pd_pp_collect_sub_keys_tangs sc tag sf ef outTimes outTags outIns outOuts =
(
    if sc == undefined do return ok
    local nk = try (numKeys sc) catch (0)
    for k = 1 to nk do (
        try (
            local tf = ((getKeyTime sc k).frame as float)
            if tf >= (sf - 1e-4) and tf <= (ef + 1e-4) do (
                local ko = sc.keys[k]
                local inT = try ((ko.inTangentType as string)) catch ("auto")
                local outT = try ((ko.outTangentType as string)) catch ("auto")
                append outTimes tf
                append outTags tag
                append outIns inT
                append outOuts outT
            )
        ) catch ()
    )
)

fn g_pd_pp_scan_node_keys_tangents nd sf ef =
(
    local outTimes = #()
    local outTags = #()
    local outIns = #()
    local outOuts = #()
    if not (isValidNode nd) do return #(outTimes, outTags, outIns, outOuts)
    try (
        local rc = g_pd_pp_resolve_track_ctrl nd "rot"
        if rc != undefined do (
            local rCls = classOf rc
            if rCls == Euler_XYZ or rCls == Local_Euler_XYZ then (
                g_pd_pp_collect_sub_keys_tangs (try ((getSubAnim rc 1).controller) catch (undefined)) "rot_x" sf ef outTimes outTags outIns outOuts
                g_pd_pp_collect_sub_keys_tangs (try ((getSubAnim rc 2).controller) catch (undefined)) "rot_y" sf ef outTimes outTags outIns outOuts
                g_pd_pp_collect_sub_keys_tangs (try ((getSubAnim rc 3).controller) catch (undefined)) "rot_z" sf ef outTimes outTags outIns outOuts
            ) else (
                g_pd_pp_collect_sub_keys_tangs rc "rot" sf ef outTimes outTags outIns outOuts
            )
        )
        local pc = g_pd_pp_resolve_track_ctrl nd "pos"
        if pc != undefined do (
            if (classOf pc) == Position_XYZ then (
                g_pd_pp_collect_sub_keys_tangs pc.x_position.controller "pos_x" sf ef outTimes outTags outIns outOuts
                g_pd_pp_collect_sub_keys_tangs pc.y_position.controller "pos_y" sf ef outTimes outTags outIns outOuts
                g_pd_pp_collect_sub_keys_tangs pc.z_position.controller "pos_z" sf ef outTimes outTags outIns outOuts
            ) else (
                g_pd_pp_collect_sub_keys_tangs pc "pos" sf ef outTimes outTags outIns outOuts
            )
        )
    ) catch ()
    return #(outTimes, outTags, outIns, outOuts)
)

fn g_pd_pp_apply_sub_tangent sc frameFloat inStr outStr =
(
    if sc == undefined do return false
    try (
        local idx = getKeyIndex sc ((frameFloat as float) as time)
        if idx >= 1 do (
            local ko = sc.keys[idx]
            try (ko.inTangentType = (inStr as name)) catch ()
            try (ko.outTangentType = (outStr as name)) catch ()
            return true
        )
    ) catch ()
    return false
)

fn g_pd_pp_apply_key_tangents nd frameFloat tagArr inArr outArr =
(
    if not (isValidNode nd) or tagArr == undefined or tagArr.count == 0 do return 0
    local applied = 0
    try (
        local rc = g_pd_pp_resolve_track_ctrl nd "rot"
        local pc = g_pd_pp_resolve_track_ctrl nd "pos"
        local rIsEuler = (rc != undefined and ((classOf rc) == Euler_XYZ or (classOf rc) == Local_Euler_XYZ))
        local pIsXyz = (pc != undefined and (classOf pc) == Position_XYZ)
        for i = 1 to tagArr.count do (
            local tg = tagArr[i] as string
            local inS = inArr[i] as string
            local outS = outArr[i] as string
            local sc = undefined
            if tg == "rot_x" and rIsEuler then sc = try ((getSubAnim rc 1).controller) catch (undefined)
            else if tg == "rot_y" and rIsEuler then sc = try ((getSubAnim rc 2).controller) catch (undefined)
            else if tg == "rot_z" and rIsEuler then sc = try ((getSubAnim rc 3).controller) catch (undefined)
            else if tg == "rot" then sc = rc
            else if tg == "pos_x" and pIsXyz then sc = pc.x_position.controller
            else if tg == "pos_y" and pIsXyz then sc = pc.y_position.controller
            else if tg == "pos_z" and pIsXyz then sc = pc.z_position.controller
            else if tg == "pos" then sc = pc
            if sc != undefined and (g_pd_pp_apply_sub_tangent sc frameFloat inS outS) do applied += 1
        )
    ) catch ()
    return applied
)
"""


def _ensure_mxs_pose_key_ops():
    global _MXS_POSE_KEY_OPS_READY
    if _MXS_POSE_KEY_OPS_READY:
        return True
    try:
        rt.execute(_MXS_POSE_KEY_OPS_SCRIPT)
        if not hasattr(rt, "g_pd_pp_scan_node_keys_tangents") or not hasattr(rt, "g_pd_pp_apply_key_tangents"):
            raise RuntimeError("动作库关键帧与切线 MAXScript 全局函数未成功注册")
        _MXS_POSE_KEY_OPS_READY = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化动作库关键帧 MAXScript 失败:", exc)
        return False


def _scan_node_key_times_and_tangents(node, start_f, end_f):
    sf, ef = float(start_f), float(end_f)
    times_map = {}
    if is_biped_node(node):
        for tf in get_node_rot_key_times(node, sf, ef):
            rk = round(float(tf), 4)
            times_map.setdefault(rk, {"t": rk, "tangents": {}})
        return [times_map[k] for k in sorted(times_map.keys())]

    if not _ensure_mxs_pose_key_ops():
        return []
    try:
        res = rt.g_pd_pp_scan_node_keys_tangents(node, sf, ef)
        if res is not None and len(res) >= 4:
            t_arr = list(res[0])
            tag_arr = list(res[1])
            in_arr = list(res[2])
            out_arr = list(res[3])
            for tf, tg, in_s, out_s in zip(t_arr, tag_arr, in_arr, out_arr):
                rk = round(float(tf), 4)
                ent = times_map.setdefault(rk, {"t": rk, "tangents": {}})
                ent["tangents"][str(tg)] = (str(in_s).lstrip("#"), str(out_s).lstrip("#"))
    except Exception:
        pass
    return [times_map[k] for k in sorted(times_map.keys())]


def _apply_node_key_tangents(node, frame_t, tangents_dict):
    if not tangents_dict or is_biped_node(node) or not _ensure_mxs_pose_key_ops():
        return
    tags, ins, outs = [], [], []
    for tag, pair in tangents_dict.items():
        if pair and len(pair) == 2:
            tags.append(str(tag))
            ins.append(str(pair[0]).lstrip("#"))
            outs.append(str(pair[1]).lstrip("#"))
    if not tags:
        return
    try:
        rt.g_pd_pp_apply_key_tangents(node, float(frame_t), rt.Array(*tags), rt.Array(*ins), rt.Array(*outs))
    except Exception:
        pass


def capture_pose_snapshot(nodes):
    valid = [n for n in nodes if is_valid_node(n)]
    if not valid:
        return None
    items = _capture_items_at_current_time(valid)
    return {
        "kind": "pose",
        "frame": int(round(float(rt.currentTime.frame))),
        "count": len(items),
        "items": items,
    }


def capture_anim_clip(nodes, start_f, end_f, step=1.0, key_mode="original"):
    """抓取一组骨骼/控制器在 [start_f, end_f] 的动画片段。
    - key_mode="original"（默认）：按单骨独立扫描真实原始关键帧并记录 PRS 切线，绝不串帧打满曲线。
    - key_mode="frame"：按步长 step 等距逐帧采样。
    """
    from .wave_follow_solver import build_bake_frame_list

    valid = [n for n in nodes if is_valid_node(n)]
    if not valid:
        return None
    sf, ef = float(start_f), float(end_f)
    if ef < sf:
        sf, ef = ef, sf
    st = max(0.05, float(step))
    mode = "original" if str(key_mode or "original") == "original" else "frame"

    cur_t = rt.currentTime
    if mode == "original":
        per_node_keys = []
        unique_times = {round(sf, 4)}
        total_orig_keys = 0
        for n in valid:
            k_list = _scan_node_key_times_and_tangents(n, sf, ef)
            if not k_list:
                k_list = [{"t": round(sf, 4), "tangents": {}}]
                if abs(ef - sf) > 1e-4:
                    k_list.append({"t": round(ef, 4), "tangents": {}})
            per_node_keys.append(k_list)
            total_orig_keys += len(k_list)
            for ke in k_list:
                unique_times.add(ke["t"])

        need_nodes_by_t = {}
        for ni, k_list in enumerate(per_node_keys):
            for ke in k_list:
                need_nodes_by_t.setdefault(ke["t"], []).append((ni, ke["tangents"]))

        tracks_data = [
            {"name": str(n.name), "handle": int(n.inode.handle), "is_biped": is_biped_node(n), "keys": []}
            for n in valid
        ]
        first_items = []
        with safe_redraw_off():
            with pymxs.attime(sf):
                first_items = _capture_items_at_current_time(valid)
            for t_val in sorted(need_nodes_by_t.keys()):
                with pymxs.attime(t_val):
                    for ni, tangs in need_nodes_by_t[t_val]:
                        nd = valid[ni]
                        if not is_valid_node(nd):
                            continue
                        it = _capture_single_node_item(nd)
                        it["offset"] = round(float(t_val) - sf, 4)
                        if tangs:
                            it["tangents"] = tangs
                        tracks_data[ni]["keys"].append(it)
        rt.sliderTime = cur_t
        if not first_items:
            return None
        return {
            "kind": "anim",
            "key_mode": "original",
            "frame": int(round(sf)),
            "start_frame": sf,
            "end_frame": ef,
            "step": st,
            "frame_count": len(unique_times),
            "total_keys": total_orig_keys,
            "count": len(first_items),
            "items": first_items,
            "tracks": tracks_data,
        }

    frame_list = build_bake_frame_list(sf, ef, step=st)
    if not frame_list:
        return None
    frames_data = []
    first_items = []
    with safe_redraw_off():
        for idx, f in enumerate(frame_list):
            with pymxs.attime(f):
                its = _capture_items_at_current_time(valid)
            if idx == 0:
                first_items = its
            frames_data.append({"offset": round(float(f) - sf, 4), "items": its})
    rt.sliderTime = cur_t
    if not frames_data or not first_items:
        return None
    return {
        "kind": "anim",
        "key_mode": "frame",
        "frame": int(round(sf)),
        "start_frame": sf,
        "end_frame": ef,
        "step": st,
        "frame_count": len(frames_data),
        "count": len(first_items),
        "items": first_items,
        "frames": frames_data,
    }


def _resolve_target_pairs(snapshot, target_nodes, match_mode="name", mirror_axis="none", mirror_names=False):
    items = snapshot.get("items") or []
    if not items:
        return []
    use_mirror_nm = bool(mirror_names and mirror_axis in ("x", "y", "z", "com"))

    if match_mode == "order" and target_nodes:
        valid_t = [n for n in target_nodes if is_valid_node(n)]
        count = min(len(items), len(valid_t))
        return [(items[i], valid_t[i]) for i in range(count)]

    if target_nodes:
        by_name = {str(n.name): n for n in target_nodes if is_valid_node(n)}
        pairs = []
        for it in items:
            src_nm = str(it["name"])
            node = None
            if use_mirror_nm:
                m_nm = map_mirror_node_name(src_nm)
                node = by_name.get(m_nm)
            if node is None:
                node = by_name.get(src_nm)
            if node is not None:
                pairs.append((it, node))
        return pairs

    pairs = []
    for it in items:
        src_nm = str(it["name"])
        node = None
        if use_mirror_nm:
            m_nm = map_mirror_node_name(src_nm)
            if m_nm != src_nm:
                node = rt.getNodeByName(m_nm, exact=True)
        if node is None or not is_valid_node(node):
            node = rt.getNodeByName(src_nm, exact=True)
        if node is not None and is_valid_node(node):
            pairs.append((it, node))
    return pairs


def _apply_single_item_to_node(
    it, node, space="world", paste_rot=True, paste_pos=False,
    mirror_axis="none", blend=1.0, set_key=True, mirror_plane=None,
):
    if not is_valid_node(node):
        return False
    cur_rot, cur_scale, cur_pos = get_matrix_components(node.transform)
    has_parent = node.parent is not None and is_valid_node(node.parent)

    if mirror_axis == "com" and mirror_plane is not None:
        des_rot, des_pos = mirror_rot_and_pos_about_plane(
            it["world_rot"], it["world_pos"], mirror_plane[0], mirror_plane[1]
        )
    elif space == "local" and has_parent:
        p_rot, _p_sc, p_pos = get_matrix_components(node.parent.transform)
        src_lrot = it["local_rot"]
        if mirror_axis in ("x", "y", "z"):
            src_lrot = _mirror_matrix_rot(src_lrot, mirror_axis)
        des_rot = m_mul(src_lrot, p_rot)
        lp = _mirror_point(it["local_pos"], mirror_axis) if mirror_axis in ("x", "y", "z") else it["local_pos"]
        des_pos = (
            p_pos[0] + lp[0] * p_rot[0][0] + lp[1] * p_rot[1][0] + lp[2] * p_rot[2][0],
            p_pos[1] + lp[0] * p_rot[0][1] + lp[1] * p_rot[1][1] + lp[2] * p_rot[2][1],
            p_pos[2] + lp[0] * p_rot[0][2] + lp[1] * p_rot[1][2] + lp[2] * p_rot[2][2],
        )
    else:
        des_rot = _mirror_matrix_rot(it["world_rot"], mirror_axis) if mirror_axis in ("x", "y", "z") else it["world_rot"]
        des_pos = _mirror_point(it["world_pos"], mirror_axis) if mirror_axis in ("x", "y", "z") else it["world_pos"]

    final_rot = m_slerp_approx(cur_rot, des_rot, blend) if paste_rot else cur_rot
    final_pos = v_lerp(cur_pos, des_pos, blend) if paste_pos else cur_pos
    is_bip = is_biped_node(node)

    def _do_write():
        if is_bip:
            if paste_rot:
                tm_rot = build_max_matrix3(final_rot, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                rt.biped.setTransform(node, rt.Name("rotation"), tm_rot.rotationPart, set_key)
            if paste_pos:
                rt.biped.setTransform(node, rt.Name("pos"), rt.Point3(*final_pos), set_key)
        else:
            if paste_rot and not paste_pos:
                if not apply_prs_world_rot_only(node, final_rot, scale_3=cur_scale, set_key=set_key):
                    node.transform = build_max_matrix3(final_rot, cur_scale, final_pos)
            else:
                node.transform = build_max_matrix3(final_rot, cur_scale, final_pos)

    if set_key:
        with safe_animate(True):
            _do_write()
    else:
        with safe_animate(False):
            _do_write()
    return True


def _order_pairs_parent_first(pairs):
    """将 (item, node) 列表按父→子层级拓扑排序，确保父骨始终先于子骨写入。"""
    if not pairs or len(pairs) <= 1:
        return list(pairs or ())
    def _depth(nd):
        d = 0
        cur = getattr(nd, "parent", None)
        while cur is not None and is_valid_node(cur) and d < 128:
            d += 1
            cur = getattr(cur, "parent", None)
        return d
    return [p for _d, _i, p in sorted(((_depth(nd), i, (it, nd)) for i, (it, nd) in enumerate(pairs)), key=lambda x: (x[0], x[1]))]


def _collect_root_handles(nodes):
    h_set = set()
    for n in nodes:
        if is_valid_node(n):
            try:
                h_set.add(int(n.inode.handle))
            except Exception:
                pass
    roots = set()
    for n in nodes:
        if not is_valid_node(n):
            continue
        p = n.parent
        p_in = False
        if p is not None and is_valid_node(p):
            try:
                p_in = int(p.inode.handle) in h_set
            except Exception:
                p_in = False
        if not p_in:
            try:
                roots.add(int(n.inode.handle))
            except Exception:
                pass
    return roots


def apply_pose_snapshot(
    snapshot,
    target_nodes=None,
    space="world",
    match_mode="name",
    paste_rot=True,
    paste_pos=False,
    mirror_axis="none",
    mirror_names=False,
    blend=1.0,
    set_key=True,
    ignore_root_pos=False,
    mirror_plane=None,
):
    if not snapshot:
        return 0
    blend = max(0.0, min(1.0, float(blend)))
    pairs = _order_pairs_parent_first(_resolve_target_pairs(
        snapshot, target_nodes, match_mode=match_mode, mirror_axis=mirror_axis, mirror_names=mirror_names
    ))
    if not pairs:
        return 0
    eff_nodes = [nd for _it, nd in pairs]
    root_handles = _collect_root_handles(eff_nodes) if (ignore_root_pos and paste_pos) else set()
    eff_plane = mirror_plane
    if mirror_axis == "com" and eff_plane is None:
        eff_plane = find_character_mirror_plane(eff_nodes)
    applied = 0
    for it, node in pairs:
        nd_paste_pos = paste_pos
        if ignore_root_pos and paste_pos and root_handles:
            try:
                if int(node.inode.handle) in root_handles:
                    nd_paste_pos = False
            except Exception:
                pass
        if _apply_single_item_to_node(
            it, node, space=space, paste_rot=paste_rot, paste_pos=nd_paste_pos,
            mirror_axis=mirror_axis, blend=blend, set_key=set_key, mirror_plane=eff_plane,
        ):
            applied += 1
    return applied


def _select_extremum_frame_indices_for_clip(frames_list):
    n_f = len(frames_list)
    if n_f <= 3:
        return list(range(n_f))

    def _max_angle_deg(its_a, its_b):
        best = 0.0
        for a, b in zip(its_a, its_b):
            za, zb = a["world_rot"][2], b["world_rot"][2]
            d = max(-1.0, min(1.0, za[0] * zb[0] + za[1] * zb[1] + za[2] * zb[2]))
            ang = math.degrees(math.acos(d))
            if ang > best:
                best = ang
        return best

    kept = [0]
    last_i = 0
    for i in range(1, n_f - 1):
        v_prev = _max_angle_deg(frames_list[i - 1]["items"], frames_list[i]["items"])
        v_next = _max_angle_deg(frames_list[i]["items"], frames_list[i + 1]["items"])
        chord = _max_angle_deg(frames_list[last_i]["items"], frames_list[i]["items"])
        is_turn = (v_prev > 0.4 and v_next > 0.4 and _max_angle_deg(frames_list[i - 1]["items"], frames_list[i + 1]["items"]) < (v_prev + v_next) * 0.85)
        if is_turn or chord >= 6.0:
            kept.append(i)
            last_i = i
    if kept[-1] != n_f - 1:
        kept.append(n_f - 1)
    return kept


def apply_anim_clip(
    clip,
    target_nodes=None,
    insert_frame=None,
    space="world",
    match_mode="name",
    paste_rot=True,
    paste_pos=False,
    mirror_axis="none",
    mirror_names=True,
    blend=1.0,
    time_scale=1.0,
    unwrap_euler=True,
    decimate_extremum=False,
    ignore_root_pos=False,
):
    if not clip:
        return 0, 0, 0.0
    ins_f = float(rt.currentTime.frame) if insert_frame is None else float(insert_frame)
    t_scale = max(0.05, float(time_scale))
    blend = max(0.0, min(1.0, float(blend)))
    cur_t = rt.currentTime

    if clip.get("key_mode") == "original" and isinstance(clip.get("tracks"), list):
        tracks = clip["tracks"]
        base_snap = {"items": [{"name": tr["name"], "handle": tr.get("handle")} for tr in tracks]}
        pairs = _resolve_target_pairs(
            base_snap, target_nodes, match_mode=match_mode, mirror_axis=mirror_axis, mirror_names=mirror_names
        )
        if not pairs:
            return 0, 0, ins_f
        name_to_tr = {tr["name"]: tr for tr in tracks}
        node_track_pairs = []
        for idx_p, (it_stub, nd) in enumerate(pairs):
            tr = tracks[idx_p] if (match_mode == "order" and idx_p < len(tracks)) else name_to_tr.get(it_stub["name"])
            if tr and tr.get("keys"):
                node_track_pairs.append((tr, nd))
        if not node_track_pairs:
            return 0, 0, ins_f

        events_by_t = {}
        for tr, nd in node_track_pairs:
            for ke in tr["keys"]:
                tgt_f = round(ins_f + float(ke.get("offset", 0.0)) / t_scale, 4)
                events_by_t.setdefault(tgt_f, []).append((ke, nd))

        all_nds = [nd for _tr, nd in node_track_pairs]
        root_handles = _collect_root_handles(all_nds) if (ignore_root_pos and paste_pos) else set()
        written_events = 0
        last_f = ins_f
        touched_nodes = []
        seen_h = set()
        with safe_redraw_off():
            for tgt_f in sorted(events_by_t.keys()):
                rt.sliderTime = tgt_f
                eff_plane = find_character_mirror_plane(all_nds) if mirror_axis == "com" else None
                for ke, nd in _order_pairs_parent_first(events_by_t[tgt_f]):
                    nd_paste_pos = paste_pos
                    if ignore_root_pos and paste_pos and root_handles:
                        try:
                            if int(nd.inode.handle) in root_handles:
                                nd_paste_pos = False
                        except Exception:
                            pass
                    if _apply_single_item_to_node(
                        ke, nd, space=space, paste_rot=paste_rot, paste_pos=nd_paste_pos,
                        mirror_axis=mirror_axis, blend=blend, set_key=True, mirror_plane=eff_plane,
                    ):
                        written_events += 1
                        if ke.get("tangents"):
                            _apply_node_key_tangents(nd, tgt_f, ke["tangents"])
                        h = int(nd.inode.handle)
                        if h not in seen_h:
                            seen_h.add(h)
                            touched_nodes.append(nd)
                last_f = tgt_f
            if unwrap_euler and paste_rot and touched_nodes and last_f > ins_f:
                unwrap_prs_euler_range(touched_nodes, ins_f, last_f)
        rt.sliderTime = cur_t
        return len(touched_nodes), written_events, last_f

    frames_list = clip.get("frames") or []
    if not frames_list:
        return 0, 0, ins_f

    if decimate_extremum and len(frames_list) > 3:
        keep_idx = _select_extremum_frame_indices_for_clip(frames_list)
        frames_to_write = [frames_list[i] for i in keep_idx]
    else:
        frames_to_write = frames_list

    applied_nodes = 0
    written_frames = 0
    last_f = ins_f
    eff_nodes = None
    with safe_redraw_off():
        for f_entry in frames_to_write:
            off = float(f_entry.get("offset", 0.0))
            tgt_f = round(ins_f + off / t_scale, 4)
            rt.sliderTime = tgt_f
            snap_f = {"items": f_entry.get("items") or []}
            if eff_nodes is None:
                pairs = _resolve_target_pairs(
                    snap_f, target_nodes, match_mode=match_mode, mirror_axis=mirror_axis, mirror_names=mirror_names
                )
                eff_nodes = [nd for _it, nd in pairs]
            eff_plane_f = find_character_mirror_plane(eff_nodes) if (mirror_axis == "com" and eff_nodes) else None
            cnt = apply_pose_snapshot(
                snap_f,
                target_nodes=target_nodes,
                space=space,
                match_mode=match_mode,
                paste_rot=paste_rot,
                paste_pos=paste_pos,
                mirror_axis=mirror_axis,
                mirror_names=mirror_names,
                blend=blend,
                set_key=True,
                ignore_root_pos=ignore_root_pos,
                mirror_plane=eff_plane_f,
            )
            if cnt > 0:
                applied_nodes = max(applied_nodes, cnt)
                written_frames += 1
                last_f = tgt_f
        if unwrap_euler and paste_rot and eff_nodes and last_f > ins_f:
            unwrap_prs_euler_range(eff_nodes, ins_f, last_f)
    rt.sliderTime = cur_t
    return applied_nodes, written_frames, last_f
