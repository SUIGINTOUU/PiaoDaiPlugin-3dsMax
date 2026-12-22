# -*- coding: utf-8 -*-
"""飘带插件 · 3ds Max 2022–2027 安装与卸载执行模块。"""

import os
import shutil
import stat
import sys
from pathlib import Path
from pymxs import runtime as rt


def _force_remove_readonly(func, path, _exc_info):
    """兼容企业加密盘/只读文件属性，覆盖安装前清除只读位再重试删除。"""
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        pass


def _make_mcr_content(install_root_posix):
    safe_root = (
        str(install_root_posix)
        .replace("\\", "/")
        .replace("'", "\\\\'")
        .replace('"', '\\"')
    )
    py_one_liner = (
        "import sys; "
        "p = '" + safe_root + "'; "
        "sys.path.insert(0, p) if p not in sys.path else None; "
        "import piaodai_max; "
        "piaodai_max.show()"
    )
    lines = [
        'macroScript PiaoDaiPluginMax',
        '    category:"飘带插件"',
        '    toolTip:"飘带插件 (3ds Max)"',
        '    buttonText:"飘带插件"',
        '(',
        '    on execute do',
        '    (',
        '        python.Execute "' + py_one_liner + '"',
        '    )',
        ')',
        '',
    ]
    py_lib_liner = (
        "import sys; "
        "p = '" + safe_root + "'; "
        "sys.path.insert(0, p) if p not in sys.path else None; "
        "import piaodai_max; "
        "piaodai_max.show_anim_library()"
    )
    lines.extend([
        'macroScript PiaoDaiAnimLibraryMax',
        '    category:"飘带插件"',
        '    toolTip:"飘带动作与姿态库 (独立窗口)"',
        '    buttonText:"飘带动作库"',
        '(',
        '    on execute do',
        '    (',
        '        python.Execute "' + py_lib_liner + '"',
        '    )',
        ')',
        '',
    ])
    return "\n".join(lines)


def _shutdown_existing_plugin_window():
    """热重载或卸载前先安全关闭旧窗口、卸载预览护盾并清理回调，防止控制器/动画层丢失。"""
    try:
        old_mw = sys.modules.get("piaodai_max.main_window")
        if old_mw is not None:
            old_win = getattr(old_mw, "_ACTIVE_WINDOW", None)
            if old_win is not None:
                try:
                    if hasattr(old_win, "_stop_all_timers"):
                        old_win._stop_all_timers()
                    else:
                        for _tn in ("_live_recompute_timer", "_full_recompute_timer", "_margin_follow_timer", "_sel_margin_sync_timer", "_idle_physics_timer", "_shape_drag_apply_timer", "_margin_recompute_timer", "_prefs_save_timer"):
                            _to = getattr(old_win, _tn, None)
                            if _to is not None:
                                _to.stop()
                    if hasattr(old_win, "_unregister_margin_time_cb"):
                        old_win._unregister_margin_time_cb()
                    if hasattr(old_win, "_unregister_selection_cb"):
                        old_win._unregister_selection_cb()
                    if hasattr(old_win, "_unregister_scene_anim_layer_cb"):
                        old_win._unregister_scene_anim_layer_cb()
                    if hasattr(old_win, "_unregister_visual_safety_cb"):
                        old_win._unregister_visual_safety_cb()
                except Exception:
                    pass
                try:
                    if hasattr(old_win, "stop_live_preview_safe"):
                        old_win.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
                except Exception as exc:
                    print("[飘带插件] 重载前停止旧预览警告:", exc)
                try:
                    old_win.close()
                except Exception as exc:
                    print("[飘带插件] 重载前关闭旧窗口警告:", exc)
                try:
                    old_mw._ACTIVE_WINDOW = None
                except Exception:
                    pass
        old_al = sys.modules.get("piaodai_max.anim_library")
        if old_al is not None:
            old_lib = getattr(old_al, "_ACTIVE_ANIM_LIB", None)
            if old_lib is not None:
                try:
                    old_lib.close()
                except Exception:
                    pass
                old_al._ACTIVE_ANIM_LIB = None
        old_lq = sys.modules.get("piaodai_max.layer_queue_dialog")
        if old_lq is not None:
            old_lq_dlg = getattr(old_lq, "_ACTIVE_LAYER_QUEUE", None)
            if old_lq_dlg is not None:
                try:
                    old_lq_dlg.close()
                except Exception:
                    pass
                old_lq._ACTIVE_LAYER_QUEUE = None
    except Exception as exc:
        print("[飘带插件] 检查旧实例失败:", exc)

    try:
        old_cs = sys.modules.get("piaodai_max.collision_solver")
        if old_cs is not None:
            if hasattr(old_cs, "clear_margin_visualization"):
                old_cs.clear_margin_visualization()
            if hasattr(old_cs, "clear_cloth_samples_preview"):
                old_cs.clear_cloth_samples_preview()
    except Exception:
        pass

    # DLL 已采用 %TEMP% 影子副本加载，安装目录绝不锁死；热升级时禁止调用 FreeLibrary，避免触发 3ds Max 原生异常

    for cb_name in ("PiaoDaiMaxPreviewSafety", "PiaoDaiMaxAutoSelectMode", "PiaoDaiMaxSceneUndoRedo", "PiaoDaiMaxVisualSafety"):
        try:
            rt.callbacks.removeScripts(id=rt.Name(cb_name))
        except Exception:
            pass


