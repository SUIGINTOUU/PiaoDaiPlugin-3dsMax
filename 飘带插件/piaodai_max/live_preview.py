# -*- coding: utf-8 -*-
"""3ds Max 2022-2027 飘带插件实时预览与骨骼蒙皮联动引擎 v2.2（支持骨骼局部蒙皮碰撞体、单碰撞体几何签名缓存与渐进窗口调参预览）。"""

from .math_core import (
    m_mul,
    m_orthonormalize_frame,
    m_transpose,
    v_add,
    v_len,
    v_norm,
    v_scale,
    v_sub,
)
from .wave_follow_solver import (
    step_dynamic_follow_single,
    step_spring_magic_coupled_single,
)
from . import anim_layer_manager

RIBBON_PREFIX = "__PiaoDai_Ribbon_"
RIBBON_MAT_NAME = "__PiaoDai_RibbonMat__"
TRAIL_PREFIX = "__PiaoDai_Trail_"
TICKS_REGULAR_NAME = "__PiaoDai_TicksReg__"
TICKS_MAJOR_NAME = "__PiaoDai_TicksMaj__"
TICK_CURRENT_NAME = "__PiaoDai_TickCur__"
PREVIEW_OBJ_PREFIX = "__PiaoDai_"
PREVIEW_LAYER_NAME = "预览飘带"

_MXS_RIG_HELPERS_READY = False
_REGISTERED_TIME_CBS = set()


def _ensure_mxs_rig_helpers():
    """逐条注册原生 MAXScript 高性能批量函数（单条 execute，杜绝语法冲突）。"""
    global _MXS_RIG_HELPERS_READY
    if _MXS_RIG_HELPERS_READY:
        return
    from pymxs import runtime as rt

    stmts = [
        "global g_pd_guard_pairs",
        "if g_pd_guard_pairs == undefined do g_pd_guard_pairs = #()",
        "global g_pd_invert_rotpart = false",
        """fn g_pd_calibrate_quat_sign =
(
    with animate off
    (
        with undo off
        (
            local p = undefined
            try
            (
                p = Point pos:[0,0,0]
                local bc = Bezier_Rotation()
                p.rotation.controller = bc
                local testM = Matrix3 [0,1,0] [-1,0,0] [0,0,1] [0,0,0]
                bc.value = testM.rotationPart
                local actualR1 = p.transform.row1
                delete p
                p = undefined
                g_pd_invert_rotpart = ((dot actualR1 [0,1,0]) < 0.0)
            )
            catch
            (
                if p != undefined and (isValidNode p) do try (delete p) catch ()
                g_pd_invert_rotpart = false
            )
        )
    )
)""",
        """fn g_pd_set_mat_style mat r g b opVal selfIllum =
(
    with animate off
    (
        with undo off
        (
            try (deleteKeys mat #allKeys) catch ()
            try
            (
                local c = color r g b
                mat.diffuse = c
                mat.ambient = c
                mat.selfIllumAmount = selfIllum
                mat.opacity = opVal
                mat.twoSided = true
                deleteKeys mat #allKeys
            )
            catch ()
        )
    )
)""",
        """fn g_pd_update_ribbon_verts node flatCoords =
(
    with animate off
    (
        with undo off
        (
            try
            (
                local nv = (flatCoords.count / 3) as integer
                for i = 1 to nv do
                (
                    local k = (i - 1) * 3
                    setVert node i [flatCoords[k+1], flatCoords[k+2], flatCoords[k+3]]
                )
                update node
            )
            catch ()
        )
    )
)""",
        """fn g_pd_update_all_ribbons nodesArr countsArr flatCoords =
(
    with animate off
    (
        with undo off
        (
            try
            (
                local cursor = 0
                for idx = 1 to nodesArr.count do
                (
                    local nd = nodesArr[idx]
                    local nv = countsArr[idx]
                    if isValidNode nd and nv > 0 do
                    (
                        for i = 1 to nv do
                        (
                            setVert nd i [flatCoords[cursor+1], flatCoords[cursor+2], flatCoords[cursor+3]]
                            cursor += 3
                        )
                        update nd
                    )
                )
            )
            catch ()
        )
    )
)""",
        """fn g_pd_attach_live_rot n =
(
    with animate off
    (
        with undo off
        (
            try
            (
                if not (isValidNode n) do return #("skip", undefined, undefined)
                local c = n.controller
                if c == undefined or (classOf c) != prs do return #("skip", undefined, undefined)
                local origCtrl = n.rotation.controller
                for gp in g_pd_guard_pairs do
                (
                    if gp.count >= 3 and gp[3] == origCtrl do return #("skip", undefined, undefined)
                )
                local curQ = try (origCtrl.value) catch (quat 0 0 0 1)
                local tmpCtrl = Bezier_Rotation()
                tmpCtrl.value = curQ
                n.rotation.controller = tmpCtrl
                append g_pd_guard_pairs #(n, origCtrl, tmpCtrl)
                return #("temp_rot", origCtrl, tmpCtrl)
            )
            catch
            (
                return #("skip", undefined, undefined)
            )
        )
    )
)""",
        """fn g_pd_detach_live_rot n origCtrl =
(
    with animate off
    (
        with undo off
        (
            try
            (
                if (isValidNode n) and origCtrl != undefined do
                (
                    n.rotation.controller = origCtrl
                )
                if g_pd_guard_pairs != undefined do
                (
                    for i = g_pd_guard_pairs.count to 1 by -1 do
                    (
                        local gp = g_pd_guard_pairs[i]
                        if gp.count >= 2 and gp[1] == n and gp[2] == origCtrl do
                        (
                            deleteItem g_pd_guard_pairs i
                        )
                    )
                )
                return true
            )
            catch
            (
                return false
            )
        )
    )
)""",
        """fn g_pd_sweep_orphan_guards =
(
    local swept = 0
    if g_pd_guard_pairs == undefined do return 0
    with animate off
    (
        with undo off
        (
            for i = g_pd_guard_pairs.count to 1 by -1 do
            (
                local gp = g_pd_guard_pairs[i]
                if gp.count >= 3 then
                (
                    local nd = gp[1]
                    local origC = gp[2]
                    local tmpC = gp[3]
                    if not (isValidNode nd) then
                    (
                        deleteItem g_pd_guard_pairs i
                    )
                    else
                    (
                        local curC = try (nd.rotation.controller) catch (undefined)
                        if curC == tmpC and origC != undefined then
                        (
                            try
                            (
                                nd.rotation.controller = origC
                                deleteItem g_pd_guard_pairs i
                                swept += 1
                            )
                            catch ()
                        )
                        else if curC != tmpC then
                        (
                            deleteItem g_pd_guard_pairs i
                        )
                    )
                )
                else
                (
                    deleteItem g_pd_guard_pairs i
                )
            )
        )
    )
    return swept
)""",
        """fn g_pd_ctrl_has_any_keys_rec ctrl depth:0 =
(
    if ctrl == undefined or depth > 6 do return false
    if (try (numKeys ctrl) catch (0)) > 0 do return true
    local ns = try (ctrl.numSubs) catch (0)
    for s = 1 to ns do
    (
        local sub = try (getSubAnim ctrl s) catch (undefined)
        if sub != undefined and sub.controller != undefined and sub.controller != ctrl do
        (
            if (g_pd_ctrl_has_any_keys_rec sub.controller depth:(depth + 1)) do return true
        )
    )
    return false
)""",
        """fn g_pd_node_has_any_keys nd =
(
    if not (isValidNode nd) do return false
    try (if (g_pd_ctrl_has_any_keys_rec nd.rotation.controller depth:0) do return true) catch ()
    try (if (g_pd_ctrl_has_any_keys_rec nd.position.controller depth:0) do return true) catch ()
    try (if (g_pd_ctrl_has_any_keys_rec nd.scale.controller depth:0) do return true) catch ()
    return false
)""",
        """fn g_pd_apply_batch_live_rots nodesArr ctrlsArr flatMats =
(
    with animate off
    (
        with undo off
        (
            local cnt = nodesArr.count
            for idx = 1 to cnt do
            (
                try
                (
                    local n = nodesArr[idx]
                    local tmpCtrl = ctrlsArr[idx]
                    if (isValidNode n) and tmpCtrl != undefined do
                    (
                        local b = (idx - 1) * 9
                        local desiredWorldA = Matrix3 [flatMats[b+1], flatMats[b+2], flatMats[b+3]] [flatMats[b+4], flatMats[b+5], flatMats[b+6]] [flatMats[b+7], flatMats[b+8], flatMats[b+9]] [0, 0, 0]
                        local localA = desiredWorldA
                        if n.parent != undefined do
                        (
                            local ptm = copy n.parent.transform
                            ptm.row4 = [0, 0, 0]
                            localA = desiredWorldA * (inverse ptm)
                        )
                        local sc = try (n.scale.controller.value) catch ([1, 1, 1])
                        local sx = if (abs sc.x) > 1e-5 then sc.x else 1.0
                        local sy = if (abs sc.y) > 1e-5 then sc.y else 1.0
                        local r0 = normalize (localA.row1 / sx)
                        local r2 = normalize (cross r0 (localA.row2 / sy))
                        local r1 = normalize (cross r2 r0)
                        local rotM = Matrix3 r0 r1 r2 [0, 0, 0]
                        local q = rotM.rotationPart
                        if g_pd_invert_rotpart do q = inverse q
                        tmpCtrl.value = q
                    )
                )
                catch ()
            )
        )
    )
)""",
        "g_pd_calibrate_quat_sign()",
    ]
    try:
        for st in stmts:
            rt.execute(st)
        req_fns = (
            "g_pd_attach_live_rot",
            "g_pd_detach_live_rot",
            "g_pd_apply_batch_live_rots",
            "g_pd_update_all_ribbons",
            "g_pd_sweep_orphan_guards",
            "g_pd_node_has_any_keys",
        )
        if not all(hasattr(rt, fn) for fn in req_fns):
            raise RuntimeError("实时预览 MAXScript 核心函数未完整注册")
        _MXS_RIG_HELPERS_READY = True
    except Exception as exc:
        print("[飘带插件] 初始化 MAXScript 辅助函数失败:", exc)
