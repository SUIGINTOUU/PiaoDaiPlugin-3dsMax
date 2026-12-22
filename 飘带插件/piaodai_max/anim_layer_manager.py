# -*- coding: utf-8 -*-
"""3ds Max 原生骨骼动画层管理模块（纯 MAXScript 封装，零 pymxs byref/SubAnim 陷阱，不修改骨骼原色）。"""

from pymxs import runtime as rt
import pymxs


DEFAULT_WORK_LAYER_NAME = "PiaoDai_Layer"
_MXS_ANIM_LAYER_READY = False


_MXS_ANIM_LAYER_SCRIPT = r"""
fn g_pd_al_is_prs_bone n =
(
    if not (isValidNode n) do return false
    try (
        local c = n.controller
        if c == undefined do return false
        local cls = (classOf c) as string
        if cls == "Vertical_Horizontal_Turn" or cls == "BipSlave_Control" or cls == "Footsteps" do return false
        if (classOf c) != prs do return false
        return true
    ) catch (
        return false
    )
)

fn g_pd_al_has_rot_layer n =
(
    if not (g_pd_al_is_prs_bone n) do return false
    try (
        return ((classOf n.rotation.controller) == Rotation_Layer)
    ) catch (
        return false
    )
)

fn g_pd_al_has_any_layer n =
(
    if not (g_pd_al_is_prs_bone n) do return false
    try (
        if (classOf n.rotation.controller) == Rotation_Layer do return true
        if (classOf n.position.controller) == Position_Layer do return true
        if (classOf n.scale.controller) == Scale_Layer do return true
    ) catch ()
    return false
)

fn g_pd_al_track_local_idx trackCtrl layerName fallbackIdx =
(
    if trackCtrl == undefined do return 0
    try (
        local nCnt = try (trackCtrl.count) catch (0)
        if nCnt <= 0 do return 0
        if layerName != undefined and layerName != "" do (
            local actIdx = try (trackCtrl.active) catch (0)
            if actIdx >= 1 and actIdx <= nCnt do (
                local actNm = try (trackCtrl.getLayerName actIdx) catch (undefined)
                if actNm == undefined do actNm = try (trackCtrl.getName actIdx) catch (undefined)
                if actNm == layerName do return actIdx
            )
            local anyNameOk = false
            for k = nCnt to 1 by -1 do (
                local nm = try (trackCtrl.getLayerName k) catch (undefined)
                if nm == undefined do nm = try (trackCtrl.getName k) catch (undefined)
                if nm != undefined do (
                    anyNameOk = true
                    if nm == layerName do return k
                )
            )
            if anyNameOk do return 0
        )
        if fallbackIdx >= 1 and fallbackIdx <= nCnt do return fallbackIdx
    ) catch ()
    return 0
)

fn g_pd_al_local_idx n sceneLayerId =
(
    if not (isValidNode n) do return 0
    try (
        local arr = #(n)
        local lyrIds = AnimLayerManager.getNodesLayers arr
        if lyrIds == undefined do return 0
        local idx = findItem lyrIds sceneLayerId
        if idx <= 0 then return 0 else return idx
    ) catch (
        return 0
    )
)

fn g_pd_al_get_node_layer_info n =
(
    if not (g_pd_al_is_prs_bone n) do return #(#(), #(), 0)
    try (
        local arr = #(n)
        local lyrIds = AnimLayerManager.getNodesLayers arr
        if lyrIds == undefined or lyrIds.count == 0 do return #(#(), #(), 0)
        local actIds = AnimLayerManager.getActiveLayersNodes arr
        local actId = if (actIds != undefined and actIds.count > 0) then actIds[1] else lyrIds[1]
        local outIds = #()
        local outNames = #()
        for lid in lyrIds do (
            append outIds lid
            local nm = try (AnimLayerManager.getLayerName lid) catch ("Layer_" + (lid as string))
            append outNames nm
        )
        return #(outIds, outNames, actId)
    ) catch (
        return #(#(), #(), 0)
    )
)

fn g_pd_al_get_all_layered_bones =
(
    local outArr = #()
    for obj in objects do (
        if (g_pd_al_has_any_layer obj) do append outArr obj
    )
    return outArr
)

fn g_pd_al_find_scene_layer_by_name targetName =
(
    local cnt = try (AnimLayerManager.getLayerCount()) catch (0)
    for i = 1 to cnt do (
        local nm = try (AnimLayerManager.getLayerName i) catch ("")
        if nm == targetName do return i
    )
    return 0
)

fn g_pd_al_add_layer nodesArr layerName startF endF =
(
    local validPrs = #()
    local skippedBip = 0
    for n in nodesArr do (
        if (g_pd_al_is_prs_bone n) then (
            append validPrs n
        ) else if (isValidNode n) do (
            skippedBip += 1
        )
    )
    if validPrs.count == 0 do return #(false, 0, skippedBip, 0, "未选中可用的 PRS 骨骼（CS/Biped 不支持 Max 动画层）。")

    try (
        local toEnable = #()
        for n in validPrs do (
            local lyrIds = AnimLayerManager.getNodesLayers #(n)
            if lyrIds == undefined or lyrIds.count == 0 do append toEnable n
        )
        if toEnable.count > 0 do (
            AnimLayerManager.enableLayers toEnable
        )

        local needAdd = #()
        for n in validPrs do (
            local lyrIds = AnimLayerManager.getNodesLayers #(n)
            local hasNamed = false
            if lyrIds != undefined do (
                for lid in lyrIds do (
                    if lid > 1 and (try (AnimLayerManager.getLayerName lid) catch ("")) == layerName do (
                        hasNamed = true
                    )
                )
            )
            if not hasNamed do append needAdd n
        )
        if needAdd.count > 0 do (
            AnimLayerManager.addLayer layerName needAdd true
        )

        local workId = 0
        for n in validPrs do (
            try (
                local lyrIds = AnimLayerManager.getNodesLayers #(n)
                local nodeWorkId = 0
                if lyrIds != undefined and lyrIds.count > 0 do (
                    for idx = lyrIds.count to 1 by -1 do (
                        local lid = lyrIds[idx]
                        if lid > 1 and (try (AnimLayerManager.getLayerName lid) catch ("")) == layerName do (
                            nodeWorkId = lid
                            exit
                        )
                    )
                    if nodeWorkId <= 0 do nodeWorkId = lyrIds[lyrIds.count]
                )
                if nodeWorkId > 0 do (
                    workId = nodeWorkId
                    AnimLayerManager.setLayerActiveNodes nodeWorkId #(n)
                    AnimLayerManager.setLayerActive nodeWorkId
                    try (AnimLayerManager.setLayerMute nodeWorkId false) catch ()
                    local rc = n.rotation.controller
                    if (classOf rc) == Rotation_Layer do (
                        local workNm = try (AnimLayerManager.getLayerName nodeWorkId) catch ("")
                        local locIdx = g_pd_al_track_local_idx rc workNm (g_pd_al_local_idx n nodeWorkId)
                        if locIdx >= 1 and locIdx <= rc.count do (
                            local subC = rc[locIdx].controller
                            if subC != undefined do (
                                addNewKey subC (startF as time)
                                if endF != startF do addNewKey subC (endF as time)
                            )
                        )
                    )
                )
            ) catch ()
        )

        return #(true, validPrs.count, skippedBip, workId, "ok")
    ) catch (
        return #(false, 0, skippedBip, 0, (getCurrentException() as string))
    )
)

fn g_pd_al_switch_layer nodesArr targetSceneLayerId =
(
    local validPrs = for n in nodesArr where (g_pd_al_has_rot_layer n) collect n
    if validPrs.count == 0 do return #(false, "当前骨骼未启用动画层。")
    try (
        AnimLayerManager.setLayerActiveNodes targetSceneLayerId validPrs
        AnimLayerManager.setLayerActive targetSceneLayerId

        local allNodeLyrs = AnimLayerManager.getNodesLayers validPrs
        if allNodeLyrs != undefined do (
            for lid in allNodeLyrs do (
                if lid > 1 do (
                    if targetSceneLayerId == 1 then (
                        try (AnimLayerManager.setLayerMute lid true) catch ()
                    ) else if lid == targetSceneLayerId then (
                        try (AnimLayerManager.setLayerMute lid false) catch ()
                    )
                )
            )
        )
        sliderTime = currentTime
        return #(true, "ok")
    ) catch (
        return #(false, (getCurrentException() as string))
    )
)

fn g_pd_al_disable_if_only_base nodesArr =
(
    local toDisable = #()
    for n in nodesArr do (
        if (g_pd_al_has_rot_layer n) do (
            local lyrIds = AnimLayerManager.getNodesLayers #(n)
            if lyrIds != undefined and lyrIds.count <= 1 do append toDisable n
        )
    )
    if toDisable.count > 0 do (
        try (AnimLayerManager.disableLayerNodes toDisable) catch ()
    )
    return toDisable.count
)

fn g_pd_al_delete_active_layer nodesArr =
(
    local validPrs = for n in nodesArr where (g_pd_al_has_rot_layer n) collect n
    if validPrs.count == 0 do return #(false, 0, "当前目标未启用动画层。")
    try (
        local actIds = AnimLayerManager.getActiveLayersNodes validPrs
        if actIds == undefined or actIds.count == 0 do return #(false, 0, "未检测到激活的动画层。")
        local targetId = actIds[1]
        if targetId <= 1 do return #(false, 0, "基础层 (Base Layer) 不能直接删除，请先切换到上层工作层。")

        local targetsWithLayer = #()
        for n in validPrs do (
            if (g_pd_al_local_idx n targetId) > 0 do append targetsWithLayer n
        )
        if targetsWithLayer.count == 0 do return #(false, 0, "目标骨骼上不存在当前激活的动画层。")

        AnimLayerManager.deleteLayerNodes targetId targetsWithLayer
        g_pd_al_disable_if_only_base targetsWithLayer
        sliderTime = currentTime
        return #(true, targetsWithLayer.count, "ok")
    ) catch (
        return #(false, 0, (getCurrentException() as string))
    )
)

fn g_pd_al_has_any_keys ctrl =
(
    if ctrl == undefined do return false
    try (
        if (try (numKeys ctrl) catch (0)) > 0 do return true
        if ctrl.numSubs > 0 do (
            for s = 1 to ctrl.numSubs do (
                local sub = getSubAnim ctrl s
                if sub != undefined and sub.controller != undefined do (
                    if (g_pd_al_has_any_keys sub.controller) do return true
                )
            )
        )
    ) catch ()
    return false
)

fn g_pd_al_collect_sub_key_times ctrl sf ef outArr =
(
    if ctrl == undefined do return ok
    try (
        local nk = numKeys ctrl
        if nk > 0 do (
            for k = 1 to nk do (
                local tf = ((getKeyTime ctrl k).frame as float)
                if tf >= (sf - 0.01) and tf <= (ef + 0.01) do (
                    local dup = false
                    for ex in outArr do (
                        if (abs (ex - tf)) < 0.001 do (dup = true; exit)
                    )
                    if not dup do append outArr tf
                )
            )
        )
        if ctrl.numSubs > 0 do (
            for s = 1 to ctrl.numSubs do (
                local sub = getSubAnim ctrl s
                if sub != undefined and sub.controller != undefined do (
                    g_pd_al_collect_sub_key_times sub.controller sf ef outArr
                )
            )
        )
    ) catch ()
)

fn g_pd_al_collect_layer_track_times ctrl sf ef outArr =
(
    if ctrl == undefined do return ok
    try (
        local cls = classOf ctrl
        if cls == Position_Layer or cls == Rotation_Layer or cls == Scale_Layer then (
            for li = 1 to ctrl.count do (
                local sc = try (ctrl[li].controller) catch (undefined)
                if sc != undefined do g_pd_al_collect_sub_key_times sc sf ef outArr
            )
        ) else (
            g_pd_al_collect_sub_key_times ctrl sf ef outArr
        )
    ) catch ()
)

fn g_pd_al_resolve_track_ctrl nd trackKind =
(
    if not (isValidNode nd) do return undefined
    try (
        local ctrl = undefined
        if trackKind == "pos" then ctrl = nd.position.controller
        else if trackKind == "rot" then ctrl = nd.rotation.controller
        else if trackKind == "scale" then ctrl = nd.scale.controller
        if ctrl == undefined do return undefined
        local cls = classOf ctrl
        if cls == Position_Layer or cls == Rotation_Layer or cls == Scale_Layer do (
            local actLocal = try (ctrl.active) catch (0)
            if actLocal >= 1 and actLocal <= ctrl.count do return ctrl[actLocal].controller
            local arr = #(nd)
            local actIds = AnimLayerManager.getActiveLayersNodes arr
            if actIds != undefined and actIds.count > 0 do (
                local actNm = try (AnimLayerManager.getLayerName actIds[1]) catch ("")
                local locIdx = g_pd_al_track_local_idx ctrl actNm (g_pd_al_local_idx nd actIds[1])
                if locIdx >= 1 and locIdx <= ctrl.count do return ctrl[locIdx].controller
            )
            if ctrl.count >= 1 do return ctrl[1].controller
        )
        return ctrl
    ) catch (
        return undefined
    )
)

fn g_pd_al_unwrap_euler_ctrl ctrl sf ef =
(
    if ctrl == undefined do return ok
    local tCls = classOf ctrl
    if tCls != Euler_XYZ and tCls != Local_Euler_XYZ do return ok
    try (
        local subList = #(
            (try ((getSubAnim ctrl 1).controller) catch (undefined)),
            (try ((getSubAnim ctrl 2).controller) catch (undefined)),
            (try ((getSubAnim ctrl 3).controller) catch (undefined))
        )
        for sc in subList do (
            if sc != undefined do (
                local nk = try (numKeys sc) catch (0)
                if nk >= 2 do (
                    local prevSet = false
                    local prevVal = 0.0
                    for k = 1 to nk do (
                        local kfPre = ((getKeyTime sc k).frame as float)
                        if kfPre < (sf - 0.01) then (
                            prevVal = sc.keys[k].value as float
                            prevSet = true
                        ) else exit
                    )
                    for k = 1 to nk do (
                        local kf = ((getKeyTime sc k).frame as float)
                        if kf >= (sf - 0.01) and kf <= (ef + 0.01) do (
                            local v = sc.keys[k].value as float
                            if prevSet then (
                                local adj = v
                                while (adj - prevVal) > 180.0 do adj -= 360.0
                                while (adj - prevVal) < -180.0 do adj += 360.0
                                if (abs (adj - v)) > 1e-3 do (
                                    try (sc.keys[k].value = adj) catch ()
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
    ) catch ()
)

fn g_pd_al_set_auto_tangents ctrl sf ef =
(
    if ctrl == undefined do return ok
    try (
        local nk = try (numKeys ctrl) catch (0)
        if nk > 0 do (
            for k = 1 to nk do (
                local tf = ((getKeyTime ctrl k).frame as float)
                if tf >= (sf - 0.01) and tf <= (ef + 0.01) do (
                    try (
                        ctrl.keys[k].inTangentType = #auto
                        ctrl.keys[k].outTangentType = #auto
                    ) catch ()
                )
            )
        )
        if (try (ctrl.numSubs) catch (0)) > 0 do (
            for s = 1 to ctrl.numSubs do (
                local sub = try (getSubAnim ctrl s) catch (undefined)
                if sub != undefined and sub.controller != undefined do (
                    g_pd_al_set_auto_tangents sub.controller sf ef
                )
            )
        )
    ) catch ()
)

fn g_pd_al_delete_non_kept_keys ctrl sf ef keptTimes =
(
    if ctrl == undefined do return ok
    try (
        local nk = numKeys ctrl
        if nk > 0 do (
            for k = nk to 1 by -1 do (
                local tf = ((getKeyTime ctrl k).frame as float)
                if tf >= (sf - 0.01) and tf <= (ef + 0.01) do (
                    local keep = false
                    for kt in keptTimes do (
                        if (abs (kt - tf)) < 0.005 do (keep = true; exit)
                    )
                    if not keep do deleteKey ctrl k
                )
            )
        )
        if ctrl.numSubs > 0 do (
            for s = 1 to ctrl.numSubs do (
                local sub = getSubAnim ctrl s
                if sub != undefined and sub.controller != undefined do (
                    g_pd_al_delete_non_kept_keys sub.controller sf ef keptTimes
                )
            )
        )
    ) catch ()
)

fn g_pd_al_collapse_layer nodesArr sparseMode startF endF =
(
    local validPrs = for n in nodesArr where (g_pd_al_has_rot_layer n) collect n
    if validPrs.count == 0 do return #(false, 0, "当前目标未启用动画层。")
    local prevRange = animationRange
    local rangeChanged = false
    local prevPerFrame = undefined
    local savedMuteTargetId = 0
    local savedWasMuted = false
    try (
        local actIds = AnimLayerManager.getActiveLayersNodes validPrs
        if actIds == undefined or actIds.count == 0 do return #(false, 0, "未检测到激活的动画层。")
        local targetId = actIds[1]
        if targetId <= 1 do return #(false, 0, "基础层 (Base Layer) 无需塌陷，请先切换到上层工作层。")

        local targetsWithLayer = #()
        for n in validPrs do (
            if (g_pd_al_local_idx n targetId) > 0 do append targetsWithLayer n
        )
        if targetsWithLayer.count == 0 do return #(false, 0, "目标骨骼上不存在当前激活的动画层。")

        savedMuteTargetId = targetId
        savedWasMuted = try (AnimLayerManager.getLayerMute targetId) catch (false)
        try (AnimLayerManager.setLayerMute targetId false) catch ()

        local animS = (prevRange.start.frame as integer)
        local animE = (prevRange.end.frame as integer)
        local effStart = if startF < animS then startF else animS
        local effEnd = if endF > animE then endF else animE

        local targetNameStr = try (AnimLayerManager.getLayerName targetId) catch ("")
        local keptPosByNode = #()
        local keptRotByNode = #()
        local keptSclByNode = #()
        local hasStaticOffPos = #()
        local hasStaticOffRot = #()
        local hasStaticOffScl = #()
        local staticPosByNode = #()
        local staticRotByNode = #()
        local staticSclByNode = #()
        local fracPosByNode = #()
        local fracRotByNode = #()
        local fracSclByNode = #()

        if sparseMode do (
            for n in targetsWithLayer do (
                local pArr = #()
                local rArr = #()
                local sArr = #()
                try (g_pd_al_collect_layer_track_times n.position.controller effStart effEnd pArr) catch ()
                try (g_pd_al_collect_layer_track_times n.rotation.controller effStart effEnd rArr) catch ()
                try (g_pd_al_collect_layer_track_times n.scale.controller effStart effEnd sArr) catch ()
                sort pArr
                sort rArr
                sort sArr
                local pOffNz = false
                local rOffNz = false
                local sOffNz = false
                try (
                    local pcL = n.position.controller
                    if (classOf pcL) == Position_Layer do (
                        local piL = g_pd_al_track_local_idx pcL targetNameStr (g_pd_al_local_idx n targetId)
                        if piL > 1 and piL <= pcL.count do (
                            local pvL = try (pcL[piL].value) catch ([0, 0, 0])
                            if (length pvL) > 1e-4 do pOffNz = true
                        )
                    )
                ) catch ()
                try (
                    local rcL = n.rotation.controller
                    if (classOf rcL) == Rotation_Layer do (
                        local riL = g_pd_al_track_local_idx rcL targetNameStr (g_pd_al_local_idx n targetId)
                        if riL > 1 and riL <= rcL.count do (
                            local rvL = try (rcL[riL].value) catch (quat 0 0 0 1)
                            if (abs (1.0 - (abs rvL.w))) > 1e-5 do rOffNz = true
                        )
                    )
                ) catch ()
                try (
                    local scL = n.scale.controller
                    if (classOf scL) == Scale_Layer do (
                        local siL = g_pd_al_track_local_idx scL targetNameStr (g_pd_al_local_idx n targetId)
                        if siL > 1 and siL <= scL.count do (
                            local svL = try (scL[siL].value) catch ([1, 1, 1])
                            if (distance svL [1, 1, 1]) > 1e-4 do sOffNz = true
                        )
                    )
                ) catch ()
                append keptPosByNode pArr
                append keptRotByNode rArr
                append keptSclByNode sArr
                append hasStaticOffPos pOffNz
                append hasStaticOffRot rOffNz
                append hasStaticOffScl sOffNz

                local pStat = at time (effStart as time) (try (n.position.controller.value) catch (undefined))
                local rStat = at time (effStart as time) (try (n.rotation.controller.value) catch (undefined))
                local sStat = at time (effStart as time) (try (n.scale.controller.value) catch (undefined))
                append staticPosByNode pStat
                append staticRotByNode rStat
                append staticSclByNode sStat

                local pFrac = #()
                for tf in pArr do (
                    if (abs (tf - (floor (tf + 0.5)))) > 0.001 do (
                        local v = at time (tf as time) (try (n.position.controller.value) catch (undefined))
                        if v != undefined do append pFrac #(tf, v)
                    )
                )
                local rFrac = #()
                for tf in rArr do (
                    if (abs (tf - (floor (tf + 0.5)))) > 0.001 do (
                        local v = at time (tf as time) (try (n.rotation.controller.value) catch (undefined))
                        if v != undefined do append rFrac #(tf, v)
                    )
                )
                local sFrac = #()
                for tf in sArr do (
                    if (abs (tf - (floor (tf + 0.5)))) > 0.001 do (
                        local v = at time (tf as time) (try (n.scale.controller.value) catch (undefined))
                        if v != undefined do append sFrac #(tf, v)
                    )
                )
                append fracPosByNode pFrac
                append fracRotByNode rFrac
                append fracSclByNode sFrac
            )
        )

        if effStart < animS or effEnd > animE do (
            try (
                animationRange = interval (effStart as time) (effEnd as time)
                rangeChanged = true
            ) catch ()
        )

        prevPerFrame = try (AnimLayerManager.getCollapsePerFrame()) catch (undefined)
        AnimLayerManager.setCollapsePerFrame true
        AnimLayerManager.collapseLayerNodes targetId targetsWithLayer
        if prevPerFrame != undefined do (
            try (AnimLayerManager.setCollapsePerFrame prevPerFrame) catch ()
            prevPerFrame = undefined
        )
        if rangeChanged do (
            try (animationRange = prevRange) catch ()
            rangeChanged = false
        )
        g_pd_al_disable_if_only_base targetsWithLayer

        if sparseMode do (
            for idx = 1 to targetsWithLayer.count do (
                local n = targetsWithLayer[idx]
                local pKept = keptPosByNode[idx]
                local rKept = keptRotByNode[idx]
                local sKept = keptSclByNode[idx]

                local pCtrl = g_pd_al_resolve_track_ctrl n "pos"
                local rCtrl = g_pd_al_resolve_track_ctrl n "rot"
                local sCtrl = g_pd_al_resolve_track_ctrl n "scale"

                if pKept.count == 0 and hasStaticOffPos[idx] and (g_pd_al_has_any_keys pCtrl) do (
                    append pKept (effStart as float)
                    if effEnd != effStart do append pKept (effEnd as float)
                )
                if rKept.count == 0 and hasStaticOffRot[idx] and (g_pd_al_has_any_keys rCtrl) do (
                    append rKept (effStart as float)
                    if effEnd != effStart do append rKept (effEnd as float)
                )
                if sKept.count == 0 and hasStaticOffScl[idx] and (g_pd_al_has_any_keys sCtrl) do (
                    append sKept (effStart as float)
                    if effEnd != effStart do append sKept (effEnd as float)
                )

                try (g_pd_al_delete_non_kept_keys pCtrl effStart effEnd pKept) catch ()
                try (g_pd_al_delete_non_kept_keys rCtrl effStart effEnd rKept) catch ()
                try (g_pd_al_delete_non_kept_keys sCtrl effStart effEnd sKept) catch ()
                try (g_pd_al_set_auto_tangents pCtrl effStart effEnd) catch ()
                try (g_pd_al_set_auto_tangents rCtrl effStart effEnd) catch ()
                try (g_pd_al_set_auto_tangents sCtrl effStart effEnd) catch ()

                if pKept.count == 0 and staticPosByNode[idx] != undefined and (not (g_pd_al_has_any_keys pCtrl)) do (
                    with animate off (try (n.position.controller.value = staticPosByNode[idx]) catch ())
                )
                if rKept.count == 0 and staticRotByNode[idx] != undefined and (not (g_pd_al_has_any_keys rCtrl)) do (
                    with animate off (try (n.rotation.controller.value = staticRotByNode[idx]) catch ())
                )
                if sKept.count == 0 and staticSclByNode[idx] != undefined and (not (g_pd_al_has_any_keys sCtrl)) do (
                    with animate off (try (n.scale.controller.value = staticSclByNode[idx]) catch ())
                )

                local pFrac = fracPosByNode[idx]
                if pFrac.count > 0 do (
                    with animate on (
                        for item in pFrac do (
                            at time ((item[1]) as time) (try (n.position.controller.value = item[2]) catch ())
                        )
                    )
                )
                local rFrac = fracRotByNode[idx]
                if rFrac.count > 0 do (
                    with animate on (
                        for item in rFrac do (
                            at time ((item[1]) as time) (try (n.rotation.controller.value = item[2]) catch ())
                        )
                    )
                    try (g_pd_al_unwrap_euler_ctrl rCtrl effStart effEnd) catch ()
                )
                local sFrac = fracSclByNode[idx]
                if sFrac.count > 0 do (
                    with animate on (
                        for item in sFrac do (
                            at time ((item[1]) as time) (try (n.scale.controller.value = item[2]) catch ())
                        )
                    )
                )
            )
        )
        sliderTime = currentTime
        return #(true, targetsWithLayer.count, "ok")
    ) catch (
        if savedMuteTargetId > 1 and savedWasMuted do try (AnimLayerManager.setLayerMute savedMuteTargetId true) catch ()
        if prevPerFrame != undefined do try (AnimLayerManager.setCollapsePerFrame prevPerFrame) catch ()
        if rangeChanged do try (animationRange = prevRange) catch ()
        return #(false, 0, (getCurrentException() as string))
    )
)

fn g_pd_al_snap_base_pose nodesArr =
(
    local validPrs = for n in nodesArr where (g_pd_al_has_rot_layer n) collect n
    if validPrs.count == 0 do return #(false, 0, "当前目标未启用动画层。")
    try (
        local actIds = AnimLayerManager.getActiveLayersNodes validPrs
        if actIds == undefined or actIds.count == 0 do return #(false, 0, "未检测到激活的动画层。")
        local targetId = actIds[1]
        if targetId <= 1 do return #(false, 0, "当前已在基础层，请先切换到上层工作层再提取 Base Pose。")

        local targetNm = try (AnimLayerManager.getLayerName targetId) catch ("")
        local countOk = 0
        with animate on (
            for n in validPrs do (
                local fbIdx = g_pd_al_local_idx n targetId
                local didNode = false
                try (
                    local rc = n.rotation.controller
                    if (classOf rc) == Rotation_Layer do (
                        local matchedAny = false
                        if targetNm != "" do (
                            for k = 2 to rc.count do (
                                if (try (rc.getLayerName k) catch ("")) == targetNm do (
                                    rc[k].value = (quat 0 0 0 1)
                                    didNode = true
                                    matchedAny = true
                                )
                            )
                        )
                        if not matchedAny do (
                            local rIdx = g_pd_al_track_local_idx rc targetNm fbIdx
                            if rIdx > 1 and rIdx <= rc.count do (
                                rc[rIdx].value = (quat 0 0 0 1)
                                didNode = true
                            )
                        )
                    )
                ) catch ()
                try (
                    local pc = n.position.controller
                    if (classOf pc) == Position_Layer do (
                        local matchedAny = false
                        if targetNm != "" do (
                            for k = 2 to pc.count do (
                                if (try (pc.getLayerName k) catch ("")) == targetNm do (
                                    matchedAny = true
                                    local pSub = try (pc[k].controller) catch (undefined)
                                    local pHasK = g_pd_al_has_any_keys pSub
                                    local pVal = try (pc[k].value) catch ([0, 0, 0])
                                    if pHasK or (length pVal) > 1e-4 do (
                                        pc[k].value = [0, 0, 0]
                                        didNode = true
                                    )
                                )
                            )
                        )
                        if not matchedAny do (
                            local pIdx = g_pd_al_track_local_idx pc targetNm fbIdx
                            if pIdx > 1 and pIdx <= pc.count do (
                                local pSub = try (pc[pIdx].controller) catch (undefined)
                                local pHasK = g_pd_al_has_any_keys pSub
                                local pVal = try (pc[pIdx].value) catch ([0, 0, 0])
                                if pHasK or (length pVal) > 1e-4 do (
                                    pc[pIdx].value = [0, 0, 0]
                                    didNode = true
                                )
                            )
                        )
                    )
                ) catch ()
                try (
                    local sc = n.scale.controller
                    if (classOf sc) == Scale_Layer do (
                        local matchedAny = false
                        if targetNm != "" do (
                            for k = 2 to sc.count do (
                                if (try (sc.getLayerName k) catch ("")) == targetNm do (
                                    matchedAny = true
                                    local sSub = try (sc[k].controller) catch (undefined)
                                    if (g_pd_al_has_any_keys sSub) do (
                                        sc[k].value = [1, 1, 1]
                                        didNode = true
                                    )
                                )
                            )
                        )
                        if not matchedAny do (
                            local sIdx = g_pd_al_track_local_idx sc targetNm fbIdx
                            if sIdx > 1 and sIdx <= sc.count do (
                                local sSub = try (sc[sIdx].controller) catch (undefined)
                                if (g_pd_al_has_any_keys sSub) do (
                                    sc[sIdx].value = [1, 1, 1]
                                    didNode = true
                                )
                            )
                        )
                    )
                ) catch ()
                if didNode do countOk += 1
            )
        )
        return #(true, countOk, "ok")
    ) catch (
        return #(false, 0, (getCurrentException() as string))
    )
)

fn g_pd_al_clear_all_scene_layers =
(
    try (
        local allLayered = g_pd_al_get_all_layered_bones()
        local cnt = AnimLayerManager.getLayerCount()
        if cnt > 1 do (
            for i = cnt to 2 by -1 do (
                try (AnimLayerManager.deleteLayer i) catch ()
            )
        )
        if allLayered.count > 0 do (
            try (AnimLayerManager.disableLayerNodes allLayered) catch ()
        )
        sliderTime = currentTime
        return #(true, allLayered.count, "ok")
    ) catch (
        return #(false, 0, (getCurrentException() as string))
    )
)

fn g_pd_al_mute_work_layers_for_sampling nodesArr =
(
    local muted = #()
    local seen = #()
    with animate off (
        with undo off (
            for n in nodesArr do (
                if (g_pd_al_has_rot_layer n) do (
                    local actIds = AnimLayerManager.getActiveLayersNodes #(n)
                    if actIds != undefined and actIds.count > 0 do (
                        local actId = actIds[1]
                        if actId > 1 and (findItem seen actId) == 0 do (
                            append seen actId
                            local wasMuted = try (AnimLayerManager.getLayerMute actId) catch (false)
                            if not wasMuted do (
                                try (
                                    AnimLayerManager.setLayerMute actId true
                                    append muted actId
                                ) catch ()
                            )
                        )
                    )
                )
            )
        )
    )
    return muted
)

fn g_pd_al_unmute_layers layerIdsArr =
(
    if layerIdsArr == undefined do return ok
    with animate off (
        with undo off (
            for lid in layerIdsArr do (
                try (AnimLayerManager.setLayerMute lid false) catch ()
            )
        )
    )
    return ok
)

fn g_pd_al_ensure_active_unmuted nodesArr =
(
    local seen = #()
    for n in nodesArr do (
        if (g_pd_al_has_rot_layer n) do (
            local actIds = AnimLayerManager.getActiveLayersNodes #(n)
            if actIds != undefined and actIds.count > 0 do (
                local actId = actIds[1]
                if actId > 1 and (findItem seen actId) == 0 do (
                    append seen actId
                    try (AnimLayerManager.setLayerMute actId false) catch ()
                )
            )
        )
    )
    return ok
)

fn g_pd_al_smooth_loop_tangents nodesArr startF endF =
(
    local countOk = 0
    for n in nodesArr do (
        if (g_pd_al_is_prs_bone n) do (
            try (
                local rc = n.rotation.controller
                local tgt = rc
                if (classOf rc) == Rotation_Layer then (
                    local actLocal = try (rc.active) catch (0)
                    if actLocal >= 1 and actLocal <= rc.count then (
                        tgt = rc[actLocal].controller
                    ) else (
                        local arr = #(n)
                        local actIds = AnimLayerManager.getActiveLayersNodes arr
                        if actIds != undefined and actIds.count > 0 do (
                            local actNm = try (AnimLayerManager.getLayerName actIds[1]) catch ("")
                            local locIdx = g_pd_al_track_local_idx rc actNm (g_pd_al_local_idx n actIds[1])
                            if locIdx >= 1 and locIdx <= rc.count do tgt = rc[locIdx].controller
                        )
                    )
                ) else if (classOf rc) == Rotation_List do (
                    local act = rc.active
                    if act >= 1 and act <= rc.count do tgt = rc[act].controller
                )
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
                    local touched = false
                    for sc in subList do (
                        if sc != undefined and (numKeys sc) > 0 do (
                            for k = 1 to (numKeys sc) do (
                                local kf = ((getKeyTime sc k).frame as float)
                                if (abs (kf - startF)) < 0.05 or (abs (kf - endF)) < 0.05 do (
                                    try (
                                        sc.keys[k].inTangentType = #smooth
                                        sc.keys[k].outTangentType = #smooth
                                        touched = true
                                    ) catch ()
                                )
                            )
                        )
                    )
                    if touched do countOk += 1
                )
            ) catch ()
        )
    )
    return countOk
)
"""