def do_install():
    src_dir = Path(str(rt.g_piaodai_max_src_dir)).resolve()
    pkg_src = src_dir / "piaodai_max"
    if not pkg_src.is_dir():
        raise RuntimeError(
            "未找到 piaodai_max 文件夹，请先完整解压压缩包再拖入安装脚本。\n当前路径: " + str(src_dir)
        )

    _shutdown_existing_plugin_window()

    install_root = Path(str(rt.g_piaodai_max_user_scripts)) / "PiaoDaiPlugin"
    pkg_dst = install_root / "piaodai_max"
    install_root.mkdir(parents=True, exist_ok=True)
    prev_prefs_bytes = None
    existing_prefs = pkg_dst / "user_prefs.json"
    if existing_prefs.is_file():
        try:
            prev_prefs_bytes = existing_prefs.read_bytes()
        except Exception:
            prev_prefs_bytes = None

    prev_dll_bytes = None
    existing_dll = pkg_dst / "native" / "piaodai_core.dll"
    src_dll = pkg_src / "native" / "piaodai_core.dll"
    if (not src_dll.is_file()) and existing_dll.is_file():
        try:
            prev_dll_bytes = existing_dll.read_bytes()
        except Exception:
            prev_dll_bytes = None

    if pkg_dst.exists():
        try:
            shutil.rmtree(str(pkg_dst), onerror=_force_remove_readonly)
        except Exception:
            pass
    if pkg_dst.exists():
        # 兜底原地逐文件覆盖，避免加密盘/杀软短暂占用残留目录时抛出 FileExistsError
        for dp, dn, fns in os.walk(str(pkg_src)):
            dn[:] = [d for d in dn if d != "__pycache__"]
            rel = os.path.relpath(dp, str(pkg_src))
            dst_dir = pkg_dst if rel == "." else (pkg_dst / rel)
            dst_dir.mkdir(parents=True, exist_ok=True)
            for fn in fns:
                if fn.endswith((".pyc", ".pyo")) or fn == "user_prefs.json":
                    continue
                src_f = Path(dp) / fn
                dst_f = dst_dir / fn
                try:
                    if dst_f.exists():
                        try:
                            os.chmod(str(dst_f), stat.S_IWRITE)
                        except Exception:
                            pass
                    shutil.copy2(str(src_f), str(dst_f))
                except PermissionError:
                    # DLL 若被旧进程锁定且内容一致则跳过，否则保留已有影子副本
                    if fn.lower().endswith(".dll") and dst_f.is_file():
                        continue
                    raise
    else:
        shutil.copytree(
            str(pkg_src),
            str(pkg_dst),
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", "user_prefs.json"),
        )
    if prev_prefs_bytes is not None and not (pkg_dst / "user_prefs.json").is_file():
        try:
            (pkg_dst / "user_prefs.json").write_bytes(prev_prefs_bytes)
        except Exception:
            pass
    if prev_dll_bytes is not None and not (pkg_dst / "native" / "piaodai_core.dll").is_file():
        try:
            (pkg_dst / "native").mkdir(parents=True, exist_ok=True)
            (pkg_dst / "native" / "piaodai_core.dll").write_bytes(prev_dll_bytes)
        except Exception:
            pass

    bat_src = src_dir / "编译C++极速核_build_dll.bat"
    if bat_src.is_file():
        try:
            shutil.copy2(str(bat_src), str(install_root / bat_src.name))
        except Exception:
            pass

    required_mods = ("mw_theme.py", "mw_persistence.py", "mw_help.py", "main_window.py", "anim_library.py", "bk_tools.py", "layer_queue_dialog.py", "collision_solver.py", "wave_follow_solver.py", "native_bridge.py")
    missing = [m for m in required_mods if not (pkg_dst / m).is_file()]
    if missing:
        raise RuntimeError("安装校验失败，缺少核心模块：" + ", ".join(missing))

    macros_dir = Path(str(rt.g_piaodai_max_user_macros))
    macros_dir.mkdir(parents=True, exist_ok=True)
    mcr_path = macros_dir / "PiaoDai-PiaoDaiPluginMax.mcr"
    mcr_path.write_text(_make_mcr_content(install_root.resolve().as_posix()), encoding="utf-8-sig")
    rt.fileIn(str(mcr_path))

    install_root_str = str(install_root)
    if install_root_str in sys.path:
        sys.path.remove(install_root_str)
    sys.path.insert(0, install_root_str)
    for k in list(sys.modules.keys()):
        if k == "piaodai_max" or k.startswith("piaodai_max."):
            sys.modules.pop(k, None)

    import piaodai_max
    from piaodai_max import native_bridge
    dll_dst = pkg_dst / "native" / "piaodai_core.dll"
    if dll_dst.is_file() and native_bridge.is_native_available():
        eng_txt = native_bridge.get_engine_label()
    elif dll_dst.is_file():
        eng_txt = "Python 兼容核（检测到旧版 DLL，请双击「编译C++极速核_build_dll.bat」升级至 v2.6.3 C++17 极速核）"
    else:
        eng_txt = "Python 兼容核（未检测到 piaodai_core.dll，双击「编译C++极速核_build_dll.bat」即可启用 C++17 极速核）"
    piaodai_max.show()
    print("[飘带插件] 安装完成 ->", install_root, "| 内核:", eng_txt)
    rt.messageBox(
        "飘带插件 (v" + piaodai_max.__version__ + " " + piaodai_max.__edition__ + ") 安装成功并已打开面板！\n"
        "当前碰撞引擎：" + eng_txt + "\n\n"
        "如需固定到顶部工具栏：\n"
        "Customize -> Customize User Interface -> Toolbars\n"
        "Category 选择「飘带插件」-> 将「飘带插件 (3ds Max)」拖到工具栏即可。",
        title="飘带插件安装完成",
    )


def do_uninstall():
    _shutdown_existing_plugin_window()
    install_root = Path(str(rt.g_piaodai_max_user_scripts)) / "PiaoDaiPlugin"
    mcr_path = Path(str(rt.g_piaodai_max_user_macros)) / "PiaoDai-PiaoDaiPluginMax.mcr"
    if install_root.exists():
        shutil.rmtree(str(install_root), ignore_errors=True)
    if mcr_path.exists():
        try:
            mcr_path.unlink()
        except OSError:
            pass
    print("[飘带插件] 已卸载")
    rt.messageBox("飘带插件已卸载，重启 3ds Max 生效。", title="卸载完成")


def main():
    action = "install"
    try:
        if rt.g_piaodai_max_action is not None:
            action = str(rt.g_piaodai_max_action)
    except Exception:
        pass
    try:
        if action == "uninstall":
            do_uninstall()
        else:
            do_install()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        rt.messageBox("操作未完成：\n" + str(exc), title="飘带插件提示")


if __name__ == "__main__":
    main()