def compute_ribbon_geometry(root_pos, lengths, world_frames, width=4.0, tip_taper=0.55):
    """构造 3D 飘带双面网格顶点与三角面片。"""
    n = len(lengths)
    if n == 0 or not world_frames:
        return [], [], []

    spine = [root_pos]
    for i in range(n):
        spine.append(v_add(spine[-1], v_scale(world_frames[i][2], lengths[i])))

    sides = []
    for k in range(n + 1):
        if k == 0:
            s = world_frames[0][0]
        elif k == n:
            s = world_frames[-1][0]
        else:
            s = v_norm(v_add(world_frames[k - 1][0], world_frames[k][0]), world_frames[k][0])
        sides.append(s)

    half_base = max(0.1, float(width) * 0.5)
    vertices = []
    for k in range(n + 1):
        u = float(k) / float(max(1, n))
        hw = half_base * (1.0 + (tip_taper - 1.0) * u)
        off = v_scale(sides[k], hw)
        p = spine[k]
        vertices.append(v_sub(p, off))
        vertices.append(v_add(p, off))

    faces = []
    for i in range(n):
        v0 = 2 * i + 1
        v1 = 2 * i + 2
        v2 = 2 * i + 3
        v3 = 2 * i + 4
        faces.append((v0, v1, v3))
        faces.append((v0, v3, v2))

    return vertices, faces, spine