def ensure_mxs_anim_layer_helpers():
    global _MXS_ANIM_LAYER_READY
    if _MXS_ANIM_LAYER_READY:
        return True
    try:
        rt.execute(_MXS_ANIM_LAYER_SCRIPT)
        if not hasattr(rt, "g_pd_al_add_layer") or not hasattr(rt, "g_pd_al_collapse_layer") or not hasattr(rt, "g_pd_al_mute_work_layers_for_sampling"):
            raise RuntimeError("动画层 MAXScript 全局函数未成功注册")
        _MXS_ANIM_LAYER_READY = True
        return True
    except Exception as exc:
        print("[飘带插件] 初始化动画层 MAXScript 辅助函数失败:", exc)
        return False


def has_any_anim_layer(nodes):
    if not nodes or not ensure_mxs_anim_layer_helpers():
        return False
    for n in nodes:
        try:
            if rt.isValidNode(n) and bool(rt.g_pd_al_has_rot_layer(n)):
                return True
        except Exception:
            pass
    return False


def get_node_layer_info(node):
    if node is None or not ensure_mxs_anim_layer_helpers():
        return [], [], 0
    try:
        res = rt.g_pd_al_get_node_layer_info(node)
        if res is None or len(res) < 3:
            return [], [], 0
        ids = [int(x) for x in list(res[0])]
        names = [str(x) for x in list(res[1])]
        act_id = int(res[2])
        return ids, names, act_id
    except Exception as exc:
        print("[飘带插件] 读取动画层信息失败:", exc)
        return [], [], 0


