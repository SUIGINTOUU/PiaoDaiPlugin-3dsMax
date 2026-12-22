# -*- coding: utf-8 -*-
"""3ds Max 2022-2026 (pymxs) 多链条骨骼与控制器交互适配层。

支持：
- 多选首关节自动拾取多条多节子链接（Hair / Skirt / Cape / Tails / Tentacles）
- 多选散落节点按父子层级自动分组为多条独立子链
- 自动穿透归零偏移组（Dummy / Point）拾取同类型 FK 控制器链
- 普通 Bone / Helper / Spline FK 控制器 / Biped (CS 骨骼) / 游离控制器
"""

from contextlib import contextmanager
from pymxs import runtime as rt
import pymxs

from .math_core import (
    m_min_rotation,
    m_mul,
    m_orthonormalize_frame,
    m_transpose,
    transport_frames,
    v_add,
    v_cross,
    v_dot,
    v_len,
    v_norm,
    v_scale,
    v_sub,
    vm_mul,
)


_SAFE_REDRAW_DEPTH = 0


@contextmanager
def safe_redraw_off():
    """可重入、异常安全的 3ds Max 视口静默重绘上下文。

    彻底规避 Autodesk 官方 pymxs.redraw(False) 的两项致命缺陷：
    1. 官方实现缺少 try/finally，块内任何异常都会导致 DisableSceneRedraw 永久泄漏、视口黑屏卡死；
    2. 官方实现嵌套调用时在退出阶段误将已禁用状态再次 DisableSceneRedraw，导致引用计数翻倍永久卡死。
    """
    global _SAFE_REDRAW_DEPTH
    did_disable = False
    if _SAFE_REDRAW_DEPTH == 0:
        try:
            if not bool(rt.isSceneRedrawDisabled()):
                rt.disableSceneRedraw()
                did_disable = True
        except Exception:
            did_disable = False
    _SAFE_REDRAW_DEPTH += 1
    try:
        yield
    finally:
        _SAFE_REDRAW_DEPTH = max(0, _SAFE_REDRAW_DEPTH - 1)
        if did_disable:
            try:
                rt.enableSceneRedraw()
            except Exception:
                pass


def ensure_scene_redraw_enabled(redraw_views=False):
    """在非静默块顶层安全恢复可能被外部脚本或异常卡死的视口重绘计数。"""
    if _SAFE_REDRAW_DEPTH > 0:
        return
    try:
        for _ in range(16):
            if bool(rt.isSceneRedrawDisabled()):
                rt.enableSceneRedraw()
            else:
                break
        if redraw_views:
            rt.redrawViews()
    except Exception:
        pass


@contextmanager
def safe_animate(onoff):
    """异常安全的 AutoKey 上下文（规避官方 pymxs.animate 缺少 try/finally 导致 AutoKey 误常开的问题）。"""
    prev = False
    try:
        prev = bool(rt.animButtonState)
    except Exception:
        prev = False
    try:
        rt.animButtonState = bool(onoff)
    except Exception:
        pass
    try:
        yield
    finally:
        try:
            rt.animButtonState = prev
        except Exception:
            pass


def is_valid_node(node):
    try:
        return node is not None and bool(rt.isValidNode(node))
    except Exception:
        return False


def is_biped_node(node):
    """判断节点是否为 3ds Max Biped (CS) 骨骼。"""
    if not is_valid_node(node):
        return False
    try:
        cls_name = str(rt.classOf(node))
        if cls_name == "Biped_Object":
            return True
        ctrl = node.controller
        if ctrl is not None:
            ctrl_cls = str(rt.classOf(ctrl))
            if ctrl_cls in ("Vertical_Horizontal_Turn", "BipSlave_Control", "Footsteps"):
                return True
    except Exception:
        pass
    return False


def _node_ancestors(node):
    anc = set()
    cur = node.parent
    guard = 0
    while is_valid_node(cur) and guard < 256:
        anc.add(cur.inode.handle)
        cur = cur.parent
        guard += 1
    return anc


def _chain_depth(node):
    d = 0
    cur = node.parent
    guard = 0
    while is_valid_node(cur) and guard < 256:
        d += 1
        cur = cur.parent
        guard += 1
    return d


def _is_plugin_helper_node(node):
    try:
        nm = str(node.name)
        return (
            nm.startswith("__PiaoDai_")
            or nm.startswith("飘带碰撞球_")
            or nm.startswith("飘带碰撞胶囊_")
            or nm.startswith("飘带碰撞锥台_")
            or nm.startswith("飘带碰撞椭球_")
            or nm.startswith("飘带碰撞盒_")
            or nm.startswith("飘带容纳套筒_")
            or nm.startswith("飘带弧形凹槽_")
            or nm.startswith("飘带碰撞挡板_")
        )
    except Exception:
        return False


def _is_terminal_nub(node):
    if not is_valid_node(node):
        return True
    kids = [c for c in node.children if is_valid_node(c)]
    if kids:
        return False
    nm = str(node.name).lower()
    return ("nub" in nm) or nm.endswith("_end") or nm.endswith("end")


def _node_pos_tuple(node):
    tm = node.transform
    return (float(tm.row4.x), float(tm.row4.y), float(tm.row4.z))


def order_selected_chain(nodes):
    """将单条链的选中节点按父子层级从根到尖排序；若无层级关系则保持选择顺序。"""
    valid = [n for n in nodes if is_valid_node(n)]
    if len(valid) <= 1:
        return valid

    handle_set = {n.inode.handle for n in valid}
    has_hierarchy = any(bool(_node_ancestors(n) & handle_set) for n in valid)
    if not has_hierarchy:
        return valid

    scored = []
    for idx, n in enumerate(valid):
        anc_count = len(_node_ancestors(n) & handle_set)
        scored.append((anc_count, _chain_depth(n), idx, n))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [item[3] for item in scored]


def partition_selected_chains(nodes):
    """将用户选中的多个节点自动按父子连通分量拆分为多条独立子链 [chain_0, chain_1, ...]。"""
    valid = []
    seen = set()
    for n in nodes:
        if is_valid_node(n):
            h = n.inode.handle
            if h not in seen:
                seen.add(h)
                valid.append(n)
    if not valid:
        return []
    if len(valid) == 1:
        return [valid]

    handle_set = set(seen)
    has_hierarchy = any(bool(_node_ancestors(n) & handle_set) for n in valid)
    if not has_hierarchy:
        return [valid]

    groups = {}
    root_order = []
    for idx, n in enumerate(valid):
        cur = n
        top_selected = n
        guard = 0
        while is_valid_node(cur.parent) and guard < 256:
            p = cur.parent
            if p.inode.handle in handle_set:
                top_selected = p
            cur = p
            guard += 1
        rh = top_selected.inode.handle
        if rh not in groups:
            groups[rh] = []
            root_order.append(rh)
        groups[rh].append((idx, n))

    chains = []
    for rh in root_order:
        sub_nodes = [item[1] for item in groups[rh]]
        chains.append(order_selected_chain(sub_nodes))
    return chains


def auto_pick_descendant_chain(root_node, max_count=64):
    """从单个首关节自动向下拾取完整多节子链（自动跳过末端 Nub 与归零偏移组）。"""
    if not is_valid_node(root_node):
        return []
    chain = [root_node]
    cur = root_node
    root_cls = str(rt.classOf(root_node))

    while len(chain) < max_count:
        children = [c for c in cur.children if is_valid_node(c) and not _is_plugin_helper_node(c)]
        if not children:
            break

        same_type = [c for c in children if str(rt.classOf(c)) == root_cls]
        if same_type:
            nxt = same_type[0]
        else:
            bridged = None
            cur_p = _node_pos_tuple(cur)
            for c in children:
                grandkids = [g for g in c.children if is_valid_node(g) and not _is_plugin_helper_node(g) and str(rt.classOf(g)) == root_cls]
                if grandkids:
                    if v_len(v_sub(_node_pos_tuple(c), _node_pos_tuple(grandkids[0]))) < 1e-2 or v_len(v_sub(_node_pos_tuple(c), cur_p)) > 1e-4:
                        bridged = grandkids[0]
                        break
            nxt = bridged if bridged is not None else children[0]

        if _is_terminal_nub(nxt):
            break
        chain.append(nxt)
        cur = nxt

    return chain


def auto_pick_multi_chains(selected_nodes, max_count=64):
    """支持多选多个首关节，自动为每个首关节拾取完整的多节子链列表 [chain_0, chain_1, ...]。"""
    valid = []
    seen = set()
    for n in selected_nodes:
        if is_valid_node(n):
            h = n.inode.handle
            if h not in seen:
                seen.add(h)
                valid.append(n)
    if not valid:
        return []

    handle_set = set(seen)
    roots = []
    for n in valid:
        if not (_node_ancestors(n) & handle_set):
            roots.append(n)

    if not roots:
        roots = [valid[0]]

    chains = []
    for r in roots:
        c = auto_pick_descendant_chain(r, max_count=max_count)
        if c:
            chains.append(c)
    return chains


def get_matrix_components(tm):
    """从 Max Matrix3 提取 (ortho_rot_3x3, scale_3, pos_3)。"""
    r0 = (float(tm.row1.x), float(tm.row1.y), float(tm.row1.z))
    r1 = (float(tm.row2.x), float(tm.row2.y), float(tm.row2.z))
    r2 = (float(tm.row3.x), float(tm.row3.y), float(tm.row3.z))
    pos = (float(tm.row4.x), float(tm.row4.y), float(tm.row4.z))

    sx = v_len(r0) or 1.0
    sy = v_len(r1) or 1.0
    sz = v_len(r2) or 1.0

    det = v_dot(r0, v_cross(r1, r2))
    if det < 0.0:
        sx = -sx

    x = v_scale(r0, 1.0 / sx)
    y = v_scale(r1, 1.0 / sy)
    z = v_norm(v_cross(x, y), v_scale(r2, 1.0 / sz))
    y = v_norm(v_cross(z, x), y)
    return (x, y, z), (sx, sy, sz), pos

def _decompose_a3x3_rs(a3):
    """从纯 3x3 矩阵元组分解出正交旋转矩阵与三轴缩放（供批量 MAXScript 采样高速解包）。"""
    r0, r1, r2 = a3[0], a3[1], a3[2]
    sx = v_len(r0) or 1.0
    sy = v_len(r1) or 1.0
    sz = v_len(r2) or 1.0
    det = v_dot(r0, v_cross(r1, r2))
    if det < 0.0:
        sx = -sx
    x = v_scale(r0, 1.0 / sx)
    y = v_scale(r1, 1.0 / sy)
    z = v_norm(v_cross(x, y), v_scale(r2, 1.0 / sz))
    y = v_norm(v_cross(z, x), y)
    return (x, y, z), (sx, sy, sz)


def build_max_matrix3(rot_3x3, scale_3, pos_3):
    """由正交 3x3 旋转、缩放、位置组装 3ds Max Matrix3。"""
    sx, sy, sz = scale_3
    r0 = v_scale(rot_3x3[0], sx)
    r1 = v_scale(rot_3x3[1], sy)
    r2 = v_scale(rot_3x3[2], sz)
    return rt.Matrix3(
        rt.Point3(r0[0], r0[1], r0[2]),
        rt.Point3(r1[0], r1[1], r1[2]),
        rt.Point3(r2[0], r2[1], r2[2]),
        rt.Point3(pos_3[0], pos_3[1], pos_3[2]),
    )


def _detect_reference_frame(base_dirs, base_rots, ref_axis_mode="auto"):
    """计算链条根参考系 F_ref（Row 0=side, Row 1=fb, Row 2=aim）。"""
    aim_ref = base_dirs[0]
    r0 = base_rots[0]

    if ref_axis_mode == "world_z":
        side_hint = (0.0, 0.0, 1.0)
    elif ref_axis_mode == "world_y":
        side_hint = (0.0, 1.0, 0.0)
    elif ref_axis_mode == "world_x":
        side_hint = (1.0, 0.0, 0.0)
    elif ref_axis_mode == "local_y":
        side_hint = r0[1]
    elif ref_axis_mode == "local_z":
        side_hint = r0[2]
    else:
        best = r0[2]
        if abs(v_dot(best, aim_ref)) > 0.85:
            best = r0[1]
        if abs(v_dot(best, aim_ref)) > 0.85:
            best = r0[0]
        side_hint = best

    return m_orthonormalize_frame(side_hint, aim_ref)