class LivePreviewController:
    """管理 3ds Max 视口实时飘带片、「预览飘带」专属图层、时间点轨迹与骨骼蒙皮实时联动。"""

    def __init__(self):
        self.active = False
        self.mode = "ribbon"  # "ribbon" | "rig" | "both"
        self.ribbon_width = 4.0
        self.ribbon_color = (40, 200, 255)
        self.ribbon_opacity = 55.0
        self.show_ribbon = True
        self.show_cloth_pts = False
        self._hold_original_pose = False

        self.session = None
        self.start_frame = 0
        self.end_frame = 100
        self.frame_step = 1.0

        self.base_bindings = {}
        self._sorted_base_frames = []
        self._base_has_motion = False
        self._base_mute_work_layers = True
        self.solved_cache = {}
        self._sorted_cache_frames = []

        self._live_follow_mode = False
        self._follow_params = {}
        self._collision_cfg = None
        self._collider_nodes = []
        self._collider_repel_map = {}
        self._live_col_cache = {}
        self._phys_collider_sigs = []
        self._on_collider_moved_cb = None
        self._phys_last_frame = None
        self._phys_root_positions = []
        self._phys_root_rots = []
        self._phys_tip_positions = []
        self._phys_tip_velocities = []
        self._sm_phys_states = []
        self._sm_side_memory = {}
        self._sm_rest_clearances = None
        self._sm_self_rest_dists = None
        self._cloth_samples = []
        self._sm_last_max_disp = 0.0
        self._drag_enabled = False
        self._drag_weight = 0.45

        self._ribbon_nodes = []
        self._ribbon_vert_counts = []
        self._preview_layer = None

        self._callback_registered = False
        self._on_frame_rendered_cb = None
        self._in_callback = False
        self._rig_guards = []
        self._initial_pose_snapshot = None  # 开启预览时保存的首帧原始姿态快照
        self._rig_guard_includes_root = False
        # 缓存给批量 MAXScript 调用的扁平数组，避免每帧重建
        self._batch_nodes_arr = None
        self._batch_ctrls_arr = None
        self._batch_index_map = []  # [(c_idx, joint_idx), ...]

    def has_base_cache_for(self, session, start_f, end_f, step=1.0, mute_work_layers=True):
        if self.session is not session:
            return False
        st = max(0.05, float(step))
        if abs(float(self.start_frame) - float(start_f)) > 1e-4 or abs(float(self.end_frame) - float(end_f)) > 1e-4:
            return False
        if abs(float(self.frame_step) - st) > 1e-4:
            return False
        if bool(getattr(self, "_base_mute_work_layers", True)) != bool(mute_work_layers):
            return False
        from .wave_follow_solver import build_bake_frame_list
        expected = len(build_bake_frame_list(start_f, end_f, step=st))
        if len(self.base_bindings) != expected:
            return False
        sample = next(iter(self.base_bindings.values()), None)
        return sample is not None and len(sample) == session.chain_count

    def _lookup_base_binding(self, eval_f):
        """查找最接近 eval_f 的基础绑定（精确命中 O(1)，小数亚帧取最近采样帧，避免错误回退到第 0 帧）。"""
        if not self.base_bindings:
            return None
        if eval_f in self.base_bindings:
            return self.base_bindings[eval_f]
        if abs(float(eval_f) - round(float(eval_f))) < 1e-5:
            ci = int(round(float(eval_f)))
            if ci in self.base_bindings:
                return self.base_bindings[ci]
        s_frames = self._sorted_base_frames
        if not s_frames:
            s_frames = sorted(self.base_bindings.keys(), key=lambda x: float(x))
            self._sorted_base_frames = s_frames
        if not s_frames:
            return None
        tf = float(eval_f)
        if tf <= float(s_frames[0]):
            return self.base_bindings[s_frames[0]]
        if tf >= float(s_frames[-1]):
            return self.base_bindings[s_frames[-1]]
        lo, hi = 0, len(s_frames) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if float(s_frames[mid]) <= tf:
                lo = mid
            else:
                hi = mid
        pick = s_frames[lo] if (tf - float(s_frames[lo])) <= (float(s_frames[hi]) - tf) else s_frames[hi]
        return self.base_bindings.get(pick)

    def _detect_base_motion(self, bindings):
        if not bindings or len(bindings) < 2:
            return False
        frames = sorted(bindings.keys())
        b_first = bindings[frames[0]]
        for f in frames[1:]:
            b_cur = bindings[f]
            for c_idx in range(min(len(b_first), len(b_cur))):
                pos0 = b_first[c_idx]["positions"]
                pos1 = b_cur[c_idx]["positions"]
                for j in range(min(len(pos0), len(pos1))):
                    if v_len(v_sub(pos1[j], pos0[j])) > 1e-3:
                        return True
                wfs0 = b_first[c_idx]["base_world_frames"]
                wfs1 = b_cur[c_idx]["base_world_frames"]
                for j in range(min(len(wfs0), len(wfs1))):
                    wf0, wf1 = wfs0[j], wfs1[j]
                    diff = sum(abs(wf1[r][c] - wf0[r][c]) for r in range(3) for c in range(3))
                    if diff > 1e-3:
                        return True
        return False

    @staticmethod
    def _cur_frame_num(rt_obj):
        tf = float(rt_obj.currentTime.frame)
        return int(round(tf)) if abs(tf - round(tf)) < 1e-4 else round(tf, 4)

    def refresh_base_cache(self, session, start_f, end_f, step=1.0, mute_work_layers=True):
        from pymxs import runtime as rt
        import pymxs

        had_guards = bool(self._rig_guards)
        if had_guards:
            self._teardown_rig_guards()

        sf_f, ef_f = float(start_f), float(end_f)
        if ef_f < sf_f:
            sf_f, ef_f = ef_f, sf_f
        start_f = int(round(sf_f)) if abs(sf_f - round(sf_f)) < 1e-6 else round(sf_f, 4)
        end_f = int(round(ef_f)) if abs(ef_f - round(ef_f)) < 1e-6 else round(ef_f, 4)
        st_f = max(0.05, float(step))

        self.session = session
        self.start_frame = start_f
        self.end_frame = end_f
        self.frame_step = st_f
        self._base_mute_work_layers = bool(mute_work_layers)

        cur_t = rt.currentTime
        muted_ids = anim_layer_manager.mute_work_layers_for_base_sampling(session.all_nodes) if mute_work_layers else []
        try:
            from .max_rig_adapter import safe_redraw_off
            with safe_redraw_off():
                if hasattr(session, "sample_range_bindings"):
                    bindings = session.sample_range_bindings(start_f, end_f, step=step)
                else:
                    from .wave_follow_solver import build_bake_frame_list
                    bindings = {}
                    for f in build_bake_frame_list(start_f, end_f, step=st_f):
                        bindings[f] = session.sample_frame_bindings(f)
        finally:
            anim_layer_manager.unmute_layers(muted_ids)
        prev_in_cb = self._in_callback
        self._in_callback = True
        try:
            rt.sliderTime = cur_t
        finally:
            self._in_callback = prev_in_cb
        self.base_bindings = bindings
        self._sorted_base_frames = sorted(bindings.keys(), key=lambda x: float(x))
        self._base_has_motion = self._detect_base_motion(bindings)
        self._live_col_cache.clear()
        self._sm_rest_clearances = None

        first_b = self._lookup_base_binding(start_f)
        if first_b:
            total_l = sum(first_b[0]["lengths"])
            if total_l > 1e-3 and abs(self.ribbon_width - 4.0) < 1e-4:
                self.ribbon_width = max(0.3, round(total_l * 0.08, 2))

        if had_guards and self.active and self.mode in ("rig", "both"):
            self._setup_rig_guards()

        return self.base_bindings

    # -------------------------------------------------------------------------
    # 「预览飘带」专属图层管理（仅在创建与关闭时操作，绝不在播放帧循环中调用）
    # -------------------------------------------------------------------------
    def _ensure_preview_layer(self):
        from pymxs import runtime as rt
        import pymxs

        lm = getattr(rt, "LayerManager", None)
        if lm is None:
            return None
        with pymxs.animate(False), pymxs.undo(False):
            layer = lm.getLayerFromName(PREVIEW_LAYER_NAME)
            if layer is None:
                layer = lm.newLayerFromName(PREVIEW_LAYER_NAME)
            try:
                layer.isHidden = False
                layer.isFrozen = False
            except Exception:
                pass
        self._preview_layer = layer
        return layer

    def _assign_node_to_preview_layer(self, node, layer=None):
        from pymxs import runtime as rt
        import pymxs

        if node is None or not rt.isValidNode(node):
            return
        lyr = layer or self._ensure_preview_layer()
        if lyr is None:
            return
        with pymxs.animate(False), pymxs.undo(False):
            try:
                lyr.addNode(node)
            except Exception:
                pass

    def _cleanup_preview_layer(self):
        from pymxs import runtime as rt
        import pymxs

        lm = getattr(rt, "LayerManager", None)
        if lm is None:
            self._preview_layer = None
            return
        _preview_exact = {TICKS_REGULAR_NAME, TICKS_MAJOR_NAME, TICK_CURRENT_NAME, "__PiaoDai_ClothPts__"}
        with pymxs.animate(False), pymxs.undo(False):
            for obj in list(rt.objects):
                if not rt.isValidNode(obj):
                    continue
                nm = str(obj.name)
                if nm.startswith(RIBBON_PREFIX) or nm.startswith(TRAIL_PREFIX) or nm in _preview_exact:
                    try:
                        rt.delete(obj)
                    except Exception:
                        pass

            layer = lm.getLayerFromName(PREVIEW_LAYER_NAME)
            if layer is not None:
                try:
                    def_layer = lm.getLayer(0)
                    if def_layer is not None and layer.current:
                        def_layer.current = True
                except Exception:
                    pass
                try:
                    lm.deleteLayerByName(PREVIEW_LAYER_NAME)
                except Exception:
                    pass
        self._preview_layer = None

    def _sample_live_all_chains(self):
        from .max_rig_adapter import get_matrix_components

        if self.session is None or not self.session.is_valid():
            return None

        results = []
        for c in self.session.chains:
            b0 = c.base_state
            lengths = b0["lengths"]
            base_wf = b0["base_world_frames"]

            cur_r0, _s0, root_pos = get_matrix_components(c.nodes[0].transform)
            base_r0, _bs0, _bp0 = get_matrix_components(b0["raw_transforms"][0])
            delta_root = m_mul(m_transpose(base_r0), cur_r0)

            target_wf = []
            for i in range(len(lengths)):
                wf = m_mul(base_wf[i], delta_root)
                target_wf.append(m_orthonormalize_frame(wf[0], wf[2]))

            results.append((root_pos, cur_r0, target_wf, lengths))
        return results

    def _unpack_collider_item(self, item):
        from pymxs import runtime as rt

        rep_map = self._collider_repel_map or {}
        if isinstance(item, dict):
            n = item.get("node")
            if n is None or not rt.isValidNode(n):
                return None
            h = int(n.inode.handle)
            cid = item.get("cid", h)
            sub_spec = item.get("submesh_spec")
            rc = item.get("repel_cfg") or rep_map.get(cid) or rep_map.get(h)
            return cid, h, n, sub_spec, rc
        if item is None or not rt.isValidNode(item):
            return None
        h = int(item.inode.handle)
        rc = rep_map.get(h)
        return h, h, item, None, rc

    def _compute_single_collider_sig(self, cid, h, n, sub_spec):
        from pymxs import runtime as rt

        tm = n.transform
        r1, r2, r3, p4 = tm.row1, tm.row2, tm.row3, tm.row4
        extra = []
        for prop in ("radius", "radius1", "radius2", "height", "width", "length"):
            try:
                if rt.isProperty(n, prop):
                    extra.append(round(float(getattr(n, prop)), 4))
            except Exception:
                pass
        # 局部蒙皮子网格直接追踪驱动骨骼变换；普通变形网格追踪包围盒，实现零误伤单碰撞体增量缓存
        deform_sig = ()
        if isinstance(sub_spec, dict) and sub_spec.get("bone_handles"):
            b_sigs = []
            for bh in sub_spec.get("bone_handles", ()):
                try:
                    bn = rt.maxOps.getNodeByHandle(int(bh))
                    if bn is not None and rt.isValidNode(bn):
                        btm = bn.transform
                        bp = btm.row4
                        br1 = btm.row1
                        br2 = btm.row2
                        b_sigs.append((
                            int(bh),
                            round(float(bp.x), 3), round(float(bp.y), 3), round(float(bp.z), 3),
                            round(float(br1.x), 3), round(float(br1.y), 3), round(float(br1.z), 3),
                            round(float(br2.x), 3), round(float(br2.y), 3), round(float(br2.z), 3),
                        ))
                except Exception:
                    pass
            deform_sig = ("sub", id(sub_spec), tuple(b_sigs))
        else:
            try:
                if rt.superClassOf(n) == rt.GeometryClass and str(rt.classOf(n)) not in ("Sphere", "GeoSphere", "Capsule", "Cylinder", "Cone", "Box", "Plane"):
                    bmin, bmax = n.min, n.max
                    deform_sig = (
                        "bb",
                        round(float(bmin.x), 3), round(float(bmin.y), 3), round(float(bmin.z), 3),
                        round(float(bmax.x), 3), round(float(bmax.y), 3), round(float(bmax.z), 3),
                    )
            except Exception:
                pass
        return (
            cid,
            h,
            round(float(p4.x), 3), round(float(p4.y), 3), round(float(p4.z), 3),
            round(float(r1.x), 3), round(float(r1.y), 3), round(float(r1.z), 3),
            round(float(r2.x), 3), round(float(r2.y), 3), round(float(r2.z), 3),
            round(float(r3.x), 3), round(float(r3.y), 3), round(float(r3.z), 3),
            tuple(extra),
            deform_sig,
        )

    def _compute_collider_sigs(self):
        if not self._collision_cfg or not self._collision_cfg.get("enabled") or not self._collider_nodes:
            return []
        sigs = []
        for item in self._collider_nodes:
            unpacked = self._unpack_collider_item(item)
            if unpacked is None:
                continue
            cid, h, n, sub_spec, _rc = unpacked
            try:
                sigs.append(self._compute_single_collider_sig(cid, h, n, sub_spec))
            except Exception:
                pass
        return sigs

    def _sample_live_colliders_now(self):
        from pymxs import runtime as rt

        if not self._collision_cfg or not self._collision_cfg.get("enabled") or not self._collider_nodes:
            return []
        try:
            from .collision_solver import extract_collider_at_current_time
        except ImportError:
            return []
        mesh_mode = self._collision_cfg.get("mesh_mode", "auto")
        _cf_raw = float(rt.currentTime.frame)
        cur_f = int(round(_cf_raw)) if abs(_cf_raw - round(_cf_raw)) < 1e-4 else round(_cf_raw, 4)
        cols = []
        active_cids = set()
        for item in self._collider_nodes:
            unpacked = self._unpack_collider_item(item)
            if unpacked is None:
                continue
            cid, h, n, sub_spec, rc = unpacked
            active_cids.add(cid)
            rep_en = bool(rc.get("repel_enabled", False)) if isinstance(rc, dict) else False
            rep_st = round(float(rc.get("repel_strength", 0.0)), 4) if isinstance(rc, dict) else 0.0
            m_off = round(float(rc.get("margin_offset", 0.0)), 4) if isinstance(rc, dict) else 0.0
            m_ovr = bool(rc.get("margin_override", False)) if isinstance(rc, dict) else False
            m_val = round(float(rc.get("margin_value", 0.5)), 4) if (isinstance(rc, dict) and rc.get("margin_value") is not None) else None
            inv_f = rc.get("inverted") if isinstance(rc, dict) else None
            try:
                geom_sig = self._compute_single_collider_sig(cid, h, n, sub_spec)
            except Exception:
                geom_sig = None
            cache_sig = (cur_f, mesh_mode, geom_sig, rep_en, rep_st, m_off, m_ovr, m_val, inv_f) if geom_sig is not None else None
            cached = self._live_col_cache.get(cid) if cache_sig is not None else None
            if cached is not None and cached[0] == cache_sig:
                c = cached[1]
            else:
                c = extract_collider_at_current_time(
                    n, mesh_mode=mesh_mode, repel_cfg=rc, live_preview=True, submesh_spec=sub_spec, cid=cid
                )
                if c is not None and cache_sig is not None:
                    self._live_col_cache[cid] = (cache_sig, c)
            if c is not None:
                cols.append(c)
        if len(self._live_col_cache) > len(active_cids):
            for stale_cid in [k for k in self._live_col_cache if k not in active_cids]:
                self._live_col_cache.pop(stale_cid, None)
        return cols

    def _rebuild_live_rest_clearances(self, sampled=None):
        if sampled is None:
            sampled = self._sample_live_all_chains()
        self._sm_self_rest_dists = None
        sc_r = float(self._follow_params.get("self_col_radius", 0.0)) if self._follow_params else 0.0
        if sampled and len(sampled) >= 2 and sc_r > 1e-5:
            try:
                from .collision_solver import compute_chain_self_rest_dists
                sj = int(self._collision_cfg.get("start_joint", 1)) if self._collision_cfg else 1
                self._sm_self_rest_dists = compute_chain_self_rest_dists(
                    [item[0] for item in sampled],
                    [item[2] for item in sampled],
                    [item[3] for item in sampled],
                    sc_r,
                    start_joint=sj,
                )
            except Exception:
                self._sm_self_rest_dists = None
        if (
            not self._collision_cfg
            or not self._collision_cfg.get("enabled")
            or not self._collision_cfg.get("fit_rest_pose")
            or not self._collider_nodes
        ):
            self._sm_rest_clearances = None
            return
        if not sampled:
            self._sm_rest_clearances = None
            return
        try:
            from .collision_solver import compute_rest_clearances
            live_cols = self._sample_live_colliders_now()
            if not live_cols:
                self._sm_rest_clearances = None
                return
            self._sm_rest_clearances = compute_rest_clearances(
                [item[0] for item in sampled],
                [item[2] for item in sampled],
                [item[3] for item in sampled],
                live_cols,
                cloth_samples=self._cloth_samples,
                margin=float(self._collision_cfg.get("margin", 0.5)),
                start_joint=int(self._collision_cfg.get("start_joint", 1)),
                side_memory=None,
                com_xy=self._collision_cfg.get("com_xy"),
            )
        except Exception:
            self._sm_rest_clearances = None

    def reset_live_physics_state(self, rebuild_rest=True):
        from pymxs import runtime as rt

        sampled = self._sample_live_all_chains()
        if not sampled:
            return
        cur_f = self._cur_frame_num(rt)
        self._phys_last_frame = cur_f
        self._phys_root_positions = []
        self._phys_root_rots = []
        self._phys_tip_positions = []
        self._phys_tip_velocities = []
        self._sm_phys_states = []
        self._sm_side_memory = {}
        self._sm_last_max_disp = 0.0
        self._phys_collider_sigs = self._compute_collider_sigs() if rebuild_rest else []
        if rebuild_rest:
            self._rebuild_live_rest_clearances(sampled=sampled)

        end_tips = []
        for root_pos, cur_r0, target_wf, lengths in sampled:
            self._phys_root_positions.append(root_pos)
            self._phys_root_rots.append(cur_r0)
            tips = []
            p = root_pos
            for L, wf in zip(lengths, target_wf):
                p = v_add(p, v_scale(wf[2], L))
                tips.append(p)
            self._phys_tip_positions.append(tips)
            self._phys_tip_velocities.append([(0.0, 0.0, 0.0) for _ in lengths])
            end_tips.append(tips[-1])

        self._live_trail_history = {cur_f: (end_tips, cur_f)}

    def _want_root_guarded(self):
        if self._live_follow_mode and not self._follow_params.get("affect_root", False):
            return False
        return True

    def _sync_rig_guard_root_policy(self):
        if not self.active or self.mode not in ("rig", "both"):
            return
        want_root = self._want_root_guarded()
        if not self._rig_guards or want_root != self._rig_guard_includes_root:
            self._teardown_rig_guards()
            self._setup_rig_guards()

    def configure_follow_live(
        self, follow_params, solved_chains_by_frame=None, collision_cfg=None, collider_nodes=None, collider_repel_map=None,
        drag_enabled=False, drag_weight=0.45, cloth_samples=None, merge_cache=False,
    ):
        self._live_follow_mode = True
        self._follow_params = dict(follow_params)
        self._collision_cfg = dict(collision_cfg) if (collision_cfg and collision_cfg.get("enabled")) else None
        self._collider_nodes = list(collider_nodes) if (self._collision_cfg and collider_nodes) else []
        self._collider_repel_map = dict(collider_repel_map) if (self._collision_cfg and collider_repel_map) else {}
        self._cloth_samples = list(cloth_samples) if (self._collision_cfg and cloth_samples) else []
        self._phys_collider_sigs = self._compute_collider_sigs()
        self._drag_enabled = bool(drag_enabled)
        self._drag_weight = float(drag_weight)
        self._sync_rig_guard_root_policy()
        if not solved_chains_by_frame:
            self._rebuild_live_rest_clearances()
        if solved_chains_by_frame:
            self.update_solved_cache(solved_chains_by_frame, is_follow=True, merge=merge_cache)
        else:
            self.reset_live_physics_state()
            if self.active:
                self.evaluate_current_frame(force_step=True)
                from pymxs import runtime as rt
                rt.redrawViews()

    def update_solved_cache(self, solved_chains_by_frame, is_follow=False, merge=False):
        from pymxs import runtime as rt

        self._live_follow_mode = bool(is_follow)
        self._sync_rig_guard_root_policy()

        cache = dict(self.solved_cache) if (merge and self.solved_cache) else {}
        for f, chain_wfs in solved_chains_by_frame.items():
            b_list = self._lookup_base_binding(f)
            if b_list is None:
                continue
            entries = []
            for c_idx, wf in enumerate(chain_wfs):
                b = b_list[c_idx]
                entries.append({
                    "world_frames": wf,
                    "root_pos": b["positions"][0],
                    "lengths": b["lengths"],
                })
            cache[f] = entries
        self.solved_cache = cache
        self._sorted_cache_frames = sorted(cache.keys(), key=lambda x: float(x))

        cur_t_f = float(rt.currentTime.frame)
        cur_entries = self._lookup_solved_cache(cur_t_f)
        if cur_entries is not None:
            self._sync_phys_from_cache_entry(cur_t_f, cur_entries)

        if self.active:
            self.evaluate_current_frame(force_step=False)
            # UI 调参或开关碰撞时立即刷新视口，所见即所得
            rt.redrawViews()

    def get_solved_world_frames_map(self):
        """导出当前预览缓存为 {frame: [chain_world_frames, ...]}，供局部区间续烘无缝承接状态。"""
        out = {}
        for f, entries in (self.solved_cache or {}).items():
            out[f] = [list(e["world_frames"]) for e in entries]
        return out

    def _lookup_solved_cache(self, cur_f):
        """查询预览缓存：精确命中 O(1)，若停在两个小数/整数缓存帧之间则自动执行标架 SLERP 插值。"""
        cache = self.solved_cache
        if not cache:
            return None
        if cur_f in cache:
            return cache[cur_f]
        if abs(float(cur_f) - round(float(cur_f))) < 1e-5:
            ci = int(round(float(cur_f)))
            if ci in cache:
                return cache[ci]
        s_frames = self._sorted_cache_frames
        if not s_frames:
            return None
        tf = float(cur_f)
        if tf < float(s_frames[0]) - 1e-5 or tf > float(s_frames[-1]) + 1e-5:
            return None
        lo, hi = 0, len(s_frames) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if float(s_frames[mid]) <= tf:
                lo = mid
            else:
                hi = mid
        f0, f1 = s_frames[lo], s_frames[hi]
        e0, e1 = cache[f0], cache[f1]
        span = float(f1) - float(f0)
        if span <= 1e-6 or lo == hi or len(e0) != len(e1):
            return e0
        u = max(0.0, min(1.0, (tf - float(f0)) / span))
        from .math_core import m_slerp_approx, v_lerp
        interp = []
        for c_i in range(len(e0)):
            w0, w1 = e0[c_i]["world_frames"], e1[c_i]["world_frames"]
            w_m = [m_slerp_approx(w0[j], w1[j], u) for j in range(min(len(w0), len(w1)))]
            interp.append({
                "world_frames": w_m,
                "root_pos": v_lerp(e0[c_i]["root_pos"], e1[c_i]["root_pos"], u),
                "lengths": e0[c_i]["lengths"],
            })
        return interp

    def _sync_phys_from_cache_entry(self, cur_f, entries):
        sampled = self._sample_live_all_chains()
        self._phys_last_frame = cur_f
        self._phys_root_positions = []
        self._phys_root_rots = []
        self._phys_tip_positions = []
        self._phys_tip_velocities = []
        self._sm_phys_states = []
        self._sm_last_max_disp = 0.0
        for idx, entry in enumerate(entries):
            r_pos = sampled[idx][0] if (sampled and idx < len(sampled)) else entry["root_pos"]
            r_rot = sampled[idx][1] if (sampled and idx < len(sampled)) else None
            self._phys_root_positions.append(r_pos)
            self._phys_root_rots.append(r_rot)
            tips, dirs, sides = [], [], []
            p = entry["root_pos"]
            for L, wf in zip(entry["lengths"], entry["world_frames"]):
                p = v_add(p, v_scale(wf[2], L))
                tips.append(p)
                dirs.append(wf[2])
                sides.append(wf[0])
            self._phys_tip_positions.append(tips)
            self._phys_tip_velocities.append([(0.0, 0.0, 0.0) for _ in entry["lengths"]])
            self._sm_phys_states.append({
                "root": r_pos,
                "tips": tips,
                "dirs": dirs,
                "sides": sides,
                "vels": [(0.0, 0.0, 0.0) for _ in entry["lengths"]],
            })

    def capture_initial_start_pose(self, target_frame=None):
        """开启预览前抓拍当前绑定链条的首帧（或指定帧）完整原始姿态快照。"""
        from pymxs import runtime as rt
        import pymxs

        if self.session is None or not self.session.is_valid():
            self._initial_pose_snapshot = None
            return False

        raw_sf = float(self.start_frame if target_frame is None else target_frame)
        snap_f = int(round(raw_sf)) if abs(raw_sf - round(raw_sf)) < 1e-6 else round(raw_sf, 4)
        chains_data = []
        with pymxs.attime(snap_f):
            for ch in self.session.chains:
                entries = []
                for i, node in enumerate(ch.nodes):
                    if node is None or not rt.isValidNode(node):
                        entries.append(None)
                        continue
                    if ch.biped_flags[i]:
                        try:
                            q = rt.biped.getTransform(node, rt.Name("rotation"))
                        except Exception:
                            q = None
                        entries.append(("biped", node, q))
                    else:
                        entries.append(("tm", node, rt.copy(node.transform)))
                chains_data.append(entries)

        self._initial_pose_snapshot = {
            "frame": snap_f,
            "chains": chains_data,
        }
        return True

    def has_initial_pose_snapshot(self):
        return bool(self._initial_pose_snapshot and self._initial_pose_snapshot.get("chains"))

    def restore_initial_start_pose(self, reset_physics=True):
        """将绑定链条恢复到开启预览前保存的首帧原始姿态（不写入额外关键帧）。"""
        from pymxs import runtime as rt
        import pymxs

        snap = self._initial_pose_snapshot
        if not snap or not snap.get("chains"):
            return False

        # 若当前正处于骨骼联动保护状态，记录已挂护盾的 PRS 骨骼句柄并先安全卸盾
        had_guards = bool(self._rig_guards)
        guarded_prs_handles = set()
        if had_guards:
            for ch_gs in self._rig_guards:
                for g in ch_gs:
                    if g.get("kind") == "temp_rot" and g.get("node") is not None and rt.isValidNode(g["node"]):
                        try:
                            guarded_prs_handles.add(int(g["node"].inode.handle))
                        except Exception:
                            pass
            self._teardown_rig_guards()
        if getattr(self, "_last_torn_down_prs_handles", None):
            guarded_prs_handles |= set(self._last_torn_down_prs_handles)

        _ensure_mxs_rig_helpers()
        raw_rf = float(snap.get("frame", float(rt.currentTime.frame)))
        snap_frame = int(round(raw_rf)) if abs(raw_rf - round(raw_rf)) < 1e-6 else round(raw_rf, 4)
        all_nodes = []
        for entries in snap["chains"]:
            for item in entries:
                if item is not None and item[1] is not None and rt.isValidNode(item[1]):
                    all_nodes.append(item[1])
        has_layers = anim_layer_manager.has_any_anim_layer(all_nodes)
        cur_t_now = float(rt.currentTime.frame)
        at_snap_frame = abs(cur_t_now - float(snap_frame)) < 1e-3
        if not has_layers:
            with pymxs.attime(snap_frame), pymxs.animate(False), pymxs.undo(False):
                for entries in snap["chains"]:
                    for item in entries:
                        if item is None:
                            continue
                        kind, node, val = item
                        if node is None or not rt.isValidNode(node):
                            continue
                        try:
                            if kind == "biped":
                                if val is not None and at_snap_frame:
                                    rt.biped.setTransform(node, rt.Name("rotation"), val, False)
                            else:
                                h_nd = int(node.inode.handle)
                                has_k = bool(_MXS_RIG_HELPERS_READY and rt.g_pd_node_has_any_keys(node))
                                if h_nd in guarded_prs_handles or has_k:
                                    continue
                                from .max_rig_adapter import apply_prs_world_rot_only, get_matrix_components
                                rot_0, sc_0, _pos_0 = get_matrix_components(val)
                                if not apply_prs_world_rot_only(node, rot_0, scale_3=sc_0, set_key=False):
                                    node.transform = rt.copy(val)
                        except Exception:
                            pass

        prev_in_cb = self._in_callback
        self._in_callback = True
        try:
            t_now = rt.currentTime
            rt.sliderTime = t_now
        except Exception:
            pass
        finally:
            self._in_callback = prev_in_cb

        if had_guards and self.active and self.mode in ("rig", "both"):
            self._setup_rig_guards()

        if reset_physics and self.active:
            self.reset_live_physics_state()
            self._phys_last_frame = self._cur_frame_num(rt)

        try:
            rt.redrawViews()
        except Exception:
            pass
        return True

    def start(
        self,
        session,
        start_f,
        end_f,
        mode="rig",
        ribbon_width=None,
        ribbon_color=None,
        ribbon_opacity=None,
        show_ribbon=True,
        step=1.0,
        mute_work_layers=True,
        **_ignored,
    ):
        from pymxs import runtime as rt

        _ensure_mxs_rig_helpers()
        if self._rig_guards:
            self._teardown_rig_guards()
        if _MXS_RIG_HELPERS_READY:
            try:
                rt.g_pd_sweep_orphan_guards()
            except Exception:
                pass

        self.mode = mode
        if ribbon_width is not None:
            self.ribbon_width = max(0.1, float(ribbon_width))
        if ribbon_color is not None:
            self.ribbon_color = tuple(max(0, min(255, int(c))) for c in ribbon_color)
        if ribbon_opacity is not None:
            self.ribbon_opacity = max(5.0, min(100.0, float(ribbon_opacity)))
        self.show_ribbon = bool(show_ribbon)

        try:
            if not self.has_base_cache_for(session, start_f, end_f, step=step, mute_work_layers=mute_work_layers):
                self.refresh_base_cache(session, start_f, end_f, step=step, mute_work_layers=mute_work_layers)

            self.capture_initial_start_pose(target_frame=self.start_frame)
            self.active = True
            self.reset_live_physics_state()
            self._apply_mode_objects()
            self._register_time_cb()
            self._register_scene_safety_cb()
            self.evaluate_current_frame(force_step=False)
            try:
                rt.redrawViews()
            except Exception:
                pass
        except Exception:
            self.active = False
            self._unregister_time_cb()
            self._unregister_scene_safety_cb()
            self._teardown_rig_guards()
            raise

    def set_mode(self, mode):
        from pymxs import runtime as rt

        if mode == self.mode:
            return
        self.mode = mode
        if not self.active:
            return
        self._apply_mode_objects()
        self.evaluate_current_frame(force_step=False)
        rt.redrawViews()

    def set_visual_options(
        self,
        ribbon_width=None,
        ribbon_color=None,
        ribbon_opacity=None,
        show_ribbon=None,
        **_ignored,
    ):
        from pymxs import runtime as rt

        color_or_op_changed = False
        if ribbon_width is not None:
            self.ribbon_width = max(0.1, float(ribbon_width))
        if ribbon_color is not None:
            self.ribbon_color = tuple(max(0, min(255, int(c))) for c in ribbon_color)
            color_or_op_changed = True
        if ribbon_opacity is not None:
            self.ribbon_opacity = max(5.0, min(100.0, float(ribbon_opacity)))
            color_or_op_changed = True
        if show_ribbon is not None:
            self.show_ribbon = bool(show_ribbon)

        if not self.active:
            return
        self._apply_mode_objects()
        if color_or_op_changed:
            self._sync_live_colors_and_opacity()
        self.evaluate_current_frame(force_step=False)
        rt.redrawViews()

    def _sync_live_colors_and_opacity(self):
        if self.mode not in ("ribbon", "both") or not self.show_ribbon:
            return
        from pymxs import runtime as rt
        import pymxs

        _ensure_mxs_rig_helpers()
        with pymxs.animate(False), pymxs.undo(False):
            mat = self._get_or_create_ribbon_material()
            r, g, b = self.ribbon_color
            for node in self._ribbon_nodes:
                if node is not None and rt.isValidNode(node):
                    node.wirecolor = rt.Color(r, g, b)
                    node.material = mat

    def set_show_cloth_pts(self, show):
        from pymxs import runtime as rt
        from .collision_solver import clear_cloth_samples_preview

        self.show_cloth_pts = bool(show)
        if not self.show_cloth_pts:
            clear_cloth_samples_preview()
        if self.active:
            self.evaluate_current_frame(force_step=False)
            try:
                rt.redrawViews()
            except Exception:
                pass
        elif not self.show_cloth_pts:
            try:
                rt.redrawViews()
            except Exception:
                pass

    def _build_original_pose_entries(self, cur_f):
        b_list = self._lookup_base_binding(cur_f)
        if b_list is None and self.session is not None and self.session.is_valid():
            b_list = [c.base_state for c in self.session.chains]
        if not b_list:
            return []
        raw_entries = [
            {
                "world_frames": b["base_world_frames"],
                "root_pos": b["positions"][0],
                "lengths": b["lengths"],
            }
            for b in b_list
        ]
        return self._apply_lightweight_root_delta(cur_f, raw_entries)

    def set_hold_original_pose(self, holding):
        """「按住看原画」：不拆护盾、不丢物理状态，瞬间切回当前帧未解算原始姿态供前后对比。"""
        from pymxs import runtime as rt

        want = bool(holding)
        if want == self._hold_original_pose:
            return
        self._hold_original_pose = want
        if not self.active or self.session is None or not self.session.is_valid():
            return
        cur_f_f = float(rt.currentTime.frame)
        cur_f = int(round(cur_f_f)) if abs(cur_f_f - round(cur_f_f)) < 1e-4 else round(cur_f_f, 4)
        if want:
            orig_entries = self._build_original_pose_entries(cur_f)
            if orig_entries:
                self._render_entries_to_viewport(cur_f, orig_entries)
        else:
            self.evaluate_current_frame(force_step=False)
        try:
            rt.redrawViews()
        except Exception:
            pass

    def stop(self, clear_base_cache=False, restore_initial_pose=True):
        from pymxs import runtime as rt

        was_active = self.active
        self.active = False
        self._hold_original_pose = False
        self._unregister_time_cb()
        self._unregister_scene_safety_cb()
        self._teardown_rig_guards()
        self._delete_preview_nodes()
        self._cleanup_preview_layer()
        self._live_col_cache.clear()
        self._sm_rest_clearances = None
        self.reset_live_physics_state(rebuild_rest=False)
        if was_active and restore_initial_pose and self.has_initial_pose_snapshot():
            self.restore_initial_start_pose(reset_physics=False)
        if clear_base_cache:
            self._initial_pose_snapshot = None
            self.base_bindings = {}
            self._sorted_base_frames = []
            self.solved_cache = {}
            self._sorted_cache_frames = []
        try:
            from .max_rig_adapter import ensure_scene_redraw_enabled
            ensure_scene_redraw_enabled(redraw_views=True)
        except Exception:
            try:
                rt.redrawViews()
            except Exception:
                pass

    def _apply_mode_objects(self):
        want_visuals = self.mode in ("ribbon", "both")
        if want_visuals and self.show_ribbon:
            self._ensure_ribbon_nodes()
        else:
            self._delete_ribbon_nodes()

        if not want_visuals and not self.show_cloth_pts:
            self._cleanup_preview_layer()

        if self.mode in ("rig", "both"):
            self._sync_rig_guard_root_policy()
        else:
            if self._rig_guards:
                self._teardown_rig_guards()

    def _register_time_cb(self):
        if self._callback_registered:
            return
        from pymxs import runtime as rt
        for old_cb in list(_REGISTERED_TIME_CBS):
            try:
                rt.unRegisterTimeCallback(old_cb)
            except Exception:
                pass
            _REGISTERED_TIME_CBS.discard(old_cb)
        try:
            rt.registerTimeCallback(self._on_time_changed)
            _REGISTERED_TIME_CBS.add(self._on_time_changed)
            self._callback_registered = True
        except Exception as exc:
            print("[飘带插件] 注册时间回调失败:", exc)

    def _unregister_time_cb(self):
        from pymxs import runtime as rt
        if self._callback_registered:
            try:
                rt.unRegisterTimeCallback(self._on_time_changed)
            except Exception:
                pass
            _REGISTERED_TIME_CBS.discard(self._on_time_changed)
            self._callback_registered = False

    def _register_scene_safety_cb(self):
        from pymxs import runtime as rt
        cb_id = rt.Name("PiaoDaiMaxPreviewSafety")
        try:
            rt.callbacks.removeScripts(id=cb_id)
            py_cmd = (
                "import piaodai_max.main_window as mw; "
                "w = getattr(mw, '_ACTIVE_WINDOW', None); "
                "w.stop_live_preview_safe() if w is not None else None"
            )
            ms_cmd = 'python.Execute "' + py_cmd + '"'
            rt.callbacks.addScript(rt.Name("filePreSave"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("filePreOpen"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("filePreMerge"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("systemPreReset"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("systemPreNew"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("sceneUndo"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("sceneRedo"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("preSystemShutdown"), ms_cmd, id=cb_id)
        except Exception:
            pass

    def _unregister_scene_safety_cb(self):
        from pymxs import runtime as rt
        try:
            rt.callbacks.removeScripts(id=rt.Name("PiaoDaiMaxPreviewSafety"))
        except Exception:
            pass

    def _on_time_changed(self):
        """时间轴回调：绝不手动调用 rt.redrawViews()（Max 播放/拖帧后会自动单次重绘，避免双倍渲染卡顿）。"""
        if not self.active or self._in_callback:
            return
        self._in_callback = True
        try:
            self.evaluate_current_frame(force_step=True)
            try:
                from pymxs import runtime as rt
                is_playing = bool(rt.isAnimPlaying())
                if callable(self._on_frame_rendered_cb):
                    try:
                        _cf_r = float(rt.currentTime.frame)
                        _cf_n = int(round(_cf_r)) if abs(_cf_r - round(_cf_r)) < 1e-4 else round(_cf_r, 4)
                        self._on_frame_rendered_cb(_cf_n, is_playing)
                    except Exception:
                        pass
                if not is_playing:
                    rt.redrawViews()
            except Exception:
                pass
        except Exception as exc:
            print("[飘带插件] 时间刷新异常:", exc)
        finally:
            self._in_callback = False

    def tick_idle_physics(self):
        """非播放状态下监控 CS 质心/根骨骼交互拖拽；播放动画期间立即跳过，绝不抢占帧率。"""
        from pymxs import runtime as rt

        if not self.active or self._in_callback or self._hold_original_pose:
            return
        try:
            if rt.isAnimPlaying():
                return
        except Exception:
            pass
        if self.session is None or not self.session.is_valid():
            return
        # 轻量预检：仅读取每条链根节点的 row4 位置与 row1 朝向，未移动则直接返回
        # 即使选中或拖拽了角色其他骨骼/父级控制器，只要带动了链条根部位置或存在惯性速度，仍保持持续实时预览
        n_chains = len(self.session.chains)
        if len(self._phys_root_positions) != n_chains:
            self.reset_live_physics_state()
            if len(self._phys_root_positions) != n_chains:
                return

        moved = False
        for idx, ch in enumerate(self.session.chains):
            tm = ch.nodes[0].transform
            p4 = tm.row4
            prev_p = self._phys_root_positions[idx]
            if prev_p is not None:
                if abs(float(p4.x) - prev_p[0]) > 1e-3 or abs(float(p4.y) - prev_p[1]) > 1e-3 or abs(float(p4.z) - prev_p[2]) > 1e-3:
                    moved = True
                    break
            prev_r = self._phys_root_rots[idx]
            if prev_r is not None and not (self.mode in ("rig", "both") and self._rig_guard_includes_root):
                r1 = tm.row1
                if abs(float(r1.x) - prev_r[0][0]) > 2e-3 or abs(float(r1.y) - prev_r[0][1]) > 2e-3 or abs(float(r1.z) - prev_r[0][2]) > 2e-3:
                    moved = True
                    break

        collider_moved = False
        changed_handles = set()
        if self._collision_cfg and self._collision_cfg.get("enabled") and self._collider_nodes:
            cur_col_sigs = self._compute_collider_sigs()
            if cur_col_sigs != self._phys_collider_sigs:
                old_map = {s[0]: s for s in (self._phys_collider_sigs or [])}
                new_map = {s[0]: s for s in cur_col_sigs}
                for h_k in (set(old_map.keys()) | set(new_map.keys())):
                    if old_map.get(h_k) != new_map.get(h_k):
                        changed_handles.add(h_k)
                self._phys_collider_sigs = cur_col_sigs
                collider_moved = True
                moved = True

        has_vel = self._live_follow_mode and (
            (self._sm_last_max_disp > 2e-3)
            or any(
                v_len(v) > 2e-3
                for chain_vels in self._phys_tip_velocities
                for v in chain_vels
            )
        )

        if not moved and not has_vel:
            return

        self._in_callback = True
        try:
            if self._live_follow_mode:
                self._step_follow_live_at_current_time(record_dynamic_trail=True)
            else:
                sampled = self._sample_live_all_chains()
                if sampled:
                    cur_f = self._cur_frame_num(rt)
                    entries = []
                    for idx, (root_pos, cur_r0, target_wf, lengths) in enumerate(sampled):
                        base_entry = (
                            self.solved_cache[cur_f][idx]
                            if (cur_f in self.solved_cache and idx < len(self.solved_cache[cur_f]))
                            else None
                        )
                        wfs = base_entry["world_frames"] if base_entry else target_wf
                        entries.append({"world_frames": wfs, "root_pos": root_pos, "lengths": lengths})
                        self._phys_root_positions[idx] = root_pos
                        self._phys_root_rots[idx] = cur_r0
                    if self.mode in ("ribbon", "both") and self.show_ribbon:
                        self._update_ribbon_meshes(entries)
                    if self.mode in ("rig", "both"):
                        self._apply_live_rig_entries(cur_f, entries, use_base_state=True)
            rt.redrawViews()
        finally:
            self._in_callback = False

        if collider_moved and callable(self._on_collider_moved_cb):
            try:
                self._on_collider_moved_cb(changed_handles)
            except TypeError:
                try:
                    self._on_collider_moved_cb()
                except Exception:
                    pass
            except Exception:
                pass

    def _step_follow_live_at_current_time(self, record_dynamic_trail=False):
        from pymxs import runtime as rt

        sampled = self._sample_live_all_chains()
        if not sampled:
            return None
        cur_f = self._cur_frame_num(rt)

        if len(self._phys_tip_positions) != len(sampled):
            self.reset_live_physics_state()

        p = self._follow_params
        live_cols = self._sample_live_colliders_now()
        entries = []
        new_root_positions = []
        new_root_rots = []
        new_tip_positions = []
        new_tip_velocities = []
        chain_wfs_list = []
        chain_lens_list = []
        chain_pushes_list = []

        use_sm = (p.get("engine", "spring_magic") == "spring_magic")
        stagger = float(p.get("stagger", 0.0))
        num_c = len(sampled)

        if use_sm:
            if len(self._sm_phys_states) != num_c:
                self._sm_phys_states = [None] * num_c
            lens_all = [item[3] for item in sampled]
            roots_all = [item[0] for item in sampled]
            twfs_all = [item[2] for item in sampled]
            chain_wfs_list, new_sm_states, max_sm_disp_all = step_spring_magic_coupled_single(
                lengths_list=lens_all,
                root_positions_list=roots_all,
                target_world_frames_list=twfs_all,
                prev_states=self._sm_phys_states,
                spring=float(p.get("sm_spring", 0.35)),
                xspring=float(p.get("sm_xspring", 0.30)),
                scale_motion=float(p.get("sm_scale_motion", 1.0)),
                root_loc_w=p.get("sm_root_loc_w", (1.0, 1.0, 1.0)),
                gravity=float(p.get("gravity", 0.0)),
                stagger=stagger,
                affect_root=bool(p.get("affect_root", False)),
                collision_cfg=self._collision_cfg,
                live_colliders=live_cols,
                cloth_samples=self._cloth_samples,
                side_memory=self._sm_side_memory,
                wind_strength=float(p.get("wind_strength", 0.0)),
                wind_dir_deg=float(p.get("wind_dir_deg", 0.0)),
                wind_gust=float(p.get("wind_gust", 0.35)),
                time_frame=float(cur_f),
                rest_clearances=self._sm_rest_clearances,
                inertia_scale=float(p.get("inertia_scale", 1.0)),
                max_root_step=float(p.get("max_root_step", 0.0)),
                max_bend_deg=float(p.get("max_bend_deg", 0.0)),
                self_col_radius=float(p.get("self_col_radius", 0.0)),
                self_rest_dists=self._sm_self_rest_dists,
                stiffness_profile=str(p.get("stiffness_profile", "uniform")),
                rel_wind_strength=float(p.get("rel_wind_strength", 0.0)),
            )
            self._sm_phys_states = new_sm_states
            self._sm_last_max_disp = max_sm_disp_all
            for idx, (root_pos, cur_r0, _twf, lengths) in enumerate(sampled):
                new_root_positions.append(root_pos)
                new_root_rots.append(cur_r0)
                new_tip_positions.append(new_sm_states[idx]["tips"])
                new_tip_velocities.append([(0.0, 0.0, 0.0)] * len(lengths))
                chain_lens_list.append(lengths)
        else:
            self._sm_last_max_disp = 0.0
            for idx, (root_pos, cur_r0, target_wf, lengths) in enumerate(sampled):
                prev_tips = self._phys_tip_positions[idx] if idx < len(self._phys_tip_positions) else []
                prev_vels = self._phys_tip_velocities[idx] if idx < len(self._phys_tip_velocities) else []
                if len(prev_tips) != len(lengths):
                    prev_tips = []
                    prev_vels = []

                delay_c = float(p.get("delay_frames", 1.8))
                if stagger > 1e-5 and num_c > 1:
                    delay_c += idx * stagger

                solved_wf, new_tips, new_vels, _, pushes = step_dynamic_follow_single(
                    lengths=lengths,
                    root_pos=root_pos,
                    target_world_frames=target_wf,
                    prev_tip_pos=prev_tips,
                    prev_tip_vel=prev_vels,
                    delay_frames=delay_c,
                    follow_weight=p.get("follow_weight", 0.8),
                    stiffness=p.get("stiffness", 0.45),
                    damping=p.get("damping", 0.6),
                    tip_scale=p.get("tip_scale", 1.3),
                    gravity=p.get("gravity", 0.0),
                    affect_root=p.get("affect_root", False),
                    spring_mode=p.get("spring_mode", True),
                    z_amp=p.get("z_amp", 1.0),
                    z_trans=p.get("z_trans", 1.0),
                    collision_cfg=self._collision_cfg,
                    live_colliders=live_cols,
                    return_pushes=True,
                )
                new_root_positions.append(root_pos)
                new_root_rots.append(cur_r0)
                new_tip_positions.append(new_tips)
                new_tip_velocities.append(new_vels)
                chain_wfs_list.append(solved_wf)
                chain_lens_list.append(lengths)
                chain_pushes_list.append(pushes)

            if self._collision_cfg and self._cloth_samples:
                try:
                    from .collision_solver import resolve_cloth_samples_on_chains
                    chain_wfs_list, _chit, _touched = resolve_cloth_samples_on_chains(
                        chain_wfs_list,
                        new_root_positions,
                        chain_lens_list,
                        self._cloth_samples,
                        live_cols,
                        floor_enabled=bool(self._collision_cfg.get("floor_enabled", False)),
                        floor_z=float(self._collision_cfg.get("floor_z", 0.0)),
                        margin=float(self._collision_cfg.get("margin", 0.5)),
                        softness=float(self._collision_cfg.get("softness", 0.55)),
                        start_joint=int(self._collision_cfg.get("start_joint", 1)),
                        side_memory=self._sm_side_memory,
                        passes=2,
                        floor_layer_offset=float(self._collision_cfg.get("floor_layer_offset", 0.0)),
                        rest_clearances=self._sm_rest_clearances,
                        fit_rest_pose=bool(self._collision_cfg.get("fit_rest_pose", False)),
                        com_xy=self._collision_cfg.get("com_xy"),
                    )
                except Exception:
                    pass

        for idx in range(len(sampled)):
            entries.append({
                "world_frames": chain_wfs_list[idx],
                "root_pos": new_root_positions[idx],
                "lengths": chain_lens_list[idx],
            })

        self._phys_last_frame = cur_f
        self._phys_root_positions = new_root_positions
        self._phys_root_rots = new_root_rots
        self._phys_tip_positions = new_tip_positions
        self._phys_tip_velocities = new_tip_velocities

        if self.mode in ("ribbon", "both") and self.show_ribbon:
            self._update_ribbon_meshes(entries)
        if self.show_cloth_pts and self._cloth_samples:
            try:
                from .collision_solver import update_cloth_samples_preview
                update_cloth_samples_preview(self._cloth_samples, entries, enabled=True)
            except Exception:
                pass
        if self.mode in ("rig", "both") and self.session is not None and self.session.is_valid():
            self._apply_live_rig_entries(cur_f, entries, use_base_state=True)

        return entries

    def evaluate_current_frame(self, force_step=True):
        from pymxs import runtime as rt

        if not self.active or self.session is None or not self.session.is_valid():
            return

        cur_f_float = float(rt.currentTime.frame)
        cur_f = int(round(cur_f_float)) if abs(cur_f_float - round(cur_f_float)) < 1e-4 else round(cur_f_float, 4)
        cached_entries = self._lookup_solved_cache(cur_f)

        if self._hold_original_pose:
            orig_entries = self._build_original_pose_entries(cur_f)
            if orig_entries:
                self._render_entries_to_viewport(cur_f, orig_entries)
            return

        # 场景 1：无关键帧动画或拖出缓存区间，走单步实时物理推演
        if self._live_follow_mode and force_step and (not self._base_has_motion or cached_entries is None):
            last_f = self._phys_last_frame
            if last_f is not None and isinstance(cur_f, int) and isinstance(last_f, int) and 1 < (cur_f - last_f) <= 6:
                import pymxs
                for mid_f in range(last_f + 1, cur_f):
                    with pymxs.attime(mid_f):
                        self._step_follow_live_at_current_time(record_dynamic_trail=False)
            self._step_follow_live_at_current_time(record_dynamic_trail=False)
            return

        # 场景 2：有动画区间内，极速路径直接渲染缓存或亚帧插值姿态
        if cached_entries is not None:
            entries = self._apply_lightweight_root_delta(cur_f, cached_entries)
            self._render_entries_to_viewport(cur_f, entries)
            return

        if self._sorted_cache_frames:
            eval_f = self._sorted_cache_frames[0] if float(cur_f) < float(self._sorted_cache_frames[0]) else self._sorted_cache_frames[-1]
        else:
            eval_f = self.start_frame if float(cur_f) < float(self.start_frame) else self.end_frame
        raw_entries = self.solved_cache.get(eval_f)
        if raw_entries is not None:
            entries = self._apply_lightweight_root_delta(eval_f, raw_entries)
            self._render_entries_to_viewport(eval_f, entries)

    def _apply_lightweight_root_delta(self, eval_f, raw_entries):
        """超轻量级根点偏移同步（仅读 row4，播放动画时几乎零开销，且支持静帧拖 CS 质心跟随）。"""
        if self.session is None:
            return raw_entries
        b_list = self._lookup_base_binding(eval_f)
        if not b_list:
            return raw_entries

        adjusted = None
        for idx, e in enumerate(raw_entries):
            if idx >= len(self.session.chains) or idx >= len(b_list):
                break
            p4 = self.session.chains[idx].nodes[0].transform.row4
            ref = b_list[idx]["positions"][0]
            dx = float(p4.x) - ref[0]
            dy = float(p4.y) - ref[1]
            dz = float(p4.z) - ref[2]
            if abs(dx) > 1e-3 or abs(dy) > 1e-3 or abs(dz) > 1e-3:
                if adjusted is None:
                    adjusted = list(raw_entries)
                rp = e["root_pos"]
                adjusted[idx] = {
                    "world_frames": e["world_frames"],
                    "root_pos": (rp[0] + dx, rp[1] + dy, rp[2] + dz),
                    "lengths": e["lengths"],
                }
        return adjusted if adjusted is not None else raw_entries

    def _render_entries_to_viewport(self, eval_f, entries):
        if self.mode in ("ribbon", "both") and self.show_ribbon:
            self._update_ribbon_meshes(entries)
        if self.show_cloth_pts and self._cloth_samples:
            try:
                from .collision_solver import update_cloth_samples_preview
                update_cloth_samples_preview(self._cloth_samples, entries, enabled=True)
            except Exception:
                pass
        if self.mode in ("rig", "both"):
            self._apply_live_rig_entries(eval_f, entries, use_base_state=False)

    # -------------------------------------------------------------------------
    # 模式 A：极速 3D 半透明飘带片 & 轨迹（零逐帧图层操作 + 原生批量 setVert）
    # -------------------------------------------------------------------------
    def _delete_nodes_by_prefix(self, prefix):
        from pymxs import runtime as rt
        import pymxs

        with pymxs.animate(False), pymxs.undo(False):
            for obj in list(rt.objects):
                if rt.isValidNode(obj) and str(obj.name).startswith(prefix):
                    try:
                        rt.delete(obj)
                    except Exception:
                        pass

    def _delete_existing_by_name(self, name):
        from pymxs import runtime as rt
        import pymxs

        with pymxs.animate(False), pymxs.undo(False):
            existing = rt.getNodeByName(name, exact=True, all=True)
            if existing:
                for n in list(existing):
                    if rt.isValidNode(n):
                        try:
                            rt.delete(n)
                        except Exception:
                            pass

    def _delete_ribbon_nodes(self):
        from pymxs import runtime as rt
        import pymxs

        with pymxs.animate(False), pymxs.undo(False):
            for n in self._ribbon_nodes:
                if n is not None and rt.isValidNode(n):
                    try:
                        rt.delete(n)
                    except Exception:
                        pass
            self._ribbon_nodes = []
            self._ribbon_vert_counts = []
        self._delete_nodes_by_prefix(RIBBON_PREFIX)

    def _delete_preview_nodes(self):
        self._delete_ribbon_nodes()
        try:
            from .collision_solver import clear_cloth_samples_preview
            clear_cloth_samples_preview()
        except Exception:
            pass

    def _get_or_create_ribbon_material(self):
        from pymxs import runtime as rt
        import pymxs

        _ensure_mxs_rig_helpers()
        with pymxs.animate(False), pymxs.undo(False):
            mat = None
            for m in list(rt.sceneMaterials):
                try:
                    if str(m.name) == RIBBON_MAT_NAME:
                        mat = m
                        break
                except Exception:
                    pass
            if mat is None:
                mat = rt.StandardMaterial()
                mat.name = RIBBON_MAT_NAME
            r, g, b = self.ribbon_color
            if _MXS_RIG_HELPERS_READY:
                rt.g_pd_set_mat_style(mat, int(r), int(g), int(b), float(self.ribbon_opacity), 52.0)
            else:
                mat.diffuse = rt.Color(r, g, b)
                mat.ambient = rt.Color(r, g, b)
                mat.selfIllumAmount = 52.0
                mat.opacity = float(self.ribbon_opacity)
                mat.twoSided = True
            return mat

    def _get_initial_entries_for_mesh(self):
        if self.solved_cache:
            first_key = sorted(self.solved_cache.keys())[0]
            return self.solved_cache[first_key]
        if self.base_bindings:
            b_list = self._lookup_base_binding(self.start_frame) or []
            return [
                {"root_pos": b["positions"][0], "lengths": b["lengths"], "world_frames": b["base_world_frames"]}
                for b in b_list
            ]
        if self.session is not None and self.session.is_valid():
            return [
                {
                    "root_pos": c.base_state["positions"][0],
                    "lengths": c.base_state["lengths"],
                    "world_frames": c.base_state["base_world_frames"],
                }
                for c in self.session.chains
            ]
        return []

    def _ensure_ribbon_nodes(self):
        from pymxs import runtime as rt
        import pymxs

        entries = self._get_initial_entries_for_mesh()
        if not entries:
            return []

        # 快速路径：节点已存在且有效时，直接返回（绝不重复调用 LayerManager！）
        if (
            len(self._ribbon_nodes) == len(entries)
            and all(n is not None and rt.isValidNode(n) for n in self._ribbon_nodes)
        ):
            return self._ribbon_nodes

        layer = self._ensure_preview_layer()
        self._delete_ribbon_nodes()
        mat = self._get_or_create_ribbon_material()
        created = []
        v_counts = []

        with pymxs.animate(False), pymxs.undo(False):
            for idx, e in enumerate(entries):
                verts, faces, _ = compute_ribbon_geometry(
                    e["root_pos"], e["lengths"], e["world_frames"], width=self.ribbon_width
                )
                if not verts or not faces:
                    created.append(None)
                    v_counts.append(0)
                    continue
                v_arr = rt.Array(*(rt.Point3(v[0], v[1], v[2]) for v in verts))
                f_arr = rt.Array(*(rt.Point3(f[0], f[1], f[2]) for f in faces))
                node = rt.Editable_Mesh()
                rt.setMesh(node, vertices=v_arr, faces=f_arr)
                node.name = "{}{}__".format(RIBBON_PREFIX, idx)
                node.wirecolor = rt.Color(*self.ribbon_color)
                node.material = mat
                node.xray = False
                node.backfacecull = False
                node.castShadows = False
                node.receiveShadows = False
                node.renderable = False
                node.showFrozenInGray = False
                node.isFrozen = True
                rt.update(node)
                self._assign_node_to_preview_layer(node, layer=layer)
                created.append(node)
                v_counts.append(len(verts))

        self._ribbon_nodes = created
        self._ribbon_vert_counts = v_counts
        return self._ribbon_nodes

    def _update_ribbon_meshes(self, entries):
        """单次原生 MAXScript 批量更新所有顶点，极致流畅。"""
        from pymxs import runtime as rt
        import pymxs

        nodes = self._ribbon_nodes
        if len(nodes) != len(entries) or any(n is None or not rt.isValidNode(n) for n in nodes):
            nodes = self._ensure_ribbon_nodes()
            if len(nodes) != len(entries):
                return

        use_mxs = _MXS_RIG_HELPERS_READY
        if use_mxs and hasattr(rt, "g_pd_update_all_ribbons"):
            all_flat = []
            counts = []
            valid_nodes = []
            for idx, (node, e) in enumerate(zip(nodes, entries)):
                if node is None:
                    continue
                verts, _faces, _ = compute_ribbon_geometry(
                    e["root_pos"], e["lengths"], e["world_frames"], width=self.ribbon_width
                )
                if not verts:
                    continue
                if idx >= len(self._ribbon_vert_counts) or self._ribbon_vert_counts[idx] != len(verts):
                    self._delete_ribbon_nodes()
                    self._ensure_ribbon_nodes()
                    return
                valid_nodes.append(node)
                counts.append(len(verts))
                for vx, vy, vz in verts:
                    all_flat.append(vx)
                    all_flat.append(vy)
                    all_flat.append(vz)
            if valid_nodes:
                rt.g_pd_update_all_ribbons(
                    rt.Array(*valid_nodes),
                    rt.Array(*(int(c) for c in counts)),
                    rt.Array(*all_flat),
                )
            return

        for idx, (node, e) in enumerate(zip(nodes, entries)):
            if node is None:
                continue
            verts, _faces, _ = compute_ribbon_geometry(
                e["root_pos"], e["lengths"], e["world_frames"], width=self.ribbon_width
            )
            if not verts:
                continue
            if idx >= len(self._ribbon_vert_counts) or self._ribbon_vert_counts[idx] != len(verts):
                self._delete_ribbon_nodes()
                self._ensure_ribbon_nodes()
                return
            if use_mxs:
                flat = []
                for vx, vy, vz in verts:
                    flat.append(vx)
                    flat.append(vy)
                    flat.append(vz)
                rt.g_pd_update_ribbon_verts(node, rt.Array(*flat))
            else:
                with pymxs.animate(False), pymxs.undo(False):
                    for v_i, v in enumerate(verts, 1):
                        rt.setVert(node, v_i, rt.Point3(v[0], v[1], v[2]))
                    rt.update(node)

    def _setup_rig_guards(self):
        from pymxs import runtime as rt
        import pymxs

        _ensure_mxs_rig_helpers()
        if self._rig_guards:
            self._teardown_rig_guards()
        self._rig_guards = []
        self._batch_nodes_arr = None
        self._batch_ctrls_arr = None
        self._batch_index_map = []
        if self.session is None or not self.session.is_valid():
            return

        include_root = self._want_root_guarded()
        self._rig_guard_includes_root = include_root

        batch_nodes = []
        batch_ctrls = []
        batch_map = []

        try:
            with pymxs.animate(False), pymxs.undo(False):
                for c_idx, c in enumerate(self.session.chains):
                    chain_guards = []
                    self._rig_guards.append(chain_guards)
                    for i, node in enumerate(c.nodes):
                        if i == 0 and not include_root:
                            chain_guards.append({"node": node, "kind": "root_unmodified"})
                            continue
                        if c.biped_flags[i]:
                            orig_q = None
                            try:
                                orig_q = rt.biped.getTransform(node, rt.Name("rotation"))
                            except Exception:
                                orig_q = None
                            chain_guards.append({"node": node, "kind": "biped", "orig_quat": orig_q, "c_idx": c_idx, "j_idx": i})
                            continue

                        if _MXS_RIG_HELPERS_READY:
                            res = rt.g_pd_attach_live_rot(node)
                            kind = str(res[0])
                            guard = {
                                "node": node,
                                "kind": kind,
                                "orig_ctrl": res[1],
                                "tmp_ctrl": res[2],
                            }
                            chain_guards.append(guard)
                            if kind == "temp_rot":
                                batch_nodes.append(node)
                                batch_ctrls.append(res[2])
                                batch_map.append((c_idx, i))
                        else:
                            chain_guards.append({"node": node, "kind": "skip"})
        except Exception as exc:
            print("[飘带插件] 挂载预览护盾异常，立即回滚已挂载骨骼:", exc)
            self._teardown_rig_guards()
            raise

        if batch_nodes:
            self._batch_nodes_arr = rt.Array(*batch_nodes)
            self._batch_ctrls_arr = rt.Array(*batch_ctrls)
            self._batch_index_map = batch_map

    def _teardown_rig_guards(self):
        from pymxs import runtime as rt
        import pymxs

        self._batch_nodes_arr = None
        self._batch_ctrls_arr = None
        self._batch_index_map = []

        if not self._rig_guards:
            return

        _ensure_mxs_rig_helpers()
        all_guards = list(self._rig_guards)
        self._rig_guards = []

        from .max_rig_adapter import build_max_matrix3
        cur_eval_f = None
        try:
            cur_eval_f = self._cur_frame_num(rt)
        except Exception:
            cur_eval_f = None
        in_cached_range = (
            cur_eval_f is not None
            and (float(self.start_frame) - 1e-4) <= float(cur_eval_f) <= (float(self.end_frame) + 1e-4)
        )
        b_cur_list = self._lookup_base_binding(cur_eval_f) if in_cached_range else None
        self._last_torn_down_prs_handles = set()

        with pymxs.animate(False), pymxs.undo(False):
            for chain_guards in all_guards:
                for g in chain_guards:
                    node = g.get("node")
                    if node is None or not rt.isValidNode(node):
                        continue
                    if g["kind"] == "temp_rot" and _MXS_RIG_HELPERS_READY:
                        try:
                            ok_det = bool(rt.g_pd_detach_live_rot(node, g.get("orig_ctrl")))
                            if ok_det:
                                self._last_torn_down_prs_handles.add(int(node.inode.handle))
                            else:
                                print("[飘带插件] 警告：骨骼 {} 预览护盾恢复失败，已保留全局恢复配对表条目。".format(node.name))
                        except Exception as exc:
                            print("[飘带插件] 警告：卸载预览护盾异常:", exc)
                    elif g["kind"] == "biped":
                        try:
                            ci = g.get("c_idx", -1)
                            ji = g.get("j_idx", -1)
                            if b_cur_list is not None and 0 <= ci < len(b_cur_list):
                                rots = b_cur_list[ci].get("rots")
                                if rots and 0 <= ji < len(rots):
                                    tm_r = build_max_matrix3(rots[ji], (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                                    rt.biped.setTransform(node, rt.Name("rotation"), tm_r.rotationPart, False)
                                    continue
                            if g.get("orig_quat") is not None:
                                rt.biped.setTransform(node, rt.Name("rotation"), g["orig_quat"], False)
                        except Exception:
                            pass

        prev_in_cb = self._in_callback
        self._in_callback = True
        try:
            t = rt.currentTime
            rt.sliderTime = t
        except Exception:
            pass
        finally:
            self._in_callback = prev_in_cb

    def _apply_live_rig_entries(self, eval_f, entries, use_base_state=False):
        """换代码极速版：直接向原生 MAXScript 投递预打包矩阵数组，跳过逐帧 Python 矩阵乘法循环。"""
        from pymxs import runtime as rt
        import pymxs
        from .max_rig_adapter import build_max_matrix3

        if self.session is None or not self.session.is_valid():
            return
        _ensure_mxs_rig_helpers()
        if not self._rig_guards:
            self._setup_rig_guards()

        if use_base_state:
            b_list = [c.base_state for c in self.session.chains]
        else:
            b_list = self._lookup_base_binding(eval_f) or [c.base_state for c in self.session.chains]

        if self._batch_index_map and self._batch_nodes_arr is not None and _MXS_RIG_HELPERS_READY:
            flat_mats = [0.0] * (len(self._batch_index_map) * 9)
            k = 0
            for c_idx, j_idx in self._batch_index_map:
                binding = b_list[c_idx]
                wf_orig = binding["base_world_frames"][j_idx]
                wf_solved = entries[c_idx]["world_frames"][j_idx]
                ra = binding["raw_a3x3"][j_idx]
                # 内联计算 q_world = wf_orig^T * wf_solved 与 da = ra * q_world，避免函数调用栈开销
                q00 = wf_orig[0][0]*wf_solved[0][0] + wf_orig[1][0]*wf_solved[1][0] + wf_orig[2][0]*wf_solved[2][0]
                q01 = wf_orig[0][0]*wf_solved[0][1] + wf_orig[1][0]*wf_solved[1][1] + wf_orig[2][0]*wf_solved[2][1]
                q02 = wf_orig[0][0]*wf_solved[0][2] + wf_orig[1][0]*wf_solved[1][2] + wf_orig[2][0]*wf_solved[2][2]
                q10 = wf_orig[0][1]*wf_solved[0][0] + wf_orig[1][1]*wf_solved[1][0] + wf_orig[2][1]*wf_solved[2][0]
                q11 = wf_orig[0][1]*wf_solved[0][1] + wf_orig[1][1]*wf_solved[1][1] + wf_orig[2][1]*wf_solved[2][1]
                q12 = wf_orig[0][1]*wf_solved[0][2] + wf_orig[1][1]*wf_solved[1][2] + wf_orig[2][1]*wf_solved[2][2]
                q20 = wf_orig[0][2]*wf_solved[0][0] + wf_orig[1][2]*wf_solved[1][0] + wf_orig[2][2]*wf_solved[2][0]
                q21 = wf_orig[0][2]*wf_solved[0][1] + wf_orig[1][2]*wf_solved[1][1] + wf_orig[2][2]*wf_solved[2][1]
                q22 = wf_orig[0][2]*wf_solved[0][2] + wf_orig[1][2]*wf_solved[1][2] + wf_orig[2][2]*wf_solved[2][2]

                flat_mats[k]   = ra[0][0]*q00 + ra[0][1]*q10 + ra[0][2]*q20
                flat_mats[k+1] = ra[0][0]*q01 + ra[0][1]*q11 + ra[0][2]*q21
                flat_mats[k+2] = ra[0][0]*q02 + ra[0][1]*q12 + ra[0][2]*q22
                flat_mats[k+3] = ra[1][0]*q00 + ra[1][1]*q10 + ra[1][2]*q20
                flat_mats[k+4] = ra[1][0]*q01 + ra[1][1]*q11 + ra[1][2]*q21
                flat_mats[k+5] = ra[1][0]*q02 + ra[1][1]*q12 + ra[1][2]*q22
                flat_mats[k+6] = ra[2][0]*q00 + ra[2][1]*q10 + ra[2][2]*q20
                flat_mats[k+7] = ra[2][0]*q01 + ra[2][1]*q11 + ra[2][2]*q21
                flat_mats[k+8] = ra[2][0]*q02 + ra[2][1]*q12 + ra[2][2]*q22
                k += 9

            rt.g_pd_apply_batch_live_rots(
                self._batch_nodes_arr,
                self._batch_ctrls_arr,
                rt.Array(*flat_mats),
            )

        if self.session.has_biped():
            with pymxs.animate(False), pymxs.undo(False):
                for c_idx, chain_guards in enumerate(self._rig_guards):
                    if c_idx >= len(entries) or c_idx >= len(b_list):
                        break
                    offsets = b_list[c_idx]["offsets"]
                    solved_wfs = entries[c_idx]["world_frames"]
                    for i, g in enumerate(chain_guards):
                        if g["kind"] != "biped":
                            continue
                        node = g.get("node")
                        if node is None or not rt.isValidNode(node):
                            continue
                        target_rot = m_mul(offsets[i], solved_wfs[i])
                        tm = build_max_matrix3(target_rot, (1.0, 1.0, 1.0), (0.0, 0.0, 0.0))
                        rt.biped.setTransform(node, rt.Name("rotation"), tm.rotationPart, False)