def add_work_layer(nodes, start_f, end_f, layer_name=DEFAULT_WORK_LAYER_NAME):
    if not nodes:
        return False, 0, 0, 0, "未选中任何骨骼。"
    if not ensure_mxs_anim_layer_helpers():
        return False, 0, 0, 0, "动画层 MAXScript 接口未就绪。"
    try:
        arr = rt.Array(*nodes)
        with pymxs.undo(True, "PiaoDai Add Anim Layer"):
            res = rt.g_pd_al_add_layer(arr, str(layer_name), float(start_f), float(end_f))
        if res is None or len(res) < 5:
            return False, 0, 0, 0, "添加动画层未返回有效结果。"
        return bool(res[0]), int(res[1]), int(res[2]), int(res[3]), str(res[4])
    except Exception as exc:
        return False, 0, 0, 0, str(exc)


def switch_active_layer(nodes, target_scene_layer_id):
    if not nodes:
        return False, "未指定目标骨骼。"
    if not ensure_mxs_anim_layer_helpers():
        return False, "动画层 MAXScript 接口未就绪。"
    try:
        arr = rt.Array(*nodes)
        with pymxs.undo(True, "PiaoDai Switch Anim Layer"):
            res = rt.g_pd_al_switch_layer(arr, int(target_scene_layer_id))
        if res is None or len(res) < 2:
            return False, "切换动画层失败。"
        return bool(res[0]), str(res[1])
    except Exception as exc:
        return False, str(exc)


