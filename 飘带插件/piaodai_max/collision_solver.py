# -*- coding: utf-8 -*-
"""飘带碰撞解算模块 v2.2（骨骼局部蒙皮碰撞、跨帧批量导出、紧贴初始不炸开、所见即所得力场与示意壳）。"""

import math
from .math_core import (
    EPS,
    m_min_rotation,
    m_orthonormalize_frame,
    m_slerp_approx,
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
from .max_rig_adapter import get_matrix_components, is_biped_node, is_valid_node, safe_redraw_off

COLLIDER_LAYER_NAME = "飘带碰撞体"
DEFAULT_COLLIDER_COLOR = (255, 125, 90)
DEFAULT_COLLIDER_OPACITY = 45
COLLIDER_MAT_NAME = "__PiaoDai_Collider_Mat__"
MARGIN_MAT_NAME = "__PiaoDai_Margin_Mat__"
CONTAIN_MARGIN_MAT_NAME = "__PiaoDai_ContainMargin_Mat__"
CONTAIN_MARGIN_DEFAULT_COLOR = (195, 110, 255)
PROXY_COLLIDER_PREFIXES = (
    "飘带碰撞球_",
    "飘带碰撞胶囊_",
    "飘带碰撞锥台_",
    "飘带碰撞椭球_",
    "飘带碰撞盒_",
    "飘带容纳套筒_", "飘带弧形凹槽_",
    "飘带碰撞挡板_",
)
MARGIN_SHELL_PREFIX = "__PiaoDai_MarginShell_"
CLOTH_PTS_NODE_NAME = "__PiaoDai_ClothPts__"
CLOTH_PTS_MAT_NAME = "__PiaoDai_ClothPtsMat__"
CLOTH_PTS_LAYER_NAME = "预览飘带"
_MARGIN_SHELL_CACHE = {}
_MARGIN_XRAY_SAVED = {}  # node_handle -> orig_xray (负值内凹示意时临时透视源模型，退出自动还原)

PREVIEW_MESH_DECIMATE_LIMIT = 3000
_MXS_MESH_HELPERS_READY = False

_MXS_MESH_HELPERS_SCRIPT = r"""
fn g_pd_is_collider_static srcNode framesArr =
(
    if not (isValidNode srcNode) do return false
    if srcNode.modifiers.count > 0 do return false
    if framesArr.count <= 1 do return true
    with animate off (
        with undo off (
            try (
                local f0 = framesArr[1]
                local tm0 = at time f0 srcNode.transform
                local bmin0 = at time f0 srcNode.min
                local bmax0 = at time f0 srcNode.max
                for i = 2 to framesArr.count do (
                    local fi = framesArr[i]
                    local tmi = at time fi srcNode.transform
                    if (distance tm0.row4 tmi.row4) > 1e-3 do return false
                    if (distance tm0.row1 tmi.row1) > 1e-3 do return false
                    if (distance tm0.row2 tmi.row2) > 1e-3 do return false
                    if (distance tm0.row3 tmi.row3) > 1e-3 do return false
                    local bmini = at time fi srcNode.min
                    local bmaxi = at time fi srcNode.max
                    if (distance bmin0 bmini) > 1e-3 or (distance bmax0 bmaxi) > 1e-3 do return false
                )
                return true
            ) catch (
                return false
            )
        )
    )
)

fn g_pd_snapshot_mesh_flat srcNode =
(
    if not (isValidNode srcNode) do return undefined
    with animate off (
        with undo off (
            local tmesh = undefined
            try (
                tmesh = snapshotAsMesh srcNode
                local nv = getNumVerts tmesh
                local nf = getNumFaces tmesh
                if nv < 3 or nf < 1 do (
                    try (delete tmesh) catch ()
                    return undefined
                )
                local vFlat = #()
                vFlat.count = nv * 3
                local k = 0
                for vi = 1 to nv do (
                    local vp = getVert tmesh vi
                    vFlat[k + 1] = vp.x
                    vFlat[k + 2] = vp.y
                    vFlat[k + 3] = vp.z
                    k += 3
                )
                local fFlat = #()
                fFlat.count = nf * 3
                k = 0
                for fi = 1 to nf do (
                    local fc = getFace tmesh fi
                    fFlat[k + 1] = (fc.x as integer)
                    fFlat[k + 2] = (fc.y as integer)
                    fFlat[k + 3] = (fc.z as integer)
                    k += 3
                )
                try (delete tmesh) catch ()
                return #(nv, nf, vFlat, fFlat)
            ) catch (
                if tmesh != undefined do try (delete tmesh) catch ()
                return undefined
            )
        )
    )
)

fn g_pd_disable_mods_above_skin srcNode =
(
    local disabledMods = #()
    local skinIdx = 0
    for mi = 1 to srcNode.modifiers.count do (
        if (classOf srcNode.modifiers[mi]) == Skin do (skinIdx = mi; exit)
    )
    if skinIdx > 1 do (
        for mi = 1 to (skinIdx - 1) do (
            local mAbove = srcNode.modifiers[mi]
            if mAbove.enabled do (
                try (
                    mAbove.enabled = false
                    append disabledMods mAbove
                ) catch ()
            )
        )
    )
    return disabledMods
)

fn g_pd_restore_skin_state _nd _wf _wh _fl _hl _og _dm _ps _pm =
(
    for m in _dm do try (m.enabled = true) catch ()
    if _wf do try (_nd.isFrozen = true) catch ()
    if _wh do try (_nd.isHidden = true) catch ()
    for g in _og do try (setGroupOpen g false) catch ()
    for lyr in _fl do try (lyr.isFrozen = true) catch ()
    for lyr in _hl do try (lyr.isHidden = true) catch ()
    try (if _ps.count > 0 then select _ps else clearSelection()) catch ()
    try (setCommandPanelTaskMode _pm) catch ()
)

fn g_pd_snapshot_submesh_verts srcNode vertIndicesArr expectedOrigNv =
(
    if not (isValidNode srcNode) do return undefined
    with animate off (
        with undo off (
            local tmesh = undefined
            local disabledMods = #()
            try (
                tmesh = snapshotAsMesh srcNode
                local nv = getNumVerts tmesh
                if expectedOrigNv > 0 and nv != expectedOrigNv and srcNode.modifiers.count > 1 do (
                    try (delete tmesh) catch ()
                    tmesh = undefined
                    disabledMods = g_pd_disable_mods_above_skin srcNode
                    tmesh = snapshotAsMesh srcNode
                    nv = getNumVerts tmesh
                )
                local nf = getNumFaces tmesh
                if nv < 3 or nf < 1 do (
                    try (delete tmesh) catch ()
                    for m in disabledMods do try (m.enabled = true) catch ()
                    return undefined
                )
                local useSub = (vertIndicesArr != undefined and vertIndicesArr.count > 0)
                local cnt = if useSub then vertIndicesArr.count else nv
                local vFlat = #()
                vFlat.count = cnt * 3
                local k = 0
                if useSub then (
                    for i = 1 to cnt do (
                        local vi = vertIndicesArr[i]
                        if vi < 1 or vi > nv do vi = 1
                        local vp = getVert tmesh vi
                        vFlat[k + 1] = vp.x
                        vFlat[k + 2] = vp.y
                        vFlat[k + 3] = vp.z
                        k += 3
                    )
                ) else (
                    for vi = 1 to nv do (
                        local vp = getVert tmesh vi
                        vFlat[k + 1] = vp.x
                        vFlat[k + 2] = vp.y
                        vFlat[k + 3] = vp.z
                        k += 3
                    )
                )
                try (delete tmesh) catch ()
                for m in disabledMods do try (m.enabled = true) catch ()
                return #(nv, nf, vFlat)
            ) catch (
                if tmesh != undefined do try (delete tmesh) catch ()
                for m in disabledMods do try (m.enabled = true) catch ()
                return undefined
            )
        )
    )
)

fn g_pd_batch_snapshot_mesh_verts srcNode framesArr vertIndicesArr expectedOrigNv =
(
    if not (isValidNode srcNode) or framesArr == undefined or framesArr.count == 0 do return undefined
    with animate off (
        with undo off (
            local tmesh = undefined
            local disabledMods = #()
            local origNv = 0
            local origNf = 0
            try (
                local fFirst = framesArr[1]
                at time fFirst (
                    tmesh = snapshotAsMesh srcNode
                    origNv = getNumVerts tmesh
                    if expectedOrigNv > 0 and origNv != expectedOrigNv and srcNode.modifiers.count > 1 do (
                        try (delete tmesh) catch ()
                        tmesh = undefined
                        disabledMods = g_pd_disable_mods_above_skin srcNode
                        tmesh = snapshotAsMesh srcNode
                        origNv = getNumVerts tmesh
                    )
                    origNf = getNumFaces tmesh
                    try (delete tmesh) catch ()
                    tmesh = undefined
                )
                if origNv < 3 or origNf < 1 do (
                    for m in disabledMods do try (m.enabled = true) catch ()
                    return undefined
                )
                local useSub = (vertIndicesArr != undefined and vertIndicesArr.count > 0)
                local vPerFrame = if useSub then vertIndicesArr.count else origNv
                local nFrames = framesArr.count
                local allFlat = #()
                allFlat.count = nFrames * vPerFrame * 3
                local k = 0
                for fi = 1 to nFrames do (
                    local fVal = framesArr[fi]
                    at time fVal (
                        tmesh = snapshotAsMesh srcNode
                        local nvNow = getNumVerts tmesh
                        if useSub then (
                            for i = 1 to vPerFrame do (
                                local vi = vertIndicesArr[i]
                                if vi < 1 or vi > nvNow do vi = 1
                                local vp = getVert tmesh vi
                                allFlat[k + 1] = vp.x
                                allFlat[k + 2] = vp.y
                                allFlat[k + 3] = vp.z
                                k += 3
                            )
                        ) else (
                            if nvNow != vPerFrame do (
                                try (delete tmesh) catch ()
                                tmesh = undefined
                                for m in disabledMods do try (m.enabled = true) catch ()
                                return undefined
                            )
                            for vi = 1 to vPerFrame do (
                                local vp = getVert tmesh vi
                                allFlat[k + 1] = vp.x
                                allFlat[k + 2] = vp.y
                                allFlat[k + 3] = vp.z
                                k += 3
                            )
                        )
                        try (delete tmesh) catch ()
                        tmesh = undefined
                    )
                )
                for m in disabledMods do try (m.enabled = true) catch ()
                return #(origNv, origNf, vPerFrame, allFlat)
            ) catch (
                if tmesh != undefined do try (delete tmesh) catch ()
                for m in disabledMods do try (m.enabled = true) catch ()
                return undefined
            )
        )
    )
)

fn g_pd_batch_sample_analytic_collider srcNode framesArr kindCode =
(
    if not (isValidNode srcNode) or framesArr == undefined or framesArr.count == 0 do return undefined
    with animate off (
        with undo off (
            try (
                local nFrames = framesArr.count
                local outArr = #()
                outArr.count = nFrames * 18
                local k = 0
                for fi = 1 to nFrames do (
                    local fVal = framesArr[fi]
                    at time fVal (
                        local tm = srcNode.transform
                        local r1 = tm.row1
                        local r2 = tm.row2
                        local r3 = tm.row3
                        local r4 = tm.row4
                        outArr[k + 1] = r1.x; outArr[k + 2] = r1.y; outArr[k + 3] = r1.z
                        outArr[k + 4] = r2.x; outArr[k + 5] = r2.y; outArr[k + 6] = r2.z
                        outArr[k + 7] = r3.x; outArr[k + 8] = r3.y; outArr[k + 9] = r3.z
                        outArr[k + 10] = r4.x; outArr[k + 11] = r4.y; outArr[k + 12] = r4.z
                        local p1 = 0.0; local p2 = 0.0; local p3 = 0.0
                        local p4 = 0.0; local p5 = 0.0; local p6 = 0.0
                        if kindCode == 1 then (
                            p1 = try (srcNode.radius as float) catch (0.05)
                        ) else if kindCode == 2 then (
                            p1 = try (srcNode.radius1 as float) catch (0.05)
                            p2 = try (srcNode.radius2 as float) catch (0.05)
                            p3 = try (srcNode.height as float) catch (1.0)
                        ) else if kindCode == 3 then (
                            p1 = try (srcNode.radius1 as float) catch (0.05)
                            p2 = try (srcNode.radius2 as float) catch (0.05)
                            p3 = try (srcNode.height as float) catch (1.0)
                            p4 = if (try (srcNode.slice) catch (false)) then 1.0 else 0.0
                            p5 = try (srcNode.sliceFrom as float) catch (-100.0)
                            p6 = try (srcNode.sliceTo as float) catch (100.0)
                        ) else if kindCode == 4 then (
                            p1 = try (srcNode.radius as float) catch (0.05)
                            p2 = try (srcNode.height as float) catch (1.0)
                            p3 = try (srcNode.heightType as float) catch (0.0)
                        ) else if kindCode == 5 then (
                            p1 = try (srcNode.radius as float) catch (0.05)
                            p2 = try (srcNode.height as float) catch (1.0)
                        ) else if kindCode == 6 then (
                            p1 = try (srcNode.width as float) catch (1.0)
                            p2 = try (srcNode.length as float) catch (1.0)
                        ) else if kindCode == 7 then (
                            p1 = try (srcNode.width as float) catch (1.0)
                            p2 = try (srcNode.length as float) catch (1.0)
                            p3 = try (srcNode.height as float) catch (1.0)
                        ) else (
                            local bmn = srcNode.min
                            local bmx = srcNode.max
                            p1 = bmn.x; p2 = bmn.y; p3 = bmn.z
                            p4 = bmx.x; p5 = bmx.y; p6 = bmx.z
                        )
                        outArr[k + 13] = p1; outArr[k + 14] = p2; outArr[k + 15] = p3
                        outArr[k + 16] = p4; outArr[k + 17] = p5; outArr[k + 18] = p6
                        k += 18
                    )
                )
                return outArr
            ) catch (
                return undefined
            )
        )
    )
)

fn g_pd_is_traversable_rig_node nd =
(
    if not (isValidNode nd) do return false
    local cls = classOf nd
    if cls == Biped_Object do return false
    local nm = nd.name as string
    if (findString nm "__PiaoDai_") == 1 or (findString nm "飘带碰撞") == 1 do return false
    local sup = superClassOf nd
    -- 注意：3ds Max 中标准骨骼 BoneGeometry 的 superClassOf 属于 GeometryClass，必须显式放行！
    if cls == BoneGeometry or sup == helper or sup == shape do return true
    return false
)

fn g_pd_expand_driven_bone_handles targetHandles maxDepth =
(
    local expanded = #()
    local frontier = #()
    for h in targetHandles do (
        if (findItem expanded h) == 0 do (
            append expanded h
            local nd = maxOps.getNodeByHandle h
            if nd != undefined and (isValidNode nd) do append frontier nd
        )
    )
    local depth = 0
    while frontier.count > 0 and depth < maxDepth do (
        local nextFrontier = #()
        for cur in frontier do (
            -- 1. 沿父子层级向下收集挂载的导出骨(BoneGeometry)/辅助点/控制器（跳过其他 Biped 肢体骨，防小腿误连到脚掌）
            for ch in cur.children do (
                if (g_pd_is_traversable_rig_node ch) do (
                    local chH = ch.inode.handle
                    if (findItem expanded chH) == 0 do (
                        append expanded chH
                        append nextFrontier ch
                    )
                )
            )
            -- 2. 沿约束/引用依赖图向下收集受控辅助点与导出骨（如 Bip01_R_Calf -> Help_Leg_R -> Bone_R_Calf）
            local deps = try (refs.dependentNodes cur) catch (#())
            for d in deps do (
                if (g_pd_is_traversable_rig_node d) do (
                    local dh = d.inode.handle
                    if (findItem expanded dh) == 0 do (
                        append expanded dh
                        append nextFrontier d
                    )
                )
            )
        )
        frontier = nextFrontier
        depth += 1
    )
    return expanded
)

fn g_pd_extract_bone_driven_submesh_v2 meshNode targetHandles targetNames weightThresh excludeHandles minFaceVerts =
(
    if not (isValidNode meshNode) do return #(false, "所选节点无效")
    local skinMod = undefined
    local skinModIdx = 0
    for mi = 1 to meshNode.modifiers.count do (
        local m = meshNode.modifiers[mi]
        if (classOf m) == Skin do (
            skinMod = m
            skinModIdx = mi
            exit
        )
    )
    if skinMod == undefined do return #(false, "模型「" + meshNode.name + "」上没有 Skin 蒙皮修改器")

    local prevSel = selection as array
    local prevMode = getCommandPanelTaskMode()
    local wasFrozen = meshNode.isFrozen
    local wasHidden = meshNode.isHidden
    local frozenLayers = #()
    local hiddenLayers = #()
    local openedGroups = #()
    local disabledAboveMods = #()
    local tmesh = undefined

    local curLyr = try (meshNode.layer) catch (undefined)
    while curLyr != undefined do (
        if curLyr.isFrozen do append frozenLayers curLyr
        if curLyr.isHidden do append hiddenLayers curLyr
        curLyr = try (curLyr.getParent()) catch (undefined)
    )
    local pWalk = meshNode.parent
    while pWalk != undefined do (
        if (isGroupHead pWalk) and (not (isOpenGroupHead pWalk)) do append openedGroups pWalk
        pWalk = pWalk.parent
    )

    with animate off (
        with undo off (
            try (
                for lyr in frozenLayers do lyr.isFrozen = false
                for lyr in hiddenLayers do lyr.isHidden = false
                for i = openedGroups.count to 1 by -1 do setGroupOpen openedGroups[i] true
                if wasFrozen do meshNode.isFrozen = false
                if wasHidden do meshNode.isHidden = false

                setCommandPanelTaskMode #modify
                select meshNode
                modPanel.setCurrentObject skinMod
                local nBones = skinOps.GetNumberBones skinMod
                if nBones <= 0 do (
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "模型「" + meshNode.name + "」的 Skin 里没有骨骼")
                )

                local boneIds = #()
                local boneNames = #()
                local maxBoneId = nBones
                for li = 1 to nBones do (
                    local bid = try (skinOps.GetBoneIDByListID skinMod li) catch (li)
                    if bid == undefined or bid < 1 do bid = li
                    local bnm = try (skinOps.GetBoneName skinMod bid 0) catch ("")
                    if bnm == "" do bnm = try (skinOps.GetBoneName skinMod li 1) catch ("")
                    append boneIds bid
                    append boneNames bnm
                    if bid > maxBoneId do maxBoneId = bid
                )

                local bidIsTarget = #()
                local bidIsExcl = #()
                bidIsTarget.count = maxBoneId
                bidIsExcl.count = maxBoneId
                for bi = 1 to maxBoneId do (
                    bidIsTarget[bi] = false
                    bidIsExcl[bi] = false
                )

                local hasExcl = (excludeHandles != undefined and excludeHandles.count > 0)
                local effHandles = g_pd_expand_driven_bone_handles targetHandles 3
                local matchedBoneCnt = 0
                for li = 1 to nBones do (
                    local bid = boneIds[li]
                    local bnm = boneNames[li]
                    local bNode = try (skinOps.GetBoneNode skinMod bid) catch (undefined)
                    if bNode == undefined do bNode = try (skinOps.GetBoneNode skinMod li) catch (undefined)
                    local isEx = false
                    if hasExcl and bNode != undefined and (isValidNode bNode) do (
                        if (findItem excludeHandles bNode.inode.handle) > 0 do isEx = true
                    )
                    if isEx then (
                        bidIsExcl[bid] = true
                    ) else (
                        local hit = false
                        if bNode != undefined and (isValidNode bNode) do (
                            local bh = bNode.inode.handle
                            if (findItem effHandles bh) > 0 do hit = true
                            if (not hit) and (classOf bNode) != Biped_Object and bNode.parent != undefined and (isValidNode bNode.parent) do (
                                if (findItem effHandles bNode.parent.inode.handle) > 0 do hit = true
                            )
                        )
                        if (not hit) and bnm != "" do (
                            if (findItem targetNames bnm) > 0 do hit = true
                        )
                        if hit do (
                            bidIsTarget[bid] = true
                            matchedBoneCnt += 1
                        )
                    )
                )

                if matchedBoneCnt == 0 do (
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "所选骨骼未参与驱动模型「" + meshNode.name + "」")
                )

                if skinModIdx > 1 do (
                    for mi = 1 to (skinModIdx - 1) do (
                        local mAbove = meshNode.modifiers[mi]
                        if mAbove.enabled do (
                            try (
                                mAbove.enabled = false
                                append disabledAboveMods mAbove
                            ) catch (0)
                        )
                    )
                )

                local skinNv = skinOps.GetNumberVertices skinMod
                tmesh = snapshotAsMesh meshNode
                local meshNv = getNumVerts tmesh
                local meshNf = getNumFaces tmesh
                local checkNv = amin #(skinNv, meshNv)

                local vHit = #()
                local vExclDom = #()
                vHit.count = meshNv
                vExclDom.count = meshNv
                for vi = 1 to meshNv do (
                    vHit[vi] = false
                    vExclDom[vi] = false
                )

                local hitVertCnt = 0
                for vi = 1 to checkNv do (
                    local nw = skinOps.GetVertexWeightCount skinMod vi
                    if nw > 0 do (
                        local sumW = 0.0
                        local exclW = 0.0
                        for wi = 1 to nw do (
                            local bid = skinOps.GetVertexWeightBoneID skinMod vi wi
                            if bid >= 1 and bid <= maxBoneId do (
                                if bidIsTarget[bid] then (
                                    sumW += (skinOps.GetVertexWeight skinMod vi wi)
                                ) else if hasExcl and bidIsExcl[bid] then (
                                    exclW += (skinOps.GetVertexWeight skinMod vi wi)
                                )
                            )
                        )
                        if hasExcl and exclW >= 0.35 do vExclDom[vi] = true
                        local okVert = (sumW >= weightThresh)
                        if hasExcl and okVert do (
                            if exclW >= 0.15 or sumW <= exclW do okVert = false
                        )
                        if okVert do (
                            vHit[vi] = true
                            hitVertCnt += 1
                        )
                    )
                )

                if hitVertCnt == 0 do (
                    try (delete tmesh) catch (0)
                    tmesh = undefined
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "所选骨骼在模型「" + meshNode.name + "」上权重过低")
                )

                local reqV = if minFaceVerts >= 2 then 2 else 1
                local oldToNew = #()
                oldToNew.count = meshNv
                for vi = 1 to meshNv do oldToNew[vi] = 0
                local usedOrigVerts = #()
                local localFacesFlat = #()
                local subFaceCnt = 0

                for fi = 1 to meshNf do (
                    local fc = getFace tmesh fi
                    local i1 = (fc.x as integer)
                    local i2 = (fc.y as integer)
                    local i3 = (fc.z as integer)
                    if i1 >= 1 and i2 >= 1 and i3 >= 1 and i1 <= meshNv and i2 <= meshNv and i3 <= meshNv do (
                        local hasExclV = hasExcl and (vExclDom[i1] or vExclDom[i2] or vExclDom[i3])
                        if not hasExclV do (
                            local hCnt = (if vHit[i1] then 1 else 0) + (if vHit[i2] then 1 else 0) + (if vHit[i3] then 1 else 0)
                            if hCnt >= reqV do (
                                if oldToNew[i1] == 0 do (append usedOrigVerts i1; oldToNew[i1] = usedOrigVerts.count)
                                if oldToNew[i2] == 0 do (append usedOrigVerts i2; oldToNew[i2] = usedOrigVerts.count)
                                if oldToNew[i3] == 0 do (append usedOrigVerts i3; oldToNew[i3] = usedOrigVerts.count)
                                append localFacesFlat oldToNew[i1]
                                append localFacesFlat oldToNew[i2]
                                append localFacesFlat oldToNew[i3]
                                subFaceCnt += 1
                            )
                        )
                    )
                )

                try (delete tmesh) catch (0)
                tmesh = undefined
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                if subFaceCnt < 1 do return #(false, "未提取到有效局部三角面")
                return #(true, meshNv, meshNf, matchedBoneCnt, subFaceCnt, usedOrigVerts, localFacesFlat)
            ) catch (
                local errMsg = (getCurrentException() as string)
                if tmesh != undefined do try (delete tmesh) catch (0)
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                return #(false, errMsg)
            )
        )
    )
)

fn g_pd_extract_bone_driven_submesh meshNode targetHandles targetNames weightThresh =
(
    return (g_pd_extract_bone_driven_submesh_v2 meshNode targetHandles targetNames weightThresh #() 1)
)

fn g_pd_dump_skin_table meshNode =
(
    if not (isValidNode meshNode) do return #(false, "所选节点无效")
    local skinMod = undefined
    local skinModIdx = 0
    for mi = 1 to meshNode.modifiers.count do (
        local m = meshNode.modifiers[mi]
        if (classOf m) == Skin do (
            skinMod = m
            skinModIdx = mi
            exit
        )
    )
    if skinMod == undefined do return #(false, "模型「" + meshNode.name + "」上没有 Skin 蒙皮修改器")

    local prevSel = selection as array
    local prevMode = getCommandPanelTaskMode()
    local wasFrozen = meshNode.isFrozen
    local wasHidden = meshNode.isHidden
    local frozenLayers = #()
    local hiddenLayers = #()
    local openedGroups = #()
    local disabledAboveMods = #()
    local tmesh = undefined

    local curLyr = try (meshNode.layer) catch (undefined)
    while curLyr != undefined do (
        if curLyr.isFrozen do append frozenLayers curLyr
        if curLyr.isHidden do append hiddenLayers curLyr
        curLyr = try (curLyr.getParent()) catch (undefined)
    )
    local pWalk = meshNode.parent
    while pWalk != undefined do (
        if (isGroupHead pWalk) and (not (isOpenGroupHead pWalk)) do append openedGroups pWalk
        pWalk = pWalk.parent
    )

    with animate off (
        with undo off (
            try (
                for lyr in frozenLayers do lyr.isFrozen = false
                for lyr in hiddenLayers do lyr.isHidden = false
                for i = openedGroups.count to 1 by -1 do setGroupOpen openedGroups[i] true
                if wasFrozen do meshNode.isFrozen = false
                if wasHidden do meshNode.isHidden = false

                setCommandPanelTaskMode #modify
                select meshNode
                modPanel.setCurrentObject skinMod
                local nBones = skinOps.GetNumberBones skinMod
                if nBones <= 0 do (
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "模型「" + meshNode.name + "」的 Skin 里没有骨骼")
                )

                local boneIds = #()
                local boneHandles = #()
                local boneParentHandles = #()
                local boneNames = #()
                boneIds.count = nBones
                boneHandles.count = nBones
                boneParentHandles.count = nBones
                boneNames.count = nBones
                local maxBoneId = nBones
                for li = 1 to nBones do (
                    local bid = try (skinOps.GetBoneIDByListID skinMod li) catch (li)
                    if bid == undefined or bid < 1 do bid = li
                    if bid > maxBoneId do maxBoneId = bid
                    local bnm = try (skinOps.GetBoneName skinMod bid 0) catch ("")
                    if bnm == "" do bnm = try (skinOps.GetBoneName skinMod li 1) catch ("")
                    local bNode = try (skinOps.GetBoneNode skinMod bid) catch (undefined)
                    if bNode == undefined do bNode = try (skinOps.GetBoneNode skinMod li) catch (undefined)
                    local bh = 0
                    local bph = 0
                    if bNode != undefined and (isValidNode bNode) do (
                        bh = (bNode.inode.handle as integer)
                        if (classOf bNode) != Biped_Object and bNode.parent != undefined and (isValidNode bNode.parent) do (
                            bph = (bNode.parent.inode.handle as integer)
                        )
                    )
                    boneIds[li] = bid
                    boneHandles[li] = bh
                    boneParentHandles[li] = bph
                    boneNames[li] = bnm
                )

                if skinModIdx > 1 do (
                    for mi = 1 to (skinModIdx - 1) do (
                        local mAbove = meshNode.modifiers[mi]
                        if mAbove.enabled do (
                            try (
                                mAbove.enabled = false
                                append disabledAboveMods mAbove
                            ) catch (0)
                        )
                    )
                )

                local skinNv = skinOps.GetNumberVertices skinMod
                tmesh = snapshotAsMesh meshNode
                local meshNv = getNumVerts tmesh
                local meshNf = getNumFaces tmesh
                local checkNv = amin #(skinNv, meshNv)

                local vCounts = #()
                vCounts.count = checkNv
                local totalW = 0
                for vi = 1 to checkNv do (
                    local nw = skinOps.GetVertexWeightCount skinMod vi
                    vCounts[vi] = nw
                    totalW += nw
                )

                local wBids = #()
                local wVals = #()
                wBids.count = totalW
                wVals.count = totalW
                local wk = 0
                for vi = 1 to checkNv do (
                    local nw = vCounts[vi]
                    for wi = 1 to nw do (
                        wk += 1
                        wBids[wk] = (skinOps.GetVertexWeightBoneID skinMod vi wi)
                        wVals[wk] = (skinOps.GetVertexWeight skinMod vi wi)
                    )
                )

                local facesFlat = #()
                facesFlat.count = meshNf * 3
                local fk = 0
                for fi = 1 to meshNf do (
                    local fc = getFace tmesh fi
                    facesFlat[fk + 1] = (fc.x as integer)
                    facesFlat[fk + 2] = (fc.y as integer)
                    facesFlat[fk + 3] = (fc.z as integer)
                    fk += 3
                )

                try (delete tmesh) catch (0)
                tmesh = undefined
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                return #(true, meshNv, meshNf, maxBoneId, boneIds, boneHandles, boneParentHandles, boneNames, vCounts, wBids, wVals, facesFlat)
            ) catch (
                local errMsg = (getCurrentException() as string)
                if tmesh != undefined do try (delete tmesh) catch (0)
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                return #(false, errMsg)
            )
        )
    )
)

fn g_pd_update_mesh_verts node flatCoords =
(
    if not (isValidNode node) or flatCoords == undefined do return false
    with animate off (
        with undo off (
            try (
                local nv = (flatCoords.count / 3) as integer
                local curNv = getNumVerts node
                if nv < 3 or curNv != nv do return false
                local k = 0
                for i = 1 to nv do (
                    setVert node i [flatCoords[k + 1], flatCoords[k + 2], flatCoords[k + 3]]
                    k += 3
                )
                update node
                return true
            ) catch (
                return false
            )
        )
    )
)

fn g_pd_update_cloth_pts_mesh node flatPts rad =
(
    if not (isValidNode node) or flatPts == undefined do return 0
    local nPts = (flatPts.count / 3) as integer
    if nPts <= 0 do return 0
    with animate off (
        with undo off (
            try (
                local rZ = rad * 1.15
                local rXY = rad * 0.95
                local verts = #()
                verts.count = nPts * 4
                local faces = #()
                faces.count = nPts * 4
                local pk = 0
                local vk = 0
                local fk = 0
                for i = 1 to nPts do (
                    local x = flatPts[pk + 1]
                    local y = flatPts[pk + 2]
                    local z = flatPts[pk + 3]
                    pk += 3
                    local b = vk + 1
                    verts[vk + 1] = [x, y, z + rZ]
                    verts[vk + 2] = [x + rXY, y - rXY * 0.58, z - rZ * 0.5]
                    verts[vk + 3] = [x - rXY, y - rXY * 0.58, z - rZ * 0.5]
                    verts[vk + 4] = [x, y + rXY * 1.15, z - rZ * 0.5]
                    vk += 4
                    faces[fk + 1] = [b, b + 1, b + 2]
                    faces[fk + 2] = [b, b + 2, b + 3]
                    faces[fk + 3] = [b, b + 3, b + 1]
                    faces[fk + 4] = [b + 1, b + 3, b + 2]
                    fk += 4
                )
                setMesh node vertices:verts faces:faces
                update node
                return nPts
            ) catch (
                return 0
            )
        )
    )
)

fn g_pd_find_skin_meshes_for_bones targetHandles =
(
    local found = #()
    local seenH = #()
    local effHandles = g_pd_expand_driven_bone_handles targetHandles 3
    -- 优先通过 refs.dependentNodes（含 3 层辅助点/约束导出骨穿透）毫秒级反查受这些骨骼蒙皮影响的模型（无视冻结/冻结层）
    for h in effHandles do (
        local bNd = maxOps.getNodeByHandle h
        if bNd != undefined and (isValidNode bNd) do (
            local deps = try (refs.dependentNodes bNd) catch (#())
            for d in deps do (
                if isValidNode d and (superClassOf d) == GeometryClass do (
                    local hasSkin = false
                    for m in d.modifiers do (
                        if (classOf m) == Skin do (hasSkin = true; exit)
                    )
                    if hasSkin do (
                        local dh = d.inode.handle
                        if (findItem seenH dh) == 0 do (
                            append seenH dh
                            append found d
                        )
                    )
                )
            )
        )
    )
    -- 若绑定的是控制器而非直接蒙皮骨，兜底扫描场景中所有带 Skin 修改器的模型
    if found.count == 0 do (
        for obj in objects do (
            if isValidNode obj and (superClassOf obj) == GeometryClass do (
                local hasSkin = false
                for m in obj.modifiers do (
                    if (classOf m) == Skin do (hasSkin = true; exit)
                )
                if hasSkin do (
                    local oh = obj.inode.handle
                    if (findItem seenH oh) == 0 do (
                        append seenH oh
                        append found obj
                    )
                )
            )
        )
    )
    return found
)

fn g_pd_read_skin_weights meshNode targetHandles targetNames =
(
    if not (isValidNode meshNode) do return #(false, "所选节点无效")
    local skinMod = undefined
    local skinModIdx = 0
    for mi = 1 to meshNode.modifiers.count do (
        local m = meshNode.modifiers[mi]
        if (classOf m) == Skin do (
            skinMod = m
            skinModIdx = mi
            exit
        )
    )
    if skinMod == undefined do return #(false, "所选模型「" + meshNode.name + "」上没有 Skin 蒙皮修改器")

    local prevSel = selection as array
    local prevMode = getCommandPanelTaskMode()
    local wasFrozen = meshNode.isFrozen
    local wasHidden = meshNode.isHidden
    local frozenLayers = #()
    local hiddenLayers = #()
    local openedGroups = #()
    local disabledAboveMods = #()
    local tmesh = undefined

    -- 收集该节点及所有上级嵌套图层的冻结/隐藏状态
    local curLyr = try (meshNode.layer) catch (undefined)
    while curLyr != undefined do (
        if curLyr.isFrozen do append frozenLayers curLyr
        if curLyr.isHidden do append hiddenLayers curLyr
        curLyr = try (curLyr.getParent()) catch (undefined)
    )
    -- 若模型在关闭的 Group 内，记录所有关闭的父组头
    local pWalk = meshNode.parent
    while pWalk != undefined do (
        if (isGroupHead pWalk) and (not (isOpenGroupHead pWalk)) do append openedGroups pWalk
        pWalk = pWalk.parent
    )

    with animate off (
        with undo off (
            try (
                for lyr in frozenLayers do lyr.isFrozen = false
                for lyr in hiddenLayers do lyr.isHidden = false
                for i = openedGroups.count to 1 by -1 do setGroupOpen openedGroups[i] true
                if wasFrozen do meshNode.isFrozen = false
                if wasHidden do meshNode.isHidden = false

                setCommandPanelTaskMode #modify
                select meshNode
                modPanel.setCurrentObject skinMod
                local nBones = skinOps.GetNumberBones skinMod
                if nBones <= 0 do (
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "模型「" + meshNode.name + "」的 Skin 修改器里没有骨骼")
                )

                -- 用 GetBoneIDByListID 兼容删增过骨骼的稀疏 boneID（生产模型常见 boneID > nBones）
                local boneIds = #()
                local boneSlots = #()
                local maxBoneId = nBones
                local matchedBoneCnt = 0
                for listIdx = 1 to nBones do (
                    local bid = try (skinOps.GetBoneIDByListID skinMod listIdx) catch (listIdx)
                    if bid == undefined or bid < 1 do bid = listIdx
                    if bid > maxBoneId do maxBoneId = bid
                    local slotIdx = 0
                    local bNode = try (skinOps.GetBoneNode skinMod bid) catch (undefined)
                    if bNode == undefined do bNode = try (skinOps.GetBoneNode skinMod listIdx) catch (undefined)
                    if bNode == undefined do (
                        local _bnTmp = try (skinOps.GetBoneName skinMod bid 0) catch ("")
                        if _bnTmp == "" do _bnTmp = try (skinOps.GetBoneName skinMod listIdx 1) catch ("")
                        if _bnTmp != "" do bNode = try (getNodeByName _bnTmp exact:true) catch (undefined)
                    )
                    if bNode != undefined and (isValidNode bNode) then (
                        local bh = bNode.inode.handle
                        local fIdx = findItem targetHandles bh
                        if fIdx > 0 do slotIdx = fIdx
                        -- 若用户绑的是父级控制器而 Skin 蒙皮在直接子骨上，自动向上找一层父节点匹配
                        if slotIdx == 0 and bNode.parent != undefined and (isValidNode bNode.parent) do (
                            local pfIdx = findItem targetHandles bNode.parent.inode.handle
                            if pfIdx > 0 do slotIdx = pfIdx
                        )
                    )
                    if slotIdx == 0 do (
                        local bName = try (skinOps.GetBoneName skinMod bid 0) catch ("")
                        if bName == "" do bName = try (skinOps.GetBoneName skinMod listIdx 1) catch ("")
                        if bName != "" do (
                            local nIdx = findItem targetNames bName
                            if nIdx > 0 do slotIdx = nIdx
                        )
                    )
                    append boneIds bid
                    append boneSlots slotIdx
                    if slotIdx > 0 do matchedBoneCnt += 1
                )

                if matchedBoneCnt == 0 do (
                    g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                    return #(false, "模型「" + meshNode.name + "」的 Skin 里共 " + (nBones as string) + " 根骨，但和当前绑定的飘带骨链没有交集")
                )

                local boneSlotById = #()
                boneSlotById.count = maxBoneId
                for k = 1 to maxBoneId do boneSlotById[k] = 0
                for k = 1 to boneIds.count do (
                    local bIdK = boneIds[k]
                    if bIdK >= 1 and bIdK <= maxBoneId do boneSlotById[bIdK] = boneSlots[k]
                )

                -- 若 Skin 上方叠加了 TurboSmooth / Shell / Edit_Poly 等修改器，先临时关闭以确保 snapshot 顶点索引与 Skin 1:1 对齐
                if skinModIdx > 1 do (
                    for mi = 1 to (skinModIdx - 1) do (
                        local upM = meshNode.modifiers[mi]
                        if upM != undefined and upM.enabled do (
                            try (
                                upM.enabled = false
                                append disabledAboveMods upM
                            ) catch ()
                        )
                    )
                )

                tmesh = snapshotAsMesh meshNode
                local nv = getNumVerts tmesh
                local skinNv = try (skinOps.GetNumberVertices skinMod) catch (nv)
                local checkNv = if skinNv < nv then skinNv else nv

                -- 骨骼链 AABB 粗筛（仅在大合模 >2500 顶时启用，跳过头部/武器/鞋靴等远处顶点）
                local useBBoxFilter = false
                local bbMinX = 1e9; local bbMinY = 1e9; local bbMinZ = 1e9
                local bbMaxX = -1e9; local bbMaxY = -1e9; local bbMaxZ = -1e9
                if checkNv > 2500 do (
                    local validBCnt = 0
                    for h in targetHandles do (
                        local bNd = maxOps.getNodeByHandle h
                        if bNd != undefined and (isValidNode bNd) do (
                            local bp = bNd.transform.row4
                            if bp.x < bbMinX do bbMinX = bp.x
                            if bp.y < bbMinY do bbMinY = bp.y
                            if bp.z < bbMinZ do bbMinZ = bp.z
                            if bp.x > bbMaxX do bbMaxX = bp.x
                            if bp.y > bbMaxY do bbMaxY = bp.y
                            if bp.z > bbMaxZ do bbMaxZ = bp.z
                            try (
                                local mn = bNd.min
                                local mx = bNd.max
                                if mn.x < bbMinX do bbMinX = mn.x
                                if mn.y < bbMinY do bbMinY = mn.y
                                if mn.z < bbMinZ do bbMinZ = mn.z
                                if mx.x > bbMaxX do bbMaxX = mx.x
                                if mx.y > bbMaxY do bbMaxY = mx.y
                                if mx.z > bbMaxZ do bbMaxZ = mx.z
                            ) catch ()
                            validBCnt += 1
                        )
                    )
                    if validBCnt > 0 do (
                        local bSpan = amax #(bbMaxX - bbMinX, bbMaxY - bbMinY, bbMaxZ - bbMinZ)
                        local bPad = amax #(bSpan * 1.0, 2.0)
                        bbMinX -= bPad; bbMinY -= bPad; bbMinZ -= bPad
                        bbMaxX += bPad; bbMaxY += bPad; bbMaxZ += bPad
                        useBBoxFilter = true
                    )
                )

                local outPos = #()
                local outInfCounts = #()
                local outInfSlots = #()
                local outInfWeights = #()

                for vi = 1 to checkNv do (
                    local vpCached = undefined
                    if useBBoxFilter do (
                        vpCached = getVert tmesh vi
                        if vpCached.x < bbMinX or vpCached.x > bbMaxX or vpCached.y < bbMinY or vpCached.y > bbMaxY or vpCached.z < bbMinZ or vpCached.z > bbMaxZ do continue
                    )
                    local wc = skinOps.GetVertexWeightCount skinMod vi
                    local slots = #()
                    local weights = #()
                    local sumW = 0.0
                    for wi = 1 to wc do (
                        local bid = skinOps.GetVertexWeightBoneID skinMod vi wi
                        if bid >= 1 and bid <= maxBoneId do (
                            local sl = boneSlotById[bid]
                            if sl > 0 do (
                                local wv = skinOps.GetVertexWeight skinMod vi wi
                                if wv > 0.01 do (
                                    append slots sl
                                    append weights wv
                                    sumW += wv
                                )
                            )
                        )
                    )
                    if sumW >= 0.20 and slots.count > 0 do (
                        local vp = if vpCached != undefined then vpCached else (getVert tmesh vi)
                        append outPos vp.x
                        append outPos vp.y
                        append outPos vp.z
                        append outInfCounts slots.count
                        for k = 1 to slots.count do (
                            append outInfSlots slots[k]
                            append outInfWeights weights[k]
                        )
                    )
                )
                try (delete tmesh) catch ()
                tmesh = undefined
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                return #(true, checkNv, matchedBoneCnt, outPos, outInfCounts, outInfSlots, outInfWeights)
            ) catch (
                local errMsg = (getCurrentException() as string)
                if tmesh != undefined do try (delete tmesh) catch ()
                g_pd_restore_skin_state meshNode wasFrozen wasHidden frozenLayers hiddenLayers openedGroups disabledAboveMods prevSel prevMode
                return #(false, errMsg)
            )
        )
    )
)
"""


def _ensure_mxs_mesh_helpers():
    global _MXS_MESH_HELPERS_READY
    if _MXS_MESH_HELPERS_READY:
        return True
    from pymxs import runtime as rt
    try:
        rt.execute(_MXS_MESH_HELPERS_SCRIPT)
        if (
            not hasattr(rt, "g_pd_batch_snapshot_mesh_verts")
            or not hasattr(rt, "g_pd_read_skin_weights")
            or not hasattr(rt, "g_pd_batch_sample_analytic_collider")
            or not hasattr(rt, "g_pd_extract_bone_driven_submesh_v2")
            or not hasattr(rt, "g_pd_dump_skin_table")
        ):
            raise RuntimeError("网格/蒙皮/碰撞体批量采样 MAXScript 全局函数未成功注册")
        _MXS_MESH_HELPERS_READY = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化网格碰撞/蒙皮采样 MAXScript 失败:", exc)
        return False


def _smoothstep01(x):
    t = max(0.0, min(1.0, float(x)))
    return t * t * (3.0 - 2.0 * t)


def _closest_point_on_tri(p, a, b, c):
    """计算点 p 到三角形 (a, b, c) 的精确最近点及重心坐标 (u, v, w) 与特征掩码 (3-bit: 哪几个顶点参与)。"""
    px, py, pz = p
    ax, ay, az = a
    bx, by, bz = b
    cx, cy, cz = c
    abx, aby, abz = bx - ax, by - ay, bz - az
    acx, acy, acz = cx - ax, cy - ay, cz - az
    apx, apy, apz = px - ax, py - ay, pz - az

    d1 = abx * apx + aby * apy + abz * apz
    d2 = acx * apx + acy * apy + acz * apz
    if d1 <= 0.0 and d2 <= 0.0:
        return a, 1.0, 0.0, 0.0, 1  # vertex A

    bpx, bpy, bpz = px - bx, py - by, pz - bz
    d3 = abx * bpx + aby * bpy + abz * bpz
    d4 = acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0.0 and d4 <= d3:
        return b, 0.0, 1.0, 0.0, 2  # vertex B

    vc = d1 * d4 - d3 * d2
    if vc <= 0.0 and d1 >= 0.0 and d3 <= 0.0:
        denom = d1 - d3
        v = d1 / denom if (denom > 1e-12 or denom < -1e-12) else 0.0
        return (ax + v * abx, ay + v * aby, az + v * abz), 1.0 - v, v, 0.0, 3  # edge AB

    cpx, cpy, cpz = px - cx, py - cy, pz - cz
    d5 = abx * cpx + aby * cpy + abz * cpz
    d6 = acx * cpx + acy * cpy + acz * cpz
    if d6 >= 0.0 and d5 <= d6:
        return c, 0.0, 0.0, 1.0, 4  # vertex C

    vb = d5 * d2 - d1 * d6
    if vb <= 0.0 and d2 >= 0.0 and d6 <= 0.0:
        denom = d2 - d6
        w = d2 / denom if (denom > 1e-12 or denom < -1e-12) else 0.0
        return (ax + w * acx, ay + w * acy, az + w * acz), 1.0 - w, 0.0, w, 5  # edge AC

    va = d3 * d6 - d5 * d4
    d43 = d4 - d3
    d56 = d5 - d6
    if va <= 0.0 and d43 >= 0.0 and d56 >= 0.0:
        denom = d43 + d56
        w = d43 / denom if (denom > 1e-12 or denom < -1e-12) else 0.0
        return (bx + w * (cx - bx), by + w * (cy - by), bz + w * (cz - bz)), 0.0, 1.0 - w, w, 6  # edge BC

    denom = va + vb + vc
    if -1e-12 < denom < 1e-12:
        return a, 1.0, 0.0, 0.0, 1
    inv = 1.0 / denom
    v = vb * inv
    w = vc * inv
    return (
        ax + abx * v + acx * w,
        ay + aby * v + acy * w,
        az + abz * v + acz * w,
    ), 1.0 - v - w, v, w, 7  # interior


def _smooth_weld_normals_py(weld_unit, adj_offsets, adj_indices, smooth_iters):
    n_w = len(weld_unit)
    s_it = int(smooth_iters or 0)
    if s_it <= 0 or not adj_offsets or len(adj_offsets) != n_w + 1:
        return weld_unit
    cur_list = list(weld_unit)
    for _ in range(s_it):
        nxt = [None] * n_w
        for wi in range(n_w):
            a0 = adj_offsets[wi]
            a1 = adj_offsets[wi + 1]
            cu = cur_list[wi]
            if a1 <= a0:
                nxt[wi] = cu
                continue
            ax = cu[0] * 1.5
            ay = cu[1] * 1.5
            az = cu[2] * 1.5
            for k in range(a0, a1):
                nb = cur_list[adj_indices[k]]
                if (cu[0] * nb[0] + cu[1] * nb[1] + cu[2] * nb[2]) > 0.15:
                    ax += nb[0] * 0.5
                    ay += nb[1] * 0.5
                    az += nb[2] * 0.5
            nxt[wi] = v_norm((ax, ay, az), cu)
        cur_list = nxt
    return cur_list


def filter_and_orient_cloth_layer_faces(verts, faces, outer_ref_points=None, com_xy=None):
    """通用里层布面净化（适用于裙摆/广袖/披风/长发/围裙等全部拓扑）：
    1) 检测正反成对双面壳（内衬背面），仅剔除背对外层骨骼（或背离角色中心）的内衬面，纯单面片 100% 保留绝不误删；
    2) 若单面片法线整体做反（背对外层首帧骨骼），自动翻转三角面绕序，保证 +N 始终朝向外层。
    返回: (filtered_faces, stripped_back_cnt, flipped_winding)
    """
    n_v = len(verts)
    n_f = len(faces)
    if n_v < 3 or n_f < 4:
        return faces, 0, False

    f_cens = []
    f_norms = []
    valid_tris = []
    edge_sum = 0.0
    bmin_x = bmin_y = bmin_z = 1e30
    bmax_x = bmax_y = bmax_z = -1e30
    for vx, vy, vz in verts:
        if vx < bmin_x: bmin_x = vx
        if vy < bmin_y: bmin_y = vy
        if vz < bmin_z: bmin_z = vz
        if vx > bmax_x: bmax_x = vx
        if vy > bmax_y: bmax_y = vy
        if vz > bmax_z: bmax_z = vz
    diag = math.sqrt((bmax_x - bmin_x) ** 2 + (bmax_y - bmin_y) ** 2 + (bmax_z - bmin_z) ** 2)
    if diag < 1e-4:
        return faces, 0, False

    for i0, i1, i2 in faces:
        if i0 < 0 or i1 < 0 or i2 < 0 or i0 >= n_v or i1 >= n_v or i2 >= n_v:
            continue
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        nl = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nl < 1e-10:
            continue
        inv_nl = 1.0 / nl
        valid_tris.append((i0, i1, i2))
        f_cens.append(((p0[0] + p1[0] + p2[0]) / 3.0, (p0[1] + p1[1] + p2[1]) / 3.0, (p0[2] + p1[2] + p2[2]) / 3.0))
        f_norms.append((nx * inv_nl, ny * inv_nl, nz * inv_nl))
        edge_sum += math.sqrt(e1x * e1x + e1y * e1y + e1z * e1z) + math.sqrt(e2x * e2x + e2y * e2y + e2z * e2z)

    nv_f = len(valid_tris)
    if nv_f < 4:
        return faces, 0, False

    avg_edge = max(1e-3, edge_sum / float(nv_f * 2))
    pair_r = min(max(avg_edge * 2.5, diag * 0.012, 0.35), max(diag * 0.065, 0.8))
    pair_r2 = pair_r * pair_r
    inv_cell = 1.0 / max(pair_r, 1e-3)
    c_grid = {}
    for fi, (cx, cy, cz) in enumerate(f_cens):
        ck = (int(math.floor(cx * inv_cell)), int(math.floor(cy * inv_cell)), int(math.floor(cz * inv_cell)))
        bkt = c_grid.get(ck)
        if bkt is None:
            c_grid[ck] = [fi]
        else:
            bkt.append(fi)

    ref_pts = [tuple(float(v) for v in p) for p in (outer_ref_points or ()) if p is not None and len(p) >= 3]
    near_ref_lim = max(diag * 0.60, 24.0)
    near_ref_lim2 = near_ref_lim * near_ref_lim

    def _nearest_ref(pt):
        if not ref_pts:
            return None, 1e30
        px, py, pz = pt
        best_p = None
        best_d2 = 1e30
        for rp in ref_pts:
            dx, dy, dz = rp[0] - px, rp[1] - py, rp[2] - pz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
                best_p = rp
        return best_p, best_d2

    is_inner_back = [False] * nv_f
    paired_cnt = 0
    for fi in range(nv_f):
        cx, cy, cz = f_cens[fi]
        ni = f_norms[fi]
        gx = int(math.floor(cx * inv_cell))
        gy = int(math.floor(cy * inv_cell))
        gz = int(math.floor(cz * inv_cell))
        best_twin = -1
        best_td2 = pair_r2
        for dx_c in (-1, 0, 1):
            for dy_c in (-1, 0, 1):
                for dz_c in (-1, 0, 1):
                    bkt = c_grid.get((gx + dx_c, gy + dy_c, gz + dz_c))
                    if not bkt:
                        continue
                    for fj in bkt:
                        if fj == fi:
                            continue
                        nj = f_norms[fj]
                        if (ni[0] * nj[0] + ni[1] * nj[1] + ni[2] * nj[2]) > -0.50:
                            continue
                        cj = f_cens[fj]
                        ddx, ddy, ddz = cx - cj[0], cy - cj[1], cz - cj[2]
                        d2 = ddx * ddx + ddy * ddy + ddz * ddz
                        if d2 < best_td2:
                            best_td2 = d2
                            best_twin = fj
        if best_twin < 0:
            continue
        paired_cnt += 1
        cj = f_cens[best_twin]
        nj = f_norms[best_twin]

        # 优先按「外层首帧骨骼实际所在侧」判定哪一面是朝向外层的外表皮（广袖/披风/裙摆/长发全通用）
        decided = False
        rp, rd2 = _nearest_ref(f_cens[fi])
        if rp is not None and rd2 <= near_ref_lim2:
            vi_x, vi_y, vi_z = rp[0] - cx, rp[1] - cy, rp[2] - cz
            li_v = math.sqrt(vi_x * vi_x + vi_y * vi_y + vi_z * vi_z)
            vj_x, vj_y, vj_z = rp[0] - cj[0], rp[1] - cj[1], rp[2] - cj[2]
            lj_v = math.sqrt(vj_x * vj_x + vj_y * vj_y + vj_z * vj_z)
            if li_v > 1e-4 and lj_v > 1e-4:
                dot_i = (ni[0] * vi_x + ni[1] * vi_y + ni[2] * vi_z) / li_v
                dot_j = (nj[0] * vj_x + nj[1] * vj_y + nj[2] * vj_z) / lj_v
                if (dot_i - dot_j) < -0.15:
                    is_inner_back[fi] = True
                    decided = True
                elif (dot_i - dot_j) > 0.15:
                    decided = True
        if (not decided) and com_xy is not None:
            ox = cx - float(com_xy[0])
            oy = cy - float(com_xy[1])
            ol = math.hypot(ox, oy)
            if ol > 1e-3:
                ri = (ni[0] * ox + ni[1] * oy) / ol
                rj = (nj[0] * ox + nj[1] * oy) / ol
                if (ri - rj) < -0.20:
                    is_inner_back[fi] = True

    stripped_cnt = sum(1 for b in is_inner_back if b)
    min_keep = max(4, int(nv_f * 0.40))
    if paired_cnt > 0 and stripped_cnt > 0 and (nv_f - stripped_cnt) >= min_keep:
        kept_indices = [fi for fi in range(nv_f) if not is_inner_back[fi]]
    else:
        kept_indices = list(range(nv_f))
        stripped_cnt = 0

    # 对保留面校验整体法线是否背对外层骨骼（逐个外层首帧关节点取其正下方最近面校验，绝不被裙子/袖子对侧背面干扰）
    flipped = False
    if ref_pts and kept_indices:
        orient_lim2 = max(diag * 0.35, 16.0) ** 2
        score_sum = 0.0
        n_chk = 0
        for rp in ref_pts:
            best_fi = -1
            best_d2 = orient_lim2
            rx, ry, rz = rp
            for fi in kept_indices:
                cx, cy, cz = f_cens[fi]
                dx, dy, dz = rx - cx, ry - cy, rz - cz
                d2 = dx * dx + dy * dy + dz * dz
                if d2 < best_d2:
                    best_d2 = d2
                    best_fi = fi
            if best_fi >= 0 and best_d2 > 1e-8:
                cx, cy, cz = f_cens[best_fi]
                dx, dy, dz = rx - cx, ry - cy, rz - cz
                dl = math.sqrt(best_d2)
                ni = f_norms[best_fi]
                score_sum += (ni[0] * dx + ni[1] * dy + ni[2] * dz) / dl
                n_chk += 1
        if n_chk >= 2 and (score_sum / float(n_chk)) < -0.18:
            flipped = True

    if flipped:
        out_faces = [(valid_tris[fi][0], valid_tris[fi][2], valid_tris[fi][1]) for fi in kept_indices]
    else:
        out_faces = [valid_tris[fi] for fi in kept_indices]
    return out_faces, stripped_cnt, flipped


def _build_tri_mesh_collider_from_raw(
    verts,
    faces,
    name="",
    decimate_limit=0,
    decimate_plan=None,
    smooth_normals_iters=0,
    cloth_layer_filter=None,
):
    """将顶点/三角面构建为支持同向焊接法线、可选拉普拉斯法线柔滑、开放边缘检测与空间网格加速的单面片/网格碰撞体。
    若传入首帧生成的 decimate_plan 且顶点数/面数一致，则直接复用降采样分组、净化绕序与焊接拓扑，提速 10~20 倍并保证跨帧拓扑一致。
    """
    n_verts = len(verts)
    n_faces = len(faces)
    if n_verts < 3 or n_faces < 1:
        return None

    orig_vert_count = n_verts
    orig_face_count = n_faces

    # 极速路径：复用首帧拓扑方案（降采样分组 + 同向焊接 ID + 开放边标记 + 平滑邻接表），只重算变形后的顶点、法线与空间网格
    if (
        isinstance(decimate_plan, dict)
        and decimate_plan.get("orig_nv") == orig_vert_count
        and decimate_plan.get("orig_nf") == orig_face_count
    ):
        groups = decimate_plan.get("groups")
        if groups is not None:
            new_verts = []
            for g in groups:
                gl = len(g)
                if gl == 1:
                    new_verts.append(verts[g[0]])
                else:
                    sx = sy = sz = 0.0
                    for vi in g:
                        p = verts[vi]
                        sx += p[0]
                        sy += p[1]
                        sz += p[2]
                    inv_g = 1.0 / float(gl)
                    new_verts.append((sx * inv_g, sy * inv_g, sz * inv_g))
            verts = new_verts
            n_verts = len(verts)
            decimated = bool(decimate_plan.get("decimated", True))
        else:
            decimated = False

        faces = decimate_plan["faces"]
        n_faces = len(faces)
        v_weld_id = decimate_plan["v_weld_id"]
        n_welds = int(decimate_plan["n_welds"])
        is_open_sheet = bool(decimate_plan["is_open_sheet"])
        tri_open_flags = decimate_plan["tri_open_flags"]
        s_offs = decimate_plan.get("smooth_adj_offsets")
        s_inds = decimate_plan.get("smooth_adj_indices")
        s_iters = int(decimate_plan.get("smooth_iters", smooth_normals_iters or 0))

        bmin_x = min(v[0] for v in verts)
        bmin_y = min(v[1] for v in verts)
        bmin_z = min(v[2] for v in verts)
        bmax_x = max(v[0] for v in verts)
        bmax_y = max(v[1] for v in verts)
        bmax_z = max(v[2] for v in verts)
        diag = math.sqrt((bmax_x - bmin_x) ** 2 + (bmax_y - bmin_y) ** 2 + (bmax_z - bmin_z) ** 2)

        weld_norm = [[0.0, 0.0, 0.0] for _ in range(n_welds)]
        edge_len_sum = 0.0
        tri_aabbs = []
        for i0, i1, i2 in faces:
            p0, p1, p2 = verts[i0], verts[i1], verts[i2]
            e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
            nx = e1y * e2z - e1z * e2y
            ny = e1z * e2x - e1x * e2z
            nz = e1x * e2y - e1y * e2x
            for vi in (i0, i1, i2):
                wn = weld_norm[v_weld_id[vi]]
                wn[0] += nx
                wn[1] += ny
                wn[2] += nz
            edge_len_sum += math.sqrt(e1x * e1x + e1y * e1y + e1z * e1z) + math.sqrt(e2x * e2x + e2y * e2y + e2z * e2z)
            tri_aabbs.append((
                min(p0[0], p1[0], p2[0]),
                min(p0[1], p1[1], p2[1]),
                min(p0[2], p1[2], p2[2]),
                max(p0[0], p1[0], p2[0]),
                max(p0[1], p1[1], p2[1]),
                max(p0[2], p1[2], p2[2]),
            ))

        weld_unit = [v_norm((wn[0], wn[1], wn[2]), (0.0, 0.0, 1.0)) for wn in weld_norm]
        if s_iters > 0 and s_offs is not None and s_inds is not None:
            weld_unit = _smooth_weld_normals_py(weld_unit, s_offs, s_inds, s_iters)
        smooth_normals = [weld_unit[v_weld_id[vi]] for vi in range(n_verts)]

        avg_edge = max(1e-3, edge_len_sum / max(1, n_faces * 2))
        cell_size = max(avg_edge * 2.2, diag / 24.0, diag * 0.02, 1e-3)
        inv_cell = 1.0 / cell_size
        grid = {}
        for ti, (tx0, ty0, tz0, tx1, ty1, tz1) in enumerate(tri_aabbs):
            gx0, gy0, gz0 = int(math.floor(tx0 * inv_cell)), int(math.floor(ty0 * inv_cell)), int(math.floor(tz0 * inv_cell))
            gx1, gy1, gz1 = int(math.floor(tx1 * inv_cell)), int(math.floor(ty1 * inv_cell)), int(math.floor(tz1 * inv_cell))
            for gx in range(gx0, gx1 + 1):
                for gy in range(gy0, gy1 + 1):
                    for gz in range(gz0, gz1 + 1):
                        ck = (gx, gy, gz)
                        bucket = grid.get(ck)
                        if bucket is None:
                            grid[ck] = [ti]
                        else:
                            bucket.append(ti)

        center = ((bmin_x + bmax_x) * 0.5, (bmin_y + bmax_y) * 0.5, (bmin_z + bmax_z) * 0.5)
        return {
            "type": "mesh_tri",
            "verts": verts,
            "verts_next": None,
            "interp_t": 0.0,
            "normals": smooth_normals,
            "faces": faces,
            "tri_aabbs": tri_aabbs,
            "tri_open_flags": tri_open_flags,
            "is_open_sheet": is_open_sheet,
            "grid": grid,
            "cell_size": cell_size,
            "inv_cell": inv_cell,
            "center": center,
            "bb_min": (bmin_x, bmin_y, bmin_z),
            "bb_max": (bmax_x, bmax_y, bmax_z),
            "max_radius": max(0.5, diag * 0.5),
            "orig_face_count": orig_face_count,
            "decimated": decimated,
            "name": name,
            "_decimate_plan": decimate_plan,
        }

    bmin_x = min(v[0] for v in verts)
    bmin_y = min(v[1] for v in verts)
    bmin_z = min(v[2] for v in verts)
    bmax_x = max(v[0] for v in verts)
    bmax_y = max(v[1] for v in verts)
    bmax_z = max(v[2] for v in verts)
    diag = math.sqrt((bmax_x - bmin_x) ** 2 + (bmax_y - bmin_y) ** 2 + (bmax_z - bmin_z) ** 2)

    decimated = False
    decimate_groups = None
    if decimate_limit and decimate_limit > 0 and n_faces > decimate_limit and diag > 1e-4:
        # 实时预览高模自适应降采样：按空间体素聚合顶点，并保存分组映射供后续帧零重建复用
        target_div = max(14.0, min(36.0, math.sqrt(float(decimate_limit) * 0.45)))
        step = max(diag / target_div, 1e-4)
        inv_step = 1.0 / step
        cell_sum = {}
        cell_indices = {}
        old_to_cell = [None] * n_verts
        for vi, (vx, vy, vz) in enumerate(verts):
            ck = (int(math.floor((vx - bmin_x) * inv_step)), int(math.floor((vy - bmin_y) * inv_step)), int(math.floor((vz - bmin_z) * inv_step)))
            old_to_cell[vi] = ck
            s = cell_sum.get(ck)
            if s is None:
                cell_sum[ck] = [vx, vy, vz]
                cell_indices[ck] = [vi]
            else:
                s[0] += vx
                s[1] += vy
                s[2] += vz
                cell_indices[ck].append(vi)
        new_verts = []
        groups_list = []
        cell_to_new = {}
        for ck, s in cell_sum.items():
            idxs = cell_indices[ck]
            cnt = float(len(idxs))
            cell_to_new[ck] = len(new_verts)
            new_verts.append((s[0] / cnt, s[1] / cnt, s[2] / cnt))
            groups_list.append(tuple(idxs))
        new_faces = []
        seen_tris = set()
        for i0, i1, i2 in faces:
            n0 = cell_to_new[old_to_cell[i0]]
            n1 = cell_to_new[old_to_cell[i1]]
            n2 = cell_to_new[old_to_cell[i2]]
            if n0 == n1 or n1 == n2 or n2 == n0:
                continue
            key = tuple(sorted((n0, n1, n2)))
            if key in seen_tris:
                continue
            seen_tris.add(key)
            new_faces.append((n0, n1, n2))
        if len(new_faces) >= 4:
            verts = new_verts
            faces = new_faces
            n_verts = len(verts)
            n_faces = len(faces)
            decimated = True
            decimate_groups = groups_list

    stripped_back_cnt = 0
    flipped_winding = False
    if isinstance(cloth_layer_filter, dict) and faces:
        ref_v_opt = cloth_layer_filter.get("ref_verts")
        topo_verts = ref_v_opt if (ref_v_opt is not None and len(ref_v_opt) == len(verts)) else verts
        faces, stripped_back_cnt, flipped_winding = filter_and_orient_cloth_layer_faces(
            topo_verts,
            faces,
            outer_ref_points=cloth_layer_filter.get("outer_ref_points"),
            com_xy=cloth_layer_filter.get("com_xy"),
        )
        n_faces = len(faces)

    # 焊接同位置顶点法线（仅合并同朝向面，杜绝双面布片正反法线互相抵消成朝天乱法线）
    v_norm_acc = [[0.0, 0.0, 0.0] for _ in range(n_verts)]
    edge_counts = {}
    edge_len_sum = 0.0
    valid_faces = []

    for i0, i1, i2 in faces:
        if i0 < 0 or i1 < 0 or i2 < 0 or i0 >= n_verts or i1 >= n_verts or i2 >= n_verts:
            continue
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        if (nx * nx + ny * ny + nz * nz) < 1e-18:
            continue
        valid_faces.append((i0, i1, i2))
        for vi in (i0, i1, i2):
            acc = v_norm_acc[vi]
            acc[0] += nx
            acc[1] += ny
            acc[2] += nz
        edge_len_sum += math.sqrt(e1x * e1x + e1y * e1y + e1z * e1z) + math.sqrt(e2x * e2x + e2y * e2y + e2z * e2z)

    if not valid_faces:
        return None
    faces = valid_faces
    n_faces = len(faces)

    # 按空间坐标量化桶 + 同向法线检验焊接顶点（消除 UV 缝跳变，同时绝不把正反双面焊在一起抵消）
    weld_scale = 500.0 / max(1.0, diag * 0.01)
    weld_norm = []
    v_weld_id = [0] * n_verts
    weld_buckets = {}
    for vi, (vx, vy, vz) in enumerate(verts):
        wk = (int(round(vx * weld_scale)), int(round(vy * weld_scale)), int(round(vz * weld_scale)))
        an = v_norm_acc[vi]
        an_l = math.sqrt(an[0] * an[0] + an[1] * an[1] + an[2] * an[2])
        an_u = (an[0] / an_l, an[1] / an_l, an[2] / an_l) if an_l > 1e-12 else None
        cand_wids = weld_buckets.get(wk)
        matched_wid = -1
        if cand_wids is not None:
            for c_wid in cand_wids:
                wn_c = weld_norm[c_wid]
                wn_l = math.sqrt(wn_c[0] * wn_c[0] + wn_c[1] * wn_c[1] + wn_c[2] * wn_c[2])
                if an_u is None or wn_l <= 1e-12:
                    matched_wid = c_wid
                    break
                if ((an_u[0] * wn_c[0] + an_u[1] * wn_c[1] + an_u[2] * wn_c[2]) / wn_l) > 0.15:
                    matched_wid = c_wid
                    break
        if matched_wid < 0:
            matched_wid = len(weld_norm)
            weld_norm.append([0.0, 0.0, 0.0])
            if cand_wids is None:
                weld_buckets[wk] = [matched_wid]
            else:
                cand_wids.append(matched_wid)
        v_weld_id[vi] = matched_wid
        wn = weld_norm[matched_wid]
        wn[0] += an[0]
        wn[1] += an[1]
        wn[2] += an[2]

    n_welds = len(weld_norm)
    weld_unit = [v_norm((wn[0], wn[1], wn[2]), (0.0, 0.0, 1.0)) for wn in weld_norm]

    s_iters = max(0, int(smooth_normals_iters or 0))
    smooth_adj_offsets = None
    smooth_adj_indices = None
    if s_iters > 0 and n_welds > 1:
        nbr_sets = [set() for _ in range(n_welds)]
        for i0, i1, i2 in faces:
            w0, w1, w2 = v_weld_id[i0], v_weld_id[i1], v_weld_id[i2]
            if w0 != w1:
                nbr_sets[w0].add(w1); nbr_sets[w1].add(w0)
            if w1 != w2:
                nbr_sets[w1].add(w2); nbr_sets[w2].add(w1)
            if w2 != w0:
                nbr_sets[w2].add(w0); nbr_sets[w0].add(w2)
        smooth_adj_offsets = [0]
        smooth_adj_indices = []
        for wi in range(n_welds):
            nbs_s = sorted(nbr_sets[wi])
            smooth_adj_indices.extend(nbs_s)
            smooth_adj_offsets.append(len(smooth_adj_indices))
        weld_unit = _smooth_weld_normals_py(weld_unit, smooth_adj_offsets, smooth_adj_indices, s_iters)

    smooth_normals = [weld_unit[v_weld_id[vi]] for vi in range(n_verts)]

    for i0, i1, i2 in faces:
        w0, w1, w2 = v_weld_id[i0], v_weld_id[i1], v_weld_id[i2]
        for ea, eb in ((w0, w1), (w1, w2), (w2, w0)):
            ek = (ea, eb) if ea < eb else (eb, ea)
            edge_counts[ek] = edge_counts.get(ek, 0) + 1

    # 每个三角形的开放边掩码：bit0=AB(feat 3), bit1=AC(feat 5), bit2=BC(feat 6) + 开放顶点集合
    open_wids = set()
    for (ea, eb), cnt in edge_counts.items():
        if cnt == 1:
            open_wids.add(ea)
            open_wids.add(eb)
    is_open_sheet = len(open_wids) > 0

    tri_open_flags = []
    tri_aabbs = []
    avg_edge = max(1e-3, edge_len_sum / max(1, n_faces * 2))
    cell_size = max(avg_edge * 2.2, diag / 24.0, diag * 0.02, 1e-3)
    inv_cell = 1.0 / cell_size
    grid = {}

    for ti, (i0, i1, i2) in enumerate(faces):
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        tx0 = min(p0[0], p1[0], p2[0])
        ty0 = min(p0[1], p1[1], p2[1])
        tz0 = min(p0[2], p1[2], p2[2])
        tx1 = max(p0[0], p1[0], p2[0])
        ty1 = max(p0[1], p1[1], p2[1])
        tz1 = max(p0[2], p1[2], p2[2])
        tri_aabbs.append((tx0, ty0, tz0, tx1, ty1, tz1))

        if is_open_sheet:
            w0, w1, w2 = v_weld_id[i0], v_weld_id[i1], v_weld_id[i2]
            e_ab = 1 if edge_counts.get((w0, w1) if w0 < w1 else (w1, w0), 2) == 1 else 0
            e_ac = 2 if edge_counts.get((w0, w2) if w0 < w2 else (w2, w0), 2) == 1 else 0
            e_bc = 4 if edge_counts.get((w1, w2) if w1 < w2 else (w2, w1), 2) == 1 else 0
            v_op = (8 if w0 in open_wids else 0) | (16 if w1 in open_wids else 0) | (32 if w2 in open_wids else 0)
            tri_open_flags.append(e_ab | e_ac | e_bc | v_op)
        else:
            tri_open_flags.append(0)

        gx0, gy0, gz0 = int(math.floor(tx0 * inv_cell)), int(math.floor(ty0 * inv_cell)), int(math.floor(tz0 * inv_cell))
        gx1, gy1, gz1 = int(math.floor(tx1 * inv_cell)), int(math.floor(ty1 * inv_cell)), int(math.floor(tz1 * inv_cell))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                for gz in range(gz0, gz1 + 1):
                    ck = (gx, gy, gz)
                    bucket = grid.get(ck)
                    if bucket is None:
                        grid[ck] = [ti]
                    else:
                        bucket.append(ti)

    center = ((bmin_x + bmax_x) * 0.5, (bmin_y + bmax_y) * 0.5, (bmin_z + bmax_z) * 0.5)
    plan_out = {
        "orig_nv": orig_vert_count,
        "orig_nf": orig_face_count,
        "decimated": decimated,
        "groups": decimate_groups,
        "faces": faces,
        "v_weld_id": v_weld_id,
        "n_welds": n_welds,
        "is_open_sheet": is_open_sheet,
        "tri_open_flags": tri_open_flags,
        "smooth_adj_offsets": smooth_adj_offsets,
        "smooth_adj_indices": smooth_adj_indices,
        "smooth_iters": s_iters,
        "stripped_back_cnt": stripped_back_cnt,
        "flipped_winding": flipped_winding,
    }
    return {
        "type": "mesh_tri",
        "verts": verts,
        "verts_next": None,
        "interp_t": 0.0,
        "normals": smooth_normals,
        "faces": faces,
        "tri_aabbs": tri_aabbs,
        "tri_open_flags": tri_open_flags,
        "is_open_sheet": is_open_sheet,
        "grid": grid,
        "cell_size": cell_size,
        "inv_cell": inv_cell,
        "center": center,
        "bb_min": (bmin_x, bmin_y, bmin_z),
        "bb_max": (bmax_x, bmax_y, bmax_z),
        "max_radius": max(0.5, diag * 0.5),
        "orig_face_count": orig_face_count,
        "decimated": decimated,
        "name": name,
        "_decimate_plan": plan_out,
    }


def _ensure_mesh_py_grid(col):
    """纯 Python 网格碰撞兜底时按需懒构建 tri_aabbs 与空间哈希 grid；C++17 BVH 生效时全程跳过省去建表开销。"""
    if col is None or col.get("type") != "mesh_tri":
        return
    if col.get("grid") is not None and col.get("tri_aabbs") is not None:
        return
    verts = col["verts"]
    faces = col["faces"]
    bmin, bmax = col["bb_min"], col["bb_max"]
    diag = math.sqrt((bmax[0] - bmin[0]) ** 2 + (bmax[1] - bmin[1]) ** 2 + (bmax[2] - bmin[2]) ** 2)
    edge_len_sum = 0.0
    tri_aabbs = []
    for i0, i1, i2 in faces:
        p0, p1, p2 = verts[i0], verts[i1], verts[i2]
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        edge_len_sum += math.sqrt(e1x * e1x + e1y * e1y + e1z * e1z) + math.sqrt(e2x * e2x + e2y * e2y + e2z * e2z)
        tri_aabbs.append((
            min(p0[0], p1[0], p2[0]),
            min(p0[1], p1[1], p2[1]),
            min(p0[2], p1[2], p2[2]),
            max(p0[0], p1[0], p2[0]),
            max(p0[1], p1[1], p2[1]),
            max(p0[2], p1[2], p2[2]),
        ))
    avg_edge = max(1e-3, edge_len_sum / max(1, len(faces) * 2))
    cell_size = max(avg_edge * 2.2, diag / 24.0, diag * 0.02, 1e-3)
    inv_cell = 1.0 / cell_size
    grid = {}
    for ti, (tx0, ty0, tz0, tx1, ty1, tz1) in enumerate(tri_aabbs):
        gx0, gy0, gz0 = int(math.floor(tx0 * inv_cell)), int(math.floor(ty0 * inv_cell)), int(math.floor(tz0 * inv_cell))
        gx1, gy1, gz1 = int(math.floor(tx1 * inv_cell)), int(math.floor(ty1 * inv_cell)), int(math.floor(tz1 * inv_cell))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                for gz in range(gz0, gz1 + 1):
                    ck = (gx, gy, gz)
                    bucket = grid.get(ck)
                    if bucket is None:
                        grid[ck] = [ti]
                    else:
                        bucket.append(ti)
    col["tri_aabbs"] = tri_aabbs
    col["grid"] = grid
    col["cell_size"] = cell_size
    col["inv_cell"] = inv_cell


def _get_or_build_swept_grid(ca, cb, bb_shift):
    """为高速移动/变形的相邻帧网格按需构建并缓存扫掠联合空间网格（保证任意子步 t in [0,1] 零漏检）。"""
    _ensure_mesh_py_grid(ca)
    _ensure_mesh_py_grid(cb)
    cb_id = id(cb)
    cached = ca.get("_swept_cache")
    if cached is not None and cached[0] == cb_id:
        return cached[1], cached[2], cached[3]

    aabbs_a = ca.get("tri_aabbs") or ()
    aabbs_b = cb.get("tri_aabbs") or ()
    n_f = min(len(aabbs_a), len(aabbs_b))
    cell_sz = max(
        float(ca.get("cell_size", 1.0)),
        float(cb.get("cell_size", 1.0)),
        float(bb_shift) * 0.45,
        1e-3,
    )
    inv_cell = 1.0 / cell_sz
    s_grid = {}
    for ti in range(n_f):
        a0 = aabbs_a[ti]
        b0 = aabbs_b[ti]
        tx0 = a0[0] if a0[0] < b0[0] else b0[0]
        ty0 = a0[1] if a0[1] < b0[1] else b0[1]
        tz0 = a0[2] if a0[2] < b0[2] else b0[2]
        tx1 = a0[3] if a0[3] > b0[3] else b0[3]
        ty1 = a0[4] if a0[4] > b0[4] else b0[4]
        tz1 = a0[5] if a0[5] > b0[5] else b0[5]
        gx0 = int(math.floor(tx0 * inv_cell))
        gy0 = int(math.floor(ty0 * inv_cell))
        gz0 = int(math.floor(tz0 * inv_cell))
        gx1 = int(math.floor(tx1 * inv_cell))
        gy1 = int(math.floor(ty1 * inv_cell))
        gz1 = int(math.floor(tz1 * inv_cell))
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                for gz in range(gz0, gz1 + 1):
                    ck = (gx, gy, gz)
                    bkt = s_grid.get(ck)
                    if bkt is None:
                        s_grid[ck] = [ti]
                    else:
                        bkt.append(ti)

    ca["_swept_cache"] = (cb_id, s_grid, cell_sz, inv_cell)
    return s_grid, cell_sz, inv_cell


def _query_tri_mesh_closest(p, col, search_pad, unbounded_search=False):
    """在空间哈希网格内查询点 p 到网格的精确最近点、插值平滑法线及是否落在开放边缘。
    v2.2.1 升级：支持扫掠联合网格与前后帧双网格查询 + 法线子步插值，彻底消除高速移动/旋转网格的子步漏检。
    v2.6.0 升级：懒构建纯 Python 空间哈希（C++17 BVH 路径零建表开销）。
    """
    _ensure_mesh_py_grid(col)
    verts = col["verts"]
    verts_next = col.get("verts_next")
    interp_t = float(col.get("interp_t", 0.0)) if verts_next is not None else 0.0
    use_interp = (verts_next is not None and interp_t > 1e-4 and len(verts_next) == len(verts))
    if use_interp and col.get("_src_next_col") is not None:
        cb_src = col["_src_next_col"]
        _ensure_mesh_py_grid(cb_src)
        if col.get("tri_aabbs_next") is None:
            col["tri_aabbs_next"] = cb_src.get("tri_aabbs")
            col["grid_next"] = cb_src.get("grid")
            col["cell_size_next"] = cb_src.get("cell_size", col["cell_size"])
            col["inv_cell_next"] = cb_src.get("inv_cell", col["inv_cell"])
        if col.get("swept_grid") is None and float(col.get("_bb_shift", 0.0)) > float(col.get("cell_size", 1.0)) * 0.35:
            ca_src = col.get("_src_cur_col") or col
            s_grid, s_cell, s_inv = _get_or_build_swept_grid(ca_src, cb_src, float(col.get("_bb_shift", 0.0)))
            col["swept_grid"] = s_grid
            col["swept_cell_size"] = s_cell
            col["swept_inv_cell"] = s_inv
    tri_aabbs_next = col.get("tri_aabbs_next") if use_interp else None
    normals = col["normals"]
    normals_next = col.get("normals_next") if use_interp else None
    use_norm_interp = (use_interp and normals_next is not None and len(normals_next) == len(normals))
    faces = col["faces"]
    tri_aabbs = col["tri_aabbs"]
    tri_open_flags = col["tri_open_flags"]

    px, py, pz = p
    swept_grid = col.get("swept_grid") if use_interp else None
    if swept_grid is not None:
        grid_specs = ((swept_grid, float(col["swept_cell_size"]), float(col["swept_inv_cell"])),)
    elif use_interp and col.get("grid_next") is not None:
        grid_specs = (
            (col["grid"], float(col["cell_size"]), float(col["inv_cell"])),
            (col["grid_next"], float(col.get("cell_size_next", col["cell_size"])), float(col.get("inv_cell_next", col["inv_cell"]))),
        )
    else:
        grid_specs = ((col["grid"], float(col["cell_size"]), float(col["inv_cell"])),)

    r_pad = float(search_pad)
    best_d2 = 1e30 if unbounded_search else (r_pad * r_pad * 1.44)
    best_hp = None
    best_hn = None
    best_open = False
    visited = set()
    one_m_t = 1.0 - interp_t

    for grid, c_sz, inv_c in grid_specs:
        q_pad = max(float(search_pad), c_sz * 0.65)
        gx0 = int(math.floor((px - q_pad) * inv_c))
        gy0 = int(math.floor((py - q_pad) * inv_c))
        gz0 = int(math.floor((pz - q_pad) * inv_c))
        gx1 = int(math.floor((px + q_pad) * inv_c))
        gy1 = int(math.floor((py + q_pad) * inv_c))
        gz1 = int(math.floor((pz + q_pad) * inv_c))

        if not unbounded_search:
            if (gx1 - gx0) > 6:
                cgx = int(math.floor(px * inv_c))
                gx0, gx1 = cgx - 3, cgx + 3
            if (gy1 - gy0) > 6:
                cgy = int(math.floor(py * inv_c))
                gy0, gy1 = cgy - 3, cgy + 3
            if (gz1 - gz0) > 6:
                cgz = int(math.floor(pz * inv_c))
                gz0, gz1 = cgz - 3, cgz + 3

        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                for gz in range(gz0, gz1 + 1):
                    bucket = grid.get((gx, gy, gz))
                    if not bucket:
                        continue
                    for ti in bucket:
                        if ti in visited:
                            continue
                        visited.add(ti)
                        if not use_interp:
                            ax0, ay0, az0, ax1, ay1, az1 = tri_aabbs[ti]
                            dx_b = (ax0 - px) if px < ax0 else ((px - ax1) if px > ax1 else 0.0)
                            dy_b = (ay0 - py) if py < ay0 else ((py - ay1) if py > ay1 else 0.0)
                            dz_b = (az0 - pz) if pz < az0 else ((pz - az1) if pz > az1 else 0.0)
                            if (dx_b * dx_b + dy_b * dy_b + dz_b * dz_b) >= best_d2:
                                continue
                        elif tri_aabbs_next is not None:
                            a0 = tri_aabbs[ti]
                            b0 = tri_aabbs_next[ti]
                            ax0 = a0[0] if a0[0] < b0[0] else b0[0]
                            ay0 = a0[1] if a0[1] < b0[1] else b0[1]
                            az0 = a0[2] if a0[2] < b0[2] else b0[2]
                            ax1 = a0[3] if a0[3] > b0[3] else b0[3]
                            ay1 = a0[4] if a0[4] > b0[4] else b0[4]
                            az1 = a0[5] if a0[5] > b0[5] else b0[5]
                            dx_b = (ax0 - px) if px < ax0 else ((px - ax1) if px > ax1 else 0.0)
                            dy_b = (ay0 - py) if py < ay0 else ((py - ay1) if py > ay1 else 0.0)
                            dz_b = (az0 - pz) if pz < az0 else ((pz - az1) if pz > az1 else 0.0)
                            if (dx_b * dx_b + dy_b * dy_b + dz_b * dz_b) >= best_d2:
                                continue
                        i0, i1, i2 = faces[ti]
                        if use_interp:
                            va0, vb0 = verts[i0], verts_next[i0]
                            va1, vb1 = verts[i1], verts_next[i1]
                            va2, vb2 = verts[i2], verts_next[i2]
                            a = (va0[0] * one_m_t + vb0[0] * interp_t, va0[1] * one_m_t + vb0[1] * interp_t, va0[2] * one_m_t + vb0[2] * interp_t)
                            b = (va1[0] * one_m_t + vb1[0] * interp_t, va1[1] * one_m_t + vb1[1] * interp_t, va1[2] * one_m_t + vb1[2] * interp_t)
                            c = (va2[0] * one_m_t + vb2[0] * interp_t, va2[1] * one_m_t + vb2[1] * interp_t, va2[2] * one_m_t + vb2[2] * interp_t)
                        else:
                            a, b, c = verts[i0], verts[i1], verts[i2]
                        hp, u, v, w, feat = _closest_point_on_tri(p, a, b, c)
                        dx, dy, dz = px - hp[0], py - hp[1], pz - hp[2]
                        d2 = dx * dx + dy * dy + dz * dz
                        if d2 < best_d2:
                            best_d2 = d2
                            best_hp = hp
                            if use_norm_interp:
                                na0, nb0 = normals[i0], normals_next[i0]
                                na1, nb1 = normals[i1], normals_next[i1]
                                na2, nb2 = normals[i2], normals_next[i2]
                                n0x = na0[0] * one_m_t + nb0[0] * interp_t
                                n0y = na0[1] * one_m_t + nb0[1] * interp_t
                                n0z = na0[2] * one_m_t + nb0[2] * interp_t
                                n1x = na1[0] * one_m_t + nb1[0] * interp_t
                                n1y = na1[1] * one_m_t + nb1[1] * interp_t
                                n1z = na1[2] * one_m_t + nb1[2] * interp_t
                                n2x = na2[0] * one_m_t + nb2[0] * interp_t
                                n2y = na2[1] * one_m_t + nb2[1] * interp_t
                                n2z = na2[2] * one_m_t + nb2[2] * interp_t
                                hnx = n0x * u + n1x * v + n2x * w
                                hny = n0y * u + n1y * v + n2y * w
                                hnz = n0z * u + n1z * v + n2z * w
                            else:
                                n0, n1, n2 = normals[i0], normals[i1], normals[i2]
                                hnx = n0[0] * u + n1[0] * v + n2[0] * w
                                hny = n0[1] * u + n1[1] * v + n2[1] * w
                                hnz = n0[2] * u + n1[2] * v + n2[2] * w
                            hnl = math.sqrt(hnx * hnx + hny * hny + hnz * hnz)
                            best_hn = (hnx / hnl, hny / hnl, hnz / hnl) if hnl > 1e-12 else (0.0, 0.0, 1.0)
                            fl = tri_open_flags[ti]
                            if fl:
                                if feat == 3:
                                    best_open = bool(fl & 1)
                                elif feat == 5:
                                    best_open = bool(fl & 2)
                                elif feat == 6:
                                    best_open = bool(fl & 4)
                                elif feat == 1:
                                    best_open = bool(fl & 8)
                                elif feat == 2:
                                    best_open = bool(fl & 16)
                                elif feat == 4:
                                    best_open = bool(fl & 32)
                                else:
                                    best_open = False
                            else:
                                best_open = False

    if best_hp is None and unbounded_search:
        for ti in range(len(faces)):
            i0, i1, i2 = faces[ti]
            if use_interp:
                va0, vb0 = verts[i0], verts_next[i0]
                va1, vb1 = verts[i1], verts_next[i1]
                va2, vb2 = verts[i2], verts_next[i2]
                a = (va0[0] * one_m_t + vb0[0] * interp_t, va0[1] * one_m_t + vb0[1] * interp_t, va0[2] * one_m_t + vb0[2] * interp_t)
                b = (va1[0] * one_m_t + vb1[0] * interp_t, va1[1] * one_m_t + vb1[1] * interp_t, va1[2] * one_m_t + vb1[2] * interp_t)
                c = (va2[0] * one_m_t + vb2[0] * interp_t, va2[1] * one_m_t + vb2[1] * interp_t, va2[2] * one_m_t + vb2[2] * interp_t)
            else:
                a, b, c = verts[i0], verts[i1], verts[i2]
            hp, u, v, w, feat = _closest_point_on_tri(p, a, b, c)
            dx, dy, dz = px - hp[0], py - hp[1], pz - hp[2]
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
                best_hp = hp
                n0, n1, n2 = normals[i0], normals[i1], normals[i2]
                hnx = n0[0] * u + n1[0] * v + n2[0] * w
                hny = n0[1] * u + n1[1] * v + n2[1] * w
                hnz = n0[2] * u + n1[2] * v + n2[2] * w
                hnl = math.sqrt(hnx * hnx + hny * hny + hnz * hnz)
                best_hn = (hnx / hnl, hny / hnl, hnz / hnl) if hnl > 1e-12 else (0.0, 0.0, 1.0)
                best_open = bool(tri_open_flags[ti])
    if best_hp is None:
        return None, None, 0.0, False
    return best_hp, best_hn, math.sqrt(best_d2), best_open


def _copy_col_meta(dst, src_col):
    dst["name"] = src_col.get("name", "")
    dst["handle"] = src_col.get("handle")
    dst["cid"] = src_col.get("cid", src_col.get("handle"))
    dst["repel_enabled"] = bool(src_col.get("repel_enabled", False))
    dst["repel_strength"] = float(src_col.get("repel_strength", 0.0))
    dst["margin_offset"] = float(src_col.get("margin_offset", 0.0))
    dst["margin_override"] = bool(src_col.get("margin_override", False))
    if "margin_value" in src_col and src_col["margin_value"] is not None:
        dst["margin_value"] = float(src_col["margin_value"])
    dst["inverted"] = bool(src_col.get("inverted", dst.get("type") in ("open_sleeve", "arc_shell")))
    dst["is_cloth_layer"] = bool(src_col.get("is_cloth_layer", False))
    return dst


def interpolate_colliders(cols_a, cols_b, t):
    """在两帧碰撞体列表间平滑插值（供 Subs 子帧步进使用，支持全部 8 种几何体与独立边距/容纳标记）。"""
    if not cols_b or t <= 1e-5:
        return cols_a or []
    if not cols_a or t >= 1.0 - 1e-5:
        return cols_b or []

    b_by_key = {}
    for cb in cols_b:
        ck = cb.get("cid", cb.get("handle"))
        if ck is not None:
            b_by_key[ck] = cb

    out = []
    for ca in cols_a:
        ck = ca.get("cid", ca.get("handle"))
        cb = b_by_key.get(ck) if ck is not None else None
        if cb is None or cb is ca or cb.get("type") != ca.get("type"):
            out.append(ca)
            continue
        ct = ca.get("type")
        if ct == "sphere":
            c_pos = v_lerp(ca["center"], cb["center"], t)
            rad = ca["radius"] + (cb["radius"] - ca["radius"]) * t
            out.append(_copy_col_meta({
                "type": "sphere",
                "center": c_pos,
                "radius": rad,
                "bb_min": (c_pos[0] - rad, c_pos[1] - rad, c_pos[2] - rad),
                "bb_max": (c_pos[0] + rad, c_pos[1] + rad, c_pos[2] + rad),
            }, ca))
        elif ct == "capsule":
            p0 = v_lerp(ca["p0"], cb["p0"], t)
            p1 = v_lerp(ca["p1"], cb["p1"], t)
            rad = ca["radius"] + (cb["radius"] - ca["radius"]) * t
            out.append(_copy_col_meta({
                "type": "capsule",
                "p0": p0,
                "p1": p1,
                "radius": rad,
                "bb_min": (min(p0[0], p1[0]) - rad, min(p0[1], p1[1]) - rad, min(p0[2], p1[2]) - rad),
                "bb_max": (max(p0[0], p1[0]) + rad, max(p0[1], p1[1]) + rad, max(p0[2], p1[2]) + rad),
            }, ca))
        elif ct in ("tapered_capsule", "open_sleeve"):
            p0 = v_lerp(ca["p0"], cb["p0"], t)
            p1 = v_lerp(ca["p1"], cb["p1"], t)
            r0 = ca["r0"] + (cb["r0"] - ca["r0"]) * t
            r1 = ca["r1"] + (cb["r1"] - ca["r1"]) * t
            rmax = max(r0, r1)
            out.append(_copy_col_meta({
                "type": ct,
                "p0": p0,
                "p1": p1,
                "r0": r0,
                "r1": r1,
                "max_radius": rmax,
                "bb_min": (min(p0[0], p1[0]) - rmax, min(p0[1], p1[1]) - rmax, min(p0[2], p1[2]) - rmax),
                "bb_max": (max(p0[0], p1[0]) + rmax, max(p0[1], p1[1]) + rmax, max(p0[2], p1[2]) + rmax),
            }, ca))
        elif ct == "arc_shell":
            p0 = v_lerp(ca["p0"], cb["p0"], t)
            p1 = v_lerp(ca["p1"], cb["p1"], t)
            r0 = ca["r0"] + (cb["r0"] - ca["r0"]) * t
            r1 = ca["r1"] + (cb["r1"] - ca["r1"]) * t
            rmax = max(r0, r1)
            ua = v_norm(v_lerp(ca["u_axis"], cb["u_axis"], t), ca["u_axis"])
            va = v_norm(v_lerp(ca["v_axis"], cb["v_axis"], t), ca["v_axis"])
            ha = ca["half_angle_rad"] + (cb["half_angle_rad"] - ca["half_angle_rad"]) * t
            out.append(_copy_col_meta({
                "type": "arc_shell",
                "p0": p0,
                "p1": p1,
                "r0": r0,
                "r1": r1,
                "u_axis": ua,
                "v_axis": va,
                "half_angle_rad": ha,
                "max_radius": rmax,
                "bb_min": (min(p0[0], p1[0]) - rmax, min(p0[1], p1[1]) - rmax, min(p0[2], p1[2]) - rmax),
                "bb_max": (max(p0[0], p1[0]) + rmax, max(p0[1], p1[1]) + rmax, max(p0[2], p1[2]) + rmax),
            }, ca))
        elif ct == "ellipsoid":
            c_pos = v_lerp(ca["center"], cb["center"], t)
            axes = m_slerp_approx(ca["axes"], cb["axes"], t)
            ra, rb = ca["radii"], cb["radii"]
            rx_l = ra[0] + (rb[0] - ra[0]) * t
            ry_l = ra[1] + (rb[1] - ra[1]) * t
            rz_l = ra[2] + (rb[2] - ra[2]) * t
            ux, uy, uz = axes
            ex = math.sqrt((ux[0] * rx_l) ** 2 + (uy[0] * ry_l) ** 2 + (uz[0] * rz_l) ** 2)
            ey = math.sqrt((ux[1] * rx_l) ** 2 + (uy[1] * ry_l) ** 2 + (uz[1] * rz_l) ** 2)
            ez = math.sqrt((ux[2] * rx_l) ** 2 + (uy[2] * ry_l) ** 2 + (uz[2] * rz_l) ** 2)
            out.append(_copy_col_meta({
                "type": "ellipsoid",
                "center": c_pos,
                "axes": axes,
                "radii": (rx_l, ry_l, rz_l),
                "max_radius": max(rx_l, ry_l, rz_l),
                "bb_min": (c_pos[0] - ex, c_pos[1] - ey, c_pos[2] - ez),
                "bb_max": (c_pos[0] + ex, c_pos[1] + ey, c_pos[2] + ez),
            }, ca))
        elif ct == "obb":
            c_pos = v_lerp(ca["center"], cb["center"], t)
            axes = m_slerp_approx(ca["axes"], cb["axes"], t)
            he_a, he_b = ca["half_extents"], cb["half_extents"]
            hx = he_a[0] + (he_b[0] - he_a[0]) * t
            hy = he_a[1] + (he_b[1] - he_a[1]) * t
            hz = he_a[2] + (he_b[2] - he_a[2]) * t
            ux, uy, uz = axes
            rx = abs(ux[0]) * hx + abs(uy[0]) * hy + abs(uz[0]) * hz
            ry = abs(ux[1]) * hx + abs(uy[1]) * hy + abs(uz[1]) * hz
            rz = abs(ux[2]) * hx + abs(uy[2]) * hy + abs(uz[2]) * hz
            out.append(_copy_col_meta({
                "type": "obb",
                "center": c_pos,
                "axes": axes,
                "half_extents": (hx, hy, hz),
                "max_radius": math.sqrt(hx * hx + hy * hy + hz * hz),
                "bb_min": (c_pos[0] - rx, c_pos[1] - ry, c_pos[2] - rz),
                "bb_max": (c_pos[0] + rx, c_pos[1] + ry, c_pos[2] + rz),
            }, ca))
        elif ct == "plane":
            pt = v_lerp(ca["point"], cb["point"], t)
            axes = m_slerp_approx(ca["axes"], cb["axes"], t)
            he_a = ca.get("half_extents", (50.0, 50.0))
            he_b = cb.get("half_extents", he_a)
            hx = he_a[0] + (he_b[0] - he_a[0]) * t
            hy = he_a[1] + (he_b[1] - he_a[1]) * t
            out.append(_copy_col_meta({
                "type": "plane",
                "point": pt,
                "normal": axes[2],
                "axes": axes,
                "half_extents": (hx, hy),
                "bounded": bool(ca.get("bounded", True)),
                "max_radius": max(hx, hy),
            }, ca))
        elif ct == "mesh_tri":
            can_lerp = (len(ca["verts"]) == len(cb["verts"]) and len(ca["faces"]) == len(cb["faces"]))
            if can_lerp:
                bmin_a, bmax_a = ca["bb_min"], ca["bb_max"]
                bmin_b, bmax_b = cb["bb_min"], cb["bb_max"]
                bb_shift = max(
                    abs(bmin_b[0] - bmin_a[0]), abs(bmin_b[1] - bmin_a[1]), abs(bmin_b[2] - bmin_a[2]),
                    abs(bmax_b[0] - bmax_a[0]), abs(bmax_b[1] - bmax_a[1]), abs(bmax_b[2] - bmax_a[2]),
                )
                va_list = ca["verts"]
                vb_list = cb["verts"]
                nv_l = len(va_list)
                step_v = max(1, nv_l // 32)
                for vi in range(0, nv_l, step_v):
                    pa_v = va_list[vi]
                    pb_v = vb_list[vi]
                    dv = max(abs(pb_v[0] - pa_v[0]), abs(pb_v[1] - pa_v[1]), abs(pb_v[2] - pa_v[2]))
                    if dv > bb_shift:
                        bb_shift = dv

                shallow = dict(ca)
                shallow["verts_next"] = vb_list
                shallow["normals_next"] = cb.get("normals")
                shallow["_flat_verts_next_c"] = cb.get("_flat_verts_c")
                shallow["_flat_norms_next_c"] = cb.get("_flat_norms_c")
                shallow["tri_aabbs_next"] = cb.get("tri_aabbs")
                shallow["grid_next"] = cb.get("grid")
                shallow["cell_size_next"] = cb.get("cell_size", ca.get("cell_size", 1.0))
                shallow["inv_cell_next"] = cb.get("inv_cell", ca.get("inv_cell", 1.0))
                shallow["interp_t"] = float(t)
                shallow["bb_min"] = (min(bmin_a[0], bmin_b[0]), min(bmin_a[1], bmin_b[1]), min(bmin_a[2], bmin_b[2]))
                shallow["bb_max"] = (max(bmax_a[0], bmax_b[0]), max(bmax_a[1], bmax_b[1]), max(bmax_a[2], bmax_b[2]))
                shallow["_src_cur_col"] = ca
                shallow["_src_next_col"] = cb
                shallow["_bb_shift"] = bb_shift
                if ca.get("grid") is not None and cb.get("grid") is not None and bb_shift > float(ca.get("cell_size", 1.0)) * 0.35:
                    s_grid, s_cell, s_inv = _get_or_build_swept_grid(ca, cb, bb_shift)
                    shallow["swept_grid"] = s_grid
                    shallow["swept_cell_size"] = s_cell
                    shallow["swept_inv_cell"] = s_inv
                else:
                    shallow["swept_grid"] = None
                out.append(shallow)
            else:
                out.append(cb if t >= 0.5 else ca)
        else:
            out.append(cb if t >= 0.5 else ca)
    return out


def auto_find_skin_meshes_for_session(session):
    """无需解冻或手选模型：根据当前绑定的飘带骨骼链，自动在场景里找出受其 Skin 蒙皮驱动的模型。"""
    from pymxs import runtime as rt

    if session is None or not session.is_valid():
        return []
    if not _ensure_mxs_mesh_helpers():
        return []
    handles = []
    for ch in session.chains:
        for nd in ch.nodes:
            if is_valid_node(nd):
                handles.append(int(nd.inode.handle))
    if not handles:
        return []
    try:
        res = rt.g_pd_find_skin_meshes_for_bones(rt.Array(*handles))
        return [nd for nd in list(res) if is_valid_node(nd)] if res is not None else []
    except Exception:
        return []


def _read_skin_mesh_table(mesh_node):
    """单次读取蒙皮模型的完整骨骼/权重/三角面表，供多层衣摆队列多轮子网切片 O(1) 复用，彻底消除重复打开 Modify 面板的几十秒卡顿。"""
    from pymxs import runtime as rt

    if not is_valid_node(mesh_node) or not _ensure_mxs_mesh_helpers():
        return None
    if not hasattr(rt, "g_pd_dump_skin_table"):
        return None
    try:
        with safe_redraw_off():
            res = rt.g_pd_dump_skin_table(mesh_node)
    except Exception:
        return None
    if res is None or len(res) < 12 or not bool(res[0]):
        return None
    return {
        "orig_nv": int(res[1]),
        "orig_nf": int(res[2]),
        "max_bid": int(res[3]),
        "bone_ids": [int(x) for x in list(res[4])],
        "bone_handles": [int(x) for x in list(res[5])],
        "bone_parent_handles": [int(x) for x in list(res[6])],
        "bone_names": [str(x) for x in list(res[7])],
        "v_counts": [int(x) for x in list(res[8])],
        "w_bids": [int(x) for x in list(res[9])],
        "w_vals": [float(x) for x in list(res[10])],
        "faces_flat": [int(x) for x in list(res[11])],
    }


def _slice_submesh_from_skin_table(
    table,
    eff_handles_set,
    target_names_set,
    weight_thresh,
    excl_bone_set,
    min_face_verts,
):
    """在纯 Python 内存里按骨骼权重切片局部三角面（与 g_pd_extract_bone_driven_submesh_v2 100% 等价，耗时仅 ~15ms）。"""
    orig_nv = table["orig_nv"]
    orig_nf = table["orig_nf"]
    max_bid = table["max_bid"]
    bone_ids = table["bone_ids"]
    bone_handles = table["bone_handles"]
    bone_parent_handles = table["bone_parent_handles"]
    bone_names = table["bone_names"]
    has_excl = bool(excl_bone_set)

    bid_is_target = [False] * (max_bid + 1)
    bid_is_excl = [False] * (max_bid + 1)
    matched_b = 0
    for li in range(len(bone_ids)):
        bid = bone_ids[li]
        if bid < 1 or bid > max_bid:
            continue
        bh = bone_handles[li]
        bph = bone_parent_handles[li]
        bnm = bone_names[li]
        if has_excl and bh > 0 and (bh in excl_bone_set):
            bid_is_excl[bid] = True
            continue
        hit = (
            (bh > 0 and bh in eff_handles_set)
            or (bph > 0 and bph in eff_handles_set)
            or (bool(bnm) and bnm in target_names_set)
        )
        if hit:
            bid_is_target[bid] = True
            matched_b += 1

    if matched_b == 0:
        return None, "所选骨骼未参与驱动该模型"

    v_counts = table["v_counts"]
    w_bids = table["w_bids"]
    w_vals = table["w_vals"]
    check_nv = len(v_counts)
    v_sum_w = [0.0] * (orig_nv + 1)
    v_excl_w = [0.0] * (orig_nv + 1)
    wk = 0
    for vi in range(1, check_nv + 1):
        nw = v_counts[vi - 1]
        if nw <= 0:
            continue
        sw = 0.0
        ew = 0.0
        end_k = wk + nw
        while wk < end_k:
            bid = w_bids[wk]
            if 1 <= bid <= max_bid:
                if bid_is_target[bid]:
                    sw += w_vals[wk]
                elif has_excl and bid_is_excl[bid]:
                    ew += w_vals[wk]
            wk += 1
        v_sum_w[vi] = sw
        v_excl_w[vi] = ew

    faces_flat = table["faces_flat"]

    def _run_slice(thr, req_v):
        v_hit = [False] * (orig_nv + 1)
        v_excl_dom = [False] * (orig_nv + 1)
        hit_cnt = 0
        for vi in range(1, check_nv + 1):
            sw = v_sum_w[vi]
            ew = v_excl_w[vi]
            if has_excl and ew >= 0.35:
                v_excl_dom[vi] = True
            if sw >= thr:
                if (not has_excl) or (ew < 0.15 and sw > ew):
                    v_hit[vi] = True
                    hit_cnt += 1
        if hit_cnt == 0:
            return None
        old_to_new = [0] * (orig_nv + 1)
        used_orig = []
        local_faces = []
        for fi3 in range(0, orig_nf * 3, 3):
            i1 = faces_flat[fi3]
            i2 = faces_flat[fi3 + 1]
            i3 = faces_flat[fi3 + 2]
            if i1 < 1 or i2 < 1 or i3 < 1 or i1 > orig_nv or i2 > orig_nv or i3 > orig_nv:
                continue
            if has_excl and (v_excl_dom[i1] or v_excl_dom[i2] or v_excl_dom[i3]):
                continue
            hc = (1 if v_hit[i1] else 0) + (1 if v_hit[i2] else 0) + (1 if v_hit[i3] else 0)
            if hc >= req_v:
                n1 = old_to_new[i1]
                if n1 == 0:
                    used_orig.append(i1)
                    n1 = len(used_orig)
                    old_to_new[i1] = n1
                n2 = old_to_new[i2]
                if n2 == 0:
                    used_orig.append(i2)
                    n2 = len(used_orig)
                    old_to_new[i2] = n2
                n3 = old_to_new[i3]
                if n3 == 0:
                    used_orig.append(i3)
                    n3 = len(used_orig)
                    old_to_new[i3] = n3
                local_faces.append((n1 - 1, n2 - 1, n3 - 1))
        if not local_faces or len(used_orig) < 3:
            return None
        return used_orig, local_faces

    req_v0 = 2 if int(min_face_verts) >= 2 else 1
    sliced = _run_slice(float(weight_thresh), req_v0)
    if (sliced is None or len(sliced[1]) < 4) and (float(weight_thresh) > 0.15 or req_v0 >= 2):
        sliced_fb = _run_slice(0.15, 1)
        if sliced_fb is not None:
            sliced = sliced_fb
    if sliced is None:
        return None, "所选骨骼在模型上权重过低或未提取到有效三角面"
    return (orig_nv, orig_nf, matched_b, sliced[0], sliced[1]), "ok"


def extract_bone_driven_submeshes(
    bone_nodes,
    exclude_handles=None,
    weight_thresh=0.15,
    exclude_bone_handles=None,
    min_face_verts=1,
    only_mesh_nodes=None,
    skin_table_cache=None,
):
    """从选中的骨骼（如 CS/Biped 大腿、小腿或里裙骨骼）自动穿越冻结层反查 Skin 蒙皮模型，
    只截取受这些骨骼权重影响的局部三角面子集（独立小片覆盖率 >=85% 时自动整片收录）。
    支持 exclude_bone_handles（排除外层自身骨骼权重防合并整模自撞）、min_face_verts、
    only_mesh_nodes（直指已知共享模型跳过无关模型）与 skin_table_cache（同模多层零重复切面板）。
    返回: (entries_list, err_msg)
      每条 entry: {"node": mesh_node, "submesh_spec": dict_or_None, "label": str, "sub_faces": int, "total_faces": int, "is_full": bool}
    """
    from pymxs import runtime as rt

    valid_bones = [n for n in (bone_nodes or []) if is_valid_node(n)]
    if not valid_bones:
        return [], "请先在视口选中至少一根骨骼（如 CS 大腿骨、小腿骨或里裙骨骼）。"
    if not _ensure_mxs_mesh_helpers():
        return [], "蒙皮子网格 MAXScript 辅助接口未就绪。"

    target_handles = [int(n.inode.handle) for n in valid_bones]
    target_names = [str(n.name) for n in valid_bones]
    excl = {int(h) for h in (exclude_handles or [])}
    excl_bone_hs = [int(h) for h in (exclude_bone_handles or []) if int(h) not in set(target_handles)]

    if only_mesh_nodes is not None:
        mesh_list = [nd for nd in only_mesh_nodes if is_valid_node(nd)]
    else:
        try:
            cand_meshes = rt.g_pd_find_skin_meshes_for_bones(rt.Array(*target_handles))
            mesh_list = [nd for nd in list(cand_meshes) if is_valid_node(nd)] if cand_meshes is not None else []
        except Exception as exc:
            return [], "反查骨骼蒙皮模型失败：{}".format(exc)

    if not mesh_list:
        return [], "未找到受所选骨骼 Skin 蒙皮驱动的模型。"

    filtered = [m for m in mesh_list if int(m.inode.handle) not in excl]
    if not filtered:
        return [], "所选骨骼驱动的模型均是当前正在解算的飘带自身（已自动排除防自碰）。"

    bone_tag = target_names[0] if len(target_names) == 1 else "{} 等{}骨".format(target_names[0], len(target_names))
    out_entries = []
    last_err = ""
    w_thr = max(0.02, min(0.95, float(weight_thresh)))
    req_mv = 2 if int(min_face_verts) >= 2 else 1
    has_v2 = hasattr(rt, "g_pd_extract_bone_driven_submesh_v2")
    excl_b_arr = rt.Array(*excl_bone_hs) if excl_bone_hs else rt.Array()

    # 若传入了 skin_table_cache，优先走单次 Skin 表缓存 + 纯 Python 极速切片（多层队列提速 30~50 倍）
    eff_handles_set = None
    target_names_set = set(target_names)
    excl_bone_set = set(excl_bone_hs)
    if skin_table_cache is not None:
        try:
            exp_arr = rt.g_pd_expand_driven_bone_handles(rt.Array(*target_handles), 3)
            eff_handles_set = {int(h) for h in list(exp_arr)} if exp_arr is not None else set(target_handles)
        except Exception:
            eff_handles_set = set(target_handles)

    for mnd in filtered:
        mh = int(mnd.inode.handle)
        if skin_table_cache is not None and eff_handles_set is not None:
            tbl = skin_table_cache.get(mh)
            if tbl is None and mh not in skin_table_cache:
                tbl = _read_skin_mesh_table(mnd)
                skin_table_cache[mh] = tbl
            if tbl is not None:
                sl_res, sl_msg = _slice_submesh_from_skin_table(
                    tbl, eff_handles_set, target_names_set, w_thr, excl_bone_set, req_mv
                )
                if sl_res is None:
                    last_err = sl_msg
                    continue
                orig_nv, orig_nf, matched_b, used_verts, local_faces = sl_res
                sub_nf = len(local_faces)
                cov_ratio = float(sub_nf) / float(max(1, orig_nf))
                is_full = (cov_ratio >= 0.85) and (not excl_bone_hs)
                if is_full:
                    submesh_spec = None
                    label = "{} ({} · {}面)".format(mnd.name, bone_tag, orig_nf)
                else:
                    submesh_spec = {
                        "vert_indices": used_verts,
                        "faces": local_faces,
                        "orig_nv": orig_nv,
                        "orig_nf": orig_nf,
                        "sub_nf": sub_nf,
                        "bone_handles": list(target_handles),
                        "bone_names": list(target_names),
                        "matched_bones": matched_b,
                        "bone_tag": bone_tag,
                    }
                    label = "{} ({} · {}面)".format(mnd.name, bone_tag, sub_nf)
                out_entries.append({
                    "node": mnd,
                    "submesh_spec": submesh_spec,
                    "label": label,
                    "sub_faces": sub_nf,
                    "total_faces": orig_nf,
                    "is_full": is_full,
                })
                continue

        res = None
        try:
            with safe_redraw_off():
                if has_v2 and (excl_bone_hs or req_mv >= 2):
                    res = rt.g_pd_extract_bone_driven_submesh_v2(
                        mnd,
                        rt.Array(*target_handles),
                        rt.Array(*target_names),
                        float(w_thr),
                        excl_b_arr,
                        int(req_mv),
                    )
                    # 仅当骨骼确实驱动了该模型但严格阈值面数过少时才降级重试；未参与驱动直接跳过绝不白跑二遍
                    err_s = str(res[1]) if (res is not None and len(res) >= 2 and not bool(res[0])) else ""
                    no_drive = ("未参与驱动" in err_s) or ("没有 Skin" in err_s)
                    if (not no_drive) and (res is None or len(res) < 5 or (not bool(res[0])) or int(res[4]) < 4):
                        res_fb = rt.g_pd_extract_bone_driven_submesh_v2(
                            mnd,
                            rt.Array(*target_handles),
                            rt.Array(*target_names),
                            0.15,
                            excl_b_arr,
                            1,
                        )
                        if res_fb is not None and len(res_fb) >= 2 and bool(res_fb[0]):
                            res = res_fb
                else:
                    res = rt.g_pd_extract_bone_driven_submesh(
                        mnd,
                        rt.Array(*target_handles),
                        rt.Array(*target_names),
                        float(w_thr),
                    )
        except Exception as exc:
            last_err = str(exc)
            continue
        if res is None or len(res) < 2 or not bool(res[0]):
            last_err = str(res[1]) if (res is not None and len(res) >= 2) else "提取局部蒙皮失败"
            continue

        orig_nv = int(res[1])
        orig_nf = int(res[2])
        matched_b = int(res[3])
        sub_nf = int(res[4])
        used_verts = [int(v) for v in list(res[5])]
        faces_flat = [int(x) for x in list(res[6])]
        if len(used_verts) < 3 or sub_nf < 1 or len(faces_flat) < sub_nf * 3:
            continue

        cov_ratio = float(sub_nf) / float(max(1, orig_nf))
        is_full = (cov_ratio >= 0.85) and (not excl_bone_hs)
        if is_full:
            submesh_spec = None
            label = "{} ({} · {}面)".format(mnd.name, bone_tag, orig_nf)
        else:
            local_faces = [
                (faces_flat[i] - 1, faces_flat[i + 1] - 1, faces_flat[i + 2] - 1)
                for i in range(0, sub_nf * 3, 3)
            ]
            submesh_spec = {
                "vert_indices": used_verts,
                "faces": local_faces,
                "orig_nv": orig_nv,
                "orig_nf": orig_nf,
                "sub_nf": sub_nf,
                "bone_handles": list(target_handles),
                "bone_names": list(target_names),
                "matched_bones": matched_b,
                "bone_tag": bone_tag,
            }
            label = "{} ({} · {}面)".format(mnd.name, bone_tag, sub_nf)

        out_entries.append({
            "node": mnd,
            "submesh_spec": submesh_spec,
            "label": label,
            "sub_faces": sub_nf,
            "total_faces": orig_nf,
            "is_full": is_full,
        })

    if not out_entries:
        return [], last_err or "所选骨骼未驱动任何有效蒙皮面片。"
    return out_entries, "ok"


def find_skin_mesh_candidates(nodes):
    """从所选节点（支持多选、Group 组头）中展开找到所有挂有 Skin 修改器的模型节点。"""
    from pymxs import runtime as rt

    candidates = []
    seen = set()

    def _visit(nd):
        if not is_valid_node(nd):
            return
        h = int(nd.inode.handle)
        if h in seen:
            return
        seen.add(h)
        has_skin = False
        try:
            for m in list(nd.modifiers):
                if str(rt.classOf(m)) == "Skin":
                    has_skin = True
                    break
        except Exception:
            has_skin = False
        if has_skin:
            candidates.append(nd)
        # 如果是 Group 组头，展开它的子节点
        try:
            if bool(rt.isGroupHead(nd)):
                for ch in list(nd.children):
                    _visit(ch)
        except Exception:
            pass

    for n in (nodes or []):
        _visit(n)
    return candidates


def has_skin_modifier(node):
    from pymxs import runtime as rt
    if not is_valid_node(node):
        return False
    try:
        for m in list(node.modifiers):
            if str(rt.classOf(m)) == "Skin":
                return True
    except Exception:
        pass
    return False


def extract_skinned_cloth_samples(mesh_node, session, max_samples=None, sample_mode="segment_inner", com_xy=None):
    """一次性读取飘带/裙摆模型的 Skin 蒙皮权重，抽取代表性布面点（按骨骼数自适应上限，优先保留双链间过渡顶点和外缘）。"""
    from pymxs import runtime as rt

    if not is_valid_node(mesh_node) or session is None or not session.is_valid():
        return None, "请先绑定飘带骨骼链并选中蒙皮模型。"
    if not _ensure_mxs_mesh_helpers():
        return None, "无法初始化 MAXScript 蒙皮读取辅助函数。"

    # 建立扁平骨骼表：slot (1-based) -> (chain_idx, joint_idx)
    target_handles = []
    target_names = []
    slot_to_cj = {}
    for c_idx, ch in enumerate(session.chains):
        for j_idx, nd in enumerate(ch.nodes):
            if is_valid_node(nd):
                slot_1 = len(target_handles) + 1
                target_handles.append(int(nd.inode.handle))
                target_names.append(str(nd.name))
                slot_to_cj[slot_1] = (c_idx, j_idx)

    if not target_handles:
        return None, "当前绑定链条没有有效骨骼节点。"

    res = rt.g_pd_read_skin_weights(
        mesh_node,
        rt.Array(*target_handles),
        rt.Array(*target_names),
    )
    if res is None or len(res) < 2 or not bool(res[0]):
        err = str(res[1]) if (res is not None and len(res) >= 2) else "读取 Skin 权重失败"
        return None, err

    total_verts = int(res[1])
    matched_bones = int(res[2])
    out_pos = list(res[3])
    out_counts = list(res[4])
    out_slots = list(res[5])
    out_weights = list(res[6])

    n_matched = len(out_counts)
    if n_matched == 0:
        return None, "未找到受当前飘带骨骼链影响的顶点（请确认所选模型绑定了当前飘带骨链）。"

    # 当前帧骨骼世界位置与正交标架（用于将世界顶点转换到各骨骼局部空间）
    cur_f = int(rt.currentTime.frame)
    cur_bindings = session.sample_frame_bindings(cur_f)

    candidates = []
    p_cur = 0
    inf_cur = 0
    for idx in range(n_matched):
        vx = float(out_pos[p_cur])
        vy = float(out_pos[p_cur + 1])
        vz = float(out_pos[p_cur + 2])
        p_cur += 3
        vp = (vx, vy, vz)

        cnt = int(out_counts[idx])
        raw_infs = []
        chain_weight_sums = {}
        w_sum = 0.0
        for _k in range(cnt):
            sl = int(out_slots[inf_cur])
            wv = float(out_weights[inf_cur])
            inf_cur += 1
            cj = slot_to_cj.get(sl)
            if cj is None or wv <= 1e-4:
                continue
            raw_infs.append((cj[0], cj[1], wv))
            chain_weight_sums[cj[0]] = chain_weight_sums.get(cj[0], 0.0) + wv
            w_sum += wv

        if w_sum <= 1e-4 or not raw_infs:
            continue

        # 归一化权重并计算在每个影响骨骼标架内的局部偏移 (lx, ly, lz)
        infs = []
        radial_dist = 0.0
        for c_idx, j_idx, wv in raw_infs:
            wn = wv / w_sum
            b = cur_bindings[c_idx]
            jp = b["positions"][j_idx]
            wf = b["base_world_frames"][j_idx]
            rel = v_sub(vp, jp)
            lx = v_dot(rel, wf[0])
            ly = v_dot(rel, wf[1])
            lz = v_dot(rel, wf[2])
            infs.append((c_idx, j_idx, wn, (lx, ly, lz)))
            radial_dist += wn * math.hypot(lx, ly)

        distinct_chains = len(chain_weight_sums)
        is_bridge = distinct_chains >= 2
        if is_bridge:
            # 越接近 50%/50% 双链交界优先级越高
            max_cw = max(chain_weight_sums.values()) / w_sum
            balance = max(0.0, 1.0 - abs(max_cw - 0.5) * 2.0)
            score = 10.0 + balance * 5.0 + min(2.0, radial_dist * 0.1)
        else:
            score = min(4.0, radial_dist * 0.15)

        infs.sort(key=lambda x: x[2], reverse=True)
        candidates.append((score, is_bridge, vp, infs))

    if not candidates:
        return None, "有效蒙皮顶点不足，无法构建布面采样点。"

    # 空间均匀分桶抽样：保住双链过渡点 + 宽边缘点，防止顶点扎堆
    bmin_x = min(c[2][0] for c in candidates)
    bmin_y = min(c[2][1] for c in candidates)
    bmin_z = min(c[2][2] for c in candidates)
    bmax_x = max(c[2][0] for c in candidates)
    bmax_y = max(c[2][1] for c in candidates)
    bmax_z = max(c[2][2] for c in candidates)
    diag = math.sqrt((bmax_x - bmin_x) ** 2 + (bmax_y - bmin_y) ** 2 + (bmax_z - bmin_z) ** 2)

    if str(sample_mode) == "segment_inner":
        # 方案 B：按骨段/链间桥接定额分配（取消 220 硬上限，选再多骨骼绝不稀释）+ 内侧面优先筛选（剔除外层装饰面）
        if com_xy is None:
            cx_sum, cy_sum, c_cnt = 0.0, 0.0, 0
            for ch in session.chains:
                if ch.nodes and is_valid_node(ch.nodes[0]):
                    try:
                        p0 = ch.nodes[0].transform.pos
                        cx_sum += float(p0.x); cy_sum += float(p0.y); c_cnt += 1
                    except Exception:
                        pass
            ref_com = (cx_sum / c_cnt, cy_sum / c_cnt) if c_cnt > 0 else ((bmin_x + bmax_x) * 0.5, (bmin_y + bmax_y) * 0.5)
        else:
            ref_com = (float(com_xy[0]), float(com_xy[1]))

        # 按主控骨段 (chain_idx, joint_idx) 或双链桥接对 ((c0,c1), j) 分桶，桶内优先保留更靠近身体内侧的顶点
        seg_buckets = {}
        bridge_buckets = {}
        for item in candidates:
            score, is_br, vp, infs = item
            r_com = math.hypot(vp[0] - ref_com[0], vp[1] - ref_com[1])
            inward_bonus = -r_com  # 越小（越贴近身体内侧）越优先
            if is_br and len(infs) >= 2:
                c0, j0 = infs[0][0], infs[0][1]
                c1, j1 = infs[1][0], infs[1][1]
                bkey = (min(c0, c1), max(c0, c1), min(j0, j1))
                bridge_buckets.setdefault(bkey, []).append((inward_bonus, score, item))
            elif infs:
                skey = (infs[0][0], infs[0][1])
                seg_buckets.setdefault(skey, []).append((inward_bonus, score, item))

        chosen = []
        chosen_ids = set()
        # 每对相邻链桥接骨段固定配额 3 个内侧点；每根单骨段固定配额 2 个内侧点
        for _bk, grp in sorted(bridge_buckets.items()):
            grp.sort(key=lambda x: (x[0], x[1]), reverse=True)
            # 仅从内侧前 60% 候选中均匀抽取，自动过滤外层装饰物顶点
            inner_pool = grp[:max(3, int(len(grp) * 0.60))]
            take = min(3, len(inner_pool))
            step = max(1, len(inner_pool) // max(1, take))
            for k in range(take):
                it = inner_pool[min(len(inner_pool) - 1, k * step)][2]
                if id(it) not in chosen_ids:
                    chosen_ids.add(id(it))
                    chosen.append(it)
        for _sk, grp in sorted(seg_buckets.items()):
            grp.sort(key=lambda x: (x[0], x[1]), reverse=True)
            inner_pool = grp[:max(2, int(len(grp) * 0.55))]
            take = min(2, len(inner_pool))
            step = max(1, len(inner_pool) // max(1, take))
            for k in range(take):
                it = inner_pool[min(len(inner_pool) - 1, k * step)][2]
                if id(it) not in chosen_ids:
                    chosen_ids.add(id(it))
                    chosen.append(it)
        if not chosen:
            chosen = candidates[:min(64, len(candidates))]
    else:
        candidates.sort(key=lambda item: item[0], reverse=True)
        if max_samples is None:
            total_bones = sum(len(ch.nodes) for ch in session.chains)
            limit = max(64, min(220, int(total_bones) * 4))
        else:
            limit = max(16, int(max_samples))
        if len(candidates) <= limit:
            chosen = candidates
        else:
            min_sep = max(diag / math.sqrt(float(limit) * 1.8), diag * 0.01, 1e-4)
            inv_sep = 1.0 / min_sep
            occupied = set()
            chosen = []
            # 第一轮：按优先级 + 空间去重挑点
            for item in candidates:
                if len(chosen) >= limit:
                    break
                vp = item[2]
                ck = (
                    int(math.floor((vp[0] - bmin_x) * inv_sep)),
                    int(math.floor((vp[1] - bmin_y) * inv_sep)),
                    int(math.floor((vp[2] - bmin_z) * inv_sep)),
                )
                if ck in occupied:
                    continue
                occupied.add(ck)
                chosen.append(item)
            # 第二轮：若数量还不够，按均匀步长补足
            if len(chosen) < min(limit, len(candidates)):
                chosen_ids = {id(x) for x in chosen}
                rem = [c for c in candidates if id(c) not in chosen_ids]
                need = min(limit, len(candidates)) - len(chosen)
                step = max(1.0, float(len(rem)) / float(max(1, need)))
                for k in range(need):
                    chosen.append(rem[min(len(rem) - 1, int(k * step))])

    samples = []
    bridge_cnt = 0
    for idx, (_score, is_bridge, _vp, infs) in enumerate(chosen):
        if is_bridge:
            bridge_cnt += 1
        samples.append({
            "id": ("skin", idx),
            "is_bridge": bool(is_bridge),
            "influences": infs,
        })

    info = {
        "node": mesh_node,
        "name": str(mesh_node.name),
        "handle": int(mesh_node.inode.handle),
        "total_verts": total_verts,
        "matched_verts": n_matched,
        "matched_bones": matched_bones,
        "sample_count": len(samples),
        "bridge_count": bridge_cnt,
        "samples": samples,
    }
    return info, "ok"


def build_virtual_bridge_samples(bindings_f0, start_joint=1):
    """未拾取蒙皮模型时，在相邻两条飘带链之间自动生成虚拟布面桥接点，防双链中间穿帮。"""
    num_c = len(bindings_f0) if bindings_f0 else 0
    if num_c < 2:
        return []

    # 按每条链的中段位置找相邻配对
    chain_mids = []
    avg_len = 0.0
    for b in bindings_f0:
        pts = b["positions"]
        mid_p = pts[len(pts) // 2] if pts else (0.0, 0.0, 0.0)
        chain_mids.append(mid_p)
        avg_len += sum(b["lengths"])
    avg_len = max(1.0, avg_len / float(num_c))
    max_pair_dist = avg_len * 0.95

    pairs = set()
    for i in range(num_c):
        dists = []
        for j in range(num_c):
            if i == j:
                continue
            d = v_len(v_sub(chain_mids[i], chain_mids[j]))
            if d <= max_pair_dist:
                dists.append((d, j))
        dists.sort(key=lambda x: x[0])
        for _d, j in dists[:2]:
            a, b = (i, j) if i < j else (j, i)
            pairs.add((a, b))

    samples = []
    s_idx = 0
    sj = max(0, int(start_joint))
    for ca, cb in sorted(pairs):
        ba, bb = bindings_f0[ca], bindings_f0[cb]
        na = len(ba["lengths"])
        nb = len(bb["lengths"])
        n_min = min(na, nb)
        for j in range(sj, n_min):
            pa = ba["positions"][j]
            pb = bb["positions"][j]
            wfa = ba["base_world_frames"][j]
            wfb = bb["base_world_frames"][j]
            La = ba["lengths"][j]
            Lb = bb["lengths"][j]
            # 同时覆盖每节中段 (0.5L) 与末端 (1.0L)，彻底封住相邻骨节间的纵向空隙
            for axial_u in (0.5, 1.0):
                pt_a = v_add(pa, v_scale(wfa[2], La * axial_u))
                pt_b = v_add(pb, v_scale(wfb[2], Lb * axial_u))
                gap = v_len(v_sub(pt_a, pt_b))
                fracs = (0.25, 0.5, 0.75) if gap > max(La, Lb) * 1.25 else (0.5,)
                for t in fracs:
                    vp = v_lerp(pt_a, pt_b, t)
                    rel_a = v_sub(vp, pa)
                    rel_b = v_sub(vp, pb)
                    loc_a = (v_dot(rel_a, wfa[0]), v_dot(rel_a, wfa[1]), v_dot(rel_a, wfa[2]))
                    loc_b = (v_dot(rel_b, wfb[0]), v_dot(rel_b, wfb[1]), v_dot(rel_b, wfb[2]))
                    samples.append({
                        "id": ("vbridge", s_idx),
                        "is_bridge": True,
                        "influences": [
                            (ca, j, 1.0 - t, loc_a),
                            (cb, j, t, loc_b),
                        ],
                    })
                    s_idx += 1
    return samples


def _tangent_hint(normal, prefer_dir=None):
    if prefer_dir is not None:
        proj = v_sub(prefer_dir, v_scale(normal, v_dot(prefer_dir, normal)))
        if v_len(proj) > 1e-5:
            return v_norm(proj)
    alt = (1.0, 0.0, 0.0) if abs(normal[0]) < 0.8 else (0.0, 1.0, 0.0)
    return v_norm(v_sub(alt, v_scale(normal, v_dot(alt, normal))), (1.0, 0.0, 0.0))


def _get_collider_base_margin(col, global_margin):
    """独立安全边距覆写：勾选 margin_override 时完全使用单条独立值，不随全局边距变动；未勾时兼容全局边距 + margin_offset。"""
    if col.get("margin_override", False):
        mv = col.get("margin_value")
        return float(mv) if mv is not None else float(global_margin)
    return float(global_margin) + float(col.get("margin_offset", 0.0))


def _collider_is_unbounded_aabb(col):
    """容纳(内凹)体与单向挡板/开口套筒不能被自身外包盒跳过，确保甩出腔体的点必定被拉回内部。"""
    return bool(col.get("inverted", False)) or col.get("type") in ("open_sleeve", "arc_shell", "plane")


def _collider_repel_zone(col, margin):
    rep_str = max(0.0, min(2.0, float(col.get("repel_strength", 0.0))))
    if not col.get("repel_enabled") or rep_str <= 1e-5:
        return 0.0, 0.0
    ctype = col.get("type")
    if ctype in ("sphere", "capsule"):
        base_scale = max(0.02, float(col.get("radius", 4.0)) * 0.30)
    elif ctype in ("tapered_capsule", "open_sleeve", "arc_shell"):
        base_scale = max(0.02, max(float(col.get("r0", 4.0)), float(col.get("r1", 4.0))) * 0.30)
    elif ctype == "ellipsoid":
        rad3 = col.get("radii", (4.0, 4.0, 4.0))
        base_scale = max(0.02, min(rad3) * 0.32)
    elif ctype == "obb":
        he = col.get("half_extents", (4.0, 4.0, 4.0))
        base_scale = max(0.02, min(he) * 0.35)
    else:
        base_scale = max(0.02, float(col.get("max_radius", 6.0)) * 0.20)
    zone = max(0.02, max(0.0, float(margin)) * 0.35 + base_scale * (0.25 + 0.45 * rep_str))
    return rep_str, zone


def _resolve_effective_margin(col, sample_id, base_margin, rest_clearances, fit_rest_pose, min_hard_gap):
    m = float(base_margin)
    if not fit_rest_pose or rest_clearances is None or sample_id is None:
        return m
    col_key = col.get("cid", col.get("handle"))
    d0 = rest_clearances.get((col_key, sample_id))
    if d0 is None or d0 >= m:
        return m
    if m <= 0.0:
        return float(d0)
    is_weft = isinstance(sample_id, tuple) and len(sample_id) >= 1 and sample_id[0] == "weft"
    if bool(col.get("is_cloth_layer", False)) and m > 0.0:
        if d0 <= 0.0:
            return m
        return min(m, float(d0))
    if (bool(col.get("is_submesh", False)) or is_weft) and d0 <= 0.0:
        return float(d0)
    if d0 > min_hard_gap:
        return float(d0)
    return min(m, float(min_hard_gap))


def _relax_rest_clearance(rest_clearances, col, sample_id, signed_d, m_base):
    if rest_clearances is None or sample_id is None:
        return
    key = (col.get("cid", col.get("handle")), sample_id)
    d0 = rest_clearances.get(key)
    if d0 is not None and signed_d > d0 + 1e-4:
        if bool(col.get("is_cloth_layer", False)):
            target = min(float(signed_d), float(m_base))
            next_d = d0 + (target - d0) * 0.22
            if next_d >= float(m_base) - 1e-4:
                rest_clearances.pop(key, None)
            else:
                rest_clearances[key] = float(next_d)
        else:
            if signed_d >= m_base:
                rest_clearances.pop(key, None)
            else:
                rest_clearances[key] = float(signed_d)


def _resolve_open_sheet_side(col, hp, hn, raw_signed, side_memory, sample_id, com_xy, margin):
    col_key = col.get("cid", col.get("handle"))
    mem_key = (col_key, sample_id) if (side_memory is not None and sample_id is not None) else None
    if mem_key is not None:
        cached = side_memory.get(mem_key)
        if cached is not None:
            return cached

    is_inv_col = bool(col.get("inverted", False))
    side_sign = 1.0 if raw_signed >= 0.0 else -1.0
    if bool(col.get("is_cloth_layer", False)) and not is_inv_col:
        side_sign = 1.0
    elif is_inv_col:
        if com_xy is not None:
            ox = hp[0] - float(com_xy[0])
            oy = hp[1] - float(com_xy[1])
            olen = math.hypot(ox, oy)
            if olen > 1e-3:
                dot_out = hn[0] * (ox / olen) + hn[1] * (oy / olen)
                if abs(dot_out) > 0.18:
                    side_sign = 1.0 if dot_out <= 0.0 else -1.0
    elif com_xy is not None and abs(raw_signed) < max(abs(float(margin)) * 1.5, 1.5):
        ox = hp[0] - float(com_xy[0])
        oy = hp[1] - float(com_xy[1])
        olen = math.hypot(ox, oy)
        if olen > 1e-3:
            dot_out = hn[0] * (ox / olen) + hn[1] * (oy / olen)
            if abs(dot_out) > 0.18:
                side_sign = 1.0 if dot_out >= 0.0 else -1.0
            elif abs(hn[2]) > 0.65:
                side_sign = 1.0 if hn[2] >= 0.0 else -1.0

    if mem_key is not None:
        side_memory[mem_key] = side_sign
    return side_sign


def _sdf_tapered_capsule_ext(p, p0, p1, r0, r1):
    """精确锥台胶囊 (RoundCone) 外有符号距离与外法线，三区 (球0 / 侧锥面 / 球1) 严格 C1 连续。"""
    ax, ay, az = p0
    bx, by, bz = p1
    r0 = max(1e-4, float(r0))
    r1 = max(1e-4, float(r1))
    bax, bay, baz = bx - ax, by - ay, bz - az
    l2 = bax * bax + bay * bay + baz * baz
    if l2 < EPS:
        dx, dy, dz = p[0] - ax, p[1] - ay, p[2] - az
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        n = (dx / dist, dy / dist, dz / dist) if dist > EPS else (0.0, 0.0, 1.0)
        return dist - max(r0, r1), n

    L = math.sqrt(l2)
    inv_l = 1.0 / L
    ux, uy, uz = bax * inv_l, bay * inv_l, baz * inv_l
    dr = r0 - r1

    if abs(dr) >= L - 1e-6:
        if r0 >= r1:
            dx, dy, dz = p[0] - ax, p[1] - ay, p[2] - az
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            n = (dx / dist, dy / dist, dz / dist) if dist > EPS else (0.0, 0.0, 1.0)
            return dist - r0, n
        dx, dy, dz = p[0] - bx, p[1] - by, p[2] - bz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        n = (dx / dist, dy / dist, dz / dist) if dist > EPS else (0.0, 0.0, 1.0)
        return dist - r1, n

    pax, pay, paz = p[0] - ax, p[1] - ay, p[2] - az
    h = pax * ux + pay * uy + paz * uz
    rx, ry, rz = pax - ux * h, pay - uy * h, paz - uz * h
    rho = math.sqrt(rx * rx + ry * ry + rz * rz)

    s = math.sqrt(max(0.0, l2 - dr * dr))
    cos_a = s * inv_l
    sin_a = dr * inv_l
    k = cos_a * h - sin_a * rho

    if k <= 0.0:
        dist = math.sqrt(pax * pax + pay * pay + paz * paz)
        n = (pax / dist, pay / dist, paz / dist) if dist > EPS else (-ux, -uy, -uz)
        return dist - r0, n
    if k >= s:
        pbx, pby, pbz = p[0] - bx, p[1] - by, p[2] - bz
        dist = math.sqrt(pbx * pbx + pby * pby + pbz * pbz)
        n = (pbx / dist, pby / dist, pbz / dist) if dist > EPS else (ux, uy, uz)
        return dist - r1, n

    if rho > EPS:
        ir = 1.0 / rho
        r_dir = (rx * ir, ry * ir, rz * ir)
    else:
        r_dir = _tangent_hint((ux, uy, uz))
    n = v_norm((r_dir[0] * cos_a + ux * sin_a, r_dir[1] * cos_a + uy * sin_a, r_dir[2] * cos_a + uz * sin_a), r_dir)
    sd = rho * cos_a + h * sin_a - r0
    return sd, n


def _closest_point_ellipse_2d(e0, e1, y0, y1):
    if y1 > 1e-12:
        if y0 > 1e-12:
            z0 = y0 / e0
            z1 = y1 / e1
            g = z0 * z0 + z1 * z1 - 1.0
            if abs(g) <= 1e-12:
                return y0, y1
            r0 = (e0 / e1) ** 2
            t_min = -1.0 + z1
            t_max = 0.0 if g < 0.0 else (math.hypot(r0 * z0, z1) - 1.0)
            sbar = 0.5 * (t_min + t_max)
            for _ in range(18):
                ratio0 = (r0 * z0) / (sbar + r0)
                ratio1 = z1 / (sbar + 1.0)
                fval = ratio0 * ratio0 + ratio1 * ratio1 - 1.0
                if abs(fval) <= 1e-12:
                    break
                if fval > 0.0:
                    t_min = sbar
                else:
                    t_max = sbar
                sbar = 0.5 * (t_min + t_max)
            return (r0 * y0) / (sbar + r0), y1 / (sbar + 1.0)
        return 0.0, e1
    num = e0 * y0
    den = e0 * e0 - e1 * e1
    if den > 1e-12 and num < den:
        xde0 = num / den
        return e0 * xde0, e1 * math.sqrt(max(0.0, 1.0 - xde0 * xde0))
    return e0, 0.0


def _closest_point_ellipsoid_3d(e0, e1, e2, y0, y1, y2):
    if y2 > 1e-12:
        if y1 > 1e-12:
            if y0 > 1e-12:
                z0, z1, z2 = y0 / e0, y1 / e1, y2 / e2
                g = z0 * z0 + z1 * z1 + z2 * z2 - 1.0
                if abs(g) <= 1e-12:
                    return y0, y1, y2
                r0 = (e0 / e2) ** 2
                r1 = (e1 / e2) ** 2
                t_min = -1.0 + z2
                t_max = 0.0 if g < 0.0 else (math.sqrt((r0 * z0) ** 2 + (r1 * z1) ** 2 + z2 * z2) - 1.0)
                sbar = 0.5 * (t_min + t_max)
                for _ in range(22):
                    q0 = (r0 * z0) / (sbar + r0)
                    q1 = (r1 * z1) / (sbar + r1)
                    q2 = z2 / (sbar + 1.0)
                    fval = q0 * q0 + q1 * q1 + q2 * q2 - 1.0
                    if abs(fval) <= 1e-12:
                        break
                    if fval > 0.0:
                        t_min = sbar
                    else:
                        t_max = sbar
                    sbar = 0.5 * (t_min + t_max)
                return (r0 * y0) / (sbar + r0), (r1 * y1) / (sbar + r1), y2 / (sbar + 1.0)
            x1, x2 = _closest_point_ellipse_2d(e1, e2, y1, y2)
            return 0.0, x1, x2
        if y0 > 1e-12:
            x0, x2 = _closest_point_ellipse_2d(e0, e2, y0, y2)
            return x0, 0.0, x2
        return 0.0, 0.0, e2
    den0 = e0 * e0 - e2 * e2
    den1 = e1 * e1 - e2 * e2
    if den0 > 1e-12 and den1 > 1e-12:
        xde0 = (e0 * y0) / den0
        xde1 = (e1 * y1) / den1
        discr = 1.0 - xde0 * xde0 - xde1 * xde1
        if discr > 0.0:
            return e0 * xde0, e1 * xde1, e2 * math.sqrt(discr)
    elif den0 > 1e-12 and y1 <= 1e-12:
        xde0 = (e0 * y0) / den0
        if xde0 < 1.0:
            return e0 * xde0, 0.0, e2 * math.sqrt(max(0.0, 1.0 - xde0 * xde0))
    x0, x1 = _closest_point_ellipse_2d(e0, e1, y0, y1)
    return x0, x1, 0.0


def _sdf_ellipsoid_ext(p, center, axes, radii):
    ux, uy, uz = axes
    d = v_sub(p, center)
    lx = v_dot(d, ux)
    ly = v_dot(d, uy)
    lz = v_dot(d, uz)
    ra = max(1e-4, float(radii[0]))
    rb = max(1e-4, float(radii[1]))
    rc = max(1e-4, float(radii[2]))

    items = [(ra, abs(lx), 1.0 if lx >= 0.0 else -1.0, 0),
             (rb, abs(ly), 1.0 if ly >= 0.0 else -1.0, 1),
             (rc, abs(lz), 1.0 if lz >= 0.0 else -1.0, 2)]
    items.sort(key=lambda it: it[0], reverse=True)
    e0, e1, e2 = items[0][0], items[1][0], items[2][0]
    y0, y1, y2 = items[0][1], items[1][1], items[2][1]

    cx0, cx1, cx2 = _closest_point_ellipsoid_3d(e0, e1, e2, y0, y1, y2)
    cl_loc = [0.0, 0.0, 0.0]
    cl_loc[items[0][3]] = cx0 * items[0][2]
    cl_loc[items[1][3]] = cx1 * items[1][2]
    cl_loc[items[2][3]] = cx2 * items[2][2]

    dx, dy, dz = lx - cl_loc[0], ly - cl_loc[1], lz - cl_loc[2]
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    g0 = (lx / ra) ** 2 + (ly / rb) ** 2 + (lz / rc) ** 2
    sd = dist if g0 >= 1.0 else -dist

    gx = cl_loc[0] / (ra * ra)
    gy = cl_loc[1] / (rb * rb)
    gz = cl_loc[2] / (rc * rc)
    gl = math.sqrt(gx * gx + gy * gy + gz * gz)
    if gl > EPS:
        nlx, nly, nlz = gx / gl, gy / gl, gz / gl
    else:
        nlx, nly, nlz = 0.0, 0.0, 1.0
    n_world = v_norm(
        v_add(v_add(v_scale(ux, nlx), v_scale(uy, nly)), v_scale(uz, nlz)),
        (0.0, 0.0, 1.0),
    )
    return sd, n_world


def _eval_analytic_sdf(point, col, pad=0.0):
    p = point
    ctype = col.get("type")
    inv = bool(col.get("inverted", False))

    if ctype == "sphere":
        cx, cy, cz = col["center"]
        r = float(col["radius"])
        dx, dy, dz = p[0] - cx, p[1] - cy, p[2] - cz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        n = (dx / dist, dy / dist, dz / dist) if dist > EPS else (0.0, 0.0, 1.0)
        sd = dist - r
        return (-sd, v_scale(n, -1.0)) if inv else (sd, n)

    if ctype == "capsule":
        ax, ay, az = col["p0"]
        bx, by, bz = col["p1"]
        r = float(col["radius"])
        abx, aby, abz = bx - ax, by - ay, bz - az
        ab_len2 = abx * abx + aby * aby + abz * abz
        if ab_len2 < EPS:
            qx, qy, qz = ax, ay, az
        else:
            t = max(0.0, min(1.0, ((p[0] - ax) * abx + (p[1] - ay) * aby + (p[2] - az) * abz) / ab_len2))
            qx, qy, qz = ax + abx * t, ay + aby * t, az + abz * t
        dx, dy, dz = p[0] - qx, p[1] - qy, p[2] - qz
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        n = (dx / dist, dy / dist, dz / dist) if dist > EPS else (0.0, 0.0, 1.0)
        sd = dist - r
        return (-sd, v_scale(n, -1.0)) if inv else (sd, n)

    if ctype == "tapered_capsule":
        sd, n = _sdf_tapered_capsule_ext(p, col["p0"], col["p1"], col["r0"], col["r1"])
        return (-sd, v_scale(n, -1.0)) if inv else (sd, n)

    if ctype == "ellipsoid":
        sd, n = _sdf_ellipsoid_ext(p, col["center"], col["axes"], col["radii"])
        return (-sd, v_scale(n, -1.0)) if inv else (sd, n)

    if ctype == "obb":
        c = col["center"]
        ux, uy, uz = col["axes"]
        hx, hy, hz = col["half_extents"]
        d = v_sub(p, c)
        lx, ly, lz = v_dot(d, ux), v_dot(d, uy), v_dot(d, uz)
        cx_c = max(-hx, min(hx, lx))
        cy_c = max(-hy, min(hy, ly))
        cz_c = max(-hz, min(hz, lz))
        dx, dy, dz = lx - cx_c, ly - cy_c, lz - cz_c
        out_dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if out_dist > 1e-6:
            nx_l, ny_l, nz_l = dx / out_dist, dy / out_dist, dz / out_dist
            n_world = v_norm(
                v_add(v_add(v_scale(ux, nx_l), v_scale(uy, ny_l)), v_scale(uz, nz_l)),
                (0.0, 0.0, 1.0),
            )
            sd = out_dist
        else:
            px_d = hx - abs(lx)
            py_d = hy - abs(ly)
            pz_d = hz - abs(lz)
            if px_d <= py_d and px_d <= pz_d:
                n_world = v_scale(ux, 1.0 if lx >= 0.0 else -1.0)
                sd = -px_d
            elif py_d <= px_d and py_d <= pz_d:
                n_world = v_scale(uy, 1.0 if ly >= 0.0 else -1.0)
                sd = -py_d
            else:
                n_world = v_scale(uz, 1.0 if lz >= 0.0 else -1.0)
                sd = -pz_d
        return (-sd, v_scale(n_world, -1.0)) if inv else (sd, n_world)

    if ctype == "open_sleeve":
        ax, ay, az = col["p0"]
        bx, by, bz = col["p1"]
        r0 = max(1e-4, float(col["r0"]))
        r1 = max(1e-4, float(col["r1"]))
        bax, bay, baz = bx - ax, by - ay, bz - az
        l2 = bax * bax + bay * bay + baz * baz
        if l2 < EPS:
            return None
        L = math.sqrt(l2)
        inv_l = 1.0 / L
        ux, uy, uz = bax * inv_l, bay * inv_l, baz * inv_l
        pax, pay, paz = p[0] - ax, p[1] - ay, p[2] - az
        h = pax * ux + pay * uy + paz * uz
        if h < 0.0 or h > L:
            return None
        u = h * inv_l
        r_u = r0 + (r1 - r0) * u
        rx, ry, rz = pax - ux * h, pay - uy * h, paz - uz * h
        rho = math.sqrt(rx * rx + ry * ry + rz * rz)
        if rho > EPS:
            ir = 1.0 / rho
            r_dir = (rx * ir, ry * ir, rz * ir)
        else:
            r_dir = _tangent_hint((ux, uy, uz))
        dr = r0 - r1
        hyp = math.sqrt(l2 + dr * dr)
        cos_a = L / hyp
        sin_a = dr / hyp
        n_out = v_norm(
            (r_dir[0] * cos_a + ux * sin_a, r_dir[1] * cos_a + uy * sin_a, r_dir[2] * cos_a + uz * sin_a),
            r_dir,
        )
        sd_out = (rho - r_u) * cos_a
        sleeve_inv = bool(col.get("inverted", True))
        return (-sd_out, v_scale(n_out, -1.0)) if sleeve_inv else (sd_out, n_out)

    if ctype == "arc_shell":
        ax, ay, az = col["p0"]
        bx, by, bz = col["p1"]
        r0 = max(1e-4, float(col["r0"]))
        r1 = max(1e-4, float(col["r1"]))
        bax, bay, baz = bx - ax, by - ay, bz - az
        l2 = bax * bax + bay * bay + baz * baz
        if l2 < EPS:
            return None
        L = math.sqrt(l2)
        inv_l = 1.0 / L
        ux, uy, uz = bax * inv_l, bay * inv_l, baz * inv_l
        pax, pay, paz = p[0] - ax, p[1] - ay, p[2] - az
        h = pax * ux + pay * uy + paz * uz
        if h < 0.0 or h > L:
            return None
        rx, ry, rz = pax - ux * h, pay - uy * h, paz - uz * h
        rho = math.sqrt(rx * rx + ry * ry + rz * rz)
        u_ax = col["u_axis"]
        v_ax = col["v_axis"]
        half_ang = max(0.05, min(math.pi, float(col.get("half_angle_rad", math.pi * 0.55))))
        if rho > EPS:
            ang = math.atan2(rx * v_ax[0] + ry * v_ax[1] + rz * v_ax[2], rx * u_ax[0] + ry * u_ax[1] + rz * u_ax[2])
            if abs(ang) > half_ang:
                return None
            ir = 1.0 / rho
            r_dir = (rx * ir, ry * ir, rz * ir)
        else:
            r_dir = u_ax
        u_t = h * inv_l
        r_u = r0 + (r1 - r0) * u_t
        dr = r0 - r1
        hyp = math.sqrt(l2 + dr * dr)
        cos_a = L / hyp
        sin_a = dr / hyp
        n_out = v_norm(
            (r_dir[0] * cos_a + ux * sin_a, r_dir[1] * cos_a + uy * sin_a, r_dir[2] * cos_a + uz * sin_a),
            r_dir,
        )
        sd_out = (rho - r_u) * cos_a
        arc_inv = bool(col.get("inverted", True))
        return (-sd_out, v_scale(n_out, -1.0)) if arc_inv else (sd_out, n_out)

    if ctype == "plane":
        pt = col["point"]
        n_base = col.get("normal") or col["axes"][2]
        n_eff = v_scale(n_base, -1.0) if inv else n_base
        d = v_sub(p, pt)
        sd = v_dot(d, n_eff)
        if bool(col.get("bounded", True)):
            axes = col.get("axes")
            he = col.get("half_extents")
            if axes is not None and he is not None:
                lx = v_dot(d, axes[0])
                ly = v_dot(d, axes[1])
                b_pad = max(0.0, float(pad))
                if abs(lx) > float(he[0]) + b_pad or abs(ly) > float(he[1]) + b_pad:
                    return None
                back_lim = max(float(he[0]), float(he[1]), 20.0) * 1.5
                if sd < -back_lim:
                    return None
        return sd, n_eff

    return None


def measure_point_signed_distance(point, col, ref_scale=2.5, side_memory=None, sample_id=None, com_xy=None, margin=0.5):
    p = point
    ctype = col.get("type")
    if ctype in ("sphere", "capsule", "tapered_capsule", "ellipsoid", "obb", "open_sleeve", "arc_shell", "plane"):
        res = _eval_analytic_sdf(p, col, pad=max(abs(float(margin)), 0.0))
        return res[0] if res is not None else None
    elif ctype == "mesh_tri":
        bmin, bmax = col.get("bb_min"), col.get("bb_max")
        pad = max(abs(float(margin)) * 2.5, float(ref_scale) * 0.8, 0.2)
        if bmin is not None and bmax is not None and not _point_in_aabb(p, bmin, bmax, pad):
            return None
        hp, hn, dist_hp, on_open = _query_tri_mesh_closest(p, col, pad)
        if hp is None or hn is None:
            return None
        raw_signed = v_dot(v_sub(p, hp), hn)
        is_sub = bool(col.get("is_submesh", False))
        is_cloth = bool(col.get("is_cloth_layer", False))
        side_sign = 1.0
        if bool(col.get("is_open_sheet", False)) and (not is_sub or is_cloth):
            side_sign = _resolve_open_sheet_side(col, hp, hn, raw_signed, side_memory, sample_id, com_xy, margin)
        if bool(col.get("inverted", False)):
            side_sign = -side_sign
        sd = raw_signed * side_sign
        if (bool(col.get("is_open_sheet", False)) or is_sub) and on_open and dist_hp > 1e-4 and abs(sd) / dist_hp < 0.35:
            return None
        return sd
    return None


def compute_rest_clearances(
    chain_roots,
    chain_frames,
    chain_lengths,
    colliders,
    cloth_samples=None,
    margin=0.5,
    start_joint=1,
    side_memory=None,
    com_xy=None,
    weft_pairs=None,
):
    rest_map = {}
    if not colliders:
        return rest_map
    m = float(margin)

    num_c = len(chain_frames)
    sj = max(0, int(start_joint))
    jpos_all = []
    for ci in range(num_c):
        frms = chain_frames[ci]
        lens = chain_lengths[ci]
        pts = []
        acc = chain_roots[ci]
        for j in range(len(frms)):
            pts.append(acc)
            acc = v_add(acc, v_scale(frms[j][2], lens[j]))
        jpos_all.append(pts)

        for j in range(sj, len(frms)):
            jp = pts[j]
            L = max(1e-4, lens[j])
            tip = v_add(jp, v_scale(frms[j][2], L))
            mid = ((jp[0] + tip[0]) * 0.5, (jp[1] + tip[1]) * 0.5, (jp[2] + tip[2]) * 0.5)
            for tag, pt in (("mid", mid), ("tip", tip)):
                sid = ((ci, j), tag)
                for col in colliders:
                    col_m = _get_collider_base_margin(col, m)
                    d0 = measure_point_signed_distance(
                        pt, col, ref_scale=L, side_memory=side_memory, sample_id=sid, com_xy=com_xy, margin=max(abs(col_m), abs(m))
                    )
                    if d0 is not None and d0 < col_m:
                        is_cl_c = bool(col.get("is_cloth_layer", False))
                        if d0 <= 0.0 and bool(col.get("is_open_sheet", False)) and (not bool(col.get("is_submesh", False))) and (not is_cl_c):
                            continue
                        if is_cl_c and d0 < 0.0:
                            d0 = 0.0
                        col_key = col.get("cid", col.get("handle"))
                        rest_map[(col_key, sid)] = d0

    if cloth_samples:
        for sample in cloth_samples:
            infs = sample.get("influences")
            sid = sample.get("id")
            if not infs or sid is None:
                continue
            px = py = pz = 0.0
            w_tot = 0.0
            l_acc = 0.0
            for ci, ji, wv, loc in infs:
                if ci >= num_c or ji >= len(chain_frames[ci]):
                    continue
                jp = jpos_all[ci][ji]
                wf = chain_frames[ci][ji]
                lx, ly, lz = loc
                px += wv * (jp[0] + wf[0][0] * lx + wf[1][0] * ly + wf[2][0] * lz)
                py += wv * (jp[1] + wf[0][1] * lx + wf[1][1] * ly + wf[2][1] * lz)
                pz += wv * (jp[2] + wf[0][2] * lx + wf[1][2] * ly + wf[2][2] * lz)
                w_tot += wv
                l_acc += wv * chain_lengths[ci][ji]
            if w_tot <= 1e-5:
                continue
            p_lbs = (px / w_tot, py / w_tot, pz / w_tot)
            ref_sc = max(0.01, l_acc / w_tot)
            for col in colliders:
                col_m = _get_collider_base_margin(col, m)
                d0 = measure_point_signed_distance(
                    p_lbs, col, ref_scale=ref_sc, side_memory=side_memory, sample_id=sid, com_xy=com_xy, margin=max(abs(col_m), abs(m))
                )
                if d0 is not None and d0 < col_m:
                    is_cl_c = bool(col.get("is_cloth_layer", False))
                    if d0 <= 0.0 and bool(col.get("is_open_sheet", False)) and (not bool(col.get("is_submesh", False))) and (not is_cl_c):
                        continue
                    if is_cl_c and d0 < 0.0:
                        d0 = 0.0
                    col_key = col.get("cid", col.get("handle"))
                    rest_map[(col_key, sid)] = d0

    if weft_pairs and num_c >= 2:
        tpos_all = []
        for ci in range(num_c):
            acc = chain_roots[ci]
            ct = []
            for j, L in enumerate(chain_lengths[ci]):
                acc = v_add(acc, v_scale(chain_frames[ci][j][2], L))
                ct.append(acc)
            tpos_all.append(ct)
        for pi, (ca, cb) in enumerate(weft_pairs):
            if ca < 0 or ca >= num_c or cb < 0 or cb >= num_c or ca == cb:
                continue
            n_common = min(len(chain_lengths[ca]), len(chain_lengths[cb]))
            for j in range(sj, n_common):
                pa, pb = tpos_all[ca][j], tpos_all[cb][j]
                ref_L = 0.5 * (chain_lengths[ca][j] + chain_lengths[cb][j])
                for si, t in enumerate((0.25, 0.50, 0.75)):
                    pt = v_lerp(pa, pb, t)
                    sid = ("weft", pi, j, si)
                    for col in colliders:
                        col_m = _get_collider_base_margin(col, m)
                        d0 = measure_point_signed_distance(
                            pt, col, ref_scale=ref_L, side_memory=side_memory, sample_id=sid, com_xy=com_xy, margin=max(abs(col_m), abs(m))
                        )
                        if d0 is not None and d0 < col_m:
                            is_cl_c = bool(col.get("is_cloth_layer", False))
                            if d0 <= 0.0 and bool(col.get("is_open_sheet", False)) and (not bool(col.get("is_submesh", False))) and (not is_cl_c):
                                continue
                            if is_cl_c and d0 < 0.0:
                                d0 = 0.0
                            col_key = col.get("cid", col.get("handle"))
                            rest_map[(col_key, sid)] = d0

    return rest_map


def _point_in_aabb(p, bmin, bmax, pad):
    return (
        (bmin[0] - pad) <= p[0] <= (bmax[0] + pad)
        and (bmin[1] - pad) <= p[1] <= (bmax[1] + pad)
        and (bmin[2] - pad) <= p[2] <= (bmax[2] + pad)
    )


def _segment_near_aabb(p0, p1, bmin, bmax, pad):
    if max(p0[0], p1[0]) + pad < bmin[0] or min(p0[0], p1[0]) - pad > bmax[0]:
        return False
    if max(p0[1], p1[1]) + pad < bmin[1] or min(p0[1], p1[1]) - pad > bmax[1]:
        return False
    if max(p0[2], p1[2]) + pad < bmin[2] or min(p0[2], p1[2]) - pad > bmax[2]:
        return False
    return True


def resolve_point_collision_soft(
    point,
    colliders,
    floor_enabled=False,
    floor_z=0.0,
    margin=0.5,
    softness=0.55,
    ref_scale=2.5,
    side_memory=None,
    sample_id=None,
    rest_clearances=None,
    fit_rest_pose=False,
    com_xy=None,
    allow_relax_rest=True,
    hit_meta_out=None,
):
    px, py, pz = point
    m_base = float(margin)
    m_floor = max(0.0, m_base)
    soft_val = max(0.0, min(1.0, float(softness)))

    hit_normal = None
    max_pen = 0.0
    soft_hit = False
    hit_cloth = False
    hit_non_cloth = False
    repel_vec = (0.0, 0.0, 0.0)

    if floor_enabled:
        min_z = float(floor_z) + m_floor
        fl_soft = soft_val * min(max(m_floor * 0.65, 0.01), float(ref_scale) * 0.16) if soft_val > 1e-4 else 0.0
        dz_fl = pz - min_z
        if dz_fl < -1e-9:
            pen = -dz_fl
            pz = min_z
            hit_non_cloth = True
            if pen > max_pen:
                max_pen = pen
                hit_normal = (0.0, 0.0, 1.0)
        elif fl_soft > 1e-4 and dz_fl > 1e-6 and dz_fl < fl_soft:
            u = 1.0 - dz_fl / fl_soft
            push = min((fl_soft - dz_fl) * 0.32, fl_soft * 0.22 * _smoothstep01(u) * u)
            pz += push
            soft_hit = True
            hit_non_cloth = True
            if hit_normal is None:
                hit_normal = (0.0, 0.0, 1.0)

    p = (px, py, pz)

    for col in (colliders or ()):
        is_cloth_lyr = bool(col.get("is_cloth_layer", False))
        col_m_base = _get_collider_base_margin(col, m_base)
        col_min_hard = min(col_m_base, max(0.005, float(ref_scale) * 0.008)) if col_m_base > 1e-5 else 0.0
        eff_m = _resolve_effective_margin(col, sample_id, col_m_base, rest_clearances, fit_rest_pose, col_min_hard)
        rep_str, rep_zone = _collider_repel_zone(col, eff_m)
        outer_lim = eff_m + (rep_zone if rep_str > 1e-5 else 0.0)

        col_soft = max(soft_val, 0.72) if is_cloth_lyr else soft_val
        soft_span = 0.0
        hard_d = eff_m
        soft_outer = eff_m
        if is_cloth_lyr and col_m_base >= 0.0:
            hard_d = max(0.0, eff_m * 0.45)
            if col_soft > 1e-4:
                if eff_m < col_m_base - 1e-5:
                    soft_outer = eff_m
                    soft_span = max(0.0, soft_outer - hard_d)
                else:
                    pad_out = min(max(eff_m * 1.5, 0.04), max(0.04, float(ref_scale) * 0.04)) * col_soft
                    soft_outer = eff_m + pad_out
                    soft_span = max(0.0, soft_outer - hard_d)
        elif col_soft > 1e-4:
            if eff_m > 1e-5:
                soft_span = eff_m * (col_soft * 0.52)
            else:
                soft_span = min(max(abs(eff_m) * 0.45, float(ref_scale) * 0.04, 0.02), float(ref_scale) * 0.15) * col_soft
            hard_d = eff_m - soft_span
            soft_outer = eff_m
        outer_lim = soft_outer + (rep_zone if rep_str > 1e-5 else 0.0)

        inward_depth = max(0.0, -eff_m, -hard_d)
        ctype = col.get("type")
        skip_aabb = _collider_is_unbounded_aabb(col)
        bmin = col.get("bb_min")
        bmax = col.get("bb_max")
        aabb_pad = max(0.0, outer_lim) + inward_depth + max(0.02, abs(eff_m) * 0.15, float(ref_scale) * 0.35 if ctype == "mesh_tri" else 0.0)
        has_rest_lock = bool(allow_relax_rest and fit_rest_pose and rest_clearances is not None and sample_id is not None and ((col.get("cid", col.get("handle")), sample_id) in rest_clearances))
        if (not skip_aabb) and bmin is not None and bmax is not None:
            if not _point_in_aabb(p, bmin, bmax, aabb_pad):
                if has_rest_lock and not _point_in_aabb(p, bmin, bmax, max(0.0, col_m_base) + inward_depth + max(0.02, abs(col_m_base) * 0.1)):
                    rest_clearances.pop((col.get("cid", col.get("handle")), sample_id), None)
                continue

        if ctype in ("sphere", "capsule", "tapered_capsule", "ellipsoid", "obb", "open_sleeve", "arc_shell", "plane"):
            sdf_res = _eval_analytic_sdf(p, col, pad=max(0.0, outer_lim))
            if sdf_res is None:
                continue
            signed_d, n = sdf_res
            if signed_d >= outer_lim:
                if has_rest_lock:
                    _relax_rest_clearance(rest_clearances, col, sample_id, signed_d, col_m_base)
                continue
            if has_rest_lock:
                _relax_rest_clearance(rest_clearances, col, sample_id, signed_d, col_m_base)

            if signed_d < hard_d:
                pen = hard_d - signed_d
                if not col.get("inverted", False) and ctype in ("sphere", "capsule"):
                    rad_surf = float(col.get("radius", 1.0))
                    if rad_surf + hard_d <= 0.0:
                        pen = 0.0
                if is_cloth_lyr:
                    max_step_c = max(float(ref_scale) * 0.38, abs(col_m_base) * 3.0 + 0.25)
                    if pen > max_step_c:
                        pen = max_step_c
                if pen > 1e-5:
                    p = (p[0] + n[0] * pen, p[1] + n[1] * pen, p[2] + n[2] * pen)
                    if is_cloth_lyr:
                        hit_cloth = True
                    else:
                        hit_non_cloth = True
                else:
                    pen = 0.0
                if pen > max_pen:
                    max_pen = pen
                    hit_normal = n
                if rep_str > 1e-5:
                    if ctype in ("sphere", "capsule"):
                        r_ref = max(0.05, float(col.get("radius", 4.0)))
                    elif "max_radius" in col and col["max_radius"] is not None:
                        r_ref = max(0.05, float(col["max_radius"]))
                    elif ctype == "obb" and col.get("half_extents") is not None:
                        _he = col["half_extents"]
                        r_ref = max(0.05, math.sqrt(_he[0] ** 2 + _he[1] ** 2 + _he[2] ** 2))
                    else:
                        r_ref = 4.0
                    repel_vec = v_add(repel_vec, v_scale(n, rep_str * (1.0 + min(0.8, pen / r_ref))))
            elif signed_d < soft_outer and soft_span > 1e-5:
                u = 1.0 - (signed_d - hard_d) / soft_span
                k_lim = 0.36 if is_cloth_lyr else 0.48
                k_cur = 0.26 if is_cloth_lyr else 0.38
                push = min((soft_outer - signed_d) * k_lim, soft_span * k_cur * _smoothstep01(u) * u)
                if push > 1e-5:
                    p = (p[0] + n[0] * push, p[1] + n[1] * push, p[2] + n[2] * push)
                    soft_hit = True
                    if is_cloth_lyr:
                        hit_cloth = True
                    else:
                        hit_non_cloth = True
                    if hit_normal is None:
                        hit_normal = n
            if rep_str > 1e-5 and signed_d >= hard_d and (signed_d - eff_m) < rep_zone:
                gap_r = max(0.0, signed_d - eff_m)
                prox = max(0.0, 1.0 - gap_r / max(rep_zone, 1e-4))
                repel_vec = v_add(repel_vec, v_scale(n, rep_str * prox * prox))

        elif ctype == "mesh_tri":
            is_inv_m = bool(col.get("inverted", False))
            search_pad = max(abs(col_m_base), abs(outer_lim), inward_depth) + max(0.02, float(ref_scale) * 0.25)
            hp, hn, dist_hp, on_open_edge = _query_tri_mesh_closest(p, col, search_pad, unbounded_search=is_inv_m)
            if hp is None or hn is None:
                if has_rest_lock:
                    rest_clearances.pop((col.get("cid", col.get("handle")), sample_id), None)
                continue

            to_p = v_sub(p, hp)
            raw_signed = v_dot(to_p, hn)

            is_submesh = bool(col.get("is_submesh", False))
            is_open_sheet = bool(col.get("is_open_sheet", False))
            side_sign = 1.0
            if is_open_sheet and (not is_submesh or is_cloth_lyr):
                side_sign = _resolve_open_sheet_side(col, hp, hn, raw_signed, side_memory, sample_id, com_xy, max(abs(col_m_base), abs(m_base)))
            elif is_inv_m:
                side_sign = -1.0

            eff_n = v_scale(hn, side_sign) if side_sign < 0.0 else hn
            signed_d = raw_signed * side_sign
            if has_rest_lock:
                _relax_rest_clearance(rest_clearances, col, sample_id, signed_d, col_m_base)

            back_limit = max(abs(eff_m) * 2.5 + inward_depth, float(ref_scale) * 1.6, 0.05)
            if (is_open_sheet or is_cloth_lyr) and (not is_inv_m) and signed_d < -back_limit and dist_hp > back_limit:
                continue

            edge_w = 1.0
            if on_open_edge and dist_hp > 1e-4:
                normal_ratio = abs(signed_d) / dist_hp
                if normal_ratio < 0.72 and signed_d > -(max(abs(eff_m), 0.1) * 0.6 + inward_depth):
                    edge_w = _smoothstep01((normal_ratio - 0.15) / 0.57)
                    if edge_w <= 1e-3:
                        continue

            if signed_d < hard_d:
                pen = (hard_d - signed_d) * edge_w
                if is_cloth_lyr:
                    max_step_c = max(float(ref_scale) * 0.38, abs(col_m_base) * 3.0 + 0.25)
                    if pen > max_step_c:
                        pen = max_step_c
                if pen > 1e-5:
                    p = v_add(p, v_scale(eff_n, pen))
                    if is_cloth_lyr:
                        hit_cloth = True
                    else:
                        hit_non_cloth = True
                    if pen > max_pen:
                        max_pen = pen
                        hit_normal = eff_n
                    if rep_str > 1e-5:
                        repel_vec = v_add(repel_vec, v_scale(eff_n, rep_str * edge_w))
            elif signed_d < soft_outer and soft_span > 1e-5:
                u = 1.0 - (signed_d - hard_d) / soft_span
                k_lim = 0.36 if is_cloth_lyr else 0.48
                k_cur = 0.26 if is_cloth_lyr else 0.38
                push = min((soft_outer - signed_d) * k_lim, soft_span * k_cur * _smoothstep01(u) * u) * edge_w
                if push > 1e-5:
                    p = v_add(p, v_scale(eff_n, push))
                    soft_hit = True
                    if is_cloth_lyr:
                        hit_cloth = True
                    else:
                        hit_non_cloth = True
                    if hit_normal is None:
                        hit_normal = eff_n
            if rep_str > 1e-5 and signed_d >= hard_d and (signed_d - eff_m) < rep_zone:
                gap_r = max(0.0, signed_d - eff_m)
                prox = max(0.0, 1.0 - gap_r / max(rep_zone, 1e-4))
                repel_vec = v_add(repel_vec, v_scale(eff_n, rep_str * prox * prox * edge_w))

        elif ctype == "mesh_ray":
            pad = outer_lim
            c = col["center"]
            rmgi = col.get("rmgi")
            node = col.get("node")
            handled = False
            if rmgi is not None:
                try:
                    from pymxs import runtime as rt
                    pt3 = rt.Point3(p[0], p[1], p[2])
                    hits = rmgi.closestFace(pt3)
                    if hits and int(hits) > 0:
                        idx = int(rmgi.getClosestHit())
                        hp_p3 = rmgi.getHitPos(idx)
                        hn_p3 = rmgi.getHitNormal(idx)
                        hp = (float(hp_p3.x), float(hp_p3.y), float(hp_p3.z))
                        hn = v_norm((float(hn_p3.x), float(hn_p3.y), float(hn_p3.z)), v_norm(v_sub(p, c), (0.0, 0.0, 1.0)))
                        signed_d = v_dot(v_sub(p, hp), hn)
                        if bool(col.get("inverted", False)):
                            signed_d = -signed_d
                            hn = v_scale(hn, -1.0)
                        if signed_d < hard_d:
                            pen = hard_d - signed_d
                            p = v_add(hp, v_scale(hn, hard_d))
                            if pen > max_pen:
                                max_pen = pen
                                hit_normal = hn
                            if rep_str > 1e-5:
                                repel_vec = v_add(repel_vec, v_scale(hn, rep_str))
                        elif signed_d < eff_m and soft_span > 1e-5:
                            u = 1.0 - (signed_d - hard_d) / soft_span
                            push = min((eff_m - signed_d) * 0.48, soft_span * 0.38 * _smoothstep01(u) * u)
                            p = v_add(p, v_scale(hn, push))
                            soft_hit = True
                            if hit_normal is None:
                                hit_normal = hn
                        if rep_str > 1e-5 and signed_d >= hard_d and (signed_d - eff_m) < rep_zone:
                            gap_r = max(0.0, signed_d - eff_m)
                            prox = max(0.0, 1.0 - gap_r / max(rep_zone, 1e-4))
                            repel_vec = v_add(repel_vec, v_scale(hn, rep_str * prox * prox))
                        handled = True
                except Exception:
                    handled = False

            if not handled and node is not None:
                try:
                    from pymxs import runtime as rt
                    if rt.isValidNode(node):
                        dir_v = v_sub(p, c)
                        dist_c = v_len(dir_v)
                        if dist_c > 1e-5:
                            nd = v_scale(dir_v, 1.0 / dist_c)
                            outer_start = v_add(c, v_scale(nd, col["max_radius"] + pad + 5.0))
                            ray_in = rt.Ray(
                                rt.Point3(outer_start[0], outer_start[1], outer_start[2]),
                                rt.Point3(-nd[0], -nd[1], -nd[2]),
                            )
                            hit = rt.intersectRay(node, ray_in)
                            if hit is not None:
                                hp = (float(hit.pos.x), float(hit.pos.y), float(hit.pos.z))
                                hn = v_norm((float(hit.dir.x), float(hit.dir.y), float(hit.dir.z)), nd)
                                if v_dot(hn, nd) < 0.0:
                                    hn = v_scale(hn, -1.0)
                                surf_dist = v_len(v_sub(hp, c))
                                signed_d = dist_c - surf_dist
                                if bool(col.get("inverted", False)):
                                    signed_d = -signed_d
                                    hn = v_scale(hn, -1.0)
                                if signed_d < hard_d:
                                    pen = hard_d - signed_d
                                    p = v_add(hp, v_scale(hn, hard_d))
                                    if pen > max_pen:
                                        max_pen = pen
                                        hit_normal = hn
                                    if rep_str > 1e-5:
                                        repel_vec = v_add(repel_vec, v_scale(hn, rep_str))
                                elif signed_d < eff_m and soft_span > 1e-5:
                                    u = 1.0 - (signed_d - hard_d) / soft_span
                                    push = min((eff_m - signed_d) * 0.48, soft_span * 0.38 * _smoothstep01(u) * u)
                                    p = v_add(p, v_scale(hn, push))
                                    soft_hit = True
                                    if hit_normal is None:
                                        hit_normal = hn
                                if rep_str > 1e-5 and signed_d >= hard_d and (signed_d - eff_m) < rep_zone:
                                    gap_r = max(0.0, signed_d - eff_m)
                                    prox = max(0.0, 1.0 - gap_r / max(rep_zone, 1e-4))
                                    repel_vec = v_add(repel_vec, v_scale(hn, rep_str * prox * prox))
                except Exception:
                    pass

    if hit_meta_out is not None:
        hit_meta_out["hit_cloth"] = hit_cloth
        hit_meta_out["hit_non_cloth"] = hit_non_cloth
    return p, hit_normal, max_pen, soft_hit, repel_vec


def resolve_point_collision(point, colliders, floor_enabled=False, floor_z=0.0, margin=0.5):
    p, hit_normal, max_pen, _soft, _repel_vec = resolve_point_collision_soft(
        point, colliders, floor_enabled=floor_enabled, floor_z=floor_z, margin=margin, softness=0.0
    )
    return p, hit_normal, max_pen


def resolve_point_collision_ex(point, colliders, floor_enabled=False, floor_z=0.0, margin=0.5):
    p, hit_normal, max_pen, _soft, repel_vec = resolve_point_collision_soft(
        point, colliders, floor_enabled=floor_enabled, floor_z=floor_z, margin=margin, softness=0.0
    )
    return p, hit_normal, max_pen, repel_vec


def _project_tip_on_floor_sphere(
    joint_pos,
    tip_pos,
    length,
    min_z,
    side_hint=None,
    floor_spread=True,
    outward_dir=None,
):
    if tip_pos[2] >= min_z:
        return tip_pos, False
    dz = max(-length, min(length, min_z - joint_pos[2]))
    r_horiz = math.sqrt(max(0.0, length * length - dz * dz))
    dx = tip_pos[0] - joint_pos[0]
    dy = tip_pos[1] - joint_pos[1]
    h_len = math.hypot(dx, dy)

    # 道袍/汉服下蹲自动外铺：当衣摆接近垂直落向地面（或微向内弯）时，按链条朝外辐射方向自然散开，
    # 而行走向后拖曳（h_len 较大）时平滑淡出，保留自然拖地尾迹
    if floor_spread and outward_dir is not None:
        ox, oy = float(outward_dir[0]), float(outward_dir[1])
        o_len = math.hypot(ox, oy)
        if o_len > 1e-5:
            ox /= o_len
            oy /= o_len
            vert_ratio = max(0.0, 1.0 - h_len / max(float(length) * 0.58, 1e-4))
            if vert_ratio > 1e-4:
                bias = float(length) * 0.52 * vert_ratio
                dx += ox * bias
                dy += oy * bias
                h_len = math.hypot(dx, dy)

    if h_len > 1e-5:
        ux, uy = dx / h_len, dy / h_len
    else:
        t_dir = _tangent_hint((0.0, 0.0, 1.0), outward_dir if (floor_spread and outward_dir is not None) else side_hint)
        ux, uy = t_dir[0], t_dir[1]
    return (joint_pos[0] + ux * r_horiz, joint_pos[1] + uy * r_horiz, joint_pos[2] + dz), True


def resolve_segment_collision_ex(
    joint_pos,
    tip_pos,
    length,
    vel,
    colliders,
    floor_enabled=False,
    floor_z=0.0,
    margin=0.5,
    friction=0.25,
    side_hint=None,
    softness=0.55,
    side_memory=None,
    seg_id=None,
    floor_layer_offset=0.0,
    floor_spread=True,
    outward_dir=None,
    rest_clearances=None,
    fit_rest_pose=False,
    com_xy=None,
    allow_relax_rest=True,
):
    """所见即所得保骨长线段碰撞投影（壳内 C1 软缓冲 + 紧贴初始不炸开 + 光滑切向滑移 + 拖地外铺分层），返回 (cur_tip, cur_vel, collided, push_vec)。"""
    if not floor_enabled and not colliders:
        return tip_pos, vel, False, (0.0, 0.0, 0.0)

    orig_tip = tip_pos
    cur_tip = tip_pos
    cur_vel = vel
    collided = False
    m = float(margin)
    m_floor = max(0.0, m)
    soft_val = max(0.0, min(1.0, float(softness)))
    fl_soft = soft_val * min(max(m_floor * 0.65, 0.01), float(length) * 0.16) if soft_val > 1e-4 else 0.0
    eff_floor_z = float(floor_z) + float(floor_layer_offset)
    min_z = eff_floor_z + m_floor
    repel_applied = False
    hit_hard_floor = False
    # 柔和切向贴滑：不粗暴清空切向速度
    damp_t = max(0.15, 1.0 - max(0.0, min(1.0, float(friction))) * 0.42)

    near_cols = []
    if colliders:
        for col in colliders:
            if _collider_is_unbounded_aabb(col):
                near_cols.append(col)
                continue
            col_m_eff = _get_collider_base_margin(col, m)
            _rs, rz = _collider_repel_zone(col, col_m_eff)
            seg_pad = max(0.0, col_m_eff) + max(0.0, -col_m_eff) + rz + max(0.02, float(length) * 0.25)
            bmin = col.get("bb_min")
            bmax = col.get("bb_max")
            if bmin is None or bmax is None or _segment_near_aabb(joint_pos, cur_tip, bmin, bmax, seg_pad):
                near_cols.append(col)

    if not near_cols and (not floor_enabled or cur_tip[2] >= min_z + fl_soft):
        return tip_pos, vel, False, (0.0, 0.0, 0.0)

    mid_id = (seg_id, "mid") if seg_id is not None else None
    tip_id = (seg_id, "tip") if seg_id is not None else None
    slide_pref = vel if v_len(vel) > 1e-4 else side_hint

    max_passes = 3 if near_cols else 1
    for _pass in range(max_passes):
        pass_hit = False

        if near_cols:
            mid = (
                (joint_pos[0] + cur_tip[0]) * 0.5,
                (joint_pos[1] + cur_tip[1]) * 0.5,
                (joint_pos[2] + cur_tip[2]) * 0.5,
            )
            meta_mid = {}
            mid_fixed, n_mid, pen_mid, soft_mid, rep_mid = resolve_point_collision_soft(
                mid,
                near_cols,
                floor_enabled=False,
                floor_z=floor_z,
                margin=(m * 0.92 if m > 0.0 else m),
                softness=soft_val,
                ref_scale=length,
                side_memory=side_memory,
                sample_id=mid_id,
                rest_clearances=rest_clearances,
                fit_rest_pose=fit_rest_pose,
                com_xy=com_xy,
                allow_relax_rest=allow_relax_rest,
                hit_meta_out=meta_mid,
            )
            if (n_mid is not None and pen_mid > 1e-5) or soft_mid:
                pass_hit = True
                mid_delta = v_sub(mid_fixed, mid)
                mid_gain = 1.15 if (meta_mid.get("hit_cloth") and not meta_mid.get("hit_non_cloth")) else 1.35
                cur_tip = v_add(cur_tip, v_scale(mid_delta, mid_gain))

            meta_tip = {}
            tip_fixed, n_tip, pen_tip, soft_tip, rep_tip = resolve_point_collision_soft(
                cur_tip,
                near_cols,
                floor_enabled=False,
                floor_z=floor_z,
                margin=m,
                softness=soft_val,
                ref_scale=length,
                side_memory=side_memory,
                sample_id=tip_id,
                rest_clearances=rest_clearances,
                fit_rest_pose=fit_rest_pose,
                com_xy=com_xy,
                allow_relax_rest=allow_relax_rest,
                hit_meta_out=meta_tip,
            )
            if n_tip is not None and pen_tip > 1e-5:
                pass_hit = True
                seg_n = v_norm(v_sub(tip_fixed, joint_pos), (0.0, 0.0, -1.0))
                abs_dot = abs(v_dot(seg_n, n_tip))
                if abs_dot > 0.78:
                    head_on = _smoothstep01((abs_dot - 0.78) / 0.22)
                    t_slide = _tangent_hint(n_tip, slide_pref)
                    slide_gain = 0.35 if (meta_tip.get("hit_cloth") and not meta_tip.get("hit_non_cloth")) else 0.65
                    slide_amt = head_on * min(pen_tip * slide_gain + length * 0.02, length * 0.08)
                    tip_fixed = v_add(tip_fixed, v_scale(t_slide, slide_amt))
                cur_tip = tip_fixed
                vn = v_dot(cur_vel, n_tip)
                if vn < 0.0:
                    cur_vel = v_sub(cur_vel, v_scale(n_tip, vn))
                cur_vel = v_scale(cur_vel, damp_t)
            elif soft_tip:
                pass_hit = True
                cur_tip = tip_fixed
                if n_tip is not None:
                    vn = v_dot(cur_vel, n_tip)
                    if vn < 0.0:
                        cur_vel = v_sub(cur_vel, v_scale(n_tip, vn * 0.45))

            if not repel_applied:
                rep_total = v_add(v_scale(rep_mid, 0.5), rep_tip)
                rep_mag = v_len(rep_total)
                if rep_mag > 1e-5:
                    repel_applied = True
                    pass_hit = True
                    rep_dir = v_scale(rep_total, 1.0 / rep_mag)
                    clamped_mag = min(2.0, rep_mag)
                    push_dist = min(length * 0.22, clamped_mag * max(0.01, length * 0.11))
                    vel_kick = min(length * 0.25, clamped_mag * max(0.01, length * 0.09))
                    cur_tip = v_add(cur_tip, v_scale(rep_dir, push_dist))
                    cur_vel = v_add(cur_vel, v_scale(rep_dir, vel_kick))

            seg_dir = v_norm(v_sub(cur_tip, joint_pos), (0.0, 0.0, 1.0))
            cur_tip = v_add(joint_pos, v_scale(seg_dir, length))

        if floor_enabled:
            if cur_tip[2] < min_z - 1e-9:
                cur_tip, f_hit = _project_tip_on_floor_sphere(
                    joint_pos, cur_tip, length, min_z,
                    side_hint=side_hint, floor_spread=floor_spread, outward_dir=outward_dir,
                )
                if f_hit:
                    pass_hit = True
                    hit_hard_floor = True
                    if cur_vel[2] < 0.0:
                        cur_vel = (cur_vel[0], cur_vel[1], 0.0)
                    cur_vel = v_scale(cur_vel, damp_t)
            elif (not hit_hard_floor) and fl_soft > 1e-4 and cur_tip[2] >= min_z + 1e-9 and cur_tip[2] < min_z + fl_soft:
                dz_fl = cur_tip[2] - min_z
                u = 1.0 - dz_fl / fl_soft
                push_z = min((fl_soft - dz_fl) * 0.30, fl_soft * 0.20 * _smoothstep01(u) * u)
                if push_z > 1e-5:
                    cur_tip, _ = _project_tip_on_floor_sphere(
                        joint_pos, cur_tip, length, cur_tip[2] + push_z,
                        side_hint=side_hint, floor_spread=floor_spread, outward_dir=outward_dir,
                    )
                    pass_hit = True

        if pass_hit:
            collided = True
        else:
            break

    push_vec = v_sub(cur_tip, orig_tip) if collided else (0.0, 0.0, 0.0)
    return cur_tip, cur_vel, collided, push_vec


def resolve_segment_collision(
    joint_pos,
    tip_pos,
    length,
    vel,
    colliders,
    floor_enabled=False,
    floor_z=0.0,
    margin=0.5,
    friction=0.25,
    side_hint=None,
    softness=0.55,
    side_memory=None,
    seg_id=None,
    floor_layer_offset=0.0,
    floor_spread=True,
    outward_dir=None,
    rest_clearances=None,
    fit_rest_pose=False,
    com_xy=None,
):
    cur_tip, cur_vel, collided, _push = resolve_segment_collision_ex(
        joint_pos, tip_pos, length, vel, colliders,
        floor_enabled=floor_enabled, floor_z=floor_z, margin=margin,
        friction=friction, side_hint=side_hint,
        softness=softness, side_memory=side_memory, seg_id=seg_id,
        floor_layer_offset=floor_layer_offset, floor_spread=floor_spread, outward_dir=outward_dir,
        rest_clearances=rest_clearances, fit_rest_pose=fit_rest_pose, com_xy=com_xy,
    )
    return cur_tip, cur_vel, collided


def resolve_cloth_samples_on_chains(
    chain_frames,
    chain_roots,
    chain_lengths,
    cloth_samples,
    colliders,
    floor_enabled=False,
    floor_z=0.0,
    margin=0.5,
    softness=0.55,
    start_joint=1,
    side_memory=None,
    passes=3,
    floor_layer_offset=0.0,
    floor_spread=True,
    outward_dirs=None,
    rest_clearances=None,
    fit_rest_pose=False,
    com_xy=None,
    allow_relax_rest=True,
    native_scene=None,
):
    """在单子步内联合求解蒙皮布面采样点 / 双链桥接点碰撞（v2.2 升级：整链 AABB 粗筛 + 紧贴初始不炸开 + 相邻骨节折角软保护）。
    原地更新 chain_frames，返回 (updated_chain_frames, any_hit, touched_joints_set)。
    """
    if not cloth_samples or (not colliders and not floor_enabled):
        return chain_frames, False, set()

    num_c = len(chain_frames)
    if num_c == 0:
        return chain_frames, False, set()

    sj = max(0, int(start_joint))
    any_hit = False
    touched = set()
    n_passes = max(1, int(passes))
    m_val = float(margin)
    m_floor_val = max(0.0, m_val)
    eff_floor_z_all = float(floor_z) + float(floor_layer_offset)

    # 预先算出每个碰撞体的外扩 AABB（供整链粗筛用，直接跳过远离碰撞体的链）
    col_boxes = []
    for col in (colliders or ()):
        bmin, bmax = col.get("bb_min"), col.get("bb_max")
        if (not _collider_is_unbounded_aabb(col)) and bmin is not None and bmax is not None:
            col_m_eff = _get_collider_base_margin(col, m_val)
            _rs, rz = _collider_repel_zone(col, col_m_eff)
            pad = max(0.0, col_m_eff) + max(0.0, -col_m_eff) + rz
            col_boxes.append((col, bmin[0] - pad, bmin[1] - pad, bmin[2] - pad, bmax[0] + pad, bmax[1] + pad, bmax[2] + pad))
        else:
            col_boxes.append((col, -1e9, -1e9, -1e9, 1e9, 1e9, 1e9))

    for p_idx in range(n_passes):
        # 1. 计算当前所有骨节世界起点及每条链的整体 AABB
        jpos = []
        chain_active = [False] * num_c
        chain_near_cols = [[] for _ in range(num_c)]
        for c_idx in range(num_c):
            frms = chain_frames[c_idx]
            lens = chain_lengths[c_idx]
            pts = []
            acc = chain_roots[c_idx]
            x0 = x1 = acc[0]
            y0 = y1 = acc[1]
            z0 = z1 = acc[2]
            max_l = 0.0
            for j in range(len(frms)):
                pts.append(acc)
                L = lens[j]
                if L > max_l:
                    max_l = L
                acc = v_add(acc, v_scale(frms[j][2], L))
                if acc[0] < x0: x0 = acc[0]
                elif acc[0] > x1: x1 = acc[0]
                if acc[1] < y0: y0 = acc[1]
                elif acc[1] > y1: y1 = acc[1]
                if acc[2] < z0: z0 = acc[2]
                elif acc[2] > z1: z1 = acc[2]
            jpos.append(pts)
            # 给链包围盒留出布面横向宽度余量（约 1.8 * max_l）
            c_pad = max(0.05, max_l * 1.8)
            cx0, cy0, cz0 = x0 - c_pad, y0 - c_pad, z0 - c_pad
            cx1, cy1, cz1 = x1 + c_pad, y1 + c_pad, z1 + c_pad
            c_cols = []
            for col, bx0, by0, bz0, bx1, by1, bz1 in col_boxes:
                if cx1 >= bx0 and cx0 <= bx1 and cy1 >= by0 and cy0 <= by1 and cz1 >= bz0 and cz0 <= bz1:
                    c_cols.append(col)
            chain_near_cols[c_idx] = c_cols
            if c_cols or (floor_enabled and cz0 <= eff_floor_z_all + m_floor_val * 2.0):
                chain_active[c_idx] = True

        if not any(chain_active):
            break

        # 2. 累加每个可动骨节的平滑防穿位移（若 C++17 BVH 场景就绪，一次性批量求解提速 30~80 倍）
        tip_acc = [[(0.0, 0.0, 0.0) for _ in range(len(chain_frames[c]))] for c in range(num_c)]
        w_acc = [[0.0 for _ in range(len(chain_frames[c]))] for c in range(num_c)]
        max_mag = [[0.0 for _ in range(len(chain_frames[c]))] for c in range(num_c)]
        pass_hit = False

        active_items = []
        for sample in cloth_samples:
            infs = sample.get("influences")
            if not infs:
                continue
            any_c_act = False
            first_ci = -1
            multi_c = False
            for ci, _ji, _wv, _loc in infs:
                if ci < num_c:
                    if chain_active[ci]:
                        any_c_act = True
                    if first_ci < 0:
                        first_ci = ci
                    elif ci != first_ci:
                        multi_c = True
            if not any_c_act:
                continue

            px = py = pz = 0.0
            w_tot = 0.0
            l_acc = 0.0
            for ci, ji, wv, loc in infs:
                if ci >= num_c or ji >= len(chain_frames[ci]):
                    continue
                jp = jpos[ci][ji]
                wf = chain_frames[ci][ji]
                lx, ly, lz = loc
                px += wv * (jp[0] + wf[0][0] * lx + wf[1][0] * ly + wf[2][0] * lz)
                py += wv * (jp[1] + wf[0][1] * lx + wf[1][1] * ly + wf[2][1] * lz)
                pz += wv * (jp[2] + wf[0][2] * lx + wf[1][2] * ly + wf[2][2] * lz)
                w_tot += wv
                l_acc += wv * chain_lengths[ci][ji]
            if w_tot <= 1e-5:
                continue
            p_lbs = (px / w_tot, py / w_tot, pz / w_tot)
            ref_sc = max(0.01, l_acc / w_tot)
            active_items.append((sample, infs, p_lbs, ref_sc, multi_c, first_ci))

        batch_res = None
        if active_items and native_scene is not None and getattr(native_scene, "valid", False):
            batch_res = native_scene.resolve_points_batch(
                [it[2] for it in active_items],
                [it[3] for it in active_items],
                [it[0].get("id") for it in active_items],
                floor_enabled=floor_enabled,
                floor_z=eff_floor_z_all,
                margin=m_val,
                softness=softness,
                fit_rest_pose=fit_rest_pose,
                com_xy=com_xy,
                allow_relax_rest=allow_relax_rest,
            )

        for idx_it, (sample, infs, p_lbs, ref_sc, multi_c, first_ci) in enumerate(active_items):
            if batch_res is not None:
                p_fix = batch_res[0][idx_it]
                pen = batch_res[1][idx_it]
            else:
                sample_cols = colliders if multi_c else (chain_near_cols[first_ci] if first_ci >= 0 else colliders)
                p_fix, _hit_n, pen, _soft_h, _rep = resolve_point_collision_soft(
                    p_lbs,
                    sample_cols,
                    floor_enabled=floor_enabled,
                    floor_z=eff_floor_z_all,
                    margin=m_val,
                    softness=softness,
                    ref_scale=ref_sc,
                    side_memory=side_memory,
                    sample_id=sample.get("id"),
                    rest_clearances=rest_clearances,
                    fit_rest_pose=fit_rest_pose,
                    com_xy=com_xy,
                    allow_relax_rest=allow_relax_rest,
                )
            disp = v_sub(p_fix, p_lbs)
            d_len = v_len(disp)
            if d_len <= 1e-5:
                continue

            pass_hit = True
            any_hit = True

            joint_weights = {}
            for ci, ji, wv, loc in infs:
                if ci >= num_c or ji >= len(chain_frames[ci]) or ji < sj:
                    continue
                L = max(1e-4, chain_lengths[ci][ji])
                u_z = max(0.0, min(1.0, float(loc[2]) / L))
                if ji > sj:
                    w_parent = wv * (1.0 - u_z)
                    w_self = wv * u_z
                    if w_parent > 1e-4:
                        key_p = (ci, ji - 1)
                        joint_weights[key_p] = joint_weights.get(key_p, 0.0) + w_parent
                    if w_self > 1e-4:
                        key_s = (ci, ji)
                        joint_weights[key_s] = joint_weights.get(key_s, 0.0) + w_self
                else:
                    w_self = wv * u_z
                    if w_self > 1e-4:
                        key_s = (ci, ji)
                        joint_weights[key_s] = joint_weights.get(key_s, 0.0) + w_self

            if not joint_weights:
                continue

            w_sum_e = sum(joint_weights.values())
            if w_sum_e <= 1e-5:
                continue
            norm_jw = {k: (v / w_sum_e) for k, v in joint_weights.items()}
            denom_sq = sum(v * v for v in norm_jw.values())
            if denom_sq <= 1e-6:
                continue

            gain = 1.0 if pen > 1e-5 else 0.72
            for (ci, ji), wn in norm_jw.items():
                pbd_scale = min(1.35, (wn / denom_sq)) * gain
                t_disp = v_scale(disp, pbd_scale)
                t_mag = v_len(t_disp)
                eff_w = wn * (1.5 if pen > 1e-5 else 0.65)
                tip_acc[ci][ji] = v_add(tip_acc[ci][ji], v_scale(t_disp, eff_w))
                w_acc[ci][ji] += eff_w
                if t_mag > max_mag[ci][ji]:
                    max_mag[ci][ji] = t_mag

        if not pass_hit:
            break

        relax = 0.85 if (p_idx < n_passes - 1) else 1.0
        eff_floor_min_z = eff_floor_z_all + m_floor_val * 0.65
        pass_max_disp = 0.0
        max_kink_cos = -0.5736  # ~125° 相邻骨节最大安全折角，防极端猛蹲打结
        for ci in range(num_c):
            frms = chain_frames[ci]
            lens = chain_lengths[ci]
            out_d = outward_dirs[ci] if (outward_dirs is not None and ci < len(outward_dirs)) else None
            jp = chain_roots[ci]
            for ji in range(len(frms)):
                L = max(1e-4, lens[ji])
                if ji >= sj:
                    wa = w_acc[ci][ji]
                    if wa > 1e-5:
                        avg_d = v_scale(tip_acc[ci][ji], 1.0 / wa)
                        avg_len = v_len(avg_d)
                        if avg_len > 1e-5:
                            target_len = min(L * 0.62, max_mag[ci][ji] * 0.88 + avg_len * 0.12) * relax
                            if target_len > pass_max_disp:
                                pass_max_disp = target_len
                            final_d = v_scale(avg_d, target_len / avg_len)
                            old_dir = frms[ji][2]
                            new_dir = v_norm(v_add(v_scale(old_dir, L), final_d), old_dir)
                            # 相邻骨节折角软保护：防止极端挤压时反折超过 125° 拧麻花
                            if ji > 0:
                                p_dir = frms[ji - 1][2]
                                c_bend = v_dot(p_dir, new_dir)
                                if c_bend < max_kink_cos:
                                    perp = v_sub(new_dir, v_scale(p_dir, c_bend))
                                    perp_n = v_norm(perp, frms[ji][0])
                                    sin_lim = math.sqrt(max(0.0, 1.0 - max_kink_cos * max_kink_cos))
                                    new_dir = v_norm(v_add(v_scale(p_dir, max_kink_cos), v_scale(perp_n, sin_lim)), old_dir)
                            rot_d = m_min_rotation(old_dir, new_dir)
                            frms[ji] = m_orthonormalize_frame(vm_mul(frms[ji][0], rot_d), new_dir)
                            touched.add((ci, ji))
                    if floor_enabled:
                        cur_dir = frms[ji][2]
                        cur_tip = v_add(jp, v_scale(cur_dir, L))
                        if cur_tip[2] < eff_floor_min_z:
                            clamped_tip, f_hit = _project_tip_on_floor_sphere(
                                jp,
                                cur_tip,
                                L,
                                eff_floor_min_z,
                                side_hint=frms[ji][0],
                                floor_spread=floor_spread,
                                outward_dir=out_d,
                            )
                            if f_hit:
                                new_dir = v_norm(v_sub(clamped_tip, jp), cur_dir)
                                rot_f = m_min_rotation(cur_dir, new_dir)
                                frms[ji] = m_orthonormalize_frame(vm_mul(frms[ji][0], rot_f), new_dir)
                                touched.add((ci, ji))
                jp = v_add(jp, v_scale(frms[ji][2], L))
        if pass_max_disp < max(1e-4, abs(m_val) * 0.05):
            break

    return chain_frames, any_hit, touched


def _build_rmgi_for_node(node):
    try:
        from pymxs import runtime as rt
        rmgi = rt.RayMeshGridIntersect()
        rmgi.Initialize(10)
        rmgi.addNode(node)
        rmgi.buildGrid()
        return rmgi
    except Exception:
        return None


def _extract_mesh_tri_collider(
    node,
    decimate_limit=0,
    decimate_plan=None,
    submesh_spec=None,
    smooth_normals_iters=0,
    cloth_layer_filter=None,
):
    """通过原生 MAXScript 一次性导出变形后世界网格（或仅骨骼驱动的局部蒙皮子网格）并构建平滑法线网格碰撞体。"""
    from pymxs import runtime as rt

    if not is_valid_node(node) or not _ensure_mxs_mesh_helpers():
        return None
    try:
        if isinstance(submesh_spec, dict) and submesh_spec.get("vert_indices") and submesh_spec.get("faces"):
            v_idx_arr = rt.Array(*(int(vi) for vi in submesh_spec["vert_indices"]))
            exp_nv = int(submesh_spec.get("orig_nv", 0))
            res = rt.g_pd_snapshot_submesh_verts(node, v_idx_arr, exp_nv)
            if res is None or len(res) < 3:
                return None
            v_flat = list(res[2])
            n_sub_v = len(submesh_spec["vert_indices"])
            if n_sub_v < 3 or len(v_flat) < n_sub_v * 3:
                return None
            verts = [
                (float(v_flat[i]), float(v_flat[i + 1]), float(v_flat[i + 2]))
                for i in range(0, n_sub_v * 3, 3)
            ]
            faces = submesh_spec["faces"]
            return _build_tri_mesh_collider_from_raw(
                verts,
                faces,
                name=str(submesh_spec.get("bone_tag") or node.name),
                decimate_limit=decimate_limit,
                decimate_plan=decimate_plan,
                smooth_normals_iters=smooth_normals_iters,
                cloth_layer_filter=cloth_layer_filter,
            )

        res = rt.g_pd_snapshot_mesh_flat(node)
        if res is None or len(res) < 4:
            return None
        nv = int(res[0])
        nf = int(res[1])
        v_flat = list(res[2])
        f_flat = list(res[3])
        if nv < 3 or nf < 1 or len(v_flat) < nv * 3 or len(f_flat) < nf * 3:
            return None
        verts = [
            (float(v_flat[i]), float(v_flat[i + 1]), float(v_flat[i + 2]))
            for i in range(0, nv * 3, 3)
        ]
        # 复用拓扑方案时无需重建 Python faces 列表（仅需校验面数一致）
        if (
            isinstance(decimate_plan, dict)
            and decimate_plan.get("orig_nv") == nv
            and decimate_plan.get("orig_nf") == nf
        ):
            faces = [None] * nf
        else:
            faces = [
                (int(f_flat[i]) - 1, int(f_flat[i + 1]) - 1, int(f_flat[i + 2]) - 1)
                for i in range(0, nf * 3, 3)
            ]
        return _build_tri_mesh_collider_from_raw(
            verts,
            faces,
            name=str(node.name),
            decimate_limit=decimate_limit,
            decimate_plan=decimate_plan,
            smooth_normals_iters=smooth_normals_iters,
            cloth_layer_filter=cloth_layer_filter,
        )
    except Exception:
        return None


def extract_collider_at_current_time(
    node,
    mesh_mode="auto",
    repel_cfg=None,
    use_rmgi=False,
    live_preview=False,
    decimate_plan=None,
    submesh_spec=None,
    cid=None,
    is_cloth_layer=False,
    cloth_layer_filter=None,
    smooth_normals_iters=0,
):
    from pymxs import runtime as rt

    if not is_valid_node(node):
        return None

    is_rc = isinstance(repel_cfg, dict)
    rep_en = bool(repel_cfg.get("repel_enabled", False)) if is_rc else False
    rep_st = float(repel_cfg.get("repel_strength", 0.0)) if is_rc else 0.0
    m_off = float(repel_cfg.get("margin_offset", 0.0)) if is_rc else 0.0
    m_ovr = bool(repel_cfg.get("margin_override", False)) if is_rc else False
    m_val_opt = float(repel_cfg["margin_value"]) if (is_rc and repel_cfg.get("margin_value") is not None) else None
    inv_flag = bool(repel_cfg.get("inverted", False)) if is_rc else False
    cl_flag = bool(is_cloth_layer or (is_rc and repel_cfg.get("is_cloth_layer", False)))
    s_iters = int(smooth_normals_iters) if int(smooth_normals_iters or 0) > 0 else (2 if cl_flag else 0)
    h = int(node.inode.handle)
    eff_cid = cid if cid is not None else h

    def _attach(d, default_inverted=False):
        if d is not None:
            d["handle"] = h
            d["cid"] = eff_cid
            d["repel_enabled"] = rep_en
            d["repel_strength"] = rep_st
            d["margin_offset"] = m_off
            d["margin_override"] = m_ovr
            if m_val_opt is not None:
                d["margin_value"] = m_val_opt
            if is_rc and "inverted" in repel_cfg:
                d["inverted"] = bool(repel_cfg.get("inverted", default_inverted))
            else:
                d["inverted"] = bool(default_inverted or inv_flag)
            d["is_cloth_layer"] = cl_flag
        return d

    if isinstance(submesh_spec, dict) and submesh_spec.get("vert_indices") and submesh_spec.get("faces"):
        dec_limit = PREVIEW_MESH_DECIMATE_LIMIT if live_preview else 0
        tri_col = _extract_mesh_tri_collider(
            node,
            decimate_limit=dec_limit,
            decimate_plan=decimate_plan,
            submesh_spec=submesh_spec,
            smooth_normals_iters=s_iters,
            cloth_layer_filter=cloth_layer_filter,
        )
        if tri_col is not None:
            tri_col["is_submesh"] = True
            return _attach(tri_col)

    cls_name = str(rt.classOf(node))
    node_name = str(node.name)
    rot, scales, pos = get_matrix_components(node.transform)
    sx, sy, sz = abs(scales[0]), abs(scales[1]), abs(scales[2])
    min_s = max(1e-4, min(sx, sy, sz))
    max_s = max(sx, sy, sz, 1e-4)
    avg_xy = max(1e-4, 0.5 * (sx + sy))

    if cls_name in ("Sphere", "GeoSphere"):
        try:
            raw_r = max(0.05, float(node.radius))
            is_ellip = node_name.startswith("飘带碰撞椭球_") or (max_s / min_s > 1.03)
            if is_ellip:
                rx_l = max(0.05, raw_r * sx)
                ry_l = max(0.05, raw_r * sy)
                rz_l = max(0.05, raw_r * sz)
                ux, uy, uz = rot
                ex = math.sqrt((ux[0] * rx_l) ** 2 + (uy[0] * ry_l) ** 2 + (uz[0] * rz_l) ** 2)
                ey = math.sqrt((ux[1] * rx_l) ** 2 + (uy[1] * ry_l) ** 2 + (uz[1] * rz_l) ** 2)
                ez = math.sqrt((ux[2] * rx_l) ** 2 + (uy[2] * ry_l) ** 2 + (uz[2] * rz_l) ** 2)
                return _attach({
                    "type": "ellipsoid",
                    "center": pos,
                    "axes": rot,
                    "radii": (rx_l, ry_l, rz_l),
                    "max_radius": max(rx_l, ry_l, rz_l),
                    "bb_min": (pos[0] - ex, pos[1] - ey, pos[2] - ez),
                    "bb_max": (pos[0] + ex, pos[1] + ey, pos[2] + ez),
                    "name": node_name,
                })
            rad = max(0.05, raw_r * max_s)
            bmin = (pos[0] - rad, pos[1] - rad, pos[2] - rad)
            bmax = (pos[0] + rad, pos[1] + rad, pos[2] + rad)
            return _attach({"type": "sphere", "center": pos, "radius": rad, "bb_min": bmin, "bb_max": bmax, "name": node_name})
        except Exception:
            pass

    if cls_name == "Cone":
        try:
            r_scale = max(sx, sy, 1e-4)
            r0 = max(0.05, abs(float(node.radius1)) * r_scale)
            r1 = max(0.05, abs(float(node.radius2)) * r_scale)
            h_raw = float(node.height) * sz
            z_axis = rot[2]
            p0 = pos
            p1 = v_add(pos, v_scale(z_axis, h_raw))
            rmax = max(r0, r1)
            is_sleeve = node_name.startswith("飘带容纳套筒_")
            if not is_sleeve:
                try:
                    is_sleeve = bool(rt.getUserProp(node, "piaodai_open_sleeve"))
                except Exception:
                    is_sleeve = False
            bmin = (min(p0[0], p1[0]) - rmax, min(p0[1], p1[1]) - rmax, min(p0[2], p1[2]) - rmax)
            bmax = (max(p0[0], p1[0]) + rmax, max(p0[1], p1[1]) + rmax, max(p0[2], p1[2]) + rmax)
            return _attach({
                "type": "open_sleeve" if is_sleeve else "tapered_capsule",
                "p0": p0,
                "p1": p1,
                "r0": r0,
                "r1": r1,
                "max_radius": rmax,
                "bb_min": bmin,
                "bb_max": bmax,
                "name": node_name,
            }, default_inverted=is_sleeve)
        except Exception:
            pass

    if cls_name == "Tube" or node_name.startswith("飘带弧形凹槽_"):
        try:
            r_a = max(1e-3, abs(float(node.radius1)) * avg_xy)
            r_b = max(1e-3, abs(float(node.radius2)) * avg_xy)
            r_eff = max(r_a, r_b)
            h_raw = float(node.height) * sz
            z_axis = rot[2] if h_raw >= 0.0 else v_scale(rot[2], -1.0)
            p0 = pos
            p1 = v_add(pos, v_scale(z_axis, abs(h_raw)))
            sl_on = bool(getattr(node, "slice", False))
            if sl_on:
                sf_deg = float(getattr(node, "sliceFrom", -100.0))
                st_deg = float(getattr(node, "sliceTo", 100.0))
                span_deg = (st_deg - sf_deg) % 360.0
                if span_deg < 10.0:
                    span_deg = 200.0
                mid_rad = math.radians(sf_deg + span_deg * 0.5)
                half_ang = math.radians(min(350.0, max(20.0, span_deg)) * 0.5)
            else:
                mid_rad = 0.0
                half_ang = math.pi
            c_m, s_m = math.cos(mid_rad), math.sin(mid_rad)
            u_ax = v_norm(v_add(v_scale(rot[0], c_m), v_scale(rot[1], s_m)), rot[0])
            v_ax = v_norm(v_cross(z_axis, u_ax), rot[1])
            bmin = (min(p0[0], p1[0]) - r_eff, min(p0[1], p1[1]) - r_eff, min(p0[2], p1[2]) - r_eff)
            bmax = (max(p0[0], p1[0]) + r_eff, max(p0[1], p1[1]) + r_eff, max(p0[2], p1[2]) + r_eff)
            return _attach({
                "type": "arc_shell",
                "p0": p0,
                "p1": p1,
                "r0": r_eff,
                "r1": r_eff,
                "u_axis": u_ax,
                "v_axis": v_ax,
                "half_angle_rad": half_ang,
                "max_radius": r_eff,
                "bb_min": bmin,
                "bb_max": bmax,
                "name": node_name,
            }, default_inverted=True)
        except Exception:
            pass

    if cls_name in ("Capsule", "Cylinder"):
        try:
            rad = max(0.05, float(node.radius) * max(sx, sy, 1e-4))
            h_raw = float(node.height) * sz
            z_axis = rot[2]
            if cls_name == "Capsule":
                h_type = getattr(node, "heightType", 0)
                inner_h = max(0.0, abs(h_raw) - 2.0 * rad) if h_type == 0 else abs(h_raw)
                sign = 1.0 if h_raw >= 0 else -1.0
                p0 = v_add(pos, v_scale(z_axis, sign * rad))
                p1 = v_add(p0, v_scale(z_axis, sign * inner_h))
            else:
                p0 = pos
                p1 = v_add(pos, v_scale(z_axis, h_raw))
            bmin = (min(p0[0], p1[0]) - rad, min(p0[1], p1[1]) - rad, min(p0[2], p1[2]) - rad)
            bmax = (max(p0[0], p1[0]) + rad, max(p0[1], p1[1]) + rad, max(p0[2], p1[2]) + rad)
            return _attach({"type": "capsule", "p0": p0, "p1": p1, "radius": rad, "bb_min": bmin, "bb_max": bmax, "name": node_name})
        except Exception:
            pass

    if cls_name == "Plane":
        try:
            hx = max(0.1, abs(float(node.width)) * sx * 0.5)
            hy = max(0.1, abs(float(node.length)) * sy * 0.5)
            return _attach({
                "type": "plane",
                "point": pos,
                "normal": rot[2],
                "axes": rot,
                "half_extents": (hx, hy),
                "bounded": True,
                "max_radius": max(hx, hy),
                "name": node_name,
            })
        except Exception:
            pass

    if cls_name == "Box":
        try:
            hx = max(0.05, abs(float(node.width)) * sx * 0.5)
            hy = max(0.05, abs(float(node.length)) * sy * 0.5)
            hz = max(0.05, abs(float(node.height)) * sz * 0.5)
            sign_z = 1.0 if float(node.height) >= 0 else -1.0
            center = v_add(pos, v_scale(rot[2], sign_z * hz))
            ux, uy, uz = rot
            rx = abs(ux[0]) * hx + abs(uy[0]) * hy + abs(uz[0]) * hz
            ry = abs(ux[1]) * hx + abs(uy[1]) * hy + abs(uz[1]) * hz
            rz = abs(ux[2]) * hx + abs(uy[2]) * hy + abs(uz[2]) * hz
            return _attach({
                "type": "obb",
                "center": center,
                "axes": rot,
                "half_extents": (hx, hy, hz),
                "max_radius": math.sqrt(hx * hx + hy * hy + hz * hz),
                "bb_min": (center[0] - rx, center[1] - ry, center[2] - rz),
                "bb_max": (center[0] + rx, center[1] + ry, center[2] + rz),
                "name": node_name,
            })
        except Exception:
            pass

    try:
        bmin_p = node.min
        bmax_p = node.max
        bmin = (float(bmin_p.x), float(bmin_p.y), float(bmin_p.z))
        bmax = (float(bmax_p.x), float(bmax_p.y), float(bmax_p.z))
        center = (
            (bmin[0] + bmax[0]) * 0.5,
            (bmin[1] + bmax[1]) * 0.5,
            (bmin[2] + bmax[2]) * 0.5,
        )
        ex = max(0.05, (bmax[0] - bmin[0]) * 0.5)
        ey = max(0.05, (bmax[1] - bmin[1]) * 0.5)
        ez = max(0.05, (bmax[2] - bmin[2]) * 0.5)

        is_geom = (rt.superClassOf(node) == rt.GeometryClass)
        if mesh_mode == "surface" and is_geom:
            dec_limit = PREVIEW_MESH_DECIMATE_LIMIT if live_preview else 0
            tri_col = _extract_mesh_tri_collider(
                node,
                decimate_limit=dec_limit,
                decimate_plan=decimate_plan,
                smooth_normals_iters=s_iters,
                cloth_layer_filter=cloth_layer_filter,
            )
            if tri_col is not None:
                return _attach(tri_col)
            max_r = math.sqrt(ex * ex + ey * ey + ez * ez)
            rmgi = _build_rmgi_for_node(node) if use_rmgi else None
            return _attach({
                "type": "mesh_ray",
                "node": node,
                "rmgi": rmgi,
                "center": center,
                "bb_min": bmin,
                "bb_max": bmax,
                "max_radius": max_r,
                "name": node_name,
            })

        if mesh_mode == "auto" and is_geom and not is_biped_node(node):
            dec_limit = PREVIEW_MESH_DECIMATE_LIMIT if live_preview else 0
            tri_col = _extract_mesh_tri_collider(
                node,
                decimate_limit=dec_limit,
                decimate_plan=decimate_plan,
                smooth_normals_iters=s_iters,
                cloth_layer_filter=cloth_layer_filter,
            )
            if tri_col is not None and bool(tri_col.get("is_open_sheet", False)):
                return _attach(tri_col)

        extents = [(ex, (1.0, 0.0, 0.0)), (ey, (0.0, 1.0, 0.0)), (ez, (0.0, 0.0, 1.0))]
        extents.sort(key=lambda item: item[0], reverse=True)
        maj_len, maj_axis = extents[0]
        rad = max(0.05, (extents[1][0] + extents[2][0]) * 0.5)
        half_seg = max(0.0, maj_len - rad)
        p0 = v_sub(center, v_scale(maj_axis, half_seg))
        p1 = v_add(center, v_scale(maj_axis, half_seg))
        return _attach({"type": "capsule", "p0": p0, "p1": p1, "radius": rad, "bb_min": bmin, "bb_max": bmax, "name": node_name})
    except Exception:
        return None


def sample_single_collider_over_range(
    node,
    frame_list,
    mesh_mode="auto",
    repel_cfg=None,
    use_rmgi=False,
    live_preview=False,
    submesh_spec=None,
    cid=None,
    decimate_plan=None,
    is_cloth_layer=False,
    cloth_layer_filter=None,
    smooth_normals_iters=0,
):
    """按单个碰撞体独立采样整段帧范围（v2.6.1：修复局部蒙皮面数校验并接入 C++17 多线程法线柔滑 + 里层表皮净化）。
    返回 {frame: collider_dict_or_None}。
    """
    import pymxs
    from pymxs import runtime as rt

    frames = list(frame_list)
    if not frames or not is_valid_node(node):
        return {f: None for f in frames}

    h = int(node.inode.handle)
    eff_cid = cid if cid is not None else h
    is_rc = isinstance(repel_cfg, dict)
    rep_en = bool(repel_cfg.get("repel_enabled", False)) if is_rc else False
    rep_st = float(repel_cfg.get("repel_strength", 0.0)) if is_rc else 0.0
    m_off = float(repel_cfg.get("margin_offset", 0.0)) if is_rc else 0.0
    m_ovr = bool(repel_cfg.get("margin_override", False)) if is_rc else False
    m_val_opt = float(repel_cfg["margin_value"]) if (is_rc and repel_cfg.get("margin_value") is not None) else None
    inv_flag = bool(repel_cfg.get("inverted", False)) if is_rc else False
    cl_flag = bool(is_cloth_layer or (is_rc and repel_cfg.get("is_cloth_layer", False)))
    s_iters = int(smooth_normals_iters) if int(smooth_normals_iters or 0) > 0 else (2 if cl_flag else 0)
    has_sub = isinstance(submesh_spec, dict) and bool(submesh_spec.get("vert_indices")) and bool(submesh_spec.get("faces"))

    # 1. 静态快路径检查
    is_static = False
    if len(frames) > 1 and not has_sub and not cl_flag and _ensure_mxs_mesh_helpers():
        try:
            is_static = bool(rt.g_pd_is_collider_static(node, rt.Array(*(int(f) if isinstance(f, int) else float(f) for f in frames))))
        except Exception:
            is_static = False

    if is_static or len(frames) == 1:
        with pymxs.attime(frames[0]):
            c0 = extract_collider_at_current_time(
                node,
                mesh_mode=mesh_mode,
                repel_cfg=repel_cfg,
                use_rmgi=use_rmgi,
                live_preview=live_preview,
                decimate_plan=decimate_plan,
                submesh_spec=submesh_spec,
                cid=eff_cid,
                is_cloth_layer=cl_flag,
                cloth_layer_filter=cloth_layer_filter,
                smooth_normals_iters=s_iters,
            )
        return {f: c0 for f in frames}

    # 2. 动态/蒙皮碰撞体：首帧探测类型、净化双面表皮并建立拓扑方案
    out = {}
    with pymxs.attime(frames[0]):
        c0 = extract_collider_at_current_time(
            node,
            mesh_mode=mesh_mode,
            repel_cfg=repel_cfg,
            use_rmgi=use_rmgi,
            live_preview=live_preview,
            decimate_plan=decimate_plan,
            submesh_spec=submesh_spec,
            cid=eff_cid,
            is_cloth_layer=cl_flag,
            cloth_layer_filter=cloth_layer_filter,
            smooth_normals_iters=s_iters,
        )
    out[frames[0]] = c0

    # 3. 变形网格 / 骨骼局部蒙皮极速批量跨帧导出路径（1 次 MAXScript 调用导出剩余全部帧顶点）
    if c0 is not None and c0.get("type") == "mesh_tri" and len(frames) > 1 and _ensure_mxs_mesh_helpers():
        plan = c0.get("_decimate_plan") or decimate_plan
        rem_frames = frames[1:]
        try:
            v_idx_ms = (
                rt.Array(*(int(vi) for vi in submesh_spec["vert_indices"]))
                if has_sub
                else rt.Array()
            )
            exp_nv = int(submesh_spec.get("orig_nv", 0)) if has_sub else int(plan.get("orig_nv", 0) if plan else 0)
            batch_res = rt.g_pd_batch_snapshot_mesh_verts(
                node,
                rt.Array(*(int(f) if isinstance(f, int) else float(f) for f in rem_frames)),
                v_idx_ms,
                exp_nv,
            )
            if batch_res is not None and len(batch_res) >= 4:
                b_orig_nv = int(batch_res[0])
                b_orig_nf = int(batch_res[1])
                v_per_f = int(batch_res[2])
                all_flat = list(batch_res[3])
                need_len = len(rem_frames) * v_per_f * 3
                # v2.6.1 修复：局部蒙皮应校验原整模面数 submesh_spec["orig_nf"]，不再误用子网格面数导致掉出 C++ 极速路径
                exp_nf = int(submesh_spec.get("orig_nf", 0)) if has_sub else int(plan.get("orig_nf", 0) if isinstance(plan, dict) else 0)
                topo_ok = (exp_nv <= 0 or b_orig_nv == exp_nv) and (exp_nf <= 0 or b_orig_nf == exp_nf)
                if topo_ok and v_per_f >= 3 and len(all_flat) >= need_len:
                    if has_sub:
                        faces_ref = submesh_spec["faces"]
                    elif isinstance(plan, dict) and plan.get("orig_nf"):
                        faces_ref = [None] * int(plan["orig_nf"])
                    else:
                        faces_ref = c0["faces"]
                    dec_limit = PREVIEW_MESH_DECIMATE_LIMIT if live_preview else 0
                    nm_lbl = str(submesh_spec.get("bone_tag") or node.name) if has_sub else str(node.name)
                    # v2.6.1 极速路径：整段 N 帧顶点交给 C++17 常驻线程池并行算同向焊接 + 可选拉普拉斯柔滑法线与包围盒
                    used_native_norm = False
                    try:
                        from . import native_bridge
                        if (
                            isinstance(plan, dict)
                            and plan.get("orig_nv") == int(v_per_f)
                            and native_bridge.is_native_available()
                        ):
                            groups_p = plan.get("groups")
                            nat_r = native_bridge.batch_compute_mesh_normals_native(
                                len(rem_frames),
                                v_per_f,
                                plan["faces"],
                                plan["v_weld_id"],
                                int(plan["n_welds"]),
                                all_flat,
                                groups=groups_p,
                                smooth_adj_offsets=plan.get("smooth_adj_offsets"),
                                smooth_adj_indices=plan.get("smooth_adj_indices"),
                                smooth_iters=int(plan.get("smooth_iters", s_iters)),
                            )
                            if nat_r is not None:
                                import ctypes as _ct
                                out_v_c, out_n_c, out_bb_c, out_nv = nat_r
                                stride_out = out_nv * 3
                                elem_bytes = _ct.sizeof(_ct.c_double)
                                faces_p = plan["faces"]
                                oflags_p = plan["tri_open_flags"]
                                is_open_p = bool(plan["is_open_sheet"])
                                dec_p = bool(plan.get("decimated", False)) if groups_p is not None else False
                                orig_fc_p = int(plan.get("orig_nf", len(faces_p)))
                                buf_keep = (out_v_c, out_n_c)
                                for f_i, f_val in enumerate(rem_frames):
                                    b_off = f_i * stride_out
                                    v_view = (_ct.c_double * stride_out).from_buffer(out_v_c, b_off * elem_bytes)
                                    n_view = (_ct.c_double * stride_out).from_buffer(out_n_c, b_off * elem_bytes)
                                    verts_f = [
                                        (v_view[j], v_view[j + 1], v_view[j + 2])
                                        for j in range(0, stride_out, 3)
                                    ]
                                    norms_f = [
                                        (n_view[j], n_view[j + 1], n_view[j + 2])
                                        for j in range(0, stride_out, 3)
                                    ]
                                    bb0 = f_i * 6
                                    bmin_x, bmin_y, bmin_z = out_bb_c[bb0], out_bb_c[bb0 + 1], out_bb_c[bb0 + 2]
                                    bmax_x, bmax_y, bmax_z = out_bb_c[bb0 + 3], out_bb_c[bb0 + 4], out_bb_c[bb0 + 5]
                                    diag_f = math.sqrt((bmax_x - bmin_x) ** 2 + (bmax_y - bmin_y) ** 2 + (bmax_z - bmin_z) ** 2)
                                    col_f = {
                                        "type": "mesh_tri",
                                        "verts": verts_f,
                                        "verts_next": None,
                                        "interp_t": 0.0,
                                        "normals": norms_f,
                                        "_flat_verts_c": v_view,
                                        "_flat_norms_c": n_view,
                                        "_flat_buf_keep": buf_keep,
                                        "faces": faces_p,
                                        "tri_aabbs": None,
                                        "tri_open_flags": oflags_p,
                                        "is_open_sheet": is_open_p,
                                        "grid": None,
                                        "cell_size": max(diag_f / 24.0, 1e-3),
                                        "inv_cell": 1.0 / max(diag_f / 24.0, 1e-3),
                                        "center": ((bmin_x + bmax_x) * 0.5, (bmin_y + bmax_y) * 0.5, (bmin_z + bmax_z) * 0.5),
                                        "bb_min": (bmin_x, bmin_y, bmin_z),
                                        "bb_max": (bmax_x, bmax_y, bmax_z),
                                        "max_radius": max(0.5, diag_f * 0.5),
                                        "orig_face_count": orig_fc_p,
                                        "decimated": dec_p,
                                        "name": nm_lbl,
                                        "_decimate_plan": plan,
                                        "handle": h,
                                        "cid": eff_cid,
                                        "repel_enabled": rep_en,
                                        "repel_strength": rep_st,
                                        "margin_offset": m_off,
                                        "margin_override": m_ovr,
                                        "inverted": inv_flag,
                                        "is_cloth_layer": cl_flag,
                                    }
                                    if m_val_opt is not None:
                                        col_f["margin_value"] = m_val_opt
                                    if has_sub:
                                        col_f["is_submesh"] = True
                                    out[f_val] = col_f
                                used_native_norm = True
                    except Exception:
                        used_native_norm = False

                    if used_native_norm:
                        return out

                    stride = v_per_f * 3
                    for f_i, f_val in enumerate(rem_frames):
                        base_k = f_i * stride
                        verts_f = [
                            (float(all_flat[base_k + j]), float(all_flat[base_k + j + 1]), float(all_flat[base_k + j + 2]))
                            for j in range(0, stride, 3)
                        ]
                        col_f = _build_tri_mesh_collider_from_raw(
                            verts_f,
                            faces_ref,
                            name=nm_lbl,
                            decimate_limit=dec_limit,
                            decimate_plan=plan,
                            smooth_normals_iters=s_iters,
                        )
                        if col_f is not None:
                            col_f["handle"] = h
                            col_f["cid"] = eff_cid
                            col_f["repel_enabled"] = rep_en
                            col_f["repel_strength"] = rep_st
                            col_f["margin_offset"] = m_off
                            col_f["margin_override"] = m_ovr
                            if m_val_opt is not None:
                                col_f["margin_value"] = m_val_opt
                            col_f["inverted"] = inv_flag
                            col_f["is_cloth_layer"] = cl_flag
                            if has_sub:
                                col_f["is_submesh"] = True
                        out[f_val] = col_f
                    return out
        except Exception:
            pass

    # 4. v2.6.0 解析/代理碰撞体（球/椭球/胶囊/锥台/套筒/弧槽/盒体/挡板/通用包围盒）1 次 MAXScript 批量跨帧采样
    if c0 is not None and c0.get("type") not in ("mesh_tri", "mesh_ray") and len(frames) > 1 and _ensure_mxs_mesh_helpers():
        cls_name = str(rt.classOf(node))
        node_name = str(node.name)
        kind_code = 0
        if cls_name in ("Sphere", "GeoSphere"):
            kind_code = 1
        elif cls_name == "Cone":
            kind_code = 2
        elif cls_name == "Tube" or node_name.startswith("飘带弧形凹槽_"):
            kind_code = 3
        elif cls_name == "Capsule":
            kind_code = 4
        elif cls_name == "Cylinder":
            kind_code = 5
        elif cls_name == "Plane":
            kind_code = 6
        elif cls_name == "Box":
            kind_code = 7
        else:
            kind_code = 8
        is_sleeve_flag = (c0.get("type") == "open_sleeve")
        default_inv_batch = is_sleeve_flag or (c0.get("type") == "arc_shell")
        eff_inv_batch = bool(repel_cfg.get("inverted", default_inv_batch)) if (is_rc and "inverted" in repel_cfg) else bool(default_inv_batch or inv_flag)
        rem_frames = frames[1:]
        try:
            flat_a = rt.g_pd_batch_sample_analytic_collider(
                node,
                rt.Array(*(int(f) if isinstance(f, int) else float(f) for f in rem_frames)),
                kind_code,
            )
            if flat_a is not None and len(flat_a) >= len(rem_frames) * 18:
                vals = list(flat_a)
                for f_i, f_val in enumerate(rem_frames):
                    b = f_i * 18
                    r1 = (float(vals[b]), float(vals[b + 1]), float(vals[b + 2]))
                    r2 = (float(vals[b + 3]), float(vals[b + 4]), float(vals[b + 5]))
                    r3 = (float(vals[b + 6]), float(vals[b + 7]), float(vals[b + 8]))
                    pos = (float(vals[b + 9]), float(vals[b + 10]), float(vals[b + 11]))
                    p1_v, p2_v, p3_v = float(vals[b + 12]), float(vals[b + 13]), float(vals[b + 14])
                    p4_v, p5_v, p6_v = float(vals[b + 15]), float(vals[b + 16]), float(vals[b + 17])

                    sx_raw = math.sqrt(r1[0] * r1[0] + r1[1] * r1[1] + r1[2] * r1[2]) or 1.0
                    sy_raw = math.sqrt(r2[0] * r2[0] + r2[1] * r2[1] + r2[2] * r2[2]) or 1.0
                    sz_raw = math.sqrt(r3[0] * r3[0] + r3[1] * r3[1] + r3[2] * r3[2]) or 1.0
                    det_m = r1[0] * (r2[1] * r3[2] - r2[2] * r3[1]) + r1[1] * (r2[2] * r3[0] - r2[0] * r3[2]) + r1[2] * (r2[0] * r3[1] - r2[1] * r3[0])
                    sx_s = -sx_raw if det_m < 0.0 else sx_raw
                    ux = (r1[0] / sx_s, r1[1] / sx_s, r1[2] / sx_s)
                    uy_raw = (r2[0] / sy_raw, r2[1] / sy_raw, r2[2] / sy_raw)
                    uz_fb = (r3[0] / sz_raw, r3[1] / sz_raw, r3[2] / sz_raw)
                    uz = v_norm(v_cross(ux, uy_raw), uz_fb)
                    uy = v_norm(v_cross(uz, ux), uy_raw)
                    rot = (ux, uy, uz)
                    sx, sy, sz = sx_raw, sy_raw, sz_raw
                    min_s = max(1e-4, min(sx, sy, sz))
                    max_s = max(sx, sy, sz, 1e-4)
                    avg_xy = max(1e-4, 0.5 * (sx + sy))
                    d = None
                    if kind_code == 1:
                        raw_r = max(0.05, p1_v)
                        if node_name.startswith("飘带碰撞椭球_") or (max_s / min_s > 1.03):
                            rx_l, ry_l, rz_l = max(0.05, raw_r * sx), max(0.05, raw_r * sy), max(0.05, raw_r * sz)
                            ex = math.sqrt((ux[0] * rx_l) ** 2 + (uy[0] * ry_l) ** 2 + (uz[0] * rz_l) ** 2)
                            ey = math.sqrt((ux[1] * rx_l) ** 2 + (uy[1] * ry_l) ** 2 + (uz[1] * rz_l) ** 2)
                            ez = math.sqrt((ux[2] * rx_l) ** 2 + (uy[2] * ry_l) ** 2 + (uz[2] * rz_l) ** 2)
                            d = {
                                "type": "ellipsoid", "center": pos, "axes": rot,
                                "radii": (rx_l, ry_l, rz_l), "max_radius": max(rx_l, ry_l, rz_l),
                                "bb_min": (pos[0] - ex, pos[1] - ey, pos[2] - ez),
                                "bb_max": (pos[0] + ex, pos[1] + ey, pos[2] + ez), "name": node_name,
                            }
                        else:
                            rad = max(0.05, raw_r * max_s)
                            d = {
                                "type": "sphere", "center": pos, "radius": rad,
                                "bb_min": (pos[0] - rad, pos[1] - rad, pos[2] - rad),
                                "bb_max": (pos[0] + rad, pos[1] + rad, pos[2] + rad), "name": node_name,
                            }
                    elif kind_code == 2:
                        r_scale = max(sx, sy, 1e-4)
                        r0 = max(0.05, abs(p1_v) * r_scale)
                        r1_r = max(0.05, abs(p2_v) * r_scale)
                        h_raw = p3_v * sz
                        p0_c = pos
                        p1_c = v_add(pos, v_scale(uz, h_raw))
                        rmax = max(r0, r1_r)
                        d = {
                            "type": "open_sleeve" if is_sleeve_flag else "tapered_capsule",
                            "p0": p0_c, "p1": p1_c, "r0": r0, "r1": r1_r, "max_radius": rmax,
                            "bb_min": (min(p0_c[0], p1_c[0]) - rmax, min(p0_c[1], p1_c[1]) - rmax, min(p0_c[2], p1_c[2]) - rmax),
                            "bb_max": (max(p0_c[0], p1_c[0]) + rmax, max(p0_c[1], p1_c[1]) + rmax, max(p0_c[2], p1_c[2]) + rmax),
                            "name": node_name,
                        }
                    elif kind_code == 3:
                        r_eff = max(max(1e-3, abs(p1_v) * avg_xy), max(1e-3, abs(p2_v) * avg_xy))
                        h_raw = p3_v * sz
                        z_axis = uz if h_raw >= 0.0 else v_scale(uz, -1.0)
                        p0_c = pos
                        p1_c = v_add(pos, v_scale(z_axis, abs(h_raw)))
                        if p4_v > 0.5:
                            span_deg = (p6_v - p5_v) % 360.0
                            if span_deg < 10.0:
                                span_deg = 200.0
                            mid_rad = math.radians(p5_v + span_deg * 0.5)
                            half_ang = math.radians(min(350.0, max(20.0, span_deg)) * 0.5)
                        else:
                            mid_rad = 0.0
                            half_ang = math.pi
                        c_m, s_m = math.cos(mid_rad), math.sin(mid_rad)
                        u_ax = v_norm(v_add(v_scale(ux, c_m), v_scale(uy, s_m)), ux)
                        v_ax = v_norm(v_cross(z_axis, u_ax), uy)
                        d = {
                            "type": "arc_shell", "p0": p0_c, "p1": p1_c, "r0": r_eff, "r1": r_eff,
                            "u_axis": u_ax, "v_axis": v_ax, "half_angle_rad": half_ang, "max_radius": r_eff,
                            "bb_min": (min(p0_c[0], p1_c[0]) - r_eff, min(p0_c[1], p1_c[1]) - r_eff, min(p0_c[2], p1_c[2]) - r_eff),
                            "bb_max": (max(p0_c[0], p1_c[0]) + r_eff, max(p0_c[1], p1_c[1]) + r_eff, max(p0_c[2], p1_c[2]) + r_eff),
                            "name": node_name,
                        }
                    elif kind_code == 4:
                        rad = max(0.05, p1_v * max(sx, sy, 1e-4))
                        h_raw = p2_v * sz
                        h_type = int(round(p3_v))
                        inner_h = max(0.0, abs(h_raw) - 2.0 * rad) if h_type == 0 else abs(h_raw)
                        sign = 1.0 if h_raw >= 0.0 else -1.0
                        p0_c = v_add(pos, v_scale(uz, sign * rad))
                        p1_c = v_add(p0_c, v_scale(uz, sign * inner_h))
                        d = {
                            "type": "capsule", "p0": p0_c, "p1": p1_c, "radius": rad,
                            "bb_min": (min(p0_c[0], p1_c[0]) - rad, min(p0_c[1], p1_c[1]) - rad, min(p0_c[2], p1_c[2]) - rad),
                            "bb_max": (max(p0_c[0], p1_c[0]) + rad, max(p0_c[1], p1_c[1]) + rad, max(p0_c[2], p1_c[2]) + rad),
                            "name": node_name,
                        }
                    elif kind_code == 5:
                        rad = max(0.05, p1_v * max(sx, sy, 1e-4))
                        h_raw = p2_v * sz
                        p0_c = pos
                        p1_c = v_add(pos, v_scale(uz, h_raw))
                        d = {
                            "type": "capsule", "p0": p0_c, "p1": p1_c, "radius": rad,
                            "bb_min": (min(p0_c[0], p1_c[0]) - rad, min(p0_c[1], p1_c[1]) - rad, min(p0_c[2], p1_c[2]) - rad),
                            "bb_max": (max(p0_c[0], p1_c[0]) + rad, max(p0_c[1], p1_c[1]) + rad, max(p0_c[2], p1_c[2]) + rad),
                            "name": node_name,
                        }
                    elif kind_code == 6:
                        hx = max(0.1, abs(p1_v) * sx * 0.5)
                        hy = max(0.1, abs(p2_v) * sy * 0.5)
                        d = {
                            "type": "plane", "point": pos, "normal": uz, "axes": rot,
                            "half_extents": (hx, hy), "bounded": True, "max_radius": max(hx, hy), "name": node_name,
                        }
                    elif kind_code == 7:
                        hx = max(0.05, abs(p1_v) * sx * 0.5)
                        hy = max(0.05, abs(p2_v) * sy * 0.5)
                        hz = max(0.05, abs(p3_v) * sz * 0.5)
                        sign_z = 1.0 if p3_v >= 0.0 else -1.0
                        center = v_add(pos, v_scale(uz, sign_z * hz))
                        rx = abs(ux[0]) * hx + abs(uy[0]) * hy + abs(uz[0]) * hz
                        ry = abs(ux[1]) * hx + abs(uy[1]) * hy + abs(uz[1]) * hz
                        rz = abs(ux[2]) * hx + abs(uy[2]) * hy + abs(uz[2]) * hz
                        d = {
                            "type": "obb", "center": center, "axes": rot, "half_extents": (hx, hy, hz),
                            "max_radius": math.sqrt(hx * hx + hy * hy + hz * hz),
                            "bb_min": (center[0] - rx, center[1] - ry, center[2] - rz),
                            "bb_max": (center[0] + rx, center[1] + ry, center[2] + rz), "name": node_name,
                        }
                    else:
                        bmin = (p1_v, p2_v, p3_v)
                        bmax = (p4_v, p5_v, p6_v)
                        center = ((bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5, (bmin[2] + bmax[2]) * 0.5)
                        ex = max(0.05, (bmax[0] - bmin[0]) * 0.5)
                        ey = max(0.05, (bmax[1] - bmin[1]) * 0.5)
                        ez = max(0.05, (bmax[2] - bmin[2]) * 0.5)
                        extents = [(ex, (1.0, 0.0, 0.0)), (ey, (0.0, 1.0, 0.0)), (ez, (0.0, 0.0, 1.0))]
                        extents.sort(key=lambda item: item[0], reverse=True)
                        maj_len, maj_axis = extents[0]
                        rad = max(0.05, (extents[1][0] + extents[2][0]) * 0.5)
                        half_seg = max(0.0, maj_len - rad)
                        p0_c = v_sub(center, v_scale(maj_axis, half_seg))
                        p1_c = v_add(center, v_scale(maj_axis, half_seg))
                        d = {
                            "type": "capsule", "p0": p0_c, "p1": p1_c, "radius": rad,
                            "bb_min": bmin, "bb_max": bmax, "name": node_name,
                        }
                    if d is not None:
                        d["handle"] = h
                        d["cid"] = eff_cid
                        d["repel_enabled"] = rep_en
                        d["repel_strength"] = rep_st
                        d["margin_offset"] = m_off
                        d["margin_override"] = m_ovr
                        if m_val_opt is not None:
                            d["margin_value"] = m_val_opt
                        d["inverted"] = eff_inv_batch
                    out[f_val] = d
                return out
        except Exception:
            pass

    eff_mode = mesh_mode
    plan = None
    if c0 is not None:
        if c0.get("type") == "mesh_tri":
            eff_mode = "surface"
            plan = c0.get("_decimate_plan")
        elif mesh_mode == "auto":
            eff_mode = "capsule"

    for f in frames[1:]:
        with pymxs.attime(f):
            out[f] = extract_collider_at_current_time(
                node,
                mesh_mode=eff_mode,
                repel_cfg=repel_cfg,
                use_rmgi=use_rmgi,
                live_preview=live_preview,
                decimate_plan=plan,
                submesh_spec=submesh_spec,
                cid=eff_cid,
                is_cloth_layer=cl_flag,
                smooth_normals_iters=s_iters,
            )
    return out


def build_bone_chain_proxy_colliders_over_range(
    chains_nodes,
    frame_list,
    cid_prefix="lq_bonecap",
    layer_gap=0.15,
):
    """无 Skin 蒙皮里层兜底：按已烘焙好的里层骨骼链直接生成轻量虚拟胶囊碰撞体序列 {frame: [col_dict, ...]}。"""
    import pymxs

    frames = list(frame_list or ())
    if not frames or not chains_nodes:
        return {f: [] for f in frames}

    valid_chains = []
    for ch in chains_nodes:
        nds = [n for n in (ch or ()) if is_valid_node(n)]
        if len(nds) >= 2:
            valid_chains.append(nds)
    if not valid_chains:
        return {f: [] for f in frames}

    # 按首帧骨段长度估算自然胶囊半径（兼容厘米与米制比例）
    seg_radii = []
    with pymxs.attime(frames[0]):
        for ch in valid_chains:
            pts0 = []
            for nd in ch:
                p4 = nd.transform.row4
                pts0.append((float(p4.x), float(p4.y), float(p4.z)))
            r_list = []
            for j in range(len(pts0) - 1):
                seg_l = v_len(v_sub(pts0[j + 1], pts0[j]))
                r_list.append(max(0.02, min(seg_l * 0.22, max(0.12, seg_l * 0.14))))
            seg_radii.append(r_list)

    out = {f: [] for f in frames}
    m_gap = float(layer_gap)
    for f in frames:
        cols_f = []
        with pymxs.attime(f):
            for ci, ch in enumerate(valid_chains):
                pts = []
                for nd in ch:
                    p4 = nd.transform.row4
                    pts.append((float(p4.x), float(p4.y), float(p4.z)))
                for j in range(len(pts) - 1):
                    p0, p1 = pts[j], pts[j + 1]
                    rad = seg_radii[ci][j]
                    cid_seg = "{}_{}_{}".format(cid_prefix, ci, j)
                    cols_f.append({
                        "type": "capsule",
                        "p0": p0,
                        "p1": p1,
                        "radius": rad,
                        "bb_min": (min(p0[0], p1[0]) - rad, min(p0[1], p1[1]) - rad, min(p0[2], p1[2]) - rad),
                        "bb_max": (max(p0[0], p1[0]) + rad, max(p0[1], p1[1]) + rad, max(p0[2], p1[2]) + rad),
                        "name": "{}#{}".format(ch[j].name, j),
                        "handle": int(ch[j].inode.handle),
                        "cid": cid_seg,
                        "repel_enabled": False,
                        "repel_strength": 0.0,
                        "margin_offset": 0.0,
                        "margin_override": True,
                        "margin_value": m_gap,
                        "inverted": False,
                        "is_cloth_layer": True,
                    })
        out[f] = cols_f
    return out


def sample_colliders_over_range(
    collider_nodes,
    frame_list,
    mesh_mode="auto",
    repel_cfg_by_handle=None,
    use_rmgi=False,
    live_preview=False,
    mesh_mode_by_handle=None,
):
    frames = list(frame_list)
    if not collider_nodes:
        return {f: [] for f in frames}

    rep_map = repel_cfg_by_handle or {}
    mode_map = mesh_mode_by_handle or {}
    out = {f: [] for f in frames}
    for item in collider_nodes:
        if isinstance(item, dict):
            n = item.get("node")
            if not is_valid_node(n):
                continue
            sub_spec = item.get("submesh_spec")
            cid = item.get("cid", int(n.inode.handle))
            h = int(n.inode.handle)
            rc = item.get("repel_cfg") or rep_map.get(cid) or rep_map.get(h)
            nm_mode = mode_map.get(cid, mode_map.get(h, mesh_mode))
        else:
            n = item
            if not is_valid_node(n):
                continue
            sub_spec = None
            h = int(n.inode.handle)
            cid = h
            rc = rep_map.get(h) if rep_map else None
            nm_mode = mode_map.get(h, mesh_mode) if mode_map else mesh_mode
        per_f = sample_single_collider_over_range(
            n,
            frames,
            mesh_mode=nm_mode,
            repel_cfg=rc,
            use_rmgi=use_rmgi,
            live_preview=live_preview,
            submesh_spec=sub_spec,
            cid=cid,
        )
        for f in frames:
            c = per_f.get(f)
            if c is not None:
                out[f].append(c)
    return out


def update_cached_colliders_repel(cols_by_frame, repel_cfg_by_handle):
    if not cols_by_frame or not repel_cfg_by_handle:
        return cols_by_frame
    for _f, col_list in cols_by_frame.items():
        for col in col_list:
            ck = col.get("cid", col.get("handle"))
            h = col.get("handle")
            rc = repel_cfg_by_handle.get(ck) if ck is not None else None
            if rc is None and h is not None:
                rc = repel_cfg_by_handle.get(h)
            if rc is not None:
                col["repel_enabled"] = bool(rc.get("repel_enabled", False))
                col["repel_strength"] = float(rc.get("repel_strength", 0.0))
                col["margin_offset"] = float(rc.get("margin_offset", 0.0))
                col["margin_override"] = bool(rc.get("margin_override", False))
                if rc.get("margin_value") is not None:
                    col["margin_value"] = float(rc["margin_value"])
                if "inverted" in rc:
                    col["inverted"] = bool(rc.get("inverted", False))
    return cols_by_frame


def apply_cloth_drag_propagation(
    chain_frames_list,
    chain_lengths_list,
    chain_root_positions,
    drag_enabled=True,
    drag_weight=0.40,
    chain_push_vecs_list=None,
    collision_cfg=None,
    frame_cols=None,
):
    if not drag_enabled or not chain_frames_list or not chain_push_vecs_list:
        return chain_frames_list
    w_drag = max(0.0, min(1.0, float(drag_weight)))
    if w_drag <= 1e-6:
        return chain_frames_list

    has_any_push = False
    for pvs in chain_push_vecs_list:
        for pv in pvs:
            if v_len(pv) > 1e-4:
                has_any_push = True
                break
        if has_any_push:
            break
    if not has_any_push:
        return chain_frames_list

    num_c = len(chain_frames_list)
    updated_chains = [list(frms) for frms in chain_frames_list]

    for c_idx in range(num_c):
        frms = updated_chains[c_idx]
        lens = chain_lengths_list[c_idx] if c_idx < len(chain_lengths_list) else []
        pvs = chain_push_vecs_list[c_idx] if c_idx < len(chain_push_vecs_list) else []
        n = min(len(frms), len(lens), len(pvs))
        if n < 2:
            continue

        pulled = list(frms)
        for j in range(n):
            acc_push = (0.0, 0.0, 0.0)
            for i in range(n):
                if i == j:
                    continue
                if v_len(pvs[i]) <= 1e-4:
                    continue
                dist_idx = abs(j - i)
                if dist_idx > 3:
                    continue
                decay = (0.62 ** dist_idx) if j > i else (0.38 ** dist_idx)
                acc_push = v_add(acc_push, v_scale(pvs[i], w_drag * decay))
            if v_len(acc_push) > 1e-4:
                L = max(1e-4, lens[j])
                cur_dir = pulled[j][2]
                new_dir = v_norm(v_add(v_scale(cur_dir, L), acc_push), cur_dir)
                rot_p = m_min_rotation(cur_dir, new_dir)
                pulled[j] = m_orthonormalize_frame(vm_mul(pulled[j][0], rot_p), new_dir)
        updated_chains[c_idx] = pulled

    if num_c > 1:
        chain_centers = []
        chain_avg_push = []
        for c_idx in range(num_c):
            rp = chain_root_positions[c_idx] if c_idx < len(chain_root_positions) else (0.0, 0.0, 0.0)
            lens = chain_lengths_list[c_idx] if c_idx < len(chain_lengths_list) else []
            frms = updated_chains[c_idx]
            acc_p = rp
            pts = [acc_p]
            for i, L in enumerate(lens):
                if i < len(frms):
                    acc_p = v_add(acc_p, v_scale(frms[i][2], L))
                    pts.append(acc_p)
            avg_p = (
                sum(pt[0] for pt in pts) / len(pts),
                sum(pt[1] for pt in pts) / len(pts),
                sum(pt[2] for pt in pts) / len(pts),
            )
            chain_centers.append(avg_p)

            pvs = chain_push_vecs_list[c_idx] if c_idx < len(chain_push_vecs_list) else []
            if pvs:
                sp = (0.0, 0.0, 0.0)
                for pv in pvs:
                    sp = v_add(sp, pv)
                chain_avg_push.append(v_scale(sp, 1.0 / float(len(pvs))))
            else:
                chain_avg_push.append((0.0, 0.0, 0.0))

        avg_span = max(0.02, sum(sum(ls) for ls in chain_lengths_list if ls) / max(1, num_c))
        cross_out = [list(frms) for frms in updated_chains]

        for dst_idx in range(num_c):
            n_dst = len(cross_out[dst_idx])
            lens_dst = chain_lengths_list[dst_idx] if dst_idx < len(chain_lengths_list) else []
            if n_dst == 0:
                continue
            pull_vec = (0.0, 0.0, 0.0)
            for src_idx in range(num_c):
                if src_idx == dst_idx:
                    continue
                if v_len(chain_avg_push[src_idx]) <= 1e-4:
                    continue
                pos_dist = v_len(v_sub(chain_centers[dst_idx], chain_centers[src_idx]))
                prox = 1.0 / (1.0 + (pos_dist / max(avg_span * 0.75, 0.02)) ** 2)
                idx_falloff = 0.72 ** max(0, abs(dst_idx - src_idx) - 1)
                pull_vec = v_add(pull_vec, v_scale(chain_avg_push[src_idx], w_drag * prox * idx_falloff * 1.15))

            if v_len(pull_vec) > 1e-4:
                for j in range(min(n_dst, len(lens_dst))):
                    u = float(j + 1) / float(max(1, n_dst))
                    L = max(1e-4, lens_dst[j])
                    cur_dir = cross_out[dst_idx][j][2]
                    nd = v_norm(v_add(v_scale(cur_dir, L), v_scale(pull_vec, u)), cur_dir)
                    rot_c = m_min_rotation(cur_dir, nd)
                    cross_out[dst_idx][j] = m_orthonormalize_frame(vm_mul(cross_out[dst_idx][j][0], rot_c), nd)
        updated_chains = cross_out

    if collision_cfg and collision_cfg.get("enabled") and (frame_cols or collision_cfg.get("floor_enabled")):
        col_start_j = max(0, int(collision_cfg.get("start_joint", 1)))
        for c_idx in range(num_c):
            frms = updated_chains[c_idx]
            lens = chain_lengths_list[c_idx] if c_idx < len(chain_lengths_list) else []
            jp = chain_root_positions[c_idx] if c_idx < len(chain_root_positions) else (0.0, 0.0, 0.0)
            for j in range(min(len(frms), len(lens))):
                L = lens[j]
                tip = v_add(jp, v_scale(frms[j][2], L))
                if j >= col_start_j:
                    fixed_tip, _, hit = resolve_segment_collision(
                        jp, tip, L, (0.0, 0.0, 0.0), frame_cols or [],
                        floor_enabled=collision_cfg.get("floor_enabled", False),
                        floor_z=collision_cfg.get("floor_z", 0.0),
                        margin=collision_cfg.get("margin", 0.5),
                        friction=collision_cfg.get("friction", 0.35),
                        side_hint=frms[j][0],
                        floor_layer_offset=collision_cfg.get("floor_layer_offset", 0.0),
                        floor_spread=collision_cfg.get("floor_spread", True),
                    )
                    if hit:
                        nd = v_norm(v_sub(fixed_tip, jp), frms[j][2])
                        frms[j] = m_orthonormalize_frame(
                            vm_mul(frms[j][0], m_min_rotation(frms[j][2], nd)), nd
                        )
                        tip = fixed_tip
                jp = tip

    return updated_chains


def _get_or_create_collider_material(mat_name, color_rgb, opacity, self_illum=48.0):
    from pymxs import runtime as rt
    import pymxs

    r, g, b = (max(0, min(255, int(c))) for c in color_rgb)
    op = max(5.0, min(100.0, float(opacity)))
    with pymxs.animate(False), pymxs.undo(False):
        mat = None
        for m in list(rt.sceneMaterials):
            try:
                if str(m.name) == mat_name:
                    mat = m
                    break
            except Exception:
                pass
        if mat is None:
            mat = rt.StandardMaterial()
            mat.name = mat_name
        try:
            c = rt.Color(r, g, b)
            mat.diffuse = c
            mat.ambient = c
            mat.selfIllumAmount = float(self_illum)
            mat.opacity = op
            mat.twoSided = True
        except Exception:
            pass
        return mat


def apply_collider_visual_style(
    nodes,
    color_rgb=DEFAULT_COLLIDER_COLOR,
    opacity=DEFAULT_COLLIDER_OPACITY,
    wireframe_box=False,
):
    from pymxs import runtime as rt
    import pymxs

    r, g, b = (max(0, min(255, int(c))) for c in color_rgb)
    op = max(5.0, min(100.0, float(opacity)))
    mat = _get_or_create_collider_material(COLLIDER_MAT_NAME, (r, g, b), op, self_illum=48.0)

    with pymxs.animate(False), pymxs.undo(False):
        for node in (nodes or []):
            if not is_valid_node(node) or not is_proxy_collider(node):
                continue
            try:
                node.wirecolor = rt.Color(r, g, b)
                node.boxMode = bool(wireframe_box)
                node.xray = False
                node.material = mat
            except Exception:
                pass


def scan_scene_colliders():
    from pymxs import runtime as rt

    found = []
    seen = set()

    lm = getattr(rt, "LayerManager", None)
    if lm is not None:
        try:
            layer = lm.getLayerFromName(COLLIDER_LAYER_NAME)
            if layer is not None:
                ok, layer_nodes = layer.nodes()
                if ok and layer_nodes:
                    for n in list(layer_nodes):
                        if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_"):
                            h = n.inode.handle
                            if h not in seen:
                                seen.add(h)
                                found.append(n)
        except Exception:
            pass

    for obj in list(rt.objects):
        if is_valid_node(obj) and is_proxy_collider(obj):
            h = obj.inode.handle
            if h not in seen:
                seen.add(h)
                found.append(obj)

    return found


def find_character_com_xy(session=None):
    from pymxs import runtime as rt

    try:
        bip_coms = []
        for obj in list(rt.objects):
            if not is_valid_node(obj):
                continue
            try:
                if str(rt.classOf(obj.controller)) == "Vertical_Horizontal_Turn":
                    p = obj.transform.row4
                    bip_coms.append((float(p.x), float(p.y)))
            except Exception:
                pass
        if bip_coms:
            if session is not None and session.is_valid() and session.nodes:
                rp = session.nodes[0].transform.row4
                rx, ry = float(rp.x), float(rp.y)
                bip_coms.sort(key=lambda xy: (xy[0] - rx) ** 2 + (xy[1] - ry) ** 2)
            return bip_coms[0]
    except Exception:
        pass

    if session is not None and session.is_valid():
        xs, ys = [], []
        for ch in session.chains:
            for n in ch.nodes:
                if is_valid_node(n):
                    p = n.transform.row4
                    xs.append(float(p.x))
                    ys.append(float(p.y))
        if xs:
            return (sum(xs) / len(xs), sum(ys) / len(ys))

    return (0.0, 0.0)


def create_proxy_collider(
    kind="sphere",
    near_node=None,
    color_rgb=DEFAULT_COLLIDER_COLOR,
    opacity=DEFAULT_COLLIDER_OPACITY,
    wireframe_box=False,
    floor_z=0.0,
    centroid_xy=None,
):
    from pymxs import runtime as rt
    import pymxs

    radius = 8.0
    fz = float(floor_z)
    if centroid_xy is not None:
        cx, cy = float(centroid_xy[0]), float(centroid_xy[1])
    elif near_node is not None and rt.isValidNode(near_node):
        p4 = near_node.transform.row4
        cx, cy = float(p4.x), float(p4.y)
    else:
        cx, cy = 0.0, 0.0

    with pymxs.animate(False):
        if kind == "capsule":
            cap_h = radius * 3.0
            obj = rt.Capsule(radius=radius, height=cap_h, pos=rt.Point3(cx, cy, fz))
            try:
                obj.heightType = 0
            except Exception:
                pass
            obj.name = rt.uniqueName("飘带碰撞胶囊_")
        elif kind == "tapered_capsule":
            obj = rt.Cone(radius1=radius * 1.15, radius2=radius * 0.65, height=radius * 3.0, pos=rt.Point3(cx, cy, fz))
            obj.name = rt.uniqueName("飘带碰撞锥台_")
        elif kind == "ellipsoid":
            obj = rt.Sphere(radius=radius, pos=rt.Point3(cx, cy, fz + radius * 1.2))
            obj.scale = rt.Point3(1.0, 0.72, 1.25)
            obj.name = rt.uniqueName("飘带碰撞椭球_")
        elif kind in ("obb", "box"):
            obj = rt.Box(width=radius * 2.0, length=radius * 1.6, height=radius * 2.4, pos=rt.Point3(cx, cy, fz))
            obj.name = rt.uniqueName("飘带碰撞盒_")
        elif kind == "open_sleeve":
            obj = rt.Cone(radius1=radius * 1.35, radius2=radius * 1.75, height=radius * 3.6, pos=rt.Point3(cx, cy, fz))
            obj.name = rt.uniqueName("飘带容纳套筒_")
            try:
                rt.setUserProp(obj, "piaodai_open_sleeve", True)
            except Exception:
                pass
        elif kind == "arc_shell":
            obj = rt.Tube(
                radius1=radius * 1.65,
                radius2=radius * 1.50,
                height=radius * 3.6,
                sides=24,
                heightsegs=1,
                capsegs=1,
                slice=True,
                sliceFrom=-100.0,
                sliceTo=100.0,
                pos=rt.Point3(cx, cy, fz),
            )
            obj.name = rt.uniqueName("飘带弧形凹槽_")
            try:
                rt.setUserProp(obj, "piaodai_arc_shell", True)
            except Exception:
                pass
        elif kind == "plane":
            obj = rt.Plane(width=radius * 4.5, length=radius * 4.5, widthsegs=1, lengthsegs=1, pos=rt.Point3(cx, cy, fz + radius))
            obj.name = rt.uniqueName("飘带碰撞挡板_")
        else:
            obj = rt.Sphere(radius=radius, pos=rt.Point3(cx, cy, fz + radius))
            obj.name = rt.uniqueName("飘带碰撞球_")
        obj.renderable = False
        obj.castShadows = False
        obj.receiveShadows = False
        try:
            obj.parent = None
        except Exception:
            pass

        lm = getattr(rt, "LayerManager", None)
        if lm is not None:
            layer = lm.getLayerFromName(COLLIDER_LAYER_NAME)
            if layer is None:
                layer = lm.newLayerFromName(COLLIDER_LAYER_NAME)
            try:
                layer.addNode(obj)
            except Exception:
                pass

    apply_collider_visual_style([obj], color_rgb=color_rgb, opacity=opacity, wireframe_box=wireframe_box)
    rt.redrawViews()
    return obj


def is_proxy_collider(node):
    from pymxs import runtime as rt
    if node is None or not rt.isValidNode(node):
        return False
    nm = str(node.name)
    return any(nm.startswith(p) for p in PROXY_COLLIDER_PREFIXES)


def delete_proxy_collider_node(node):
    from pymxs import runtime as rt
    import pymxs
    if not is_proxy_collider(node):
        return False
    with pymxs.animate(False), pymxs.undo(False):
        try:
            rt.delete(node)
            return True
        except Exception:
            return False


def cleanup_collider_layer_and_proxies(delete_all_proxies=True):
    from pymxs import runtime as rt
    import pymxs

    clear_margin_visualization()
    deleted_count = 0
    with pymxs.animate(False), pymxs.undo(False):
        if delete_all_proxies:
            for obj in list(rt.objects):
                if rt.isValidNode(obj) and is_proxy_collider(obj):
                    try:
                        rt.delete(obj)
                        deleted_count += 1
                    except Exception:
                        pass

        lm = getattr(rt, "LayerManager", None)
        if lm is not None:
            layer = lm.getLayerFromName(COLLIDER_LAYER_NAME)
            if layer is not None:
                try:
                    def_layer = lm.getLayer(0)
                    if def_layer is not None and layer.current:
                        def_layer.current = True
                except Exception:
                    pass
                try:
                    lm.deleteLayerByName(COLLIDER_LAYER_NAME)
                except Exception:
                    pass
    return deleted_count


def _compute_bone_centered_geometry(bone_node):
    from pymxs import runtime as rt

    rot, _scales, pos = get_matrix_components(bone_node.transform)
    bone_len = 12.0
    z_axis = rot[0]
    mid_world = pos

    bbox_center = None
    bbox_span = 0.0
    bbox_dims = (0.0, 0.0, 0.0)
    try:
        bmin = bone_node.min
        bmax = bone_node.max
        dx = abs(float(bmax.x) - float(bmin.x))
        dy = abs(float(bmax.y) - float(bmin.y))
        dz = abs(float(bmax.z) - float(bmin.z))
        bbox_dims = (dx, dy, dz)
        bbox_span = max(dx, dy, dz)
        if bbox_span > 1e-3:
            bbox_center = (
                (float(bmin.x) + float(bmax.x)) * 0.5,
                (float(bmin.y) + float(bmax.y)) * 0.5,
                (float(bmin.z) + float(bmax.z)) * 0.5,
            )
    except Exception:
        pass

    used_children = False
    try:
        kids = [
            ch for ch in list(bone_node.children)
            if rt.isValidNode(ch)
            and not str(ch.name).startswith("__PiaoDai_")
            and not is_proxy_collider(ch)
        ]
        if kids:
            kx = sum(float(ch.transform.row4.x) for ch in kids) / len(kids)
            ky = sum(float(ch.transform.row4.y) for ch in kids) / len(kids)
            kz = sum(float(ch.transform.row4.z) for ch in kids) / len(kids)
            raw_v = (kx - pos[0], ky - pos[1], kz - pos[2])
            d_kid = v_len(raw_v)
            if d_kid > 1e-3:
                bone_len = d_kid
                z_axis = v_norm(raw_v, rot[0])
                seg_mid = ((pos[0] + kx) * 0.5, (pos[1] + ky) * 0.5, (pos[2] + kz) * 0.5)
                if bbox_center is not None and v_len(v_sub(bbox_center, seg_mid)) < bone_len * 0.65:
                    mid_world = bbox_center
                else:
                    mid_world = seg_mid
                used_children = True
    except Exception:
        pass

    if not used_children:
        if bbox_center is not None and bbox_span > 1e-3:
            mid_world = bbox_center
            bone_len = bbox_span
            dx, dy, dz = bbox_dims
            world_maj = (1.0, 0.0, 0.0) if (dx >= dy and dx >= dz) else (
                (0.0, 1.0, 0.0) if (dy >= dx and dy >= dz) else (0.0, 0.0, 1.0)
            )
            z_axis = max(rot, key=lambda ax: abs(v_dot(ax, world_maj)))
        else:
            z_axis = rot[2]
            mid_world = pos

    return rot, mid_world, z_axis, max(0.01, bone_len)


_MXS_COLLIDER_LINK_READY = False

_MXS_COLLIDER_LINK_SCRIPT = r"""
fn g_pd_link_collider_pos_only nd boneNode offX offY offZ =
(
    if not (isValidNode nd) or not (isValidNode boneNode) do return #(false, "节点无效")
    with animate off (
        local origTm = copy nd.transform
        try (
            nd.parent = undefined
            local pc = Position_Constraint()
            try (pc.relative = false) catch ()
            nd.pos.controller = pc
            pc.constraints.appendTarget boneNode 100.0
            local pl = Position_List()
            nd.pos.controller = pl
            local offCtrl = Position_XYZ()
            offCtrl.value = [offX, offY, offZ]
            pl.available.controller = offCtrl
            try (pl.setActive 2) catch (try (pl.active = 2) catch ())
            return #(true, "pos_constraint")
        ) catch (
            local err1 = (getCurrentException() as string)
            try (
                nd.parent = boneNode
                setInheritanceFlags nd #{1, 2, 3}
                nd.transform = origTm
                return #(true, "inherit_pos_only")
            ) catch (
                return #(false, err1 + " | fallback: " + (getCurrentException() as string))
            )
        )
    )
)
"""


def _ensure_mxs_collider_link_fn():
    global _MXS_COLLIDER_LINK_READY
    if _MXS_COLLIDER_LINK_READY:
        return True
    from pymxs import runtime as rt
    try:
        rt.execute(_MXS_COLLIDER_LINK_SCRIPT)
        if not hasattr(rt, "g_pd_link_collider_pos_only"):
            raise RuntimeError("g_pd_link_collider_pos_only 未成功注册")
        _MXS_COLLIDER_LINK_READY = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化碰撞体仅位移链接 MAXScript 失败:", exc)
        return False


def _assign_node_to_collider_layer(node):
    from pymxs import runtime as rt
    lm = getattr(rt, "LayerManager", None)
    if lm is None or not is_valid_node(node):
        return
    try:
        layer = lm.getLayerFromName(COLLIDER_LAYER_NAME)
        if layer is None:
            layer = lm.newLayerFromName(COLLIDER_LAYER_NAME)
        layer.addNode(node)
    except Exception:
        pass


def _resolve_node_by_handle(handle):
    if handle is None:
        return None
    from pymxs import runtime as rt
    try:
        nd = rt.maxOps.getNodeByHandle(int(handle))
        return nd if is_valid_node(nd) else None
    except Exception:
        return None


def _link_collider_to_bone(collider_node, bone_node, target_pos, position_only=False):
    from pymxs import runtime as rt

    if not is_valid_node(collider_node) or not is_valid_node(bone_node):
        return False, "骨骼或碰撞体节点无效"

    if not position_only:
        try:
            collider_node.parent = bone_node
            return True, "parent"
        except Exception as exc:
            return False, str(exc)

    if not _ensure_mxs_collider_link_fn():
        return False, "仅位移链接 MAXScript 未就绪"

    try:
        bone_p = bone_node.transform.row4
        off_x = float(target_pos[0]) - float(bone_p.x)
        off_y = float(target_pos[1]) - float(bone_p.y)
        off_z = float(target_pos[2]) - float(bone_p.z)
        res = rt.g_pd_link_collider_pos_only(collider_node, bone_node, off_x, off_y, off_z)
        if res is not None and len(res) >= 2:
            return bool(res[0]), str(res[1])
        return False, "MAXScript 链接函数未返回有效状态"
    except Exception as exc:
        print("[飘带插件] 碰撞体仅链接位移失败:", exc)
        return False, str(exc)


def create_aligned_constrained_capsule(
    bone_node,
    margin=1.0,
    color_rgb=DEFAULT_COLLIDER_COLOR,
    opacity=DEFAULT_COLLIDER_OPACITY,
    wireframe_box=False,
    position_only=False,
):
    from pymxs import runtime as rt
    import pymxs

    if bone_node is None or not rt.isValidNode(bone_node):
        return None

    m = max(0.0, float(margin))
    rot, mid_world, z_axis, bone_len = _compute_bone_centered_geometry(bone_node)
    radius = max(0.02, bone_len * 0.22 + min(m, bone_len * 0.5) * 0.35)
    height = max(radius * 2.1, bone_len)

    x_hint = rot[0] if abs(v_dot(rot[0], z_axis)) < 0.92 else rot[1]
    y_axis = v_norm(v_cross(z_axis, x_hint), rot[1])
    x_axis = v_norm(v_cross(y_axis, z_axis), rot[0])

    cap_origin = (
        mid_world[0] - z_axis[0] * (height * 0.5),
        mid_world[1] - z_axis[1] * (height * 0.5),
        mid_world[2] - z_axis[2] * (height * 0.5),
    )

    with pymxs.animate(False):
        cap = rt.Capsule()
        try:
            cap.heightType = 0
        except Exception:
            pass
        cap.radius = radius
        cap.height = height
        cap.name = rt.uniqueName("飘带碰撞胶囊_")
        cap.renderable = False
        cap.castShadows = False
        cap.receiveShadows = False
        cap.transform = rt.Matrix3(
            rt.Point3(x_axis[0], x_axis[1], x_axis[2]),
            rt.Point3(y_axis[0], y_axis[1], y_axis[2]),
            rt.Point3(z_axis[0], z_axis[1], z_axis[2]),
            rt.Point3(cap_origin[0], cap_origin[1], cap_origin[2]),
        )
        ok_link, link_msg = _link_collider_to_bone(cap, bone_node, cap_origin, position_only=bool(position_only))
        if not ok_link:
            print("[飘带插件] 胶囊体链接骨骼警告:", link_msg)
        _assign_node_to_collider_layer(cap)

    apply_collider_visual_style([cap], color_rgb=color_rgb, opacity=opacity, wireframe_box=wireframe_box)
    rt.redrawViews()
    return cap


def create_linked_sphere_to_bone(
    bone_node,
    margin=1.0,
    color_rgb=DEFAULT_COLLIDER_COLOR,
    opacity=DEFAULT_COLLIDER_OPACITY,
    wireframe_box=False,
    position_only=False,
):
    from pymxs import runtime as rt
    import pymxs

    if bone_node is None or not rt.isValidNode(bone_node):
        return None

    m = max(0.0, float(margin))
    _rot, mid_world, _z_axis, bone_len = _compute_bone_centered_geometry(bone_node)
    radius = max(0.02, bone_len * 0.25 + min(m, bone_len * 0.5) * 0.35)

    with pymxs.animate(False):
        sph = rt.Sphere()
        sph.radius = radius
        sph.pos = rt.Point3(mid_world[0], mid_world[1], mid_world[2])
        sph.name = rt.uniqueName("飘带碰撞球_")
        sph.renderable = False
        sph.castShadows = False
        sph.receiveShadows = False
        ok_link, link_msg = _link_collider_to_bone(sph, bone_node, mid_world, position_only=bool(position_only))
        if not ok_link:
            print("[飘带插件] 碰撞球链接骨骼警告:", link_msg)
        _assign_node_to_collider_layer(sph)

    apply_collider_visual_style([sph], color_rgb=color_rgb, opacity=opacity, wireframe_box=wireframe_box)
    rt.redrawViews()
    return sph


def create_aligned_proxy_for_bone(
    kind,
    bone_node,
    margin=1.0,
    color_rgb=DEFAULT_COLLIDER_COLOR,
    opacity=DEFAULT_COLLIDER_OPACITY,
    wireframe_box=False,
    position_only=False,
):
    if kind == "sphere":
        return create_linked_sphere_to_bone(
            bone_node, margin=margin, color_rgb=color_rgb, opacity=opacity,
            wireframe_box=wireframe_box, position_only=position_only,
        )
    if kind == "capsule":
        return create_aligned_constrained_capsule(
            bone_node, margin=margin, color_rgb=color_rgb, opacity=opacity,
            wireframe_box=wireframe_box, position_only=position_only,
        )

    from pymxs import runtime as rt
    import pymxs

    if bone_node is None or not rt.isValidNode(bone_node):
        return None

    m = max(0.0, float(margin))
    rot, mid_world, z_axis, bone_len = _compute_bone_centered_geometry(bone_node)
    x_hint = rot[0] if abs(v_dot(rot[0], z_axis)) < 0.92 else rot[1]
    y_axis = v_norm(v_cross(z_axis, x_hint), rot[1])
    x_axis = v_norm(v_cross(y_axis, z_axis), rot[0])
    base_rad = max(0.05, bone_len * 0.24 + min(m, bone_len * 0.5) * 0.30)

    with pymxs.animate(False):
        if kind == "tapered_capsule":
            height = max(base_rad * 1.4, bone_len)
            origin = v_sub(mid_world, v_scale(z_axis, height * 0.5))
            obj = rt.Cone(radius1=base_rad * 1.15, radius2=base_rad * 0.72, height=height)
            obj.name = rt.uniqueName("飘带碰撞锥台_")
            obj.transform = rt.Matrix3(rt.Point3(*x_axis), rt.Point3(*y_axis), rt.Point3(*z_axis), rt.Point3(*origin))
            link_pos = origin
        elif kind == "open_sleeve":
            height = max(base_rad * 2.2, bone_len * 1.15)
            origin = v_sub(mid_world, v_scale(z_axis, height * 0.5))
            obj = rt.Cone(radius1=base_rad * 1.55, radius2=base_rad * 2.05, height=height)
            obj.name = rt.uniqueName("飘带容纳套筒_")
            try:
                rt.setUserProp(obj, "piaodai_open_sleeve", True)
            except Exception:
                pass
            obj.transform = rt.Matrix3(rt.Point3(*x_axis), rt.Point3(*y_axis), rt.Point3(*z_axis), rt.Point3(*origin))
            link_pos = origin
        elif kind == "arc_shell":
            height = max(base_rad * 2.2, bone_len * 1.15)
            origin = v_sub(mid_world, v_scale(z_axis, height * 0.5))
            obj = rt.Tube(
                radius1=base_rad * 1.75,
                radius2=base_rad * 1.60,
                height=height,
                sides=24,
                heightsegs=1,
                capsegs=1,
                slice=True,
                sliceFrom=-100.0,
                sliceTo=100.0,
            )
            obj.name = rt.uniqueName("飘带弧形凹槽_")
            try:
                rt.setUserProp(obj, "piaodai_arc_shell", True)
            except Exception:
                pass
            obj.transform = rt.Matrix3(rt.Point3(*x_axis), rt.Point3(*y_axis), rt.Point3(*z_axis), rt.Point3(*origin))
            link_pos = origin
        elif kind == "ellipsoid":
            obj = rt.Sphere(radius=base_rad * 1.2)
            obj.name = rt.uniqueName("飘带碰撞椭球_")
            obj.transform = rt.Matrix3(
                rt.Point3(*(v_scale(x_axis, 1.05))),
                rt.Point3(*(v_scale(y_axis, 0.75))),
                rt.Point3(*(v_scale(z_axis, max(1.15, (bone_len * 0.55) / max(base_rad * 1.2, 0.05))))),
                rt.Point3(*mid_world),
            )
            link_pos = mid_world
        elif kind in ("obb", "box"):
            height = max(base_rad * 1.6, bone_len)
            origin = v_sub(mid_world, v_scale(z_axis, height * 0.5))
            obj = rt.Box(width=base_rad * 2.0, length=base_rad * 1.5, height=height)
            obj.name = rt.uniqueName("飘带碰撞盒_")
            obj.transform = rt.Matrix3(rt.Point3(*x_axis), rt.Point3(*y_axis), rt.Point3(*z_axis), rt.Point3(*origin))
            link_pos = origin
        elif kind == "plane":
            span = max(base_rad * 4.0, bone_len * 1.6)
            obj = rt.Plane(width=span, length=span, widthsegs=1, lengthsegs=1)
            obj.name = rt.uniqueName("飘带碰撞挡板_")
            obj.transform = rt.Matrix3(rt.Point3(*x_axis), rt.Point3(*y_axis), rt.Point3(*z_axis), rt.Point3(*mid_world))
            link_pos = mid_world
        else:
            return create_linked_sphere_to_bone(
                bone_node, margin=margin, color_rgb=color_rgb, opacity=opacity,
                wireframe_box=wireframe_box, position_only=position_only,
            )

        obj.renderable = False
        obj.castShadows = False
        obj.receiveShadows = False
        ok_link, link_msg = _link_collider_to_bone(obj, bone_node, link_pos, position_only=bool(position_only))
        if not ok_link:
            print("[飘带插件] 代理碰撞体链接骨骼警告:", link_msg)
        _assign_node_to_collider_layer(obj)

    apply_collider_visual_style([obj], color_rgb=color_rgb, opacity=opacity, wireframe_box=wireframe_box)
    rt.redrawViews()
    return obj


def clear_margin_visualization():
    from pymxs import runtime as rt
    import pymxs

    removed = 0
    with pymxs.animate(False), pymxs.undo(False):
        for entry in list(_MARGIN_SHELL_CACHE.values()):
            sh = _resolve_node_by_handle(entry.get("shell_handle")) if entry else None
            if sh is not None:
                try:
                    rt.delete(sh)
                    removed += 1
                except Exception:
                    pass
        _MARGIN_SHELL_CACHE.clear()
        for src_h, orig_xr in list(_MARGIN_XRAY_SAVED.items()):
            src_nd = _resolve_node_by_handle(src_h)
            if src_nd is not None:
                try:
                    src_nd.xray = bool(orig_xr)
                except Exception:
                    pass
        _MARGIN_XRAY_SAVED.clear()
        for obj in list(rt.objects):
            if is_valid_node(obj) and str(obj.name).startswith(MARGIN_SHELL_PREFIX):
                try:
                    rt.delete(obj)
                    removed += 1
                except Exception:
                    pass
    return removed


def _apply_capsule_shell_geom(sh, p0, p1, r_eff):
    from pymxs import runtime as rt

    r_eff = max(0.01, float(r_eff))
    ax = v_sub(p1, p0)
    seg_len = v_len(ax)
    z_axis = v_scale(ax, 1.0 / seg_len) if seg_len > 1e-5 else (0.0, 0.0, 1.0)
    up_hint = (1.0, 0.0, 0.0) if abs(z_axis[0]) < 0.85 else (0.0, 1.0, 0.0)
    y_axis = v_norm(v_cross(z_axis, up_hint), (0.0, 1.0, 0.0))
    x_axis = v_norm(v_cross(y_axis, z_axis), (1.0, 0.0, 0.0))
    origin = v_sub(p0, v_scale(z_axis, r_eff))
    total_h = max(r_eff * 2.02, seg_len + r_eff * 2.0)

    try:
        sh.heightType = 0
    except Exception:
        pass
    sh.radius = max(0.01, float(r_eff))
    sh.height = float(total_h)
    sh.transform = rt.Matrix3(
        rt.Point3(x_axis[0], x_axis[1], x_axis[2]),
        rt.Point3(y_axis[0], y_axis[1], y_axis[2]),
        rt.Point3(z_axis[0], z_axis[1], z_axis[2]),
        rt.Point3(origin[0], origin[1], origin[2]),
    )


def _extract_welded_mesh_data(src_node):
    from pymxs import runtime as rt

    if not is_valid_node(src_node):
        return None
    tmesh = None
    try:
        tmesh = rt.snapshotAsMesh(src_node)
        n_verts = int(rt.getNumVerts(tmesh))
        n_faces = int(rt.getNumFaces(tmesh))
        if n_verts < 3 or n_faces < 1:
            return None
        verts = []
        for vi in range(1, n_verts + 1):
            vp = rt.getVert(tmesh, vi)
            verts.append((float(vp.x), float(vp.y), float(vp.z)))
        faces = []
        v_norm_acc = [(0.0, 0.0, 0.0)] * n_verts
        for fi in range(1, n_faces + 1):
            fc = rt.getFace(tmesh, fi)
            i0, i1, i2 = int(fc.x) - 1, int(fc.y) - 1, int(fc.z) - 1
            if i0 < 0 or i1 < 0 or i2 < 0 or i0 >= n_verts or i1 >= n_verts or i2 >= n_verts:
                continue
            faces.append((i0, i1, i2))
            e1 = v_sub(verts[i1], verts[i0])
            e2 = v_sub(verts[i2], verts[i0])
            fn = v_cross(e1, e2)
            v_norm_acc[i0] = v_add(v_norm_acc[i0], fn)
            v_norm_acc[i1] = v_add(v_norm_acc[i1], fn)
            v_norm_acc[i2] = v_add(v_norm_acc[i2], fn)

        if not faces:
            return None

        buckets = {}
        for vi, p in enumerate(verts):
            key = (int(round(p[0] * 1000.0)), int(round(p[1] * 1000.0)), int(round(p[2] * 1000.0)))
            acc = buckets.get(key)
            buckets[key] = v_norm_acc[vi] if acc is None else v_add(acc, v_norm_acc[vi])

        welded = []
        for vi, p in enumerate(verts):
            key = (int(round(p[0] * 1000.0)), int(round(p[1] * 1000.0)), int(round(p[2] * 1000.0)))
            welded.append(v_norm(buckets[key], (0.0, 0.0, 1.0)))
        return verts, welded, faces
    except Exception:
        return None
    finally:
        if tmesh is not None:
            try:
                rt.delete(tmesh)
            except Exception:
                pass


def _build_welded_extruded_mesh(src_node, margin, mesh_data=None, tri_col=None):
    from pymxs import runtime as rt

    if tri_col is not None and tri_col.get("verts") and tri_col.get("normals") and tri_col.get("faces"):
        data = (tri_col["verts"], tri_col["normals"], tri_col["faces"])
    else:
        data = mesh_data if mesh_data is not None else _extract_welded_mesh_data(src_node)
    if data is None:
        return None, None
    verts, normals, faces = data
    try:
        m = float(margin)
        out_verts = [v_add(p, v_scale(n_u, m)) for p, n_u in zip(verts, normals)]
        ms_verts = rt.Array(*(rt.Point3(v[0], v[1], v[2]) for v in out_verts))
        ms_faces = rt.Array(*(rt.Point3(f[0] + 1, f[1] + 1, f[2] + 1) for f in faces))
        sh = rt.Mesh(vertices=ms_verts, faces=ms_faces)
        sh.transform = rt.Matrix3(1)
        return sh, data
    except Exception:
        return None, None


def _is_node_deforming_mesh(node, submesh_spec=None):
    """判断节点是否会产生顶点级变形（局部蒙皮、Skin 蒙皮或任意修改器栈）；刚体模型返回 False。"""
    if submesh_spec is not None:
        return True
    if not is_valid_node(node):
        return False
    if has_skin_modifier(node):
        return True
    try:
        mods = getattr(node, "modifiers", None)
        if mods is not None and len(mods) > 0:
            return True
    except Exception:
        pass
    return False


def has_active_margin_shells():
    return bool(_MARGIN_SHELL_CACHE)


def has_active_deforming_margin_shells():
    """O(1) 判断当前视口中是否有需要随时间帧/姿态动态跟随的变形模型力场壳。"""
    for entry in _MARGIN_SHELL_CACHE.values():
        if entry and entry.get("is_deforming"):
            return True
    return False


def _update_welded_shell_verts_in_place(sh, verts, normals, margin):
    """通过原生 MAXScript 原地刷新已有力场壳顶点（零删旧重建闪烁、毫秒级响应）。"""
    from pymxs import runtime as rt
    if sh is None or not is_valid_node(sh) or not _ensure_mxs_mesh_helpers():
        return False
    m = float(margin)
    flat = []
    for p, n_u in zip(verts, normals):
        flat.append(float(p[0] + n_u[0] * m))
        flat.append(float(p[1] + n_u[1] * m))
        flat.append(float(p[2] + n_u[2] * m))
    try:
        return bool(rt.g_pd_update_mesh_verts(sh, rt.Array(*flat)))
    except Exception:
        return False


def update_margin_visualization(
    target_nodes,
    margin=1.0,
    enabled=True,
    color_rgb=(90, 215, 255),
    opacity=32,
    wireframe_box=False,
    mesh_mode="auto",
    in_place_only=False,
    precomputed_cols_by_cid=None,
    redraw=True,
    appearance_only=False,
):
    """所见即所得碰撞力场壳示意（v2.2.1：刚体模型自动父子跟随 + 变形/蒙皮模型原生原地刷新顶点零脱节）。"""
    from pymxs import runtime as rt
    import pymxs

    if not enabled or not target_nodes:
        clear_margin_visualization()
        return 0

    m_raw = float(margin)
    r, g, b = (max(0, min(255, int(c))) for c in color_rgb)
    op = max(1.0, min(100.0, float(opacity)))
    mat = _get_or_create_collider_material(MARGIN_MAT_NAME, (r, g, b), op, self_illum=65.0)
    pre_map = precomputed_cols_by_cid if isinstance(precomputed_cols_by_cid, dict) else {}

    norm_targets = []
    for item in target_nodes:
        if isinstance(item, dict):
            nd = item.get("node")
            if is_valid_node(nd):
                norm_targets.append({
                    "cid": item.get("cid", int(nd.inode.handle)),
                    "node": nd,
                    "submesh_spec": item.get("submesh_spec"),
                    "repel_cfg": item.get("repel_cfg"),
                    "label": str(item.get("label") or nd.name),
                })
        elif is_valid_node(item):
            norm_targets.append({
                "cid": int(item.inode.handle),
                "node": item,
                "submesh_spec": None,
                "repel_cfg": None,
                "label": str(item.name),
            })

    if not norm_targets:
        clear_margin_visualization()
        return 0

    target_cids = {t["cid"] for t in norm_targets}

    with pymxs.animate(False), pymxs.undo(False):
        for ck in list(_MARGIN_SHELL_CACHE.keys()):
            if ck not in target_cids:
                entry = _MARGIN_SHELL_CACHE.pop(ck, None)
                sh_old = _resolve_node_by_handle(entry.get("shell_handle")) if entry else None
                if sh_old is not None:
                    try:
                        rt.delete(sh_old)
                    except Exception:
                        pass

        if not _MARGIN_SHELL_CACHE:
            for obj in list(rt.objects):
                if is_valid_node(obj) and str(obj.name).startswith(MARGIN_SHELL_PREFIX):
                    try:
                        rt.delete(obj)
                    except Exception:
                        pass

        created_or_updated = 0
        inward_xray_handles = set()
        for item in norm_targets:
            ck = item["cid"]
            node = item["node"]
            sub_spec = item["submesh_spec"]
            rep_cfg = item["repel_cfg"]
            _pending_new_sh = None
            try:
                cached_pre = _MARGIN_SHELL_CACHE.get(ck)
                cached_dec_plan = cached_pre.get("decimate_plan") if cached_pre else None
                col = pre_map.get(ck)
                if col is None:
                    col = extract_collider_at_current_time(
                        node,
                        mesh_mode=mesh_mode,
                        repel_cfg=rep_cfg,
                        live_preview=True,
                        decimate_plan=cached_dec_plan,
                        submesh_spec=sub_spec,
                        cid=ck,
                    )
                if col is None:
                    continue

                col_for_rep = dict(col)
                if isinstance(rep_cfg, dict):
                    col_for_rep["repel_enabled"] = bool(rep_cfg.get("repel_enabled", False))
                    col_for_rep["repel_strength"] = float(rep_cfg.get("repel_strength", 0.0))
                    col_for_rep["margin_offset"] = float(rep_cfg.get("margin_offset", col.get("margin_offset", 0.0)))
                    col_for_rep["margin_override"] = bool(rep_cfg.get("margin_override", col.get("margin_override", False)))
                    if rep_cfg.get("margin_value") is not None:
                        col_for_rep["margin_value"] = float(rep_cfg["margin_value"])
                    if "inverted" in rep_cfg:
                        col_for_rep["inverted"] = bool(rep_cfg.get("inverted", False))
                col_base_m = _get_collider_base_margin(col_for_rep, m_raw)
                _rs, rep_z = _collider_repel_zone(col_for_rep, col_base_m)
                is_inverted = bool(col_for_rep.get("inverted", False))
                eff_m_raw = col_base_m + rep_z
                eff_m = (-eff_m_raw) if is_inverted else eff_m_raw
                if abs(eff_m) <= 1e-4:
                    eff_m = -0.01 if is_inverted else 0.01
                if eff_m < -1e-4:
                    src_h = int(node.inode.handle)
                    inward_xray_handles.add(src_h)
                    if src_h not in _MARGIN_XRAY_SAVED:
                        try:
                            _MARGIN_XRAY_SAVED[src_h] = bool(node.xray)
                        except Exception:
                            _MARGIN_XRAY_SAVED[src_h] = False
                    try:
                        if not bool(node.xray):
                            node.xray = True
                    except Exception:
                        pass
                item_rgb = CONTAIN_MARGIN_DEFAULT_COLOR if is_inverted else (r, g, b)
                item_mat = _get_or_create_collider_material(CONTAIN_MARGIN_MAT_NAME, CONTAIN_MARGIN_DEFAULT_COLOR, op, self_illum=65.0) if is_inverted else mat

                ctype = col.get("type")
                want_type = "welded_mesh" if ctype in ("mesh_ray", "mesh_tri") else ctype
                is_deforming_mesh = bool(_is_node_deforming_mesh(node, sub_spec))

                cached = _MARGIN_SHELL_CACHE.get(ck)
                old_sh = _resolve_node_by_handle(cached.get("shell_handle")) if cached else None
                sh = old_sh if (cached and cached.get("type") == want_type and old_sh is not None) else None
                if sh is None and old_sh is not None:
                    try:
                        rt.delete(old_sh)
                    except Exception:
                        pass

                cached_dec_plan_next = col.get("_decimate_plan") or cached_dec_plan
                last_m = float(cached.get("last_m", -999.0)) if cached else -999.0
                cached_nv = int(cached.get("n_verts", 0)) if cached else 0
                cached_nf = int(cached.get("n_faces", 0)) if cached else 0
                new_nv, new_nf = cached_nv, cached_nf

                if want_type == "sphere":
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Sphere()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    sh.radius = max(0.01, float(col["radius"]) + eff_m)
                    c = col["center"]
                    sh.pos = rt.Point3(c[0], c[1], c[2])

                elif want_type == "capsule":
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Capsule()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    _apply_capsule_shell_geom(sh, col["p0"], col["p1"], float(col["radius"]) + eff_m)

                elif want_type in ("box", "obb"):
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Box()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    hx, hy, hz = col.get("half_extents") or col.get("half")
                    sh.width = max(0.01, (hx + eff_m) * 2.0)
                    sh.length = max(0.01, (hy + eff_m) * 2.0)
                    sh.height = max(0.01, (hz + eff_m) * 2.0)
                    rot = col.get("axes") or col.get("rot")
                    c = col["center"]
                    origin = v_sub(c, v_scale(rot[2], max(0.01, hz + eff_m)))
                    sh.transform = rt.Matrix3(
                        rt.Point3(rot[0][0], rot[0][1], rot[0][2]),
                        rt.Point3(rot[1][0], rot[1][1], rot[1][2]),
                        rt.Point3(rot[2][0], rot[2][1], rot[2][2]),
                        rt.Point3(origin[0], origin[1], origin[2]),
                    )

                elif want_type in ("tapered_capsule", "open_sleeve"):
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Cone()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    p0, p1 = col["p0"], col["p1"]
                    ax_v = v_sub(p1, p0)
                    seg_l = v_len(ax_v)
                    z_ax = v_scale(ax_v, 1.0 / seg_l) if seg_l > 1e-5 else (0.0, 0.0, 1.0)
                    up_h = (1.0, 0.0, 0.0) if abs(z_ax[0]) < 0.85 else (0.0, 1.0, 0.0)
                    y_ax = v_norm(v_cross(z_ax, up_h), (0.0, 1.0, 0.0))
                    x_ax = v_norm(v_cross(y_ax, z_ax), (1.0, 0.0, 0.0))
                    r0_c, r1_c = float(col["r0"]), float(col["r1"])
                    dr_c = r1_c - r0_c
                    slant_c = math.hypot(max(seg_l, 1e-4), dr_c)
                    cos_a = max(0.2, max(seg_l, 1e-4) / max(slant_c, 1e-4))
                    radial_m = eff_m / cos_a
                    sh.radius1 = max(0.01, r0_c + radial_m)
                    sh.radius2 = max(0.01, r1_c + radial_m)
                    sh.height = max(0.05, seg_l)
                    sh.transform = rt.Matrix3(rt.Point3(*x_ax), rt.Point3(*y_ax), rt.Point3(*z_ax), rt.Point3(*p0))

                elif want_type == "arc_shell":
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Tube(sides=20, heightsegs=1, capsegs=1, slice=True)
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    p0, p1 = col["p0"], col["p1"]
                    ax_v = v_sub(p1, p0)
                    seg_l = v_len(ax_v)
                    z_ax = v_scale(ax_v, 1.0 / seg_l) if seg_l > 1e-5 else (0.0, 0.0, 1.0)
                    u_ax = col["u_axis"]
                    v_ax = v_norm(v_cross(z_ax, u_ax), col["v_axis"])
                    h_deg = math.degrees(float(col.get("half_angle_rad", math.pi * 0.55)))
                    r_vis = max(0.02, float(col["r0"]) + eff_m)
                    sh.radius1 = r_vis
                    sh.radius2 = max(0.01, r_vis * 0.94)
                    sh.height = max(0.05, seg_l)
                    if h_deg >= 179.5:
                        sh.slice = False
                    else:
                        sh.slice = True
                        sh.sliceFrom = -h_deg
                        sh.sliceTo = h_deg
                    sh.transform = rt.Matrix3(rt.Point3(*u_ax), rt.Point3(*v_ax), rt.Point3(*z_ax), rt.Point3(*p0))

                elif want_type == "ellipsoid":
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Sphere()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    sh.radius = 1.0
                    ra, rb, rc = col["radii"]
                    rot = col["axes"]
                    c = col["center"]
                    sh.transform = rt.Matrix3(
                        rt.Point3(*(v_scale(rot[0], max(0.01, ra + eff_m)))),
                        rt.Point3(*(v_scale(rot[1], max(0.01, rb + eff_m)))),
                        rt.Point3(*(v_scale(rot[2], max(0.01, rc + eff_m)))),
                        rt.Point3(*c),
                    )

                elif want_type == "plane":
                    if sh is not None:
                        try:
                            if sh.parent is not None:
                                sh.parent = None
                            sh.transform = rt.Matrix3(1)
                        except Exception:
                            pass
                    else:
                        sh = rt.Plane()
                        sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                        _pending_new_sh = sh
                    hx, hy = col.get("half_extents", (20.0, 20.0))
                    rot = col["axes"]
                    pt = v_add(col["point"], v_scale(col.get("normal") or rot[2], eff_m))
                    sh.width = max(0.2, float(hx) * 2.0)
                    sh.length = max(0.2, float(hy) * 2.0)
                    sh.widthsegs = 1
                    sh.lengthsegs = 1
                    sh.transform = rt.Matrix3(rt.Point3(*rot[0]), rt.Point3(*rot[1]), rt.Point3(*rot[2]), rt.Point3(*pt))

                elif want_type == "welded_mesh":
                    margin_changed = abs(last_m - eff_m) > 1e-5
                    tri_src = col if (ctype == "mesh_tri" and col.get("verts") and col.get("normals") and col.get("faces")) else None

                    if is_deforming_mesh:
                        src_data = (tri_src["verts"], tri_src["normals"], tri_src["faces"]) if tri_src is not None else _extract_welded_mesh_data(node)
                        if src_data is not None:
                            s_verts, s_norms, s_faces = src_data
                            new_nv, new_nf = len(s_verts), len(s_faces)
                            updated_ok = False
                            if sh is not None and cached_nv == new_nv and cached_nf == new_nf:
                                try:
                                    if sh.parent is not None:
                                        sh.parent = None
                                    sh.transform = rt.Matrix3(1)
                                except Exception:
                                    pass
                                updated_ok = _update_welded_shell_verts_in_place(sh, s_verts, s_norms, eff_m)
                            if not updated_ok:
                                if sh is not None:
                                    try:
                                        rt.delete(sh)
                                    except Exception:
                                        pass
                                sh, _ = _build_welded_extruded_mesh(node, eff_m, mesh_data=src_data, tri_col=None)
                                if sh is not None:
                                    sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                                    _pending_new_sh = sh
                        else:
                            if sh is not None:
                                try:
                                    rt.delete(sh)
                                except Exception:
                                    pass
                            sh = None
                            col_cap = extract_collider_at_current_time(node, mesh_mode="capsule")
                            if col_cap and col_cap.get("type") == "capsule":
                                sh = rt.Capsule()
                                _apply_capsule_shell_geom(sh, col_cap["p0"], col_cap["p1"], float(col_cap["radius"]) + eff_m)
                    else:
                        if appearance_only and sh is not None and not margin_changed:
                            sh.wirecolor = rt.Color(item_rgb[0], item_rgb[1], item_rgb[2])
                            sh.boxMode = bool(wireframe_box)
                            sh.material = item_mat
                            try:
                                if sh.parent != node:
                                    sh.parent = node
                            except Exception:
                                pass
                            created_or_updated += 1
                            continue

                        src_data = (tri_src["verts"], tri_src["normals"], tri_src["faces"]) if tri_src is not None else _extract_welded_mesh_data(node)
                        if src_data is not None:
                            s_verts, s_norms, s_faces = src_data
                            new_nv, new_nf = len(s_verts), len(s_faces)
                            updated_ok = False
                            if sh is not None and cached_nv == new_nv and cached_nf == new_nf:
                                try:
                                    if sh.parent is not None:
                                        sh.parent = None
                                    sh.transform = rt.Matrix3(1)
                                except Exception:
                                    pass
                                updated_ok = _update_welded_shell_verts_in_place(sh, s_verts, s_norms, eff_m)
                            if not updated_ok:
                                if sh is not None:
                                    try:
                                        rt.delete(sh)
                                    except Exception:
                                        pass
                                sh, _ = _build_welded_extruded_mesh(node, eff_m, mesh_data=src_data, tri_col=None)
                                if sh is not None:
                                    sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                                    _pending_new_sh = sh
                        else:
                            if sh is not None:
                                try:
                                    rt.delete(sh)
                                except Exception:
                                    pass
                            sh = None
                            col_cap = extract_collider_at_current_time(node, mesh_mode="capsule")
                            if col_cap and col_cap.get("type") == "capsule":
                                sh = rt.Capsule()
                                _apply_capsule_shell_geom(sh, col_cap["p0"], col_cap["p1"], float(col_cap["radius"]) + eff_m)

                if sh is None:
                    continue

                sh.name = MARGIN_SHELL_PREFIX + str(item["label"])
                sh.renderable = False
                sh.castShadows = False
                sh.receiveShadows = False
                sh.wirecolor = rt.Color(item_rgb[0], item_rgb[1], item_rgb[2])
                sh.boxMode = bool(wireframe_box)
                sh.xray = False
                sh.material = item_mat
                sh.isFrozen = True
                sh.showFrozenInGray = False
                _assign_node_to_collider_layer(sh)
                allow_parent_link = (not is_deforming_mesh) and (want_type != "ellipsoid")
                if allow_parent_link:
                    try:
                        if sh.parent != node:
                            sh.parent = node
                    except Exception:
                        pass
                else:
                    try:
                        if sh.parent is not None:
                            sh.parent = None
                    except Exception:
                        pass

                _MARGIN_SHELL_CACHE[ck] = {
                    "shell_handle": int(sh.inode.handle),
                    "type": want_type,
                    "mesh_mode": mesh_mode,
                    "last_m": eff_m,
                    "is_deforming": is_deforming_mesh,
                    "n_verts": new_nv,
                    "n_faces": new_nf,
                    "decimate_plan": cached_dec_plan_next if want_type == "welded_mesh" else None,
                }
                _pending_new_sh = None
                created_or_updated += 1
            except Exception as exc:
                if _pending_new_sh is not None and is_valid_node(_pending_new_sh):
                    try:
                        rt.delete(_pending_new_sh)
                    except Exception:
                        pass
                print("[飘带插件] 更新安全边距示意失败:", exc)

        for src_h in list(_MARGIN_XRAY_SAVED.keys()):
            if src_h not in inward_xray_handles:
                orig_xr = _MARGIN_XRAY_SAVED.pop(src_h, False)
                src_nd = _resolve_node_by_handle(src_h)
                if src_nd is not None:
                    try:
                        src_nd.xray = bool(orig_xr)
                    except Exception:
                        pass

    if redraw:
        rt.redrawViews()
    return created_or_updated


def clear_cloth_samples_preview():
    """清理视口中显示的布面防穿采样点辅助网格（不污染撤销栈）。"""
    from pymxs import runtime as rt
    import pymxs

    removed = 0
    with pymxs.animate(False), pymxs.undo(False):
        existing = rt.getNodeByName(CLOTH_PTS_NODE_NAME, exact=True, all=True)
        if existing:
            for nd in list(existing):
                if is_valid_node(nd):
                    try:
                        rt.delete(nd)
                        removed += 1
                    except Exception:
                        pass
    return removed


def _compute_cloth_sample_world_points(cloth_samples, entries):
    """按当前骨骼链条姿态实时求值所有布面采样点的世界坐标。"""
    if not cloth_samples or not entries:
        return []
    num_c = len(entries)
    jpos_all = []
    wfs_all = []
    for e in entries:
        frms = e.get("world_frames") or e.get("base_world_frames") or []
        lens = e.get("lengths") or []
        rp = e.get("root_pos")
        if rp is None:
            pts_src = e.get("positions")
            rp = pts_src[0] if pts_src else (0.0, 0.0, 0.0)
        pts = []
        acc = rp
        for j in range(len(frms)):
            pts.append(acc)
            L = lens[j] if j < len(lens) else 1.0
            acc = v_add(acc, v_scale(frms[j][2], L))
        jpos_all.append(pts)
        wfs_all.append(frms)

    out_pts = []
    for sample in cloth_samples:
        infs = sample.get("influences")
        if not infs:
            continue
        px = py = pz = 0.0
        w_tot = 0.0
        for ci, ji, wv, loc in infs:
            if ci >= num_c or ji >= len(wfs_all[ci]):
                continue
            jp = jpos_all[ci][ji]
            wf = wfs_all[ci][ji]
            lx, ly, lz = loc
            px += wv * (jp[0] + wf[0][0] * lx + wf[1][0] * ly + wf[2][0] * lz)
            py += wv * (jp[1] + wf[0][1] * lx + wf[1][1] * ly + wf[2][1] * lz)
            pz += wv * (jp[2] + wf[0][2] * lx + wf[1][2] * ly + wf[2][2] * lz)
            w_tot += wv
        if w_tot > 1e-5:
            out_pts.append((px / w_tot, py / w_tot, pz / w_tot))
    return out_pts


def update_cloth_samples_preview(cloth_samples, entries, enabled=True, marker_radius=None):
    """在视口中用单个冻结不可渲染网格轻量化显示布面防穿采样点（金黄小菱形），不污染撤销栈。"""
    from pymxs import runtime as rt
    import pymxs

    if not enabled or not cloth_samples or not entries:
        clear_cloth_samples_preview()
        return 0

    pts = _compute_cloth_sample_world_points(cloth_samples, entries)
    if not pts:
        clear_cloth_samples_preview()
        return 0

    if marker_radius is None:
        all_lens = [L for e in entries for L in (e.get("lengths") or []) if L > 1e-3]
        avg_l = (sum(all_lens) / float(len(all_lens))) if all_lens else 10.0
        rad = max(0.005, min(2.2, avg_l * 0.08))
    else:
        rad = max(0.005, float(marker_radius))

    # 优先走原生 MAXScript 单次批量生成四面体网格，大幅提速拖动时间轴时的布面点刷新
    use_mxs_pts = _ensure_mxs_mesh_helpers() and hasattr(rt, "g_pd_update_cloth_pts_mesh")
    if not use_mxs_pts:
        verts = []
        faces = []
        r_z = rad * 1.15
        r_xy = rad * 0.95
        for idx, (x, y, z) in enumerate(pts):
            base = idx * 4 + 1
            verts.append(rt.Point3(x, y, z + r_z))
            verts.append(rt.Point3(x + r_xy, y - r_xy * 0.58, z - r_z * 0.5))
            verts.append(rt.Point3(x - r_xy, y - r_xy * 0.58, z - r_z * 0.5))
            verts.append(rt.Point3(x, y + r_xy * 1.15, z - r_z * 0.5))
            faces.append(rt.Point3(base, base + 1, base + 2))
            faces.append(rt.Point3(base, base + 2, base + 3))
            faces.append(rt.Point3(base, base + 3, base + 1))
            faces.append(rt.Point3(base + 1, base + 3, base + 2))

    with pymxs.animate(False), pymxs.undo(False):
        node = None
        existing = rt.getNodeByName(CLOTH_PTS_NODE_NAME, exact=True, all=True)
        if existing:
            for nd in list(existing):
                if is_valid_node(nd):
                    if node is None:
                        node = nd
                    else:
                        try:
                            rt.delete(nd)
                        except Exception:
                            pass
        if node is None:
            node = rt.Editable_Mesh()
            node.name = CLOTH_PTS_NODE_NAME
            mat = _get_or_create_collider_material(CLOTH_PTS_MAT_NAME, (255, 220, 55), 88.0, self_illum=95.0)
            node.wirecolor = rt.Color(255, 220, 55)
            node.material = mat
            node.renderable = False
            node.castShadows = False
            node.receiveShadows = False
            node.backfacecull = False
            node.showFrozenInGray = False
            node.isFrozen = True
            lm = getattr(rt, "LayerManager", None)
            if lm is not None:
                try:
                    lyr = lm.getLayerFromName(CLOTH_PTS_LAYER_NAME)
                    if lyr is None:
                        lyr = lm.newLayerFromName(CLOTH_PTS_LAYER_NAME)
                    lyr.addNode(node)
                except Exception:
                    pass

        try:
            if use_mxs_pts:
                flat_pts = []
                for x, y, z in pts:
                    flat_pts.append(float(x))
                    flat_pts.append(float(y))
                    flat_pts.append(float(z))
                rt.g_pd_update_cloth_pts_mesh(node, rt.Array(*flat_pts), float(rad))
            else:
                rt.setMesh(node, vertices=rt.Array(*verts), faces=rt.Array(*faces))
                rt.update(node)
        except Exception as exc:
            print("[飘带插件] 更新布面采样点预览失败:", exc)
            return 0

    return len(pts)


# =============================================================================
# 物理防炸三件套（v2.5.0）：高速位移抑制/瞬移截断 + 单节最大折角限位 + 链间轻量互斥
# =============================================================================

def compute_damped_carry_root(d_root, root_loc_w=(1.0, 1.0, 1.0), max_root_step=0.0, inertia_scale=1.0):
    wx = max(0.0, min(1.0, float(root_loc_w[0])))
    wy = max(0.0, min(1.0, float(root_loc_w[1])))
    wz = max(0.0, min(1.0, float(root_loc_w[2])))
    isc = max(0.0, min(1.0, float(inertia_scale)))
    dx, dy, dz = float(d_root[0]), float(d_root[1]), float(d_root[2])

    cap_ratio = 1.0
    mstep = float(max_root_step)
    if mstep > 1e-5:
        step_len = math.sqrt(dx * dx + dy * dy + dz * dz)
        if step_len > mstep:
            cap_ratio = mstep / step_len

    eff_x = wx * isc * cap_ratio
    eff_y = wy * isc * cap_ratio
    eff_z = wz * isc * cap_ratio
    return (dx * (1.0 - eff_x), dy * (1.0 - eff_y), dz * (1.0 - eff_z))


def apply_max_bend_angle_limit(ref_dir, solved_dir, solved_side, max_bend_deg=0.0):
    lim_deg = float(max_bend_deg)
    if lim_deg <= 1e-4 or lim_deg >= 179.5:
        return solved_dir, solved_side, False
    r_d = v_norm(ref_dir, (0.0, 0.0, 1.0))
    s_d = v_norm(solved_dir, r_d)
    cos_lim = math.cos(math.radians(lim_deg))
    dot_v = max(-1.0, min(1.0, v_dot(r_d, s_d)))
    if dot_v >= cos_lim:
        return s_d, solved_side, False

    perp = v_sub(s_d, v_scale(r_d, dot_v))
    if v_len(perp) < 1e-6:
        perp = _tangent_hint(r_d, solved_side)
    else:
        perp = v_norm(perp, solved_side)
    sin_lim = math.sqrt(max(0.0, 1.0 - cos_lim * cos_lim))
    clamped_dir = v_norm(v_add(v_scale(r_d, cos_lim), v_scale(perp, sin_lim)), r_d)
    rot_back = m_min_rotation(s_d, clamped_dir)
    clamped_side = v_norm(vm_mul(solved_side, rot_back), solved_side)
    return clamped_dir, clamped_side, True


def closest_points_segments(p0, p1, q0, q1):
    u = v_sub(p1, p0)
    v = v_sub(q1, q0)
    w = v_sub(p0, q0)
    a = v_dot(u, u)
    b = v_dot(u, v)
    c = v_dot(v, v)
    d = v_dot(u, w)
    e = v_dot(v, w)
    D = a * c - b * b

    sN = 0.0
    sD = D
    tN = 0.0
    tD = D

    if D < 1e-10:
        sN = 0.0
        sD = 1.0
        tN = e
        tD = c
    else:
        sN = b * e - c * d
        tN = a * e - b * d
        if sN < 0.0:
            sN = 0.0
            tN = e
            tD = c
        elif sN > sD:
            sN = sD
            tN = e + b
            tD = c

    if tN < 0.0:
        tN = 0.0
        if -d < 0.0:
            sN = 0.0
        elif -d > a:
            sN = sD
        else:
            sN = -d
            sD = a
    elif tN > tD:
        tN = tD
        if (-d + b) < 0.0:
            sN = 0.0
        elif (-d + b) > a:
            sN = sD
        else:
            sN = -d + b
            sD = a

    sc = 0.0 if abs(sN) < 1e-12 or abs(sD) < 1e-12 else (sN / sD)
    tc = 0.0 if abs(tN) < 1e-12 or abs(tD) < 1e-12 else (tN / tD)
    sc = max(0.0, min(1.0, sc))
    tc = max(0.0, min(1.0, tc))
    cp = v_add(p0, v_scale(u, sc))
    cq = v_add(q0, v_scale(v, tc))
    return sc, tc, cp, cq, v_len(v_sub(cp, cq))


def compute_chain_self_rest_dists(chain_roots, chain_frames, chain_lengths, self_radius, start_joint=1):
    rest_pairs = {}
    rad = float(self_radius)
    if rad <= 1e-5 or len(chain_frames) < 2:
        return rest_pairs
    min_d = rad * 2.0
    sj = max(0, int(start_joint))
    num_c = len(chain_frames)
    segs = []
    for ci in range(num_c):
        pts = []
        acc = chain_roots[ci]
        for j, L in enumerate(chain_lengths[ci]):
            tip = v_add(acc, v_scale(chain_frames[ci][j][2], L))
            pts.append((acc, tip))
            acc = tip
        segs.append(pts)

    for ca in range(num_c):
        for cb in range(ca + 1, num_c):
            for ja in range(sj, len(segs[ca])):
                pa0, pa1 = segs[ca][ja]
                for jb in range(sj, len(segs[cb])):
                    pb0, pb1 = segs[cb][jb]
                    _s, _t, _cp, _cq, dist = closest_points_segments(pa0, pa1, pb0, pb1)
                    if dist < min_d:
                        rest_pairs[(ca, ja, cb, jb)] = dist
    return rest_pairs


def resolve_chain_self_collision(
    chain_frames,
    chain_roots,
    chain_lengths,
    self_radius=0.0,
    start_joint=1,
    rest_pair_dists=None,
    passes=2,
):
    rad = float(self_radius)
    num_c = len(chain_frames)
    if rad <= 1e-5 or num_c < 2:
        return False, set()

    sj = max(0, int(start_joint))
    min_d_full = rad * 2.0
    any_hit = False
    touched = set()

    for _p in range(max(1, int(passes))):
        segs = []
        aabbs = []
        for ci in range(num_c):
            acc = chain_roots[ci]
            x0 = x1 = acc[0]
            y0 = y1 = acc[1]
            z0 = z1 = acc[2]
            c_segs = []
            for j, L in enumerate(chain_lengths[ci]):
                tip = v_add(acc, v_scale(chain_frames[ci][j][2], L))
                c_segs.append((acc, tip))
                if tip[0] < x0: x0 = tip[0]
                elif tip[0] > x1: x1 = tip[0]
                if tip[1] < y0: y0 = tip[1]
                elif tip[1] > y1: y1 = tip[1]
                if tip[2] < z0: z0 = tip[2]
                elif tip[2] > z1: z1 = tip[2]
                acc = tip
            segs.append(c_segs)
            aabbs.append((x0 - min_d_full, y0 - min_d_full, z0 - min_d_full, x1 + min_d_full, y1 + min_d_full, z1 + min_d_full))

        push_acc = [[(0.0, 0.0, 0.0) for _ in range(len(chain_frames[c]))] for c in range(num_c)]
        hit_cnt = [[0 for _ in range(len(chain_frames[c]))] for c in range(num_c)]
        pass_hit = False

        for ca in range(num_c):
            ax0, ay0, az0, ax1, ay1, az1 = aabbs[ca]
            for cb in range(ca + 1, num_c):
                bx0, by0, bz0, bx1, by1, bz1 = aabbs[cb]
                if ax1 < bx0 or ax0 > bx1 or ay1 < by0 or ay0 > by1 or az1 < bz0 or az0 > bz1:
                    continue
                for ja in range(sj, len(segs[ca])):
                    pa0, pa1 = segs[ca][ja]
                    for jb in range(sj, len(segs[cb])):
                        pb0, pb1 = segs[cb][jb]
                        eff_min = min_d_full
                        if rest_pair_dists is not None:
                            d0 = rest_pair_dists.get((ca, ja, cb, jb))
                            if d0 is not None and d0 < eff_min:
                                eff_min = max(0.0, float(d0))
                        if eff_min <= 1e-5:
                            continue
                        sa, sb, cp, cq, dist = closest_points_segments(pa0, pa1, pb0, pb1)
                        if dist >= eff_min:
                            continue
                        pen = eff_min - dist
                        if pen <= 1e-5:
                            continue
                        pass_hit = True
                        any_hit = True
                        if dist > 1e-6:
                            n_ab = v_scale(v_sub(cp, cq), 1.0 / dist)
                        else:
                            n_ab = _tangent_hint(chain_frames[ca][ja][2], chain_frames[ca][ja][0])
                        half_push = pen * 0.52
                        wa = max(0.35, min(1.0, sa))
                        wb = max(0.35, min(1.0, sb))
                        push_acc[ca][ja] = v_add(push_acc[ca][ja], v_scale(n_ab, half_push * wa))
                        hit_cnt[ca][ja] += 1
                        push_acc[cb][jb] = v_add(push_acc[cb][jb], v_scale(n_ab, -half_push * wb))
                        hit_cnt[cb][jb] += 1

        if not pass_hit:
            break

        for ci in range(num_c):
            frms = chain_frames[ci]
            lens = chain_lengths[ci]
            for j in range(sj, len(frms)):
                cnt = hit_cnt[ci][j]
                if cnt <= 0:
                    continue
                L = max(1e-4, lens[j])
                disp = v_scale(push_acc[ci][j], 1.0 / float(cnt))
                old_dir = frms[j][2]
                new_dir = v_norm(v_add(v_scale(old_dir, L), disp), old_dir)
                rot_s = m_min_rotation(old_dir, new_dir)
                frms[j] = m_orthonormalize_frame(vm_mul(frms[j][0], rot_s), new_dir)
                touched.add((ci, j))

    return any_hit, touched
