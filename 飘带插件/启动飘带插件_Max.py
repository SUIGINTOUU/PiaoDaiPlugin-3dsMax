# -*- coding: utf-8 -*-
"""飘带插件免安装便携启动脚本：在 Scripting -> Run Script 中运行即可直接打开面板。"""

import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent)
if ROOT in sys.path:
    sys.path.remove(ROOT)
sys.path.insert(0, ROOT)

# 热重载前先安全关闭旧窗口、卸载预览护盾并注销回调，防止残留僵尸实例（不卸载原生 DLL 句柄防 Max 异常）
try:
    _old_inst = sys.modules.get("piaodai_max.installer")
    if _old_inst is not None and hasattr(_old_inst, "_shutdown_existing_plugin_window"):
        _old_inst._shutdown_existing_plugin_window()
    else:
        _old_mw = sys.modules.get("piaodai_max.main_window")
        _old_win = getattr(_old_mw, "_ACTIVE_WINDOW", None) if _old_mw is not None else None
        if _old_win is not None:
            if hasattr(_old_win, "_stop_all_timers"):
                _old_win._stop_all_timers()
            if hasattr(_old_win, "_unregister_margin_time_cb"):
                _old_win._unregister_margin_time_cb()
            if hasattr(_old_win, "_unregister_selection_cb"):
                _old_win._unregister_selection_cb()
            if hasattr(_old_win, "_unregister_scene_anim_layer_cb"):
                _old_win._unregister_scene_anim_layer_cb()
            if hasattr(_old_win, "_unregister_visual_safety_cb"):
                _old_win._unregister_visual_safety_cb()
            if hasattr(_old_win, "stop_live_preview_safe"):
                _old_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
            _old_win.close()
            _old_mw._ACTIVE_WINDOW = None
        _old_al = sys.modules.get("piaodai_max.anim_library")
        _old_lib = getattr(_old_al, "_ACTIVE_ANIM_LIB", None) if _old_al is not None else None
        if _old_lib is not None:
            _old_lib.close()
            _old_al._ACTIVE_ANIM_LIB = None
        _old_lq = sys.modules.get("piaodai_max.layer_queue_dialog")
        _old_lqd = getattr(_old_lq, "_ACTIVE_LAYER_QUEUE", None) if _old_lq is not None else None
        if _old_lqd is not None:
            _old_lqd.close()
            _old_lq._ACTIVE_LAYER_QUEUE = None
        _old_cs = sys.modules.get("piaodai_max.collision_solver")
        if _old_cs is not None:
            if hasattr(_old_cs, "clear_margin_visualization"):
                _old_cs.clear_margin_visualization()
            if hasattr(_old_cs, "clear_cloth_samples_preview"):
                _old_cs.clear_cloth_samples_preview()
except Exception:
    pass

for mod_name in list(sys.modules.keys()):
    if mod_name == "piaodai_max" or mod_name.startswith("piaodai_max."):
        sys.modules.pop(mod_name, None)

import piaodai_max
piaodai_max.show()