def delete_active_layer(nodes):
    if not nodes:
        return False, 0, "未指定目标骨骼。"
    if not ensure_mxs_anim_layer_helpers():
        return False, 0, "动画层 MAXScript 接口未就绪。"
    try:
        arr = rt.Array(*nodes)
        with pymxs.undo(True, "PiaoDai Delete Anim Layer"):
            res = rt.g_pd_al_delete_active_layer(arr)
        if res is None or len(res) < 3:
            return False, 0, "删除动画层失败。"
        return bool(res[0]), int(res[1]), str(res[2])
    except Exception as exc:
        return False, 0, str(exc)


def collapse_active_layer(nodes, sparse=False, start_f=0, end_f=100):
    if not nodes:
        return False, 0, "未指定目标骨骼。"
    if not ensure_mxs_anim_layer_helpers():
        return False, 0, "动画层 MAXScript 接口未就绪。"
    try:
        arr = rt.Array(*nodes)
        label = "PiaoDai Collapse Layer Keys" if sparse else "PiaoDai Collapse Layer"
        with pymxs.undo(True, label):
            res = rt.g_pd_al_collapse_layer(arr, bool(sparse), float(start_f), float(end_f))
        if res is None or len(res) < 3:
            return False, 0, "塌陷动画层失败。"
        return bool(res[0]), int(res[1]), str(res[2])
    except Exception as exc:
        return False, 0, str(exc)