def _compute_chain_geometry_at_current_time(nodes):
    """在当前时间点采样单条链条的世界旋转、缩放、位置、骨长与切线方向。"""
    n = len(nodes)
    rots, scales, positions, raw_a3x3 = [], [], [], []
    for node in nodes:
        tm = node.transform
        r, s, p = get_matrix_components(tm)
        rots.append(r)
        scales.append(s)
        positions.append(p)
        raw_a3x3.append((
            (float(tm.row1.x), float(tm.row1.y), float(tm.row1.z)),
            (float(tm.row2.x), float(tm.row2.y), float(tm.row2.z)),
            (float(tm.row3.x), float(tm.row3.y), float(tm.row3.z)),
        ))

    lengths = []
    dirs = []
    for i in range(n - 1):
        delta = v_sub(positions[i + 1], positions[i])
        L = v_len(delta)
        if L < 1e-5:
            L = 1.0
            d = rots[i][0]
        else:
            d = v_scale(delta, 1.0 / L)
        lengths.append(L)
        dirs.append(d)

    if n == 1:
        tip_dir = rots[0][0]
        tip_len = 10.0
    else:
        prev_local_aim = vm_mul(dirs[-1], m_transpose(rots[-2]))
        tip_dir = v_norm(vm_mul(prev_local_aim, rots[-1]), dirs[-1])
        tip_len = sum(lengths) / float(len(lengths))

    last_node = nodes[-1]
    try:
        kids = [c for c in last_node.children if is_valid_node(c) and not _is_plugin_helper_node(c)]
        if kids:
            kid_pos = kids[0].transform.row4
            kd = v_sub((float(kid_pos.x), float(kid_pos.y), float(kid_pos.z)), positions[-1])
            kl = v_len(kd)
            if kl > 1e-4:
                tip_len = kl
                tip_dir = v_scale(kd, 1.0 / kl)
        elif rt.isProperty(last_node, "length"):
            bl = float(last_node.length)
            if bl > 1e-4:
                tip_len = bl
    except Exception:
        pass

    lengths.append(max(1e-3, tip_len))
    dirs.append(v_norm(tip_dir))

    is_child_of_prev = [False]
    for i in range(1, n):
        anc = _node_ancestors(nodes[i])
        is_child_of_prev.append(nodes[i - 1].inode.handle in anc)

    return {
        "rots": rots,
        "raw_a3x3": raw_a3x3,
        "scales": scales,
        "positions": positions,
        "lengths": lengths,
        "dirs": dirs,
        "is_child_of_prev": is_child_of_prev,
    }



_MXS_KEY_SCANNER_READY = False


def _ensure_mxs_key_scanner():
    global _MXS_KEY_SCANNER_READY
    if _MXS_KEY_SCANNER_READY:
        return
    stmts = [
        "\n".join([
            "fn g_pd_collect_ctrl_keys ctrl sf ef ignoreName outArr =",
            "(",
            "    if ctrl == undefined do return ok",
            "    try (",
            "        if (classOf ctrl) == Rotation_Layer then (",
            "            if ctrl.count >= 1 do (",
            "                g_pd_collect_ctrl_keys ctrl[1].controller sf ef ignoreName outArr",
            "            )",
            "            return ok",
            "        )",
            "        if (classOf ctrl) == Rotation_List then (",
            "            for i = 1 to (ctrl.count - 1) do (",
            "                if (try (ctrl.getName i) catch (\"\")) != ignoreName do (",
            "                    g_pd_collect_ctrl_keys ctrl[i].controller sf ef ignoreName outArr",
            "                )",
            "            )",
            "            return ok",
            "        )",
            "        local nk = try (numKeys ctrl) catch (0)",
            "        if nk > 0 do (",
            "            for k = 1 to nk do (",
            "                local tf = ((getKeyTime ctrl k).frame as float)",
            "                local ti = (floor (tf + 0.5)) as integer",
            "                if ti >= sf and ti <= ef do appendIfUnique outArr ti",
            "            )",
            "        )",
            "        if (try (ctrl.numSubs) catch (0)) > 0 do (",
            "            for s = 1 to ctrl.numSubs do (",
            "                local sub = try (getSubAnim ctrl s) catch (undefined)",
            "                if sub != undefined and sub.controller != undefined do (",
            "                    g_pd_collect_ctrl_keys sub.controller sf ef ignoreName outArr",
            "                )",
            "            )",
            "        )",
            "    ) catch ()",
            ")",
        ]),
        "\n".join([
            "fn g_pd_scan_node_keys n sf ef ignoreName =",
            "(",
            "    local outArr = #()",
            "    if not (isValidNode n) do return outArr",
            "    try (",
            "        local rc = n.rotation.controller",
            "        if rc != undefined do (",
            "            if (classOf rc) == Rotation_Layer then (",
            "                if rc.count >= 1 do g_pd_collect_ctrl_keys rc[1].controller sf ef ignoreName outArr",
            "                local actLocal = try (rc.active) catch (0)",
            "                local locIdx = 0",
            "                if actLocal >= 2 and actLocal <= rc.count then (",
            "                    locIdx = actLocal",
            "                ) else if actLocal <= 0 do (",
            "                    local arr = #(n)",
            "                    local actIds = try (AnimLayerManager.getActiveLayersNodes arr) catch (undefined)",
            "                    if actIds != undefined and actIds.count > 0 and actIds[1] > 1 do (",
            "                        local actNm = try (AnimLayerManager.getLayerName actIds[1]) catch (\"\")",
            "                        if actNm != \"\" do (",
            "                            for li = rc.count to 1 by -1 do (",
            "                                if (try (rc.getLayerName li) catch (\"\")) == actNm do (locIdx = li; exit)",
            "                            )",
            "                        )",
            "                        if locIdx == 0 do (",
            "                            local lyrIds = try (AnimLayerManager.getNodesLayers arr) catch (undefined)",
            "                            if lyrIds != undefined do locIdx = findItem lyrIds actIds[1]",
            "                        )",
            "                    )",
            "                )",
            "                if locIdx >= 2 and locIdx <= rc.count and (try (rc.getLayerName locIdx) catch (\"\")) != ignoreName do (",
            "                    g_pd_collect_ctrl_keys rc[locIdx].controller sf ef ignoreName outArr",
            "                )",
            "            ) else (",
            "                g_pd_collect_ctrl_keys rc sf ef ignoreName outArr",
            "            )",
            "        )",
            "    ) catch ()",
            "    sort outArr",
            "    return outArr",
            ")",
        ]),
    ]
    try:
        for st in stmts:
            rt.execute(st)
        if not hasattr(rt, "g_pd_scan_node_keys") or not hasattr(rt, "g_pd_collect_ctrl_keys"):
            raise RuntimeError("关键帧扫描 MAXScript 全局函数未成功注册")
        _MXS_KEY_SCANNER_READY = True
    except Exception as exc:
        print("[飘带插件] 初始化关键帧扫描函数失败:", exc)