def snap_base_pose(nodes):
    if not nodes:
        return False, 0, "未指定目标骨骼。"
    if not ensure_mxs_anim_layer_helpers():
        return False, 0, "动画层 MAXScript 接口未就绪。"
    try:
        arr = rt.Array(*nodes)
        with pymxs.undo(True, "PiaoDai Snap Base Pose"):
            res = rt.g_pd_al_snap_base_pose(arr)
        if res is None or len(res) < 3:
            return False, 0, "提取 Base Pose 失败。"
        return bool(res[0]), int(res[1]), str(res[2])
    except Exception as exc:
        return False, 0, str(exc)


def get_all_layered_bones():
    if not ensure_mxs_anim_layer_helpers():
        return []
    try:
        res = rt.g_pd_al_get_all_layered_bones()
        return list(res) if res is not None else []
    except Exception:
        return []


def clear_all_scene_layers():
    if not ensure_mxs_anim_layer_helpers():
        return False, 0, "动画层 MAXScript 接口未就绪。"
    try:
        with pymxs.undo(True, "PiaoDai Clear All Anim Layers"):
            res = rt.g_pd_al_clear_all_scene_layers()
        if res is None or len(res) < 3:
            return False, 0, "清理动画层失败。"
        return bool(res[0]), int(res[1]), str(res[2])
    except Exception as exc:
        return False, 0, str(exc)


def mute_work_layers_for_base_sampling(nodes):
    if not nodes or not ensure_mxs_anim_layer_helpers():
        return []
    try:
        arr = rt.Array(*nodes)
        res = rt.g_pd_al_mute_work_layers_for_sampling(arr)
        return [int(x) for x in list(res)] if res is not None else []
    except Exception:
        return []


def unmute_layers(layer_ids):
    if not layer_ids or not ensure_mxs_anim_layer_helpers():
        return
    try:
        rt.g_pd_al_unmute_layers(rt.Array(*[int(x) for x in layer_ids]))
    except Exception:
        pass


def ensure_active_layer_unmuted(nodes):
    if not nodes or not ensure_mxs_anim_layer_helpers():
        return
    try:
        rt.g_pd_al_ensure_active_unmuted(rt.Array(*nodes))
    except Exception:
        pass


def smooth_loop_tangents(nodes, start_f, end_f):
    if not nodes or not ensure_mxs_anim_layer_helpers():
        return 0
    try:
        arr = rt.Array(*nodes)
        with pymxs.undo(True, "PiaoDai Smooth Loop Tangents"):
            return int(rt.g_pd_al_smooth_loop_tangents(arr, float(start_f), float(end_f)))
    except Exception:
        return 0