def scan_chain_keyframe_numbers(chains, start_frame, end_frame, ignore_layer="PiaoDai_LivePreview"):
    """扫描绑定链条在区间内的手 K 关键帧号（兼容子骨骼与根骨骼独立手 K，并精确四舍五入子帧时间）。"""
    sf, ef = int(start_frame), int(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    _ensure_mxs_key_scanner()
    child_frames = set()
    root_frames = set()

    def _scan_one(node, is_bip, target_set):
        if not is_valid_node(node):
            return
        try:
            if _MXS_KEY_SCANNER_READY:
                res = rt.g_pd_scan_node_keys(node, sf, ef, str(ignore_layer))
                if res is not None:
                    for f_val in list(res):
                        ti = int(round(float(f_val)))
                        if sf <= ti <= ef:
                            target_set.add(ti)
        except Exception:
            pass
        if is_bip:
            try:
                for kt in get_node_rot_key_times(node, sf, ef):
                    ti = int(round(float(kt)))
                    if sf <= ti <= ef:
                        target_set.add(ti)
            except Exception:
                pass

    for ch in chains:
        for idx, node in enumerate(ch.nodes):
            _scan_one(node, ch.biped_flags[idx], root_frames if idx == 0 else child_frames)

    span = max(1, ef - sf)
    mid_child = [f for f in child_frames if sf < f < ef]
    mid_root = [f for f in root_frames if sf < f < ef]
    dense_limit = max(4, int(span * 0.55))

    # 优先合并稀疏的子骨骼手K帧与稀疏的根骨骼手K帧（避免根骨骼已烘焙逐帧动画污染稀疏子骨骼）
    found = set()
    if mid_child:
        found |= child_frames
        if len(mid_root) <= dense_limit:
            found |= root_frames
    else:
        found |= root_frames
    return sorted(found)


def scan_node_keyframe_numbers(node, start_frame, end_frame, ignore_layer="PiaoDai_LivePreview"):
    """扫描单个节点在 [start_frame, end_frame] 内已有的旋转关键帧整数帧号集合（统一支持 PRS 与 Biped 三层扫键）。"""
    sf, ef = int(start_frame), int(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    if not is_valid_node(node):
        return set()
    out = set()
    if is_biped_node(node):
        for kt in get_node_rot_key_times(node, sf, ef):
            ti = int(round(float(kt)))
            if sf <= ti <= ef:
                out.add(ti)
        return out
    _ensure_mxs_key_scanner()
    try:
        if _MXS_KEY_SCANNER_READY:
            res = rt.g_pd_scan_node_keys(node, sf, ef, str(ignore_layer))
            if res is not None:
                for fv in list(res):
                    ti = int(round(float(fv)))
                    if sf <= ti <= ef:
                        out.add(ti)
    except Exception:
        pass
    if not out:
        for kt in get_node_rot_key_times(node, sf, ef):
            ti = int(round(float(kt)))
            if sf <= ti <= ef:
                out.add(ti)
    return out


def clear_prs_rot_keys_range(nodes, start_f, end_f):
    """清除一组 PRS 节点当前激活旋转轨道在 [start_f, end_f] 内的关键帧。"""
    valid = [n for n in (nodes or []) if is_valid_node(n) and not is_biped_node(n)]
    if not valid or not _ensure_batch_bake_fn():
        return 0
    try:
        return int(rt.g_pd_clear_rot_keys_range(rt.Array(*valid), float(start_f), float(end_f)))
    except Exception:
        return 0


def unwrap_prs_euler_range(nodes, start_f, end_f):
    """对一组 PRS 节点当前激活旋转轨道在 [start_f, end_f] 内执行欧拉连续展开防 ±180° 翻转。"""
    valid = [n for n in (nodes or []) if is_valid_node(n) and not is_biped_node(n)]
    if not valid or not _ensure_batch_bake_fn():
        return 0
    try:
        return int(rt.g_pd_unwrap_euler_range(rt.Array(*valid), float(start_f), float(end_f)))
    except Exception:
        return 0


def set_prs_auto_tangents_range(nodes, start_f, end_f):
    """对一组 PRS 节点当前激活旋转轨道在 [start_f, end_f] 内设置平滑自动切线。"""
    valid = [n for n in (nodes or []) if is_valid_node(n) and not is_biped_node(n)]
    if not valid or not _ensure_batch_bake_fn():
        return 0
    try:
        return int(rt.g_pd_set_auto_tangents_range(rt.Array(*valid), float(start_f), float(end_f)))
    except Exception:
        return 0


_BATCH_SAMPLE_MAXSCRIPT = """
fn piaodai_batch_sample_range chain_nodes_flat counts_arr start_f end_f =
(
    local total_frames = (end_f - start_f + 1)
    if total_frames <= 0 or chain_nodes_flat.count == 0 do return #()
    local frame_results = #()
    local idx = 1
    for f = start_f to end_f do
    (
        at time f
        (
            local f_chains = #()
            local cursor = 1
            for c_i = 1 to counts_arr.count do
            (
                local n_cnt = counts_arr[c_i]
                local rows_list = #()
                local pos_list = #()
                local tip_info = #(0.0, 0.0, 0.0, 0.0)
                for j = 1 to n_cnt do
                (
                    local nd = chain_nodes_flat[cursor]
                    cursor += 1
                    if isValidNode nd then
                    (
                        local tm = nd.transform
                        append rows_list #(
                            #(tm.row1.x, tm.row1.y, tm.row1.z),
                            #(tm.row2.x, tm.row2.y, tm.row2.z),
                            #(tm.row3.x, tm.row3.y, tm.row3.z)
                        )
                        append pos_list #(tm.row4.x, tm.row4.y, tm.row4.z)
                        if j == n_cnt do
                        (
                            local used_kid = false
                            for ch_nd in nd.children do
                            (
                                if not used_kid and isValidNode ch_nd do
                                (
                                    local cname = ch_nd.name as string
                                    local is_helper = (
                                        (findString cname "__PiaoDai_") == 1 or
                                        (findString cname "飘带碰撞球_") == 1 or
                                        (findString cname "飘带碰撞胶囊_") == 1 or
                                        (findString cname "飘带碰撞锥台_") == 1 or
                                        (findString cname "飘带碰撞椭球_") == 1 or
                                        (findString cname "飘带碰撞盒_") == 1 or
                                        (findString cname "飘带容纳套筒_") == 1 or
                                        (findString cname "飘带弧形凹槽_") == 1 or
                                        (findString cname "飘带碰撞挡板_") == 1
                                    )
                                    if is_helper do continue
                                    local kp = ch_nd.transform.row4
                                    local dx = kp.x - tm.row4.x
                                    local dy = kp.y - tm.row4.y
                                    local dz = kp.z - tm.row4.z
                                    local dist = sqrt (dx*dx + dy*dy + dz*dz)
                                    if dist > 1e-4 do
                                    (
                                        tip_info = #(dist, dx / dist, dy / dist, dz / dist)
                                        used_kid = true
                                    )
                                )
                            )
                            if not used_kid and (hasProperty nd #length) do
                            (
                                local bl = nd.length as float
                                if bl > 1e-4 do
                                (
                                    tip_info = #(-bl, 0.0, 0.0, 0.0)
                                )
                            )
                        )
                    )
                    else
                    (
                        append rows_list #(#(1.0, 0.0, 0.0), #(0.0, 1.0, 0.0), #(0.0, 0.0, 1.0))
                        append pos_list #(0.0, 0.0, 0.0)
                    )
                )
                append f_chains #(rows_list, pos_list, tip_info)
            )
            append frame_results f_chains
        )
    )
    frame_results
)

fn piaodai_batch_sample_frames chain_nodes_flat counts_arr frames_arr =
(
    if frames_arr == undefined or frames_arr.count == 0 or chain_nodes_flat.count == 0 do return #()
    local frame_results = #()
    for fi = 1 to frames_arr.count do
    (
        local f_time = (frames_arr[fi] as float)
        at time f_time
        (
            local f_chains = #()
            local cursor = 1
            for c_i = 1 to counts_arr.count do
            (
                local n_cnt = counts_arr[c_i]
                local rows_list = #()
                local pos_list = #()
                local tip_info = #(0.0, 0.0, 0.0, 0.0)
                for j = 1 to n_cnt do
                (
                    local nd = chain_nodes_flat[cursor]
                    cursor += 1
                    if isValidNode nd then
                    (
                        local tm = nd.transform
                        append rows_list #(
                            #(tm.row1.x, tm.row1.y, tm.row1.z),
                            #(tm.row2.x, tm.row2.y, tm.row2.z),
                            #(tm.row3.x, tm.row3.y, tm.row3.z)
                        )
                        append pos_list #(tm.row4.x, tm.row4.y, tm.row4.z)
                        if j == n_cnt do
                        (
                            local used_kid = false
                            for ch_nd in nd.children do
                            (
                                if not used_kid and isValidNode ch_nd do
                                (
                                    local cname = ch_nd.name as string
                                    local is_helper = (
                                        (findString cname "__PiaoDai_") == 1 or
                                        (findString cname "飘带碰撞球_") == 1 or
                                        (findString cname "飘带碰撞胶囊_") == 1 or
                                        (findString cname "飘带碰撞锥台_") == 1 or
                                        (findString cname "飘带碰撞椭球_") == 1 or
                                        (findString cname "飘带碰撞盒_") == 1 or
                                        (findString cname "飘带容纳套筒_") == 1 or
                                        (findString cname "飘带弧形凹槽_") == 1 or
                                        (findString cname "飘带碰撞挡板_") == 1
                                    )
                                    if is_helper do continue
                                    local kp = ch_nd.transform.row4
                                    local dx = kp.x - tm.row4.x
                                    local dy = kp.y - tm.row4.y
                                    local dz = kp.z - tm.row4.z
                                    local dist = sqrt (dx*dx + dy*dy + dz*dz)
                                    if dist > 1e-4 do
                                    (
                                        tip_info = #(dist, dx / dist, dy / dist, dz / dist)
                                        used_kid = true
                                    )
                                )
                            )
                            if not used_kid and (hasProperty nd #length) do
                            (
                                local bl = nd.length as float
                                if bl > 1e-4 do tip_info = #(-bl, 0.0, 0.0, 0.0)
                            )
                        )
                    )
                    else
                    (
                        append rows_list #(#(1.0, 0.0, 0.0), #(0.0, 1.0, 0.0), #(0.0, 0.0, 1.0))
                        append pos_list #(0.0, 0.0, 0.0)
                    )
                )
                append f_chains #(rows_list, pos_list, tip_info)
            )
            append frame_results f_chains
        )
    )
    frame_results
)
"""

_BATCH_MS_LOADED = False

_BATCH_BAKE_PRS_MAXSCRIPT = r"""
global g_pd_rot_prop_invert = false

fn g_pd_calibrate_rot_prop_sign =
(
    with animate off (
        with undo off (
            local p = undefined
            try (
                p = Point pos:[0, 0, 0]
                local testM = Matrix3 [0, 1, 0] [-1, 0, 0] [0, 0, 1] [0, 0, 0]
                p.rotation.controller.value = testM.rotationPart
                local actualR1 = p.transform.row1
                delete p
                p = undefined
                g_pd_rot_prop_invert = ((dot actualR1 [0, 1, 0]) < 0.0)
            ) catch (
                if p != undefined and (isValidNode p) do try (delete p) catch ()
                g_pd_rot_prop_invert = false
            )
        )
    )
    return g_pd_rot_prop_invert
)

fn g_pd_world_rot_to_local_quat nd desiredWorldA =
(
    local localA = copy desiredWorldA
    if nd.parent != undefined do (
        local ptm = copy nd.parent.transform
        ptm.row4 = [0, 0, 0]
        localA = desiredWorldA * (inverse ptm)
    )
    local sc = try (nd.scale.controller.value) catch ([1, 1, 1])
    local sx = if (abs sc.x) > 1e-5 then sc.x else 1.0
    local sy = if (abs sc.y) > 1e-5 then sc.y else 1.0
    local r0 = normalize (localA.row1 / sx)
    local r2 = normalize (cross r0 (localA.row2 / sy))
    local r1 = normalize (cross r2 r0)
    local rotM = Matrix3 r0 r1 r2 [0, 0, 0]
    local q = rotM.rotationPart
    if g_pd_rot_prop_invert do q = inverse q
    return q
)

fn g_pd_write_prs_rot_only nd r0x r0y r0z r1x r1y r1z r2x r2y r2z setKeyFlag =
(
    if not (isValidNode nd) do return false
    try (
        local rc = nd.rotation.controller
        if rc == undefined do return false
        local desiredWorldA = Matrix3 [r0x, r0y, r0z] [r1x, r1y, r1z] [r2x, r2y, r2z] [0, 0, 0]
        local q = g_pd_world_rot_to_local_quat nd desiredWorldA
        if setKeyFlag then (
            with animate on (rc.value = q)
        ) else (
            with animate off (rc.value = q)
        )
        return true
    ) catch (
        return false
    )
)

fn piaodai_batch_write_prs_keys nodes_arr frames_arr flat_tm12 =
(
    with redraw off
    (
        with animate on
        (
            local n_nodes = nodes_arr.count
            local n_frames = frames_arr.count
            local cursor = 0
            for fi = 1 to n_frames do
            (
                local f = (frames_arr[fi] as float)
                at time f
                (
                    for ni = 1 to n_nodes do
                    (
                        local nd = nodes_arr[ni]
                        if isValidNode nd do
                        (
                            local m = Matrix3                                 [flat_tm12[cursor+1], flat_tm12[cursor+2], flat_tm12[cursor+3]]                                 [flat_tm12[cursor+4], flat_tm12[cursor+5], flat_tm12[cursor+6]]                                 [flat_tm12[cursor+7], flat_tm12[cursor+8], flat_tm12[cursor+9]]                                 [flat_tm12[cursor+10], flat_tm12[cursor+11], flat_tm12[cursor+12]]
                            nd.transform = m
                        )
                        cursor += 12
                    )
                )
            )
        )
    )
    true
)

fn piaodai_batch_write_prs_rot_keys nodes_arr frames_arr flat_rot9 =
(
    with redraw off
    (
        with animate on
        (
            local n_nodes = nodes_arr.count
            local n_frames = frames_arr.count
            local cursor = 0
            for fi = 1 to n_frames do
            (
                local f = (frames_arr[fi] as float)
                at time f
                (
                    for ni = 1 to n_nodes do
                    (
                        local nd = nodes_arr[ni]
                        if isValidNode nd do
                        (
                            local rc = nd.rotation.controller
                            if rc != undefined do
                            (
                                local desiredWorldA = Matrix3 [flat_rot9[cursor+1], flat_rot9[cursor+2], flat_rot9[cursor+3]] [flat_rot9[cursor+4], flat_rot9[cursor+5], flat_rot9[cursor+6]] [flat_rot9[cursor+7], flat_rot9[cursor+8], flat_rot9[cursor+9]] [0, 0, 0]
                                local q = g_pd_world_rot_to_local_quat nd desiredWorldA
                                rc.value = q
                            )
                        )
                        cursor += 9
                    )
                )
            )
        )
    )
    true
)

fn g_pd_resolve_active_rot_ctrl nd =
(
    if not (isValidNode nd) do return undefined
    try (
        local rc = nd.rotation.controller
        if rc == undefined do return undefined
        for depth = 1 to 8 do (
            if rc == undefined do exit
            local c = classOf rc
            if c == Rotation_Layer then (
                local actLocal = try (rc.active) catch (0)
                local locIdx = 0
                if actLocal >= 1 and actLocal <= rc.count then (
                    locIdx = actLocal
                ) else (
                    local arr = #(nd)
                    local actIds = try (AnimLayerManager.getActiveLayersNodes arr) catch (undefined)
                    if actIds != undefined and actIds.count > 0 do (
                        local actNm = try (AnimLayerManager.getLayerName actIds[1]) catch ("")
                        if actNm != "" do (
                            for k = rc.count to 1 by -1 do (
                                if (try (rc.getLayerName k) catch ("")) == actNm do (locIdx = k; exit)
                            )
                        )
                        if locIdx == 0 do (
                            local lyrIds = try (AnimLayerManager.getNodesLayers arr) catch (undefined)
                            if lyrIds != undefined do locIdx = findItem lyrIds actIds[1]
                        )
                    )
                )
                if locIdx >= 1 and locIdx <= rc.count then (
                    rc = rc[locIdx].controller
                ) else exit
            ) else if c == Rotation_List then (
                local act = rc.active
                if act >= 1 and act <= rc.count then (
                    rc = rc[act].controller
                ) else exit
            ) else exit
        )
        return rc
    ) catch (
        return undefined
    )
)

fn g_pd_clear_rot_keys_range nodes_arr startF endF =
(
    local cleared = 0
    for nd in nodes_arr do (
        local tgt = g_pd_resolve_active_rot_ctrl nd
        if tgt != undefined do (
            local subList = #()
            local tCls = classOf tgt
            if tCls == Euler_XYZ or tCls == Local_Euler_XYZ then (
                append subList (try ((getSubAnim tgt 1).controller) catch (undefined))
                append subList (try ((getSubAnim tgt 2).controller) catch (undefined))
                append subList (try ((getSubAnim tgt 3).controller) catch (undefined))
            ) else (
                append subList tgt
            )
            for sc in subList do (
                if sc != undefined do (
                    local nk = try (numKeys sc) catch (0)
                    if nk > 0 do (
                        for k = nk to 1 by -1 do (
                            local kf = ((getKeyTime sc k).frame as float)
                            if kf >= (startF - 0.01) and kf <= (endF + 0.01) do (
                                try (deleteKey sc k; cleared += 1) catch ()
                            )
                        )
                    )
                )
            )
        )
    )
    return cleared
)

fn g_pd_set_auto_tangents_range nodes_arr startF endF =
(
    local touched = 0
    for nd in nodes_arr do (
        local tgt = g_pd_resolve_active_rot_ctrl nd
        if tgt != undefined do (
            local subList = #()
            local tCls = classOf tgt
            if tCls == Euler_XYZ or tCls == Local_Euler_XYZ then (
                append subList (try ((getSubAnim tgt 1).controller) catch (undefined))
                append subList (try ((getSubAnim tgt 2).controller) catch (undefined))
                append subList (try ((getSubAnim tgt 3).controller) catch (undefined))
            ) else (
                append subList tgt
            )
            for sc in subList do (
                if sc != undefined do (
                    local nk = try (numKeys sc) catch (0)
                    if nk > 0 do (
                        for k = 1 to nk do (
                            local kf = ((getKeyTime sc k).frame as float)
                            if kf >= (startF - 0.01) and kf <= (endF + 0.01) do (
                                try (
                                    sc.keys[k].inTangentType = #auto
                                    sc.keys[k].outTangentType = #auto
                                    touched += 1
                                ) catch ()
                            )
                        )
                    )
                )
            )
        )
    )
    return touched
)

fn g_pd_unwrap_euler_range nodes_arr startF endF =
(
    local unwrapped = 0
    for nd in nodes_arr do (
        local tgt = g_pd_resolve_active_rot_ctrl nd
        if tgt != undefined do (
            local tCls = classOf tgt
            if tCls == Euler_XYZ or tCls == Local_Euler_XYZ do (
                local subList = #(
                    (try ((getSubAnim tgt 1).controller) catch (undefined)),
                    (try ((getSubAnim tgt 2).controller) catch (undefined)),
                    (try ((getSubAnim tgt 3).controller) catch (undefined))
                )
                for sc in subList do (
                    if sc != undefined do (
                        local nk = try (numKeys sc) catch (0)
                        if nk >= 2 do (
                            local prevSet = false
                            local prevVal = 0.0
                            for k = 1 to nk do (
                                local kfPre = ((getKeyTime sc k).frame as float)
                                if kfPre < (startF - 0.01) then (
                                    prevVal = sc.keys[k].value as float
                                    prevSet = true
                                ) else exit
                            )
                            for k = 1 to nk do (
                                local kf = ((getKeyTime sc k).frame as float)
                                if kf >= (startF - 0.01) and kf <= (endF + 0.01) do (
                                    local v = sc.keys[k].value as float
                                    if prevSet then (
                                        local adj = v
                                        while (adj - prevVal) > 180.0 do adj -= 360.0
                                        while (adj - prevVal) < -180.0 do adj += 360.0
                                        if (abs (adj - v)) > 1e-3 do (
                                            try (sc.keys[k].value = adj; unwrapped += 1) catch ()
                                        )
                                        prevVal = adj
                                    ) else (
                                        prevVal = v
                                        prevSet = true
                                    )
                                )
                            )
                        )
                    )
                )
            )
        )
    )
    return unwrapped
)

fn g_pd_clear_prs_keys_range nodes_arr startF endF =
(
    for nd in nodes_arr do (
        if (isValidNode nd) do (
            try (g_pd_clear_rot_keys_range #(nd) startF endF) catch ()
        )
    )
    return true
)

g_pd_calibrate_rot_prop_sign()
"""

_BATCH_BAKE_MS_LOADED = False


def _ensure_batch_bake_fn():
    global _BATCH_BAKE_MS_LOADED
    if _BATCH_BAKE_MS_LOADED:
        return True
    try:
        rt.execute(_BATCH_BAKE_PRS_MAXSCRIPT)
        if not hasattr(rt, "g_pd_write_prs_rot_only") or not hasattr(rt, "piaodai_batch_write_prs_rot_keys") or not hasattr(rt, "g_pd_unwrap_euler_range"):
            raise RuntimeError("批量烘焙 MAXScript 全局函数未成功注册")
        _BATCH_BAKE_MS_LOADED = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化高速批量烘焙 MAXScript 失败:", exc)
        return False


def apply_prs_world_rot_only(node, target_rot_3x3, scale_3=(1.0, 1.0, 1.0), set_key=False):
    if not is_valid_node(node) or not _ensure_batch_bake_fn():
        return False
    try:
        sx, sy, sz = float(scale_3[0]), float(scale_3[1]), float(scale_3[2])
        r0, r1, r2 = target_rot_3x3
        return bool(
            rt.g_pd_write_prs_rot_only(
                node,
                float(r0[0] * sx), float(r0[1] * sx), float(r0[2] * sx),
                float(r1[0] * sy), float(r1[1] * sy), float(r1[2] * sy),
                float(r2[0] * sz), float(r2[1] * sz), float(r2[2] * sz),
                bool(set_key),
            )
        )
    except Exception:
        return False


def _ensure_batch_sample_fn():
    global _BATCH_MS_LOADED
    if _BATCH_MS_LOADED:
        return True
    try:
        rt.execute(_BATCH_SAMPLE_MAXSCRIPT)
        if not hasattr(rt, "piaodai_batch_sample_range") or not hasattr(rt, "piaodai_batch_sample_frames"):
            raise RuntimeError("批量采样 MAXScript 全局函数未成功注册")
        _BATCH_MS_LOADED = True
        return True
    except Exception:
        return False


class SingleChainUnit:
    """单条骨骼/控制器子链的几何绑定与写入单元。"""

    def __init__(self, nodes, ref_axis_mode="auto"):
        self.nodes = list(nodes)
        self.handles = [n.inode.handle for n in self.nodes]
        self.names = [str(n.name) for n in self.nodes]
        self.biped_flags = [is_biped_node(n) for n in self.nodes]
        self.ref_axis_mode = ref_axis_mode
        self.base_state = None
        self.capture_base(ref_axis_mode)

    def is_valid(self):
        return bool(self.nodes) and all(is_valid_node(n) for n in self.nodes)

    def has_biped(self):
        return any(self.biped_flags)

    def _build_frame_binding(self, geom, ref_axis_mode):
        rots = geom["rots"]
        dirs = geom["dirs"]
        f_ref = _detect_reference_frame(dirs, rots, ref_axis_mode)
        f_ref_t = m_transpose(f_ref)

        local_dirs = [vm_mul(d, f_ref_t) for d in dirs]
        base_local_frames = transport_frames(local_dirs, initial_side=(1.0, 0.0, 0.0))

        offsets = []
        base_world_frames = []
        for i in range(len(self.nodes)):
            wf = m_mul(base_local_frames[i], f_ref)
            base_world_frames.append(wf)
            offsets.append(m_mul(rots[i], m_transpose(wf)))

        return {
            "f_ref": f_ref,
            "rots": rots,
            "lengths": geom["lengths"],
            "scales": geom["scales"],
            "positions": geom["positions"],
            "raw_a3x3": geom["raw_a3x3"],
            "is_child_of_prev": geom["is_child_of_prev"],
            "base_local_frames": base_local_frames,
            "base_world_frames": base_world_frames,
            "offsets": offsets,
        }

    def capture_base(self, ref_axis_mode=None):
        if ref_axis_mode is not None:
            self.ref_axis_mode = ref_axis_mode
        geom = _compute_chain_geometry_at_current_time(self.nodes)
        self.base_state = self._build_frame_binding(geom, self.ref_axis_mode)
        self.base_state["raw_transforms"] = [rt.copy(n.transform) for n in self.nodes]
        self.base_state["raw_biped_quats"] = [
            rt.biped.getTransform(n, rt.Name("rotation")) if is_bip else None
            for n, is_bip in zip(self.nodes, self.biped_flags)
        ]
        return self.base_state

    def sample_current_binding(self, ref_axis_mode=None):
        mode = ref_axis_mode or self.ref_axis_mode
        geom = _compute_chain_geometry_at_current_time(self.nodes)
        return self._build_frame_binding(geom, mode)

    def apply_solved_frames(
        self,
        solved_local_frames,
        solved_local_points=None,
        binding=None,
        set_key=False,
        drive_unparented_pos=True,
        in_world_frames=False,
        target_anim_layer=None,
        include_root=True,
    ):
        state = binding or self.base_state
        f_ref = state["f_ref"]
        offsets = state["offsets"]
        scales = state["scales"]
        is_child = state["is_child_of_prev"]

        root_pos = (
            float(self.nodes[0].transform.row4.x),
            float(self.nodes[0].transform.row4.y),
            float(self.nodes[0].transform.row4.z),
        )
        start_i = 0 if include_root else 1

        def _write():
            for i in range(start_i, len(self.nodes)):
                node = self.nodes[i]
                if in_world_frames:
                    wf = solved_local_frames[i]
                else:
                    wf = m_mul(solved_local_frames[i], f_ref)
                target_rot = m_mul(offsets[i], wf)

                if self.biped_flags[i]:
                    tm = build_max_matrix3(target_rot, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                    rt.biped.setTransform(node, rt.Name("rotation"), tm.rotationPart, bool(set_key))
                else:
                    need_pos = (
                        i > 0
                        and drive_unparented_pos
                        and not is_child[i]
                        and solved_local_points is not None
                        and i < len(solved_local_points)
                    )
                    if not need_pos and apply_prs_world_rot_only(node, target_rot, scale_3=scales[i], set_key=bool(set_key)):
                        continue
                    cur_tm = node.transform
                    cur_pos = (float(cur_tm.row4.x), float(cur_tm.row4.y), float(cur_tm.row4.z))
                    if need_pos:
                        rel_w = vm_mul(solved_local_points[i], f_ref)
                        cur_pos = v_add(root_pos, rel_w)
                    new_tm = build_max_matrix3(target_rot, scales[i], cur_pos)
                    node.transform = new_tm

        if set_key:
            with safe_animate(True):
                _write()
        else:
            with safe_animate(False):
                _write()

    def restore_base(self, set_key=False):
        if not self.is_valid() or self.base_state is None:
            return
        raw_tms = self.base_state["raw_transforms"]
        raw_quats = self.base_state["raw_biped_quats"]

        def _do():
            for i, node in enumerate(self.nodes):
                if self.biped_flags[i]:
                    if raw_quats[i] is not None:
                        rt.biped.setTransform(node, rt.Name("rotation"), raw_quats[i], bool(set_key))
                else:
                    rot_b, sc_b, _pos_b = get_matrix_components(raw_tms[i])
                    is_ch = self.base_state.get("is_child_of_prev") or [True] * len(self.nodes)
                    if (i == 0 or (i < len(is_ch) and is_ch[i])) and apply_prs_world_rot_only(node, rot_b, scale_3=sc_b, set_key=bool(set_key)):
                        continue
                    node.transform = rt.copy(raw_tms[i])

        if set_key:
            with safe_animate(True):
                _do()
        else:
            with safe_animate(False):
                _do()


class ChainSession:
    """管理一条或多条被绑定的 3ds Max 骨骼/控制器链（完全兼容单链与多链）。"""

    def __init__(self, chains_or_nodes, ref_axis_mode="auto"):
        if chains_or_nodes and isinstance(chains_or_nodes[0], (list, tuple)):
            raw_chains = [list(c) for c in chains_or_nodes if c]
        else:
            raw_chains = [list(chains_or_nodes)] if chains_or_nodes else []

        self.ref_axis_mode = ref_axis_mode
        self.base_frame_num = int(rt.currentTime.frame)
        self.chains = [SingleChainUnit(c, ref_axis_mode=ref_axis_mode) for c in raw_chains]
        self.pre_bake_snapshot = None

    @property
    def chain_count(self):
        return len(self.chains)

    @property
    def total_joint_count(self):
        return sum(len(c.nodes) for c in self.chains)

    @property
    def nodes(self):
        return self.chains[0].nodes if self.chains else []

    @property
    def all_nodes(self):
        return [n for c in self.chains for n in c.nodes]

    @property
    def names(self):
        return self.chains[0].names if self.chains else []

    @property
    def biped_flags(self):
        return self.chains[0].biped_flags if self.chains else []

    @property
    def base_state(self):
        return self.chains[0].base_state if self.chains else None

    def is_valid(self):
        return bool(self.chains) and all(c.is_valid() for c in self.chains)

    def has_biped(self):
        return any(c.has_biped() for c in self.chains)

    def capture_base(self, ref_axis_mode=None):
        if ref_axis_mode is not None:
            self.ref_axis_mode = ref_axis_mode
        if not self.is_valid():
            raise RuntimeError("当前链条中的部分节点已失效，请重新拾取链条。")
        self.base_frame_num = int(rt.currentTime.frame)
        for c in self.chains:
            c.capture_base(self.ref_axis_mode)
        return self.base_state



    def sample_frame_bindings(self, frame, ref_axis_mode=None):
        mode = ref_axis_mode or self.ref_axis_mode
        with pymxs.attime(frame):
            return [c.sample_current_binding(mode) for c in self.chains]

    def sample_range_bindings(self, start_frame, end_frame, ref_axis_mode=None, step=1.0):
        """批量采样整段帧区间的全部链条绑定数据（支持整数步长与非整数亚帧步长如 0.5/0.25）。"""
        from .wave_follow_solver import build_bake_frame_list
        frame_list = build_bake_frame_list(start_frame, end_frame, step=step)
        return self.sample_frames_bindings(frame_list, ref_axis_mode=ref_axis_mode)

    def sample_frames_bindings(self, frame_list, ref_axis_mode=None):
        """按给定帧序列（支持整数帧与小数亚帧）一次性高速批量采样全部链条绑定数据。"""
        frames = list(frame_list or ())
        mode = ref_axis_mode or self.ref_axis_mode
        if not frames:
            return {}
        if not self.chains or not _ensure_batch_sample_fn():
            return {f: self.sample_frame_bindings(f, ref_axis_mode=mode) for f in frames}

        try:
            flat_nodes = []
            counts = []
            for ch in self.chains:
                counts.append(len(ch.nodes))
                flat_nodes.extend(ch.nodes)
            ms_nodes = rt.Array(*flat_nodes)
            ms_counts = rt.Array(*(int(c) for c in counts))
            is_contig_int = (
                all(isinstance(f, int) for f in frames)
                and len(frames) >= 1
                and frames == list(range(frames[0], frames[-1] + 1))
            )
            if is_contig_int:
                raw_frames = rt.piaodai_batch_sample_range(ms_nodes, ms_counts, int(frames[0]), int(frames[-1]))
            else:
                ms_frames = rt.Array(*(float(f) for f in frames))
                raw_frames = rt.piaodai_batch_sample_frames(ms_nodes, ms_counts, ms_frames)
            if raw_frames is None or len(raw_frames) != len(frames):
                raise RuntimeError("Batch sampler returned unexpected frame count")

            out = {}
            for offset, f in enumerate(frames):
                f_chains_raw = raw_frames[offset]
                if f_chains_raw is None or len(f_chains_raw) != len(self.chains):
                    out[f] = self.sample_frame_bindings(f, ref_axis_mode=mode)
                    continue
                f_bindings = []
                for c_idx, ch in enumerate(self.chains):
                    c_raw = f_chains_raw[c_idx]
                    rows_raw, pos_raw, tip_raw = c_raw[0], c_raw[1], c_raw[2]
                    n = len(ch.nodes)
                    rots, scales, positions, raw_a3x3 = [], [], [], []
                    for j in range(n):
                        r_rows = rows_raw[j]
                        p_xyz = pos_raw[j]
                        a3 = (
                            (float(r_rows[0][0]), float(r_rows[0][1]), float(r_rows[0][2])),
                            (float(r_rows[1][0]), float(r_rows[1][1]), float(r_rows[1][2])),
                            (float(r_rows[2][0]), float(r_rows[2][1]), float(r_rows[2][2])),
                        )
                        r_mat, s_xyz = _decompose_a3x3_rs(a3)
                        rots.append(r_mat)
                        scales.append(s_xyz)
                        positions.append((float(p_xyz[0]), float(p_xyz[1]), float(p_xyz[2])))
                        raw_a3x3.append(a3)

                    lengths = []
                    dirs = []
                    for j in range(n - 1):
                        delta = v_sub(positions[j + 1], positions[j])
                        L = v_len(delta)
                        if L < 1e-5:
                            L = 1.0
                            d = rots[j][0]
                        else:
                            d = v_scale(delta, 1.0 / L)
                        lengths.append(L)
                        dirs.append(d)

                    if n == 1:
                        tip_dir = rots[0][0]
                        tip_len = 10.0
                    else:
                        prev_local_aim = vm_mul(dirs[-1], m_transpose(rots[-2]))
                        tip_dir = v_norm(vm_mul(prev_local_aim, rots[-1]), dirs[-1])
                        tip_len = sum(lengths) / float(len(lengths))

                    t_val = float(tip_raw[0])
                    if t_val > 1e-4:
                        tip_len = t_val
                        tip_dir = v_norm((float(tip_raw[1]), float(tip_raw[2]), float(tip_raw[3])), tip_dir)
                    elif t_val < -1e-4:
                        tip_len = -t_val

                    lengths.append(max(1e-3, tip_len))
                    dirs.append(v_norm(tip_dir))

                    is_child = (
                        ch.base_state.get("is_child_of_prev")
                        if (ch.base_state and len(ch.base_state.get("is_child_of_prev", [])) == n)
                        else [False] + [True] * max(0, n - 1)
                    )
                    geom = {
                        "positions": positions,
                        "rots": rots,
                        "scales": scales,
                        "raw_a3x3": raw_a3x3,
                        "lengths": lengths,
                        "dirs": dirs,
                        "is_child_of_prev": is_child,
                    }
                    f_bindings.append(ch._build_frame_binding(geom, mode))
                out[f] = f_bindings
            return out
        except Exception:
            return {f: self.sample_frame_bindings(f, ref_axis_mode=mode) for f in frames}

    def sample_frame_binding(self, frame, ref_axis_mode=None):
        return self.sample_frame_bindings(frame, ref_axis_mode)[0]

    def apply_solved_all(
        self,
        solved_list,
        bindings=None,
        set_key=False,
        drive_unparented_pos=True,
        in_world_frames=False,
        target_anim_layer=None,
        include_root=True,
    ):
        if not self.is_valid():
            raise RuntimeError("链条节点已失效，请重新拾取。")
        for idx, c in enumerate(self.chains):
            item = solved_list[idx]
            if isinstance(item, dict):
                frames = item["frames"]
                pts = item.get("points")
            else:
                frames = item
                pts = None
            b = bindings[idx] if bindings is not None else None
            c.apply_solved_frames(
                frames,
                solved_local_points=pts,
                binding=b,
                set_key=set_key,
                drive_unparented_pos=drive_unparented_pos,
                in_world_frames=in_world_frames,
                target_anim_layer=target_anim_layer,
                include_root=include_root,
            )

    def restore_base(self, set_key=False):
        if not self.is_valid():
            return
        for c in self.chains:
            c.restore_base(set_key=set_key)

    def batch_write_prs_chunk(
        self,
        chunk_frames,
        solved_by_frame,
        bindings_by_frame,
        drive_unparented_pos=False,
        in_world_frames=True,
        include_root=True,
    ):
        if self.has_biped() or not self.is_valid() or not chunk_frames:
            return False
        if not _ensure_batch_bake_fn():
            return False

        start_j = 0 if include_root else 1
        rot_nodes, rot_map = [], []
        tm_nodes, tm_map = [], []
        for c_idx, ch in enumerate(self.chains):
            is_ch = ch.base_state.get("is_child_of_prev") or [True] * len(ch.nodes)
            for j in range(start_j, len(ch.nodes)):
                need_tm = bool(drive_unparented_pos and j > 0 and j < len(is_ch) and not is_ch[j])
                if need_tm:
                    tm_nodes.append(ch.nodes[j])
                    tm_map.append((c_idx, j))
                else:
                    rot_nodes.append(ch.nodes[j])
                    rot_map.append((c_idx, j))
        if not rot_nodes and not tm_nodes:
            return True

        ms_frames = rt.Array(*[int(f) if isinstance(f, int) else float(f) for f in chunk_frames])

        if rot_nodes:
            flat_rot9 = []
            for f in chunk_frames:
                solved_list = solved_by_frame[f]
                b_list = bindings_by_frame[f]
                for c_idx, j in rot_map:
                    state = b_list[c_idx]
                    item = solved_list[c_idx]
                    wf = item[j] if in_world_frames else m_mul(item["frames"][j], state["f_ref"])
                    target_rot = m_mul(state["offsets"][j], wf)
                    sx, sy, sz = state["scales"][j]
                    flat_rot9.extend((
                        float(target_rot[0][0] * sx), float(target_rot[0][1] * sx), float(target_rot[0][2] * sx),
                        float(target_rot[1][0] * sy), float(target_rot[1][1] * sy), float(target_rot[1][2] * sy),
                        float(target_rot[2][0] * sz), float(target_rot[2][1] * sz), float(target_rot[2][2] * sz),
                    ))
            try:
                if not bool(rt.piaodai_batch_write_prs_rot_keys(rt.Array(*rot_nodes), ms_frames, rt.Array(*flat_rot9))):
                    return False
            except Exception as exc:
                print("[飘带插件] 原生批量旋转烘焙回退:", exc)
                return False

        if tm_nodes:
            flat_tm12 = []
            for f in chunk_frames:
                solved_list = solved_by_frame[f]
                b_list = bindings_by_frame[f]
                for c_idx, j in tm_map:
                    state = b_list[c_idx]
                    item = solved_list[c_idx]
                    f_ref = state["f_ref"]
                    scales = state["scales"]
                    positions = state["positions"]
                    root_pos = positions[0]
                    if in_world_frames:
                        wf = item[j]
                        local_pts = None
                    else:
                        wf = m_mul(item["frames"][j], f_ref)
                        local_pts = item.get("points")
                    target_rot = m_mul(state["offsets"][j], wf)
                    sx, sy, sz = scales[j]
                    if local_pts is not None and j < len(local_pts):
                        cur_pos = v_add(root_pos, vm_mul(local_pts[j], f_ref))
                    else:
                        cur_pos = positions[j]
                    flat_tm12.extend((
                        float(target_rot[0][0] * sx), float(target_rot[0][1] * sx), float(target_rot[0][2] * sx),
                        float(target_rot[1][0] * sy), float(target_rot[1][1] * sy), float(target_rot[1][2] * sy),
                        float(target_rot[2][0] * sz), float(target_rot[2][1] * sz), float(target_rot[2][2] * sz),
                        float(cur_pos[0]), float(cur_pos[1]), float(cur_pos[2]),
                    ))
            try:
                if not bool(rt.piaodai_batch_write_prs_keys(rt.Array(*tm_nodes), ms_frames, rt.Array(*flat_tm12))):
                    return False
            except Exception as exc:
                print("[飘带插件] 原生批量矩阵烘焙回退:", exc)
                return False

        return True

    def take_range_snapshot(self, start_frame, end_frame, step=1.0):
        if not self.is_valid():
            return
        from .wave_follow_solver import build_bake_frame_list
        sf, ef = float(start_frame), float(end_frame)
        if ef < sf:
            sf, ef = ef, sf
        snap_frames = build_bake_frame_list(sf, ef, step=step)
        snap = {}
        for f in snap_frames:
            with pymxs.attime(f):
                frame_chains = []
                for c in self.chains:
                    entries = []
                    for i, node in enumerate(c.nodes):
                        if c.biped_flags[i]:
                            entries.append(("biped", rt.biped.getTransform(node, rt.Name("rotation"))))
                        else:
                            rot, sc, pos = get_matrix_components(node.transform)
                            entries.append(("prs", (rot, sc, pos)))
                    frame_chains.append(entries)
                snap[f] = frame_chains
        self.pre_bake_snapshot = snap
        self.pre_bake_range = (sf, ef)

    def _collect_prs_nodes(self, include_root=True):
        start_idx = 0 if include_root else 1
        nodes = []
        for c in self.chains:
            for i in range(start_idx, len(c.nodes)):
                node = c.nodes[i]
                if is_valid_node(node) and not c.biped_flags[i]:
                    nodes.append(node)
        return nodes

    def set_auto_tangents_in_range(self, start_f, end_f, include_root=True):
        nodes = self._collect_prs_nodes(include_root=include_root)
        if not nodes or not _ensure_batch_bake_fn():
            return 0
        try:
            return int(rt.g_pd_set_auto_tangents_range(rt.Array(*nodes), float(start_f), float(end_f)))
        except Exception as exc:
            print("[飘带插件] 设置平滑切线失败:", exc)
            return 0

    def unwrap_euler_in_range(self, start_f, end_f, include_root=True):
        nodes = self._collect_prs_nodes(include_root=include_root)
        if not nodes or not _ensure_batch_bake_fn():
            return 0
        try:
            return int(rt.g_pd_unwrap_euler_range(rt.Array(*nodes), float(start_f), float(end_f)))
        except Exception as exc:
            print("[飘带插件] 欧拉展开失败:", exc)
            return 0

    def clear_keys_for_sparse_bake(self, start_f, end_f, include_root=True):
        nodes = self._collect_prs_nodes(include_root=include_root)
        if not nodes or not _ensure_batch_bake_fn():
            return 0
        try:
            return int(rt.g_pd_clear_rot_keys_range(rt.Array(*nodes), float(start_f), float(end_f)))
        except Exception as exc:
            print("[飘带插件] 清除旧关键帧失败:", exc)
            return 0

    def _clear_keys_in_range(self, start_f, end_f):
        nodes = self._collect_prs_nodes(include_root=True)
        if not nodes or not _ensure_batch_bake_fn():
            return
        try:
            rt.g_pd_clear_prs_keys_range(rt.Array(*nodes), float(start_f), float(end_f))
        except Exception:
            pass

    def restore_range_snapshot(self):
        if not self.is_valid() or not self.pre_bake_snapshot:
            return False
        cur_t = rt.currentTime
        frames = sorted(self.pre_bake_snapshot.keys())
        sf, ef = getattr(self, "pre_bake_range", (frames[0], frames[-1]))
        with safe_redraw_off(), pymxs.undo(False):
            self._clear_keys_in_range(sf, ef)
            with safe_animate(True):
                for f in frames:
                    rt.sliderTime = f
                    for c_idx, entries in enumerate(self.pre_bake_snapshot[f]):
                        if c_idx >= len(self.chains):
                            break
                        c = self.chains[c_idx]
                        for i, (kind, val) in enumerate(entries):
                            node = c.nodes[i]
                            if not is_valid_node(node):
                                continue
                            if kind == "biped":
                                rt.biped.setTransform(node, rt.Name("rotation"), val, True)
                            elif kind == "prs":
                                rot, sc, pos = val
                                if not apply_prs_world_rot_only(node, rot, scale_3=sc, set_key=True):
                                    node.transform = build_max_matrix3(rot, sc, pos)
        rt.sliderTime = cur_t
        rt.redrawViews()
        return True

    def straighten_at_current_frame(self, set_key=True):
        if not self.is_valid():
            return 0
        cur_f = int(rt.currentTime.frame)
        cur_bindings = self.sample_frame_bindings(cur_f)
        solved_wfs = []
        for b in cur_bindings:
            bwfs = b["base_world_frames"]
            n = len(bwfs)
            if n <= 1:
                solved_wfs.append(list(bwfs))
                continue
            root_f = bwfs[0]
            root_dir = root_f[2]
            chain_wfs = [root_f]
            for i in range(1, n):
                fi = bwfs[i]
                rot_align = m_min_rotation(fi[2], root_dir)
                new_side = vm_mul(fi[0], rot_align)
                chain_wfs.append(m_orthonormalize_frame(new_side, root_dir))
            solved_wfs.append(chain_wfs)
        self.apply_solved_all(
            solved_wfs,
            bindings=cur_bindings,
            set_key=bool(set_key),
            drive_unparented_pos=False,
            in_world_frames=True,
        )
        return self.total_joint_count
_MXS_BK_KEY_OPS_READY = False

_MXS_BK_KEY_OPS_SCRIPT = r"""
fn g_pd_bk_is_biped_node nd =
(
    if not (isValidNode nd) do return false
    try (
        if (classOf nd) == Biped_Object do return true
        if nd.controller != undefined do (
            local cls = (classOf nd.controller) as string
            if cls == "Vertical_Horizontal_Turn" or cls == "BipSlave_Control" or cls == "Footsteps" do return true
        )
    ) catch ()
    return false
)

fn g_pd_bk_append_unique_time tf sf ef outArr =
(
    if tf >= (sf - 0.001) and tf <= (ef + 0.001) do (
        local dup = false
        for ex in outArr do (
            if (abs (ex - tf)) < 0.001 do (dup = true; exit)
        )
        if not dup do append outArr tf
    )
)

fn g_pd_bk_collect_direct_keys ctrl sf ef outArr =
(
    if ctrl == undefined do return ok
    local got = false
    try (
        local nk = try (numKeys ctrl) catch (0)
        if nk > 0 do (
            for k = 1 to nk do (
                local tf = ((getKeyTime ctrl k).frame as float)
                g_pd_bk_append_unique_time tf sf ef outArr
                got = true
            )
        )
    ) catch ()
    if not got do (
        try (
            local ks = ctrl.keys
            if ks != undefined and ks.count > 0 do (
                for k = 1 to ks.count do (
                    local tf = ((ks[k].time).frame as float)
                    g_pd_bk_append_unique_time tf sf ef outArr
                )
            )
        ) catch ()
    )
)

fn g_pd_bk_collect_key_times ctrl sf ef outArr depth:0 =
(
    if ctrl == undefined or depth > 8 do return ok
    try (
        g_pd_bk_collect_direct_keys ctrl sf ef outArr
        local nSubs = try (ctrl.numSubs) catch (0)
        if nSubs > 0 do (
            for s = 1 to nSubs do (
                local sub = try (getSubAnim ctrl s) catch (undefined)
                if sub != undefined do (
                    local sc = try (sub.controller) catch (undefined)
                    if sc != undefined and sc != ctrl do (
                        g_pd_bk_collect_key_times sc sf ef outArr depth:(depth + 1)
                    )
                )
            )
        )
    ) catch ()
)

fn g_pd_bk_get_biped_subctrls nd =
(
    local out = #()
    if not (isValidNode nd) do return out
    local cls = try ((classOf nd.controller) as string) catch ("")
    if cls == "Vertical_Horizontal_Turn" then (
        try (if nd.controller.vertical != undefined and nd.controller.vertical.controller != undefined do appendIfUnique out nd.controller.vertical.controller) catch ()
        try (if nd.controller.horizontal != undefined and nd.controller.horizontal.controller != undefined do appendIfUnique out nd.controller.horizontal.controller) catch ()
        try (if nd.controller.turning != undefined and nd.controller.turning.controller != undefined do appendIfUnique out nd.controller.turning.controller) catch ()
    ) else (
        try (if nd.controller != undefined do appendIfUnique out nd.controller) catch ()
        try (if nd.transform.controller != undefined do appendIfUnique out nd.transform.controller) catch ()
    )
    return out
)

fn g_pd_bk_collect_biped_all_key_times nd sf ef outArr =
(
    if not (isValidNode nd) do return ok
    local bCtrls = g_pd_bk_get_biped_subctrls nd
    -- 第 1 层 & 第 2 层：遍历 Biped 主轨道、.keys 以及全部子轨道（兼容四元数 / Euler 欧拉 / Biped 动画层 / COM）
    for bc in bCtrls do (
        g_pd_bk_collect_key_times bc sf ef outArr depth:0
    )
    -- 第 3 层兜底：若仍为空，直接扫描节点 Transform SubAnim 下的全部子控制器与 keys
    if outArr.count == 0 do (
        try (
            local tSub = try (nd[#transform]) catch (undefined)
            if tSub != undefined do (
                local tc = try (tSub.controller) catch (undefined)
                if tc != undefined do g_pd_bk_collect_key_times tc sf ef outArr depth:0
                local nts = try (tSub.numSubs) catch (0)
                for s = 1 to nts do (
                    local ss = try (getSubAnim tSub s) catch (undefined)
                    if ss != undefined and ss.controller != undefined do (
                        g_pd_bk_collect_key_times ss.controller sf ef outArr depth:0
                    )
                )
            )
        ) catch ()
    )
)

fn g_pd_bk_get_biped_track_key nd =
(
    if not (isValidNode nd) do return ""
    try (
        local cls = try ((classOf nd.controller) as string) catch ("")
        if cls == "Vertical_Horizontal_Turn" do return ("com_" + ((nd.inode.handle) as string))
        if (not (g_pd_bk_is_biped_node nd)) do return ""
        local rootH = 0
        try (
            local rn = nd.controller.rootNode
            if isValidNode rn do rootH = rn.inode.handle
        ) catch ()
        -- 3ds Max Biped 同一骨架(rootNode)下，所有相同 bodyPart ID (idPt.x) 的连杆均共用同一条旋转关键帧轨道
        -- （含 Spine=9, Tail=10, Neck=17, Pony1/2=18/19, Arms=1/2, Legs=5/6 等；单节部位天然唯一）
        local idPt = try (biped.getIdLink nd) catch (undefined)
        if idPt != undefined do (
            local pid = (idPt.x as integer)
            if pid >= 0 do return ("bip_" + (rootH as string) + "_p" + (pid as string))
        )
        return ("bip_h_" + ((nd.inode.handle) as string))
    ) catch (
        return ""
    )
)

fn g_pd_bk_get_prev_next_keys nd curF sf ef =
(
    if not (isValidNode nd) do return #(false, 0.0, false, 0.0)
    local times = #()
    try (
        if (g_pd_bk_is_biped_node nd) then (
            g_pd_bk_collect_biped_all_key_times nd sf ef times
        ) else (
            local tgt = g_pd_resolve_active_rot_ctrl nd
            if tgt != undefined do g_pd_bk_collect_key_times tgt sf ef times depth:0
        )
    ) catch ()
    sort times
    local hasPrev = false
    local prevF = 0.0
    local hasNext = false
    local nextF = 0.0
    for t in times do (
        if t < (curF - 0.005) do (
            hasPrev = true
            prevF = t
        )
        if (not hasNext) and t > (curF + 0.005) do (
            hasNext = true
            nextF = t
        )
    )
    return #(hasPrev, prevF, hasNext, nextF)
)

fn g_pd_bk_get_rot_key_times nd sf ef =
(
    local times = #()
    if not (isValidNode nd) do return times
    try (
        if (g_pd_bk_is_biped_node nd) then (
            g_pd_bk_collect_biped_all_key_times nd sf ef times
        ) else (
            local tgt = g_pd_resolve_active_rot_ctrl nd
            if tgt != undefined do g_pd_bk_collect_key_times tgt sf ef times depth:0
        )
    ) catch ()
    sort times
    return times
)

fn g_pd_bk_snapshot_all_key_times ctrl =
(
    local arr = #()
    if ctrl == undefined do return arr
    local nk = try (numKeys ctrl) catch (0)
    if nk > 0 then (
        for k = 1 to nk do (
            append arr ((getKeyTime ctrl k).frame as float)
        )
    ) else (
        try (
            local ks = ctrl.keys
            if ks != undefined and ks.count > 0 do (
                for k = 1 to ks.count do append arr ((ks[k].time).frame as float)
            )
        ) catch ()
    )
    sort arr
    return arr
)

fn g_pd_bk_count_keys_in_range ctrl sf ef =
(
    if ctrl == undefined do return 0
    local allT = g_pd_bk_snapshot_all_key_times ctrl
    local cnt = 0
    for tf in allT do (
        if tf >= (sf - 0.005) and tf <= (ef + 0.005) do cnt += 1
    )
    return cnt
)

fn g_pd_bk_key_times_changed arrA arrB =
(
    if arrA.count != arrB.count do return true
    for i = 1 to arrA.count do (
        if (abs (arrA[i] - arrB[i])) > 0.005 do return true
    )
    return false
)

fn g_pd_bk_move_ctrl_native ctrl deltaF sf ef =
(
    if ctrl == undefined or (abs deltaF) < 1e-5 do return 0
    local tickTol = amax #(0.005, (1.0 / (amax #(1.0, (ticksPerFrame as float)))) * 1.5)
    local beforeAll = g_pd_bk_snapshot_all_key_times ctrl
    if beforeAll.count <= 0 do return 0
    local cnt = 0
    for tf in beforeAll do (
        if tf >= (sf - tickTol) and tf <= (ef + tickTol) do cnt += 1
    )
    if cnt <= 0 do return 0

    -- Tier 1: 原生 C++ selectKeys + moveKeys（100% 保留手调贝塞尔手柄与 Biped 轨迹属性）
    try (
        deselectKeys ctrl
        selectKeys ctrl (interval ((sf - tickTol) as time) ((ef + tickTol) as time))
        moveKeys ctrl (deltaF as time) #selection
        deselectKeys ctrl
    ) catch ()
    local afterT1 = g_pd_bk_snapshot_all_key_times ctrl
    if (g_pd_bk_key_times_changed beforeAll afterT1) do return cnt

    -- Tier 2 兜底：按防碰撞顺序直接修改 keys[k].time（兼容 Biped 四元数/Euler/插件控制器）
    try (
        local ks = try (ctrl.keys) catch (undefined)
        local nk3 = if ks != undefined then ks.count else (try (numKeys ctrl) catch (0))
        if nk3 > 0 do (
            if deltaF >= 0.0 then (
                for k = nk3 to 1 by -1 do (
                    local tf = if ks != undefined then ((ks[k].time).frame as float) else ((getKeyTime ctrl k).frame as float)
                    if tf >= (sf - tickTol) and tf <= (ef + tickTol) do (
                        try (ctrl.keys[k].time = ((tf + deltaF) as time)) catch ()
                    )
                )
            ) else (
                for k = 1 to nk3 do (
                    local tf = if ks != undefined then ((ks[k].time).frame as float) else ((getKeyTime ctrl k).frame as float)
                    if tf >= (sf - tickTol) and tf <= (ef + tickTol) do (
                        try (ctrl.keys[k].time = ((tf + deltaF) as time)) catch ()
                    )
                )
            )
            try (sortKeys ctrl) catch ()
        )
    ) catch ()
    local afterT2 = g_pd_bk_snapshot_all_key_times ctrl
    if (g_pd_bk_key_times_changed beforeAll afterT2) do return cnt
    return 0
)

fn g_pd_bk_move_ctrl_tree_native ctrl deltaF sf ef depth:0 =
(
    if ctrl == undefined or depth > 6 do return 0
    local moved = g_pd_bk_move_ctrl_native ctrl deltaF sf ef
    if moved > 0 do return moved
    local subMoved = 0
    local nSubs = try (ctrl.numSubs) catch (0)
    if nSubs > 0 do (
        for s = 1 to nSubs do (
            local sub = try (getSubAnim ctrl s) catch (undefined)
            if sub != undefined do (
                local sc = try (sub.controller) catch (undefined)
                if sc != undefined and sc != ctrl do (
                    subMoved += g_pd_bk_move_ctrl_tree_native sc deltaF sf ef depth:(depth + 1)
                )
            )
        )
    )
    return subMoved
)

fn g_pd_bk_clear_ctrl_tree_range ctrl sf ef depth:0 =
(
    if ctrl == undefined or depth > 6 do return 0
    local cleared = 0
    local cnt = g_pd_bk_count_keys_in_range ctrl sf ef
    if cnt > 0 do (
        try (
            deselectKeys ctrl
            selectKeys ctrl (interval ((sf - 0.005) as time) ((ef + 0.005) as time))
            deleteKeys ctrl #selection
            deselectKeys ctrl
            cleared += cnt
        ) catch ()
    )
    local nSubs = try (ctrl.numSubs) catch (0)
    if nSubs > 0 do (
        for s = 1 to nSubs do (
            local sub = try (getSubAnim ctrl s) catch (undefined)
            if sub != undefined do (
                local sc = try (sub.controller) catch (undefined)
                if sc != undefined and sc != ctrl do (
                    cleared += g_pd_bk_clear_ctrl_tree_range sc sf ef depth:(depth + 1)
                )
            )
        )
    )
    return cleared
)

fn g_pd_bk_clear_biped_keys_range nd sf ef =
(
    if not (isValidNode nd) do return 0
    local bCtrls = g_pd_bk_get_biped_subctrls nd
    local cleared = 0
    for bc in bCtrls do (
        cleared += g_pd_bk_clear_ctrl_tree_range bc sf ef depth:0
    )
    return cleared
)

fn g_pd_bk_offset_sub_ctrl sc deltaF sf ef loopWrap =
(
    if sc == undefined do return 0
    local nk = try (numKeys sc) catch (0)
    if nk <= 0 do return 0
    local span = (ef - sf) as float
    if loopWrap and span <= 1e-4 do loopWrap = false

    -- 非循环模式直接走原生 C++ selectKeys + moveKeys，100% 保留手调贝塞尔手柄斜率与长度
    if not loopWrap do (
        local natCnt = g_pd_bk_move_ctrl_native sc deltaF sf ef
        if natCnt > 0 do return natCnt
    )

    local hasStartKey = false
    for k = 1 to nk do (
        local tf0 = ((getKeyTime sc k).frame as float)
        if (abs (tf0 - sf)) < 0.005 do (hasStartKey = true; exit)
    )

    local snap = #()
    local delIdx = #()
    for k = 1 to nk do (
        local tf = ((getKeyTime sc k).frame as float)
        if tf >= (sf - 0.005) and tf <= (ef + 0.005) do (
            append delIdx k
            if loopWrap and hasStartKey and (abs (tf - ef)) < 0.005 do continue
            local ko = sc.keys[k]
            local newT = tf + deltaF
            if loopWrap then (
                local rel = mod (newT - sf) span
                if rel < 0.0 do rel += span
                if (abs (rel - span)) < 0.002 do rel = 0.0
                newT = sf + rel
            )
            local inT = try (ko.inTangentType) catch (#auto)
            local outT = try (ko.outTangentType) catch (#auto)
            local dup = false
            for ex in snap do (
                if (abs ((ex[1] as float) - newT)) < 0.005 do (dup = true; exit)
            )
            if not dup do append snap #(newT, ko.value, inT, outT)
        )
    )
    if snap.count == 0 do return 0
    for i = delIdx.count to 1 by -1 do (
        try (deleteKey sc delIdx[i]) catch ()
    )
    local written = 0
    for item in snap do (
        local tVal = (item[1] as float)
        local exIdx = try (getKeyIndex sc (tVal as time)) catch (0)
        local kNew = if exIdx > 0 then sc.keys[exIdx] else (try (addNewKey sc (tVal as time)) catch (undefined))
        if kNew != undefined do (
            try (kNew.value = item[2]) catch ()
            try (kNew.inTangentType = item[3]) catch ()
            try (kNew.outTangentType = item[4]) catch ()
            written += 1
        )
    )
    try (sortKeys sc) catch ()
    if loopWrap and span > 1e-4 and snap.count >= 2 do (
        local idx0 = try (getKeyIndex sc (sf as time)) catch (0)
        if idx0 > 0 then (
            local idxEnd = try (getKeyIndex sc (ef as time)) catch (0)
            local kEnd = if idxEnd > 0 then sc.keys[idxEnd] else (try (addNewKey sc (ef as time)) catch (undefined))
            if kEnd != undefined do (
                try (kEnd.value = sc.keys[idx0].value) catch ()
                try (kEnd.inTangentType = sc.keys[idx0].inTangentType) catch ()
                try (kEnd.outTangentType = sc.keys[idx0].outTangentType) catch ()
            )
        ) else (
            local minIt = snap[1]
            local maxIt = snap[1]
            for it in snap do (
                if (it[1] as float) < (minIt[1] as float) do minIt = it
                if (it[1] as float) > (maxIt[1] as float) do maxIt = it
            )
            local gPreT = ((maxIt[1] as float) - span)
            local gPostT = ((minIt[1] as float) + span)
            local preEx = (try (getKeyIndex sc (gPreT as time)) catch (0)) > 0
            local postEx = (try (getKeyIndex sc (gPostT as time)) catch (0)) > 0
            if not preEx do (
                local kp = try (addNewKey sc (gPreT as time)) catch (undefined)
                if kp != undefined do try (kp.value = maxIt[2]) catch ()
            )
            if not postEx do (
                local kq = try (addNewKey sc (gPostT as time)) catch (undefined)
                if kq != undefined do try (kq.value = minIt[2]) catch ()
            )
            local bVal = try (at time (sf as time) sc.value) catch (undefined)
            if not preEx do (
                local pDel = try (getKeyIndex sc (gPreT as time)) catch (0)
                if pDel > 0 do try (deleteKey sc pDel) catch ()
            )
            if not postEx do (
                local qDel = try (getKeyIndex sc (gPostT as time)) catch (0)
                if qDel > 0 do try (deleteKey sc qDel) catch ()
            )
            if bVal != undefined do (
                local kS = try (addNewKey sc (sf as time)) catch (undefined)
                if kS != undefined do (try (kS.value = bVal) catch (); try (kS.inTangentType = #auto; kS.outTangentType = #auto) catch ())
                local kE = try (addNewKey sc (ef as time)) catch (undefined)
                if kE != undefined do (try (kE.value = bVal) catch (); try (kE.inTangentType = #auto; kE.outTangentType = #auto) catch ())
            )
        )
        try (sortKeys sc) catch ()
    )
    return written
)

fn g_pd_bk_offset_node_rot_keys nd deltaF sf ef loopWrap =
(
    if not (isValidNode nd) or (abs deltaF) < 1e-5 do return 0
    if (g_pd_bk_is_biped_node nd) do (
        if loopWrap do return 0
        local bCtrls = g_pd_bk_get_biped_subctrls nd
        local moved = 0
        for bc in bCtrls do (
            moved += g_pd_bk_move_ctrl_tree_native bc deltaF sf ef depth:0
        )
        return moved
    )
    local tgt = g_pd_resolve_active_rot_ctrl nd
    if tgt == undefined do return 0
    local movedTotal = 0
    local tCls = classOf tgt
    if tCls == Euler_XYZ or tCls == Local_Euler_XYZ then (
        movedTotal += g_pd_bk_offset_sub_ctrl (try ((getSubAnim tgt 1).controller) catch (undefined)) deltaF sf ef loopWrap
        movedTotal += g_pd_bk_offset_sub_ctrl (try ((getSubAnim tgt 2).controller) catch (undefined)) deltaF sf ef loopWrap
        movedTotal += g_pd_bk_offset_sub_ctrl (try ((getSubAnim tgt 3).controller) catch (undefined)) deltaF sf ef loopWrap
    ) else if (not loopWrap) and (g_pd_bk_count_keys_in_range tgt sf ef) > 0 then (
        movedTotal += g_pd_bk_move_ctrl_native tgt deltaF sf ef
    ) else if tgt.numSubs > 0 then (
        for s = 1 to tgt.numSubs do (
            local sub = getSubAnim tgt s
            if sub != undefined and sub.controller != undefined do (
                movedTotal += g_pd_bk_offset_sub_ctrl sub.controller deltaF sf ef loopWrap
            )
        )
        if movedTotal == 0 do movedTotal += g_pd_bk_offset_sub_ctrl tgt deltaF sf ef loopWrap
    ) else (
        movedTotal += g_pd_bk_offset_sub_ctrl tgt deltaF sf ef loopWrap
    )
    return movedTotal
)

fn g_pd_bk_snapshot_sub_ctrl sc sf ef =
(
    local out = #()
    if sc == undefined do return out
    local nk = try (numKeys sc) catch (0)
    for k = 1 to nk do (
        local tf = ((getKeyTime sc k).frame as float)
        if tf >= (sf - 0.005) and tf <= (ef + 0.005) do (
            local ko = sc.keys[k]
            local inT = try (ko.inTangentType) catch (#auto)
            local outT = try (ko.outTangentType) catch (#auto)
            append out #(tf, ko.value, inT, outT)
        )
    )
    return out
)

fn g_pd_bk_restore_sub_ctrl sc sf ef snapArr =
(
    if sc == undefined or snapArr == undefined do return 0
    local nk = try (numKeys sc) catch (0)
    for k = nk to 1 by -1 do (
        local tf = ((getKeyTime sc k).frame as float)
        if tf >= (sf - 0.005) and tf <= (ef + 0.005) do (
            try (deleteKey sc k) catch ()
        )
    )
    local cnt = 0
    for item in snapArr do (
        local kNew = try (addNewKey sc ((item[1] as float) as time)) catch (undefined)
        if kNew != undefined do (
            try (kNew.value = item[2]) catch ()
            try (kNew.inTangentType = item[3]) catch ()
            try (kNew.outTangentType = item[4]) catch ()
            cnt += 1
        )
    )
    try (sortKeys sc) catch ()
    return cnt
)

fn g_pd_bk_snapshot_node_rot_keys nd sf ef =
(
    if not (isValidNode nd) do return undefined
    if (g_pd_bk_is_biped_node nd) do return undefined
    local tgt = g_pd_resolve_active_rot_ctrl nd
    if tgt == undefined do return undefined
    local tCls = classOf tgt
    if tCls == Euler_XYZ or tCls == Local_Euler_XYZ then (
        return #("euler",
            g_pd_bk_snapshot_sub_ctrl (try ((getSubAnim tgt 1).controller) catch (undefined)) sf ef,
            g_pd_bk_snapshot_sub_ctrl (try ((getSubAnim tgt 2).controller) catch (undefined)) sf ef,
            g_pd_bk_snapshot_sub_ctrl (try ((getSubAnim tgt 3).controller) catch (undefined)) sf ef
        )
    )
    return #("single", g_pd_bk_snapshot_sub_ctrl tgt sf ef)
)

fn g_pd_bk_restore_node_rot_keys nd sf ef snapData =
(
    if not (isValidNode nd) or snapData == undefined do return 0
    local tgt = g_pd_resolve_active_rot_ctrl nd
    if tgt == undefined do return 0
    local kind = snapData[1] as string
    local cnt = 0
    local tCls = classOf tgt
    if kind == "euler" and (tCls == Euler_XYZ or tCls == Local_Euler_XYZ) then (
        cnt += g_pd_bk_restore_sub_ctrl (try ((getSubAnim tgt 1).controller) catch (undefined)) sf ef snapData[2]
        cnt += g_pd_bk_restore_sub_ctrl (try ((getSubAnim tgt 2).controller) catch (undefined)) sf ef snapData[3]
        cnt += g_pd_bk_restore_sub_ctrl (try ((getSubAnim tgt 3).controller) catch (undefined)) sf ef snapData[4]
    ) else if kind == "single" then (
        cnt += g_pd_bk_restore_sub_ctrl tgt sf ef snapData[2]
    )
    return cnt
)
"""

def _ensure_bk_key_ops_fn():
    global _MXS_BK_KEY_OPS_READY
    if _MXS_BK_KEY_OPS_READY:
        return True
    if not _ensure_batch_bake_fn():
        return False
    try:
        rt.execute(_MXS_BK_KEY_OPS_SCRIPT)
        if not hasattr(rt, "g_pd_bk_get_rot_key_times") or not hasattr(rt, "g_pd_bk_offset_node_rot_keys"):
            raise RuntimeError("g_pd_bk_get_rot_key_times 未注册为全局函数")
        _MXS_BK_KEY_OPS_READY = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化 BK 关键帧操作 MAXScript 失败:", exc)
        return False


def get_node_prev_next_key_frames(node, cur_frame, start_frame, end_frame):
    """查询单个节点在 [start_frame, end_frame] 内严格位于 cur_frame 前后最近的旋转关键帧时刻 (prev_f, next_f)。"""
    if not is_valid_node(node) or not _ensure_bk_key_ops_fn():
        return None, None
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    try:
        res = rt.g_pd_bk_get_prev_next_keys(node, float(cur_frame), sf, ef)
        if res is None or len(res) < 4:
            return None, None
        pf = float(res[1]) if bool(res[0]) else None
        nf = float(res[3]) if bool(res[2]) else None
        return pf, nf
    except Exception:
        return None, None


def _py_scan_ctrl_keys_recursive(ctrl, sf, ef, out_set, depth=0):
    if ctrl is None or depth > 6:
        return
    got = False
    try:
        nk = int(rt.numKeys(ctrl))
        if nk > 0:
            for k in range(1, nk + 1):
                tf = float(rt.getKeyTime(ctrl, k).frame)
                if (sf - 0.001) <= tf <= (ef + 0.001):
                    out_set.add(round(tf, 4))
                    got = True
    except Exception:
        pass
    if not got:
        try:
            ks = getattr(ctrl, "keys", None)
            if ks is not None:
                for k in range(len(ks)):
                    tf = float(ks[k].time.frame)
                    if (sf - 0.001) <= tf <= (ef + 0.001):
                        out_set.add(round(tf, 4))
        except Exception:
            pass
    try:
        ns = int(getattr(ctrl, "numSubs", 0))
        for s in range(1, ns + 1):
            sub = rt.getSubAnim(ctrl, s)
            sc = getattr(sub, "controller", None) if sub is not None else None
            if sc is not None and sc != ctrl:
                _py_scan_ctrl_keys_recursive(sc, sf, ef, out_set, depth + 1)
    except Exception:
        pass


def get_node_rot_key_times(node, start_frame, end_frame):
    """获取单个节点在 [start_frame, end_frame] 内所有旋转关键帧浮点时刻列表（升序，支持 Biped 四元数/Euler/多层三层兜底）。"""
    if not is_valid_node(node):
        return []
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    times = []
    if _ensure_bk_key_ops_fn():
        try:
            res = rt.g_pd_bk_get_rot_key_times(node, sf, ef)
            if res is not None:
                times = [float(x) for x in list(res)]
        except Exception:
            times = []
    if not times and is_biped_node(node):
        py_set = set()
        try:
            c0 = getattr(node, "controller", None)
            _py_scan_ctrl_keys_recursive(c0, sf, ef, py_set, 0)
            if str(rt.classOf(c0)) == "Vertical_Horizontal_Turn":
                for sub_nm in ("vertical", "horizontal", "turning"):
                    sub_o = getattr(c0, sub_nm, None)
                    sc = getattr(sub_o, "controller", None) if sub_o is not None else None
                    _py_scan_ctrl_keys_recursive(sc, sf, ef, py_set, 0)
        except Exception:
            pass
        if py_set:
            times = sorted(py_set)
        else:
            try:
                c_obj = getattr(node, "controller", None)
                c_cls = str(rt.classOf(c_obj)) if c_obj is not None else "None"
                n_subs = int(getattr(c_obj, "numSubs", 0)) if c_obj is not None else 0
                k_cnt = len(getattr(c_obj, "keys", [])) if c_obj is not None else 0
                print(
                    "[飘带插件] Biped 扫键诊断: node={} class={} ctrl={} numSubs={} keys={} range=[{}, {}]".format(
                        node.name, rt.classOf(node), c_cls, n_subs, k_cnt, sf, ef
                    )
                )
            except Exception:
                pass
    return times


def snapshot_chains_rot_keys(chains, start_frame, end_frame):
    """无损抓拍链条上全部 PRS 节点在区间内的原始旋转关键帧（时间、值、切线类型），供阶梯错帧一键还原对齐。"""
    if not chains or not _ensure_bk_key_ops_fn():
        return {}
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    snap = {}
    for ch in chains:
        for nd in ch.nodes:
            if is_valid_node(nd):
                h = int(nd.inode.handle)
                if h not in snap:
                    s_data = rt.g_pd_bk_snapshot_node_rot_keys(nd, sf, ef)
                    if s_data is not None:
                        snap[h] = (nd, s_data)
    return snap


def restore_chains_rot_keys(snap_map, start_frame, end_frame):
    """将 snapshot_chains_rot_keys 抓拍的原始关键帧无损还原回各节点。"""
    if not snap_map or not _ensure_bk_key_ops_fn():
        return 0
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    restored = 0
    for _h, (nd, s_data) in snap_map.items():
        if is_valid_node(nd):
            try:
                if int(rt.g_pd_bk_restore_node_rot_keys(nd, sf, ef, s_data)) >= 0:
                    restored += 1
            except Exception:
                pass
    return restored


def get_biped_shared_track_key(node):
    """返回 Biped 骨骼的共用轨道分组键（例如 CS 三节脊椎均返回相同键）；普通骨骼返回空字符串。"""
    if not is_valid_node(node) or not is_biped_node(node) or not _ensure_bk_key_ops_fn():
        return ""
    try:
        return str(rt.g_pd_bk_get_biped_track_key(node) or "")
    except Exception:
        return ""


def clear_biped_rot_keys_range(nodes, start_frame, end_frame):
    """清除一组 Biped 节点在 [start_frame, end_frame] 内的旋转关键帧（按共用轨道去重，供插件撤回无损还原稀疏键）。"""
    if not nodes or not _ensure_bk_key_ops_fn():
        return 0
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    seen_tracks = set()
    cleared = 0
    for nd in nodes:
        if not is_valid_node(nd) or not is_biped_node(nd):
            continue
        tkey = get_biped_shared_track_key(nd) or ("bip_h_" + str(int(nd.inode.handle)))
        if tkey in seen_tracks:
            continue
        seen_tracks.add(tkey)
        try:
            cleared += int(rt.g_pd_bk_clear_biped_keys_range(nd, sf, ef))
        except Exception:
            pass
    return cleared


def offset_node_rot_keys(node, delta_frames, start_frame, end_frame, loop_wrap=False):
    """对单个节点在 [start_frame, end_frame] 内的旋转关键帧执行无损纯 Key 时间平移（保留切线，不增冗余帧）。"""
    if not is_valid_node(node) or not _ensure_bk_key_ops_fn():
        return 0
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    df = float(delta_frames)
    if abs(df) < 1e-5:
        return 0
    try:
        return int(rt.g_pd_bk_offset_node_rot_keys(node, df, sf, ef, bool(loop_wrap)))
    except Exception:
        return 0


def offset_chains_rot_keys(chains, step_frames, start_frame, end_frame, loop_wrap=False, affect_root=False):
    """无损纯 Key 阶梯错帧：将第 j 节骨骼原有旋转关键帧平移 +(j * step_frames) 帧（保留切线，不增冗余帧）。"""
    if not chains or not _ensure_bk_key_ops_fn():
        return 0, 0
    sf, ef = float(start_frame), float(end_frame)
    if ef < sf:
        sf, ef = ef, sf
    step_f = float(step_frames)
    if abs(step_f) < 1e-5:
        return 0, 0
    start_j = 0 if affect_root else 1
    nodes_moved = 0
    keys_moved = 0
    for ch in chains:
        for j in range(start_j, len(ch.nodes)):
            nd = ch.nodes[j]
            if not is_valid_node(nd):
                continue
            j_order = (j - start_j + 1)
            delta_f = float(j_order) * step_f
            try:
                cnt = int(rt.g_pd_bk_offset_node_rot_keys(nd, delta_f, sf, ef, bool(loop_wrap)))
                if cnt > 0:
                    nodes_moved += 1
                    keys_moved += cnt
            except Exception:
                pass
    return nodes_moved, keys_moved
