# -*- coding: utf-8 -*-
"""飘带插件 · Studio Library 风格独立动作与姿态库弹窗 (v2.5.4 · 方案 1B 分区双击)。"""

import copy
import json
import shutil
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path

from pymxs import runtime as rt
import pymxs

from .qt_compat import QtCore, QtGui, QtWidgets, exec_menu, get_max_main_window
from .max_rig_adapter import ensure_scene_redraw_enabled, is_valid_node, safe_redraw_off, unwrap_prs_euler_range
from .widgets import SpinSlider, ZoneCardListWidget
from . import anim_layer_manager, pose_paste


def build_folder_tree_structure(slot_ids):
    """将扁平或带 '/' 路径的槽位 ID 列表解析为嵌套目录树 dict（无缝兼容旧 pose_slots.json）。"""
    tree = {}
    for sid in slot_ids:
        parts = [p.strip() for p in str(sid).split("/") if p.strip()]
        if not parts:
            parts = [str(sid)]
        cur = tree
        for p in parts:
            cur = cur.setdefault(p, {})
    return tree


_ACTIVE_ANIM_LIB = None


def _norm_folder_path(raw_path):
    parts = [p.strip() for p in str(raw_path or "").replace("\\", "/").split("/") if p.strip()]
    return "/".join(parts)


def _sanitize_thumb_filename(name):
    """严格清洗缩略图文件名，仅允许安全纯 basename（兼容中英文文件名），彻底杜绝 Zip-Slip 与跨目录删除。"""
    s = str(name or "").strip()
    if not s or "/" in s or "\\" in s or ".." in s or ":" in s or "\x00" in s:
        return ""
    if any(ch in s for ch in ('*', '?', '"', '<', '>', '|')) or any(ord(ch) < 32 for ch in s):
        return ""
    base = Path(s).name
    if base != s or base in (".", ".."):
        return ""
    return base


def _safe_thumb_path(thumbs_dir, name):
    clean = _sanitize_thumb_filename(name)
    if not clean:
        return None
    try:
        base_dir = Path(thumbs_dir).resolve()
        cand = (base_dir / clean).resolve()
        if cand.parent != base_dir:
            return None
        return cand
    except Exception:
        return None


def show_anim_library(main_win=None):
    """独立启动或唤起动作与姿态库窗口（可脱离飘带主面板单独运行，若主窗存活则自动关联并同步主题）。"""
    global _ACTIVE_ANIM_LIB
    if main_win is None:
        try:
            from . import main_window as _mw_mod
            cand_mw = getattr(_mw_mod, "_ACTIVE_WINDOW", None)
            if cand_mw is not None:
                _ = cand_mw.isVisible()
                main_win = cand_mw
        except Exception:
            main_win = None
    if _ACTIVE_ANIM_LIB is not None:
        try:
            if main_win is not None:
                _ACTIVE_ANIM_LIB.main_win = main_win
                if hasattr(main_win, "styleSheet"):
                    _ACTIVE_ANIM_LIB.setStyleSheet(main_win.styleSheet())
            _ACTIVE_ANIM_LIB.showNormal()
            _ACTIVE_ANIM_LIB.raise_()
            _ACTIVE_ANIM_LIB.activateWindow()
            _ACTIVE_ANIM_LIB._sync_from_disk_if_changed(force=False)
            _ACTIVE_ANIM_LIB._rebuild_tree()
            return _ACTIVE_ANIM_LIB
        except Exception:
            _ACTIVE_ANIM_LIB = None
    dlg = AnimLibraryDialog(main_win=main_win, parent=get_max_main_window())
    _ACTIVE_ANIM_LIB = dlg
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg


class AnimLibraryDialog(QtWidgets.QDialog):
    """Studio Library 风格完全独立动作库窗口：平级挂在 3ds Max 主窗，最小化/关闭飘带主面板均不受影响。"""

    def __init__(self, main_win=None, parent=None):
        super().__init__(parent or get_max_main_window())
        self.main_win = main_win
        self.setObjectName("PiaoDaiAnimLibraryWindow")
        self.setWindowTitle("飘带插件 · 动作与姿态库 (Studio Library)")
        self.setWindowFlags(
            self.windowFlags()
            | QtCore.Qt.Window
            | QtCore.Qt.WindowMinimizeButtonHint
            | QtCore.Qt.WindowMaximizeButtonHint
            | QtCore.Qt.WindowCloseButtonHint
        )
        self.resize(880, 610)
        self.setMinimumSize(680, 460)

        from . import mw_theme
        cfg = mw_theme._load_theme_config_from_docs()
        self._synced_theme_ver = mw_theme.get_theme_version()
        self._thumb_px = max(64, min(160, int(cfg.get("anim_lib_thumb_px", 112))))
        self._init_view_icon = bool(cfg.get("anim_lib_view_icon", True))
        if main_win is not None and hasattr(main_win, "styleSheet"):
            self.setStyleSheet(main_win.styleSheet())
        else:
            t_nm = mw_theme._normalize_theme_name(cfg.get("theme", mw_theme.DEFAULT_THEME_NAME))
            c_acc = cfg.get("custom_accent")
            f_px = int(cfg.get("font_px", 12))
            has_bg = bool(mw_theme.resolve_theme_bg_path(t_nm, bool(cfg.get("bg_enabled", True)), str(cfg.get("custom_bg_path", "") or "")))
            self.setStyleSheet(mw_theme._build_theme_stylesheet(t_nm, c_acc, f_px, has_bg_img=has_bg))

        self._local_slots = {}
        self._local_snaps = {}
        self._local_sig = None

        self._scrub_base_snap = None
        self._scrub_nodes = None
        self._scrub_active_idx = -1
        self._blend_base_snap = None
        self._blend_nodes = None

        self._build_ui()
        self._restore_layout_from_cfg(cfg)
        self._sync_from_disk_if_changed(force=True)
        self._rebuild_tree()

    def _live_mw(self):
        mw_obj = self.main_win
        if mw_obj is None:
            return None
        try:
            _ = mw_obj.isVisible()
            return mw_obj
        except RuntimeError:
            self.main_win = None
            return None

    def _slots_store(self):
        m = self._live_mw()
        return m._pose_slots if m is not None else self._local_slots

    def _snaps_store(self):
        m = self._live_mw()
        return m._pose_slot_snapshots if m is not None else self._local_snaps

    def _set_status(self, msg):
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(str(msg))
        m = self._live_mw()
        if m is not None:
            try:
                m._set_status(msg)
            except Exception:
                pass

    def _restore_layout_from_cfg(self, cfg):
        try:
            geo = cfg.get("anim_lib_geo")
            if isinstance(geo, (list, tuple)) and len(geo) == 4:
                self.setGeometry(int(geo[0]), int(geo[1]), max(680, int(geo[2])), max(460, int(geo[3])))
            sp = cfg.get("anim_lib_splitter")
            if hasattr(self, "splitter") and isinstance(sp, (list, tuple)) and len(sp) == 2 and sum(sp) > 100:
                self.splitter.setSizes([int(sp[0]), int(sp[1])])
        except Exception:
            pass

    def _save_layout_to_cfg(self):
        try:
            from . import mw_theme
            cfg = mw_theme._load_theme_config_from_docs()
            g = self.geometry()
            cfg["anim_lib_geo"] = [int(g.x()), int(g.y()), int(g.width()), int(g.height())]
            if hasattr(self, "splitter"):
                sz = self.splitter.sizes()
                if len(sz) == 2 and sum(sz) > 100:
                    cfg["anim_lib_splitter"] = [int(sz[0]), int(sz[1])]
            cfg["anim_lib_thumb_px"] = int(self._thumb_px)
            cfg["anim_lib_view_icon"] = bool(self.btn_view_mode.isChecked()) if hasattr(self, "btn_view_mode") else True
            mw_theme._save_theme_config_to_docs(cfg)
            self._synced_theme_ver = mw_theme.get_theme_version()
        except Exception:
            pass

    def _thumbs_dir(self):
        from . import mw_persistence
        return mw_persistence._resolve_max_docs_pose_thumbs_dir()

    def _slots_path(self):
        from . import mw_persistence
        return mw_persistence._resolve_max_docs_pose_slots_path()

    def _all_slot_ids(self):
        ids = []
        for k in list(self._slots_store().keys()) + list(self._snaps_store().keys()):
            ks = str(k)
            if ks not in ids:
                ids.append(ks)
        return ids

    def _save_to_disk(self):
        from . import mw_persistence
        slots = self._slots_store()
        snaps = self._snaps_store()
        mw_persistence._save_pose_slots_to_docs(slots, snaps)
        sig = mw_persistence._get_pose_slots_file_sig()
        self._local_sig = sig
        m = self._live_mw()
        if m is not None:
            m._pose_file_sig = sig

    def _sync_from_disk_if_changed(self, force=False):
        from . import mw_persistence
        cur_sig = mw_persistence._get_pose_slots_file_sig()
        m = self._live_mw()
        prev_sig = getattr(m, "_pose_file_sig", self._local_sig) if m is not None else self._local_sig
        if not force and cur_sig == prev_sig:
            return False
        slots, snaps = mw_persistence._load_pose_slots_and_snapshots_from_docs()
        self._local_slots = slots
        self._local_snaps = snaps
        self._local_sig = cur_sig
        if m is not None:
            m._pose_slots = slots
            m._pose_slot_snapshots = snaps
            m._pose_file_sig = cur_sig
        return True

    def _target_nodes(self):
        mode = self.cmb_target.currentData() or "auto"
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        m = self._live_mw()
        sess = m.session if m is not None else None
        bound = [n for ch in sess.chains for n in ch.nodes] if (sess and sess.is_valid()) else []
        if mode == "bound":
            return bound
        if mode == "selection":
            return sel
        return sel if sel else bound

    def _get_anim_range(self):
        m = self._live_mw()
        if m is not None:
            return m.spn_start.value(), m.spn_end.value()
        try:
            return int(rt.animationRange.start.frame), int(rt.animationRange.end.frame)
        except Exception:
            return 0, 100

    def _get_bake_step(self):
        m = self._live_mw()
        if m is not None and hasattr(m, "_current_bake_step"):
            return m._current_bake_step()
        return 1.0

    def _is_live_active(self):
        m = self._live_mw()
        return bool(m is not None and getattr(m, "live", None) is not None and m.live.active)

    def _stop_live_if_needed(self, clear_base_cache=False, restore_initial_pose=False):
        m = self._live_mw()
        if m is not None:
            m.stop_live_preview_safe(clear_base_cache=clear_base_cache, restore_initial_pose=restore_initial_pose)

    def _confirm_al_write(self, label, target_nodes=None):
        m = self._live_mw()
        if m is not None:
            return m._confirm_anim_layer_before_write(label, target_nodes=target_nodes)
        return True

    def _collect_scene_maps(self):
        m = self._live_mw()
        if m is not None:
            return m._collect_scene_node_maps()
        by_h, by_n = {}, {}
        for obj in list(rt.objects):
            if is_valid_node(obj) and not str(obj.name).startswith("__PiaoDai_"):
                try:
                    by_h[obj.inode.handle] = obj
                except Exception:
                    pass
                by_n.setdefault(str(obj.name), obj)
        return by_h, by_n

    def _select_nodes(self, nodes, status_msg):
        m = self._live_mw()
        if m is not None:
            m._select_nodes_safely(nodes, status_msg)
            self._set_status(status_msg)
            return
        if nodes:
            try:
                with pymxs.animate(False), pymxs.undo(False):
                    rt.select(rt.Array(*nodes))
                rt.redrawViews()
            except Exception:
                pass
            self._set_status(status_msg)

    def _build_ui(self):
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(10, 0, 10, 8)
        root.setSpacing(6)

        hdr_w = QtWidgets.QWidget()
        hdr_w.setFixedHeight(48)
        hdr_lay = QtWidgets.QHBoxLayout(hdr_w)
        hdr_lay.setContentsMargins(2, 0, 2, 0)
        hdr_lay.setSpacing(6)
        lbl_hdr = QtWidgets.QLabel("动作与姿态库")
        lbl_hdr.setObjectName("headerTitle")
        hdr_lay.addWidget(lbl_hdr)
        hdr_lay.addStretch(1)
        self.btn_refresh = QtWidgets.QPushButton("刷新")
        self.btn_refresh.setObjectName("ghostBtn")
        self.btn_refresh.setMinimumWidth(56)
        self.btn_refresh.setToolTip("从磁盘重新同步姿态/动画库（多开 Max 窗口协作或外部改动目录后点这里刷新）。")
        hdr_lay.addWidget(self.btn_refresh)
        root.addWidget(hdr_w)

        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)

        # ---- 左侧目录树 ----
        left_w = QtWidgets.QWidget()
        l_lay = QtWidgets.QVBoxLayout(left_w)
        l_lay.setContentsMargins(0, 0, 0, 0)
        l_lay.setSpacing(5)

        l_hdr_row = QtWidgets.QHBoxLayout()
        l_hdr_row.addWidget(QtWidgets.QLabel("目录 / 槽位"))
        l_hdr_row.addStretch()
        l_lay.addLayout(l_hdr_row)

        self.tree_folders = QtWidgets.QTreeWidget()
        self.tree_folders.setHeaderHidden(True)
        self.tree_folders.setMinimumWidth(185)
        self.tree_folders.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.tree_folders.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree_folders.setToolTip("左侧目录树（支持 Ctrl / Shift 多选、Delete 批量删目录、右键批量选骨/导出）：点击切换分类查看右侧卡片。")
        self.tree_folders.currentItemChanged.connect(self._on_folder_selected)
        self.tree_folders.customContextMenuRequested.connect(self._on_tree_context_menu)
        self.tree_folders.installEventFilter(self)
        l_lay.addWidget(self.tree_folders, 1)

        l_btn1 = QtWidgets.QHBoxLayout()
        l_btn1.setSpacing(4)
        self.btn_new_folder = QtWidgets.QPushButton("新建")
        self.btn_rename_folder = QtWidgets.QPushButton("改名")
        self.btn_del_folder = QtWidgets.QPushButton("删除")
        l_btn1.addWidget(self.btn_new_folder, 1)
        l_btn1.addWidget(self.btn_rename_folder, 1)
        l_btn1.addWidget(self.btn_del_folder, 1)
        l_lay.addLayout(l_btn1)

        l_btn2 = QtWidgets.QHBoxLayout()
        l_btn2.setSpacing(4)
        self.btn_export_folder = QtWidgets.QPushButton("导出包")
        self.btn_import_folder = QtWidgets.QPushButton("导入包")
        l_btn2.addWidget(self.btn_export_folder, 1)
        l_btn2.addWidget(self.btn_import_folder, 1)
        l_lay.addLayout(l_btn2)

        self.btn_sel_folder_bones = QtWidgets.QPushButton("选中目录全部骨骼")
        l_lay.addWidget(self.btn_sel_folder_bones)

        self.splitter.addWidget(left_w)

        # ---- 右侧缩略图网格 + 操作台 ----
        right_w = QtWidgets.QWidget()
        r_lay = QtWidgets.QVBoxLayout(right_w)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(6)

        top_bar = QtWidgets.QHBoxLayout()
        top_bar.setSpacing(5)
        self.edt_search = QtWidgets.QLineEdit()
        self.edt_search.setMinimumWidth(145)
        self.edt_search.setPlaceholderText("搜索姿态/动画/选择集")
        self.cmb_kind_filter = QtWidgets.QComboBox()
        self.cmb_kind_filter.addItem("全部", "all")
        self.cmb_kind_filter.addItem("姿态 (P)", "pose")
        self.cmb_kind_filter.addItem("动画 (A)", "anim")
        self.cmb_kind_filter.addItem("选择集 (S)", "selset")
        self.chk_hover_scrub = QtWidgets.QCheckBox("Anim 悬停搓帧")
        self.chk_hover_scrub.setChecked(True)
        self.chk_hover_scrub.setToolTip("鼠标在动画卡片上左右划过时，视口实时预览对应帧姿态；移开自动恢复。")
        self.sld_thumb_size = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sld_thumb_size.setRange(64, 160)
        self.sld_thumb_size.setValue(int(self._thumb_px))
        self.sld_thumb_size.setFixedWidth(72)
        self.sld_thumb_size.setToolTip("调节缩略图卡片尺寸 (64px ~ 160px)")
        self.sld_thumb_size.valueChanged.connect(self._on_thumb_size_changed)
        self.btn_view_mode = QtWidgets.QPushButton("卡片" if self._init_view_icon else "列表")
        self.btn_view_mode.setCheckable(True)
        self.btn_view_mode.setChecked(self._init_view_icon)
        self.btn_view_mode.setFixedWidth(64)
        self.btn_view_mode.setStyleSheet("padding: 2px 6px;")
        self.btn_retake_thumb = QtWidgets.QPushButton("重拍封面")
        self.btn_retake_thumb.setMinimumWidth(78)
        top_bar.addWidget(self.edt_search, 1)
        top_bar.addWidget(self.cmb_kind_filter)
        top_bar.addWidget(self.chk_hover_scrub)
        top_bar.addWidget(self.sld_thumb_size)
        top_bar.addWidget(self.btn_view_mode)
        top_bar.addWidget(self.btn_retake_thumb)
        r_lay.addLayout(top_bar)

        self.lst_cards = ZoneCardListWidget()
        self.lst_cards.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.lst_cards.setResizeMode(QtWidgets.QListView.Adjust)
        self.lst_cards.setMovement(QtWidgets.QListView.Static)
        self.lst_cards.setWordWrap(True)
        self.lst_cards.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.lst_cards.setToolTip(
            "支持 Ctrl / Shift 多选与 Delete 批量删除；\n"
            "卡片模式：双击缩略图直接应用，双击下方文字重命名；\n"
            "列表模式：双击重命名；Enter 应用 / F2 重命名 / 右键批量移动、选骨或删除。"
        )
        self._apply_view_mode(self._init_view_icon)
        r_lay.addWidget(self.lst_cards, 1)

        cap_row = QtWidgets.QHBoxLayout()
        cap_row.setSpacing(5)
        self.btn_save_pose = QtWidgets.QPushButton("+ 存姿态 (P)")
        self.btn_save_anim = QtWidgets.QPushButton("+ 存动画 (A)")
        self.btn_save_selset = QtWidgets.QPushButton("+ 存选择集 (S)")
        self.btn_del_item = QtWidgets.QPushButton("删除")
        self.btn_del_item.setMinimumWidth(58)
        cap_row.addWidget(self.btn_save_pose, 1)
        cap_row.addWidget(self.btn_save_anim, 1)
        cap_row.addWidget(self.btn_save_selset, 1)
        cap_row.addWidget(self.btn_del_item)
        r_lay.addLayout(cap_row)

        cap_opt_row = QtWidgets.QHBoxLayout()
        cap_opt_row.setSpacing(6)
        self.cmb_target = QtWidgets.QComboBox()
        self.cmb_target.addItem("自动（所选/绑定链）", "auto")
        self.cmb_target.addItem("仅已绑定链", "bound")
        self.cmb_target.addItem("仅视口所选", "selection")
        self.cmb_anim_key_mode = QtWidgets.QComboBox()
        self.cmb_anim_key_mode.addItem("存动画: 仅原始关键帧", "original")
        self.cmb_anim_key_mode.addItem("存动画: 逐帧采样", "frame")
        self.chk_anim_decimate = QtWidgets.QCheckBox("逐帧导入抽稀")
        self.chk_anim_decimate.setChecked(False)
        cap_opt_row.addWidget(QtWidgets.QLabel("目标:"))
        cap_opt_row.addWidget(self.cmb_target, 1)
        cap_opt_row.addWidget(self.cmb_anim_key_mode, 1)
        cap_opt_row.addWidget(self.chk_anim_decimate)
        r_lay.addLayout(cap_opt_row)

        opt_box = QtWidgets.QGroupBox("应用参数（镜像 / 忽略根位移 / 0%~100% 实时混合）")
        opt_lay = QtWidgets.QVBoxLayout(opt_box)
        opt_lay.setContentsMargins(8, 6, 8, 6)
        opt_lay.setSpacing(5)

        o_r1 = QtWidgets.QHBoxLayout()
        o_r1.setSpacing(6)
        self.cmb_space = QtWidgets.QComboBox()
        self.cmb_space.addItem("世界空间", "world")
        self.cmb_space.addItem("局部空间", "local")
        self.cmb_match = QtWidgets.QComboBox()
        self.cmb_match.addItem("按名称", "name")
        self.cmb_match.addItem("按顺序", "order")
        self.cmb_mirror = QtWidgets.QComboBox()
        self.cmb_mirror.addItem("不镜像", "none")
        self.cmb_mirror.addItem("质心/Root 朝向镜像", "com")
        self.cmb_mirror.addItem("世界 X 镜像", "x")
        self.cmb_mirror.addItem("世界 Y 镜像", "y")
        self.cmb_mirror.addItem("世界 Z 镜像", "z")
        self.chk_mirror_names = QtWidgets.QCheckBox("L↔R映射")
        self.chk_mirror_names.setChecked(True)
        o_r1.addWidget(QtWidgets.QLabel("空间:"))
        o_r1.addWidget(self.cmb_space)
        o_r1.addWidget(QtWidgets.QLabel("匹配:"))
        o_r1.addWidget(self.cmb_match)
        o_r1.addWidget(QtWidgets.QLabel("镜像:"))
        o_r1.addWidget(self.cmb_mirror, 1)
        o_r1.addWidget(self.chk_mirror_names)
        opt_lay.addLayout(o_r1)

        o_r2 = QtWidgets.QHBoxLayout()
        o_r2.setSpacing(8)
        self.chk_rot = QtWidgets.QCheckBox("旋转")
        self.chk_rot.setChecked(True)
        self.chk_pos = QtWidgets.QCheckBox("位置")
        self.chk_pos.setChecked(False)
        self.chk_ignore_root_pos = QtWidgets.QCheckBox("忽略根位移")
        self.chk_ignore_root_pos.setChecked(False)
        self.chk_auto_key = QtWidgets.QCheckBox("自动K帧")
        self.chk_auto_key.setChecked(True)
        self.spn_time_scale = QtWidgets.QDoubleSpinBox()
        self.spn_time_scale.setRange(0.1, 8.0)
        self.spn_time_scale.setSingleStep(0.1)
        self.spn_time_scale.setDecimals(2)
        self.spn_time_scale.setValue(1.0)
        self.spn_time_scale.setSuffix("x")
        self.spn_time_scale.setFixedWidth(80)
        o_r2.addWidget(self.chk_rot)
        o_r2.addWidget(self.chk_pos)
        o_r2.addWidget(self.chk_ignore_root_pos)
        o_r2.addWidget(self.chk_auto_key)
        o_r2.addStretch()
        o_r2.addWidget(QtWidgets.QLabel("倍速:"))
        o_r2.addWidget(self.spn_time_scale)
        opt_lay.addLayout(o_r2)

        o_r3 = QtWidgets.QHBoxLayout()
        o_r3.setSpacing(6)
        self.sl_blend = SpinSlider("实时混合", 0.0, 100.0, 100.0, step=5.0, decimals=0, suffix="%")
        self.btn_apply = QtWidgets.QPushButton("应用选中项")
        self.btn_apply.setObjectName("primaryBtn")
        self.btn_apply.setMinimumWidth(96)
        self.btn_apply.setMinimumHeight(30)
        self.btn_paste_range = QtWidgets.QPushButton("静态贴满区间")
        self.btn_paste_range.setMinimumWidth(112)
        self.btn_paste_range.setMinimumHeight(30)
        o_r3.addWidget(self.sl_blend, 1)
        o_r3.addWidget(self.btn_apply)
        o_r3.addWidget(self.btn_paste_range)
        opt_lay.addLayout(o_r3)

        r_lay.addWidget(opt_box)
        self.splitter.addWidget(right_w)
        self.splitter.setSizes([215, 625])
        root.addWidget(self.splitter, 1)

        self.lbl_status = QtWidgets.QLabel("就绪 · 独立动作库（卡片双击图应用 / 双击字改名 · Enter 应用 · F2 改名 · 右键更多）")
        self.lbl_status.setObjectName("statusBar")
        root.addWidget(self.lbl_status)

        self.btn_refresh.clicked.connect(self.on_refresh_from_disk)
        self.btn_new_folder.clicked.connect(self.on_new_folder)
        self.btn_rename_folder.clicked.connect(self.on_rename_folder)
        self.btn_del_folder.clicked.connect(self.on_delete_folder)
        self.btn_export_folder.clicked.connect(self.on_export_folder)
        self.btn_import_folder.clicked.connect(self.on_import_folder)
        self.btn_sel_folder_bones.clicked.connect(self.on_select_folder_bones)
        self.edt_search.textChanged.connect(lambda _t: self._refresh_cards())
        self.cmb_kind_filter.currentIndexChanged.connect(lambda _i: self._refresh_cards())
        self.btn_view_mode.toggled.connect(self._on_view_mode_toggled)
        self.btn_retake_thumb.clicked.connect(self.on_retake_thumb)
        self.btn_save_pose.clicked.connect(self.on_save_pose)
        self.btn_save_anim.clicked.connect(self.on_save_anim)
        self.btn_save_selset.clicked.connect(self.on_save_selset)
        self.btn_del_item.clicked.connect(self.on_delete_item)
        self.btn_apply.clicked.connect(self.on_apply_selected)
        self.btn_paste_range.clicked.connect(self.on_paste_range)

        self.lst_cards.cardApplyRequested.connect(lambda _it: self.on_apply_selected())
        self.lst_cards.deleteRequested.connect(self.on_delete_item)
        self.lst_cards.customContextMenuRequested.connect(self._on_cards_context_menu)
        self.lst_cards.itemChanged.connect(self._on_card_renamed)
        self.lst_cards.hoverScrub.connect(self._on_hover_scrub)
        self.lst_cards.hoverLeave.connect(self._on_hover_leave)

        self.sl_blend.dragStarted.connect(self._on_blend_drag_start)
        self.sl_blend.valueChanged.connect(self._on_blend_drag_move)
        self.sl_blend.dragFinished.connect(self._on_blend_drag_finish)

        # 补齐动作与姿态库全部交互控件悬停解释
        self.btn_new_folder.setToolTip("新建分类目录或子目录（用 / 分隔路径，如 角色A/跑步）。")
        self.btn_rename_folder.setToolTip("重命名左侧当前选中的目录及其全部子目录。")
        self.btn_del_folder.setToolTip("删除左侧选中的一个或多个目录及其包含的所有姿态/动画与缩略图（支持 Ctrl / Shift 多选及 Delete 键）。")
        self.btn_export_folder.setToolTip("把选中的一个或多个目录打包导出为 .pdslot.zip，方便发给同事或跨电脑迁移。")
        self.btn_import_folder.setToolTip("从 .pdslot.zip 压缩包导入目录与全部缩略图。")
        self.btn_sel_folder_bones.setToolTip("在视口中一次性合并选中所选目录内所有条目关联到的骨骼（支持多选目录）。")
        self.edt_search.setToolTip("按名称关键字实时过滤右侧姿态、动画和选择集卡片。")
        self.cmb_kind_filter.setToolTip("按类型筛选显示：全部 / 静态姿态 (P) / 动画片段 (A) / 选择集 (S)。")
        self.btn_view_mode.setToolTip("在缩略图「卡片」视图与紧凑「列表」视图之间切换。")
        self.btn_retake_thumb.setToolTip("截取当前 3ds Max 激活视口画面，替换选中条目的封面缩略图。")
        self.btn_save_pose.setToolTip("把目标骨骼在当前帧的静态姿态存入当前目录，并自动抓拍视口封面。")
        self.btn_save_anim.setToolTip("把目标骨骼在主区间内的整段动画存入当前目录（支持原始关键帧或逐帧模式）。")
        self.btn_save_selset.setToolTip("把当前选中的骨骼名单存为快捷选择集，双击即可一键重选这组骨骼。")
        self.btn_del_item.setToolTip("删除右侧选中的一条或多条姿态、动画或选择集条目（支持 Ctrl / Shift 多选及 Delete 键）。")
        self.cmb_target.setToolTip("采集与应用的目标范围：自动优先视口所选（未选则用绑定链）/ 仅绑定链 / 仅视口所选。")
        self.cmb_anim_key_mode.setToolTip("存动画模式：仅原始关键帧（保留各骨原红点与切线，不打满）/ 逐帧采样。")
        self.chk_anim_decimate.setToolTip("应用逐帧采样动画时，自动做极值抽稀，减少冗余关键帧。")
        self.cmb_space.setToolTip("粘贴参考空间：世界空间（贴合世界朝向）/ 局部空间（相对父骨骼偏移）。")
        self.cmb_match.setToolTip("骨骼匹配方式：按名称自动对应（支持 L↔R 镜像名）/ 按选择顺序一一对应。")
        self.cmb_mirror.setToolTip("镜像模式：不镜像 / 按角色质心或 Root 朝向镜像 / 按世界 X/Y/Z 轴镜像。")
        self.chk_mirror_names.setToolTip("开启镜像时，自动把左右命名互转（如 _L↔_R、Left↔Right、Bip001 L↔R）。")
        self.chk_rot.setToolTip("勾上后应用姿态或动画时写入骨骼旋转通道（大多数角色姿态只需勾这一项）。")
        self.chk_pos.setToolTip("粘贴时同时写入骨骼位移通道（默认仅旋转，避免拉断父子骨长）。")
        self.chk_ignore_root_pos.setToolTip("勾选位置粘贴时，自动忽略最顶层根骨位移，防止角色原地瞬移回存档点。")
        self.chk_auto_key.setToolTip("应用姿态时自动在当前帧打上关键帧；取消则仅摆姿势不写键。")
        self.spn_time_scale.setToolTip("插入动画片段时的播放倍速（>1 加快缩短帧数，<1 放慢拉长帧数）。")
        self.sl_blend.setToolTip("按住拖拽可实时在原姿态与选中姿态间 0%~100% 平滑混合预览，松手写入。")
        self.btn_apply.setToolTip("将选中的姿态/动画应用到目标骨骼，或一键框选选中的选择集骨骼。")
        self.btn_paste_range.setToolTip("把选中的静态姿态按主面板区间逐帧贴满并自动做欧拉连续展开。")

    def eventFilter(self, obj, event):
        if obj is getattr(self, "tree_folders", None) and event.type() == QtCore.QEvent.KeyPress:
            if event.key() == QtCore.Qt.Key_Delete:
                self.on_delete_folder()
                return True
        return super().eventFilter(obj, event)

    def _selected_folder_ids(self):
        out = []
        seen = set()
        for it in self.tree_folders.selectedItems():
            sid = it.data(0, QtCore.Qt.UserRole)
            if sid:
                s = str(sid)
                if s not in seen:
                    seen.add(s)
                    out.append(s)
        if not out:
            cur = self._current_folder_id()
            if cur:
                out.append(cur)
        return out

    @staticmethod
    def _collapse_nested_folder_ids(sids):
        """同时多选了父目录和子目录时自动去重折叠，防止重复删除或重复统计。"""
        ordered = sorted(set(str(s) for s in (sids or []) if s), key=lambda x: (x.count("/"), x))
        kept = []
        for s in ordered:
            if any(s == k or s.startswith(k + "/") for k in kept):
                continue
            kept.append(s)
        return kept

    def _selected_item_indices(self):
        sid = self._current_folder_id()
        if not sid:
            return None, []
        snaps = self._snaps_store().get(sid) or []
        idxs = set()
        for it in self.lst_cards.selectedItems():
            idx = it.data(QtCore.Qt.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(snaps):
                idxs.add(idx)
        if not idxs:
            _s, cur_i = self._active_item_index()
            if cur_i >= 0:
                idxs.add(cur_i)
        return sid, sorted(idxs)

    def _on_tree_context_menu(self, pos):
        it = self.tree_folders.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.tree_folders.clearSelection()
            self.tree_folders.setCurrentItem(it)
        sids = self._collapse_nested_folder_ids(self._selected_folder_ids())
        if not sids:
            return
        menu = QtWidgets.QMenu(self)
        if len(sids) > 1:
            act_sel_m = menu.addAction("合并选中这 {} 个目录的全部骨骼".format(len(sids)))
            act_exp_m = menu.addAction("批量导出这 {} 个目录包...".format(len(sids)))
            menu.addSeparator()
            act_del_m = menu.addAction("批量删除这 {} 个目录 (Del)".format(len(sids)))
            chosen = exec_menu(menu, self.tree_folders.viewport().mapToGlobal(pos))
            if chosen == act_sel_m:
                self.on_select_folder_bones()
            elif chosen == act_exp_m:
                self.on_export_folder()
            elif chosen == act_del_m:
                self.on_delete_folder()
            return

        act_new = menu.addAction("新建子目录...")
        act_ren = menu.addAction("重命名目录...")
        act_sel = menu.addAction("选中目录全部骨骼")
        act_exp = menu.addAction("导出目录包...")
        menu.addSeparator()
        act_del = menu.addAction("删除目录 (Del)")
        chosen = exec_menu(menu, self.tree_folders.viewport().mapToGlobal(pos))
        if chosen == act_new:
            self.on_new_folder()
        elif chosen == act_ren:
            self.on_rename_folder()
        elif chosen == act_sel:
            self.on_select_folder_bones()
        elif chosen == act_exp:
            self.on_export_folder()
        elif chosen == act_del:
            self.on_delete_folder()

    def _on_cards_context_menu(self, pos):
        it = self.lst_cards.itemAt(pos)
        if it is None:
            return
        if not it.isSelected():
            self.lst_cards.clearSelection()
            self.lst_cards.setCurrentItem(it)
        sid, sel_idxs = self._selected_item_indices()
        if not sid or not sel_idxs:
            return

        if len(sel_idxs) > 1:
            menu = QtWidgets.QMenu(self)
            act_sel_m = menu.addAction("合并选中这 {} 项关联骨骼".format(len(sel_idxs)))
            menu.addSeparator()
            act_move_m = menu.addAction("批量移动到目录...")
            act_copy_m = menu.addAction("批量复制到目录...")
            menu.addSeparator()
            act_del_m = menu.addAction("批量删除这 {} 项 (Del)".format(len(sel_idxs)))
            chosen = exec_menu(menu, self.lst_cards.viewport().mapToGlobal(pos))
            if chosen == act_sel_m:
                self.on_select_item_bones()
            elif chosen == act_move_m:
                self.on_transfer_item_to_folder(copy_only=False)
            elif chosen == act_copy_m:
                self.on_transfer_item_to_folder(copy_only=True)
            elif chosen == act_del_m:
                self.on_delete_item()
            return

        self.lst_cards.setCurrentItem(it)
        snap = self._active_snap()
        if not snap:
            return
        kind = str(snap.get("kind", "pose"))
        menu = QtWidgets.QMenu(self)
        act_lbl = "框选选择集骨骼 (Enter)" if kind == "selset" else ("插入动画片段 (Enter)" if kind == "anim" else "粘贴静态姿态 (Enter)")
        act_apply = menu.addAction(act_lbl)
        act_range = menu.addAction("静态贴满时间区间") if kind != "selset" else None
        menu.addSeparator()
        act_ren = menu.addAction("重命名 (F2)")
        act_thumb = menu.addAction("重拍视口封面")
        act_sel = menu.addAction("选中关联骨骼")
        menu.addSeparator()
        act_move = menu.addAction("移动到目录...")
        act_copy = menu.addAction("复制到目录...")
        menu.addSeparator()
        act_del = menu.addAction("删除 (Del)")

        chosen = exec_menu(menu, self.lst_cards.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_apply:
            self.on_apply_selected()
        elif act_range is not None and chosen == act_range:
            self.on_paste_range()
        elif chosen == act_ren:
            self.lst_cards.editItem(it)
        elif chosen == act_thumb:
            self.on_retake_thumb()
        elif chosen == act_sel:
            self.on_select_item_bones()
        elif chosen == act_move:
            self.on_transfer_item_to_folder(copy_only=False)
        elif chosen == act_copy:
            self.on_transfer_item_to_folder(copy_only=True)
        elif chosen == act_del:
            self.on_delete_item()

    def _on_thumb_size_changed(self, val):
        self._thumb_px = max(64, min(160, int(val)))
        if self.btn_view_mode.isChecked():
            self._apply_view_mode(True)

    def _apply_view_mode(self, icon_mode):
        if icon_mode:
            w = int(self._thumb_px)
            h = max(48, int(round(w * 0.75)))
            self.lst_cards.setViewMode(QtWidgets.QListView.IconMode)
            self.lst_cards.setIconSize(QtCore.QSize(w, h))
            self.lst_cards.setGridSize(QtCore.QSize(w + 16, h + 38))
            self.lst_cards.setSpacing(6)
        else:
            self.lst_cards.setViewMode(QtWidgets.QListView.ListMode)
            self.lst_cards.setIconSize(QtCore.QSize(44, 33))
            self.lst_cards.setGridSize(QtCore.QSize())
            self.lst_cards.setSpacing(2)

    def _on_view_mode_toggled(self, checked):
        self.btn_view_mode.setText("卡片" if checked else "列表")
        self._apply_view_mode(bool(checked))
        self._refresh_cards()

    def _current_folder_id(self):
        it = self.tree_folders.currentItem()
        if it is None:
            return None
        sid = it.data(0, QtCore.Qt.UserRole)
        return str(sid) if sid else None

    def _rebuild_tree(self, select_sid=None):
        target_sid = select_sid or self._current_folder_id()
        slot_ids = self._all_slot_ids()
        if not slot_ids:
            slot_ids = ["默认库"]
            self._snaps_store().setdefault("默认库", [])
        self.tree_folders.blockSignals(True)
        self.tree_folders.clear()
        node_map = {}

        def _ensure_path(path_str):
            if path_str in node_map:
                return node_map[path_str]
            parts = [p.strip() for p in str(path_str).split("/") if p.strip()]
            if not parts:
                parts = [str(path_str)]
            cur_path = ""
            parent_item = None
            for part in parts:
                cur_path = part if not cur_path else (cur_path + "/" + part)
                if cur_path not in node_map:
                    snaps = self._snaps_store().get(cur_path) or []
                    if not snaps and isinstance(self._slots_store().get(cur_path), dict) and self._slots_store()[cur_path].get("items"):
                        snaps = [dict(self._slots_store()[cur_path], label="姿态 1")]
                        self._snaps_store()[cur_path] = snaps
                    cnt = len(snaps)
                    label = "{} ({})".format(part, cnt) if cnt > 0 else part
                    tw = QtWidgets.QTreeWidgetItem([label])
                    tw.setData(0, QtCore.Qt.UserRole, cur_path)
                    if parent_item is None:
                        self.tree_folders.addTopLevelItem(tw)
                    else:
                        parent_item.addChild(tw)
                    node_map[cur_path] = tw
                parent_item = node_map[cur_path]
            return parent_item

        for sid in slot_ids:
            _ensure_path(sid)
        self.tree_folders.expandAll()

        sel_item = node_map.get(target_sid) if target_sid else None
        if sel_item is None and slot_ids:
            sel_item = node_map.get(slot_ids[0])
        if sel_item is not None:
            self.tree_folders.setCurrentItem(sel_item)
        self.tree_folders.blockSignals(False)
        self._refresh_cards()

    def _on_folder_selected(self, _cur, _prev):
        self._on_hover_leave()
        self._refresh_cards()

    def _build_card_icon(self, snap):
        t_name = snap.get("thumb_file")
        if t_name:
            tp = _safe_thumb_path(self._thumbs_dir(), t_name)
            if tp is not None and tp.is_file():
                pix = QtGui.QPixmap(str(tp))
                if not pix.isNull():
                    return QtGui.QIcon(pix)
        kind = str(snap.get("kind", "pose"))
        if kind == "anim":
            sf_v = int(round(float(snap.get("start_frame", snap.get("frame", 0)))))
            ef_v = int(round(float(snap.get("end_frame", sf_v))))
            badge = "A F{}~F{}".format(sf_v, ef_v)
        elif kind == "selset":
            badge = "S {}骨".format(snap.get("count", len(snap.get("items") or [])))
        else:
            badge = "P F{}".format(snap.get("frame", 0))
        pix = QtGui.QPixmap(112, 84)
        bg_c = "#2c2538" if kind == "anim" else ("#1f3028" if kind == "selset" else "#1e2a38")
        pen_c = QtGui.QColor("#f5a742" if kind == "anim" else ("#4ade80" if kind == "selset" else "#5bb8d9"))
        pix.fill(QtGui.QColor(bg_c))
        p = QtGui.QPainter(pix)
        try:
            p.setRenderHint(QtGui.QPainter.Antialiasing, True)
            p.setPen(QtGui.QPen(pen_c, 1.5))
            p.drawRoundedRect(2, 2, 108, 80, 6, 6)
            p.setPen(pen_c)
            f = p.font()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(pix.rect(), QtCore.Qt.AlignCenter, badge)
        finally:
            p.end()
        return QtGui.QIcon(pix)

    def _refresh_cards(self):
        sid = self._current_folder_id()
        snaps = list(self._snaps_store().get(sid) or []) if sid else []
        q_txt = str(self.edt_search.text() or "").strip().lower()
        k_flt = self.cmb_kind_filter.currentData() or "all"
        is_icon = bool(self.btn_view_mode.isChecked())

        self.lst_cards.blockSignals(True)
        self.lst_cards.clear()
        shown = 0
        for idx, s in enumerate(snaps, 1):
            kind = str(s.get("kind", "pose"))
            if k_flt != "all" and kind != k_flt:
                continue
            def_name = "动画 {}".format(idx) if kind == "anim" else ("选择集 {}".format(idx) if kind == "selset" else "姿态 {}".format(idx))
            lbl = str(s.get("label") or def_name)
            if q_txt and q_txt not in lbl.lower():
                continue
            prefix = "A" if kind == "anim" else ("S" if kind == "selset" else "P")
            disp_lbl = "{} {}".format(prefix, lbl)
            if kind == "anim":
                sf_v = float(s.get("start_frame", s.get("frame", 0)))
                ef_v = float(s.get("end_frame", sf_v))
                sf_s = str(int(round(sf_v))) if abs(sf_v - round(sf_v)) < 1e-4 else "{:.1f}".format(sf_v)
                ef_s = str(int(round(ef_v))) if abs(ef_v - round(ef_v)) < 1e-4 else "{:.1f}".format(ef_v)
                range_str = "F{}~F{}".format(sf_s, ef_s)
                if s.get("key_mode") == "original":
                    meta = "[{} · 原始帧 {}K·{}骨]".format(range_str, s.get("total_keys", 0), s.get("count", 0))
                else:
                    meta = "[{} · 逐帧 {}f·{}骨]".format(range_str, s.get("frame_count", len(s.get("frames") or [])), s.get("count", 0))
                tip_kind = "动画片段"
            elif kind == "selset":
                meta = "[选择集 · {}骨]".format(s.get("count", len(s.get("items") or [])))
                tip_kind = "选择集"
            else:
                meta = "[F{}·{}骨]".format(s.get("frame", 0), s.get("count", 0))
                tip_kind = "静态姿态"

            txt = disp_lbl if is_icon else "{} {}".format(disp_lbl, meta)
            it = QtWidgets.QListWidgetItem(self._build_card_icon(s), txt)
            it.setToolTip("{}：{}\n{}".format(tip_kind, lbl, meta))
            it.setData(QtCore.Qt.UserRole, idx - 1)
            it.setFlags(it.flags() | QtCore.Qt.ItemIsEditable)
            self.lst_cards.addItem(it)
            shown += 1
        if shown > 0:
            self.lst_cards.setCurrentRow(shown - 1)
        self.lst_cards.blockSignals(False)

    def _active_item_index(self):
        sid = self._current_folder_id()
        if not sid:
            return None, -1
        snaps = self._snaps_store().get(sid) or []
        it = self.lst_cards.currentItem()
        if it is not None:
            idx = it.data(QtCore.Qt.UserRole)
            if isinstance(idx, int) and 0 <= idx < len(snaps):
                return sid, idx
        return sid, -1

    def _active_snap(self):
        sid, idx = self._active_item_index()
        if not sid or idx < 0:
            return None
        snaps = self._snaps_store().get(sid) or []
        return snaps[idx] if 0 <= idx < len(snaps) else None

    def _on_card_renamed(self, item):
        sid = self._current_folder_id()
        if not sid or item is None:
            return
        idx = item.data(QtCore.Qt.UserRole)
        snaps = self._snaps_store().get(sid) or []
        if not isinstance(idx, int) or idx < 0 or idx >= len(snaps):
            return
        raw = str(item.text() or "").strip()
        if " [" in raw and raw.endswith("]"):
            raw = raw.rsplit(" [", 1)[0].strip()
        if len(raw) >= 2 and raw[0] in ("P", "A", "S") and raw[1] == " ":
            raw = raw[2:].strip()
        new_lbl = raw or "条目 {}".format(idx + 1)
        snaps[idx]["label"] = new_lbl
        if idx == len(snaps) - 1:
            self._slots_store()[sid] = snaps[idx]
        self._save_to_disk()
        self._refresh_cards()
        self.lbl_status.setText("已重命名为「{}」。".format(new_lbl))

    def on_refresh_from_disk(self):
        cur_sid = self._current_folder_id()
        self._sync_from_disk_if_changed(force=True)
        self._rebuild_tree(select_sid=cur_sid)
        slot_ids = self._all_slot_ids()
        total = sum(len(self._snaps_store().get(s) or []) for s in slot_ids)
        self.lbl_status.setText("已刷新动作库：共 {} 个目录，{} 条记录。".format(len(slot_ids), total))

    def on_new_folder(self):
        cur = self._current_folder_id() or ""
        default_txt = (cur + "/新子目录") if cur else "新目录"
        name, ok = QtWidgets.QInputDialog.getText(self, "新建目录/槽位", "目录路径（用 / 分隔可建子目录）：", text=default_txt)
        if not ok or not str(name).strip():
            return
        clean = _norm_folder_path(name)
        if not clean:
            return
        self._snaps_store().setdefault(clean, [])
        self._save_to_disk()
        self._rebuild_tree(select_sid=clean)
        self.lbl_status.setText("已新建目录「{}」。".format(clean))

    def on_rename_folder(self):
        old_sid = self._current_folder_id()
        if not old_sid:
            return
        new_name, ok = QtWidgets.QInputDialog.getText(self, "重命名目录", "新目录路径：", text=old_sid)
        if not ok or not str(new_name).strip():
            return
        new_sid = _norm_folder_path(new_name)
        if not new_sid or new_sid == old_sid:
            return
        if new_sid.startswith(old_sid + "/"):
            self.lbl_status.setText("不能把目录重命名到自身子目录内。")
            return
        all_existing = self._all_slot_ids()
        if new_sid in all_existing or any(k.startswith(new_sid + "/") for k in all_existing):
            self.lbl_status.setText("目录「{}」或其子目录已存在。".format(new_sid))
            return
        prefix_old = old_sid + "/"
        for store in (self._slots_store(), self._snaps_store()):
            to_move = [k for k in list(store.keys()) if k == old_sid or k.startswith(prefix_old)]
            for k in to_move:
                new_k = new_sid if k == old_sid else (new_sid + k[len(old_sid):])
                store[new_k] = store.pop(k)
        self._save_to_disk()
        self._rebuild_tree(select_sid=new_sid)
        self.lbl_status.setText("已重命名目录为「{}」。".format(new_sid))

    def on_delete_folder(self):
        sids = self._collapse_nested_folder_ids(self._selected_folder_ids())
        if not sids:
            return
        matched_keys = set()
        for sid in sids:
            prefix_del = sid + "/"
            for k in list(self._snaps_store().keys()) + list(self._slots_store().keys()):
                if k == sid or k.startswith(prefix_del):
                    matched_keys.add(k)
        cnt_del = sum(len(self._snaps_store().get(k) or []) for k in matched_keys)
        if len(sids) == 1:
            msg = "确定要删除目录「{}」及其子目录（共 {} 条记录）吗？此操作不可撤销。".format(sids[0], cnt_del)
        else:
            preview_s = "、".join(sids[:3]) + (" 等" if len(sids) > 3 else "")
            msg = "确定要批量删除选中的 {} 个目录（{}）及其子目录（共 {} 条记录）吗？此操作不可撤销。".format(
                len(sids), preview_s, cnt_del
            )
        ans = QtWidgets.QMessageBox.question(
            self,
            "确认删除目录",
            msg,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        thumbs_dir = self._thumbs_dir()
        for k in matched_keys:
            self._slots_store().pop(k, None)
            old_snaps = self._snaps_store().pop(k, None) or []
            for s_it in old_snaps:
                tfn = s_it.get("thumb_file") if isinstance(s_it, dict) else None
                if tfn:
                    tp = _safe_thumb_path(thumbs_dir, tfn)
                    if tp is not None and tp.is_file():
                        try:
                            tp.unlink()
                        except OSError:
                            pass
        self._save_to_disk()
        self._rebuild_tree()
        if len(sids) == 1:
            self.lbl_status.setText("已删除目录「{}」及其子目录。".format(sids[0]))
        else:
            self.lbl_status.setText("已批量删除 {} 个目录及其子目录（共 {} 条记录）。".format(len(sids), cnt_del))

    def _export_single_folder_zip(self, sid, out_path):
        from . import mw_persistence
        snaps = self._snaps_store().get(sid) or []
        payload = {"version": 2, "slot_id": sid, "items": mw_persistence._serialize_slot_snapshots({sid: snaps}).get(sid, [])}
        thumbs_dir = self._thumbs_dir()
        with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("slot.json", json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8"))
            for it in payload["items"]:
                tfn = it.get("thumb_file")
                clean_fn = _sanitize_thumb_filename(tfn)
                if clean_fn:
                    tp = _safe_thumb_path(thumbs_dir, clean_fn)
                    if tp is not None and tp.is_file():
                        zf.write(str(tp), "thumbs/" + clean_fn)
        return len(payload["items"])

    def on_export_folder(self):
        sids = self._selected_folder_ids()
        if not sids:
            self.lbl_status.setText("请先在左侧选择一个或多个要导出的目录。")
            return
        if len(sids) == 1:
            sid = sids[0]
            snaps = self._snaps_store().get(sid) or []
            if not snaps:
                self.lbl_status.setText("目录「{}」为空，无法导出。".format(sid))
                return
            safe_sid = re.sub(r'[\\/:*?"<>|]+', "_", str(sid)).strip("_") or "slot"
            default_dir = str(self._slots_path().parent / "{}.pdslot.zip".format(safe_sid))
            out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "导出目录包", default_dir, "PiaoDai Slot (*.pdslot.zip)")
            if not out_path:
                return
            if not out_path.lower().endswith(".zip"):
                out_path += ".pdslot.zip"
            try:
                cnt = self._export_single_folder_zip(sid, out_path)
                self.lbl_status.setText("已导出目录「{}」（{} 条）至：{}".format(sid, cnt, out_path))
            except Exception as exc:
                self.lbl_status.setText("导出目录包失败：{}".format(exc))
            return

        non_empty = [s for s in sids if (self._snaps_store().get(s) or [])]
        if not non_empty:
            self.lbl_status.setText("所选 {} 个目录均为空，无法导出。".format(len(sids)))
            return
        out_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self, "选择批量导出目录包的保存文件夹", str(self._slots_path().parent)
        )
        if not out_dir:
            return
        exported = 0
        total_items = 0
        try:
            for sid in non_empty:
                safe_sid = re.sub(r'[\\/:*?"<>|]+', "_", str(sid)).strip("_") or "slot"
                dst_zip = str(Path(out_dir) / "{}.pdslot.zip".format(safe_sid))
                total_items += self._export_single_folder_zip(sid, dst_zip)
                exported += 1
            self.lbl_status.setText("已批量导出 {} 个目录包（共 {} 条）至：{}".format(exported, total_items, out_dir))
        except Exception as exc:
            self.lbl_status.setText("批量导出目录包失败：{}".format(exc))

    def on_import_folder(self):
        from . import mw_persistence
        default_dir = str(self._slots_path().parent)
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "导入目录包", default_dir, "PiaoDai Slot (*.pdslot.zip *.zip)")
        if not in_path:
            return
        try:
            with zipfile.ZipFile(in_path, "r") as zf:
                raw = json.loads(zf.read("slot.json").decode("utf-8-sig"))
                base_sid = _norm_folder_path(raw.get("slot_id") or Path(in_path).stem.replace(".pdslot", "") or "导入目录") or "导入目录"
                sid = base_sid
                idx_s = 1
                existing_ids = set(self._all_slot_ids())
                while sid in existing_ids:
                    idx_s += 1
                    sid = "{}_{}".format(base_sid, idx_s)
                raw_items = raw.get("items") or []
                thumbs_dir = self._thumbs_dir()
                thumbs_dir.mkdir(parents=True, exist_ok=True)
                zf_names = set(zf.namelist())
                imp_ms = int(time.time() * 1000)
                deser_items = []
                for idx_i, it in enumerate(raw_items):
                    d = mw_persistence._deserialize_single_snap(it)
                    if d is None:
                        continue
                    clean_fn = _sanitize_thumb_filename(d.get("thumb_file"))
                    arc_key = ("thumbs/" + clean_fn) if clean_fn else ""
                    if clean_fn and arc_key in zf_names:
                        new_tfn = "imp_{}_{}_{}".format(imp_ms, idx_i, clean_fn)
                        dst_tp = _safe_thumb_path(thumbs_dir, new_tfn)
                        if dst_tp is not None:
                            dst_tp.write_bytes(zf.read(arc_key))
                            d["thumb_file"] = new_tfn
                        else:
                            d.pop("thumb_file", None)
                    else:
                        d.pop("thumb_file", None)
                    deser_items.append(d)
            if not deser_items:
                self.lbl_status.setText("导入包内没有有效姿态或动画数据。")
                return
            self._snaps_store()[sid] = deser_items
            self._slots_store()[sid] = deser_items[-1]
            self._save_to_disk()
            self._rebuild_tree(select_sid=sid)
            self.lbl_status.setText("已导入目录「{}」（共 {} 条记录）。".format(sid, len(deser_items)))
        except Exception as exc:
            self.lbl_status.setText("导入目录包失败：{}".format(exc))

    def on_select_folder_bones(self):
        sids = self._selected_folder_ids()
        if not sids:
            return
        snaps = []
        for sid in sids:
            snaps.extend(self._snaps_store().get(sid) or [])
        if not snaps:
            self.lbl_status.setText("所选目录为空。")
            return
        by_h, by_n = self._collect_scene_maps()
        found, seen = [], set()
        for sp in snaps:
            for it in (sp.get("items") or []):
                nd = by_h.get(it.get("handle")) or by_n.get(str(it.get("name", "")))
                if nd is not None and is_valid_node(nd) and nd.inode.handle not in seen:
                    seen.add(nd.inode.handle)
                    found.append(nd)
        if found:
            if len(sids) == 1:
                msg = "已在视口选中目录「{}」全部 {} 个骨骼。".format(sids[0], len(found))
            else:
                msg = "已在视口合并选中 {} 个目录的全部 {} 个骨骼。".format(len(sids), len(found))
            self._select_nodes(found, msg)
            self.lbl_status.setText(msg)
        else:
            self.lbl_status.setText("所选目录记录的骨骼在当前场景中未找到。")

    def on_select_item_bones(self):
        sid, idxs = self._selected_item_indices()
        if not sid or not idxs:
            return
        snaps = self._snaps_store().get(sid) or []
        by_h, by_n = self._collect_scene_maps()
        found, seen = [], set()
        for idx in idxs:
            if 0 <= idx < len(snaps):
                for it in (snaps[idx].get("items") or []):
                    nd = by_h.get(it.get("handle")) or by_n.get(str(it.get("name", "")))
                    if nd is not None and is_valid_node(nd) and nd.inode.handle not in seen:
                        seen.add(nd.inode.handle)
                        found.append(nd)
        if found:
            if len(idxs) == 1:
                lbl = snaps[idxs[0]].get("label", "") if idxs[0] < len(snaps) else ""
                msg = "已在视口选中「{}」关联的 {} 个骨骼。".format(lbl, len(found))
            else:
                msg = "已在视口合并选中这 {} 项关联的全部 {} 个骨骼。".format(len(idxs), len(found))
            self._select_nodes(found, msg)
            self.lbl_status.setText(msg)
        else:
            self.lbl_status.setText("所选项记录的骨骼在场景中未找到。")

    def _store_entry(self, entry, prefix_cn):
        sid = self._current_folder_id() or "默认库"
        slot_list = self._snaps_store().setdefault(sid, [])
        entry = dict(entry)
        entry["label"] = "{} {}".format(prefix_cn, len(slot_list) + 1)
        entry["timestamp"] = datetime.now().strftime("%H:%M:%S")
        thumb_fn = "thumb_{}_{}.png".format(int(time.time() * 1000), len(slot_list) + 1)
        if pose_paste.capture_viewport_thumbnail(self._thumbs_dir() / thumb_fn):
            entry["thumb_file"] = thumb_fn
        slot_list.append(entry)
        self._slots_store()[sid] = entry
        self._save_to_disk()
        self._rebuild_tree(select_sid=sid)
        return sid, entry

    def on_save_pose(self):
        nodes = self._target_nodes()
        if not nodes:
            self.lbl_status.setText("请先在视口选中骨骼或绑定飘带链。")
            return
        snap = pose_paste.capture_pose_snapshot(nodes)
        if not snap:
            self.lbl_status.setText("姿态采集失败。")
            return
        sid, entry = self._store_entry(snap, "姿态")
        self.lbl_status.setText("已在「{}」保存姿态「{}」（F{} · {}骨）。".format(sid, entry["label"], entry["frame"], entry["count"]))

    def on_save_anim(self):
        nodes = self._target_nodes()
        if not nodes:
            self.lbl_status.setText("请先在视口选中骨骼或绑定飘带链。")
            return
        sf, ef = self._get_anim_range()
        if ef <= sf:
            self.lbl_status.setText("主面板底部结束帧必须大于开始帧。")
            return
        step_v = self._get_bake_step()
        k_mode = self.cmb_anim_key_mode.currentData() or "original"
        clip = pose_paste.capture_anim_clip(nodes, sf, ef, step=step_v, key_mode=k_mode)
        if not clip:
            self.lbl_status.setText("动画片段采集失败。")
            return
        sid, entry = self._store_entry(clip, "动画")
        self.lbl_status.setText("已在「{}」保存动画「{}」（F{}~F{}，{}骨）。".format(sid, entry["label"], sf, ef, entry["count"]))

    def on_save_selset(self):
        nodes = self._target_nodes()
        if not nodes:
            self.lbl_status.setText("请先在视口选中要存入选择集的骨骼。")
            return
        snap = pose_paste.capture_pose_snapshot(nodes)
        if not snap:
            self.lbl_status.setText("选择集采集失败。")
            return
        snap["kind"] = "selset"
        sid, entry = self._store_entry(snap, "选择集")
        self.lbl_status.setText("已在「{}」保存选择集「{}」（{}骨）。".format(sid, entry["label"], entry["count"]))

    def on_delete_item(self):
        sid, idxs = self._selected_item_indices()
        if not sid or not idxs:
            return
        snaps = self._snaps_store().get(sid) or []
        valid_idxs = sorted({i for i in idxs if 0 <= i < len(snaps)}, reverse=True)
        if not valid_idxs:
            return
        removed_labels = []
        thumbs_dir = self._thumbs_dir()
        for idx in valid_idxs:
            removed = snaps.pop(idx)
            removed_labels.append(str(removed.get("label", "")))
            tfn = removed.get("thumb_file")
            if tfn:
                tp = _safe_thumb_path(thumbs_dir, tfn)
                if tp is not None and tp.is_file():
                    try:
                        tp.unlink()
                    except OSError:
                        pass
        if snaps:
            self._slots_store()[sid] = snaps[-1]
        else:
            self._slots_store().pop(sid, None)
        self._save_to_disk()
        self._rebuild_tree(select_sid=sid)
        if len(valid_idxs) == 1:
            self.lbl_status.setText("已删除「{}」。".format(removed_labels[0]))
        else:
            self.lbl_status.setText("已批量删除 {} 条记录。".format(len(valid_idxs)))

    def on_retake_thumb(self):
        snap = self._active_snap()
        if not snap:
            return
        clean_old = _sanitize_thumb_filename(snap.get("thumb_file"))
        thumb_fn = clean_old or "thumb_{}_retake.png".format(int(time.time() * 1000))
        dst_tp = _safe_thumb_path(self._thumbs_dir(), thumb_fn)
        if dst_tp is not None and pose_paste.capture_viewport_thumbnail(dst_tp):
            snap["thumb_file"] = thumb_fn
            self._save_to_disk()
            self._refresh_cards()
            self.lbl_status.setText("已重拍「{}」的视口封面。".format(snap.get("label", "")))
        else:
            self.lbl_status.setText("重拍封面失败：请确认 3ds Max 激活视口可见并重试。")

    def _extract_scrub_snapshot_at_u(self, snap, u):
        uf = max(0.0, min(1.0, float(u)))
        if snap.get("frames"):
            fl = snap["frames"]
            i = max(0, min(len(fl) - 1, int(round(uf * (len(fl) - 1)))))
            return {"items": fl[i].get("items") or []}
        if snap.get("tracks"):
            span = float(snap.get("end_frame", 0.0)) - float(snap.get("start_frame", 0.0))
            if span <= 1e-4:
                max_off = 0.0
                for tr in snap["tracks"]:
                    for k_it in (tr.get("keys") or []):
                        ov = float(k_it.get("offset", 0.0))
                        if ov > max_off:
                            max_off = ov
                span = max_off
            target_off = uf * max(0.0, span)
            items = []
            for tr in snap["tracks"]:
                ks = tr.get("keys") or []
                if not ks:
                    continue
                # 按归一化时间 offset 二分定位最近原始关键帧，避免稀疏/密集轨道按数组下标错位
                lo, hi = 0, len(ks) - 1
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    if float(ks[mid].get("offset", 0.0)) <= target_off:
                        lo = mid
                    else:
                        hi = mid
                d_lo = abs(float(ks[lo].get("offset", 0.0)) - target_off)
                d_hi = abs(float(ks[hi].get("offset", 0.0)) - target_off)
                items.append(ks[lo] if d_lo <= d_hi else ks[hi])
            if items:
                return {"items": items}
        return {"items": snap.get("items") or []}

    def _on_hover_scrub(self, idx, u):
        if not self.chk_hover_scrub.isChecked() or self._is_live_active():
            return
        sid = self._current_folder_id()
        snaps = self._snaps_store().get(sid) or [] if sid else []
        if idx < 0 or idx >= len(snaps):
            return
        snap = snaps[idx]
        if str(snap.get("kind", "pose")) != "anim":
            if self._scrub_base_snap is not None:
                self._on_hover_leave()
            return
        target_nodes = self._target_nodes()
        match_mode = self.cmb_match.currentData() or "name"
        mirror_ax = self.cmb_mirror.currentData() or "none"
        mirror_nm = bool(self.chk_mirror_names.isChecked())
        if self._scrub_base_snap is None or self._scrub_active_idx != idx:
            if self._scrub_base_snap is not None:
                self._on_hover_leave()
            eff_targets = target_nodes or None
            pairs = pose_paste._resolve_target_pairs(
                snap, eff_targets, match_mode=match_mode, mirror_axis=mirror_ax, mirror_names=mirror_nm
            )
            if not pairs and match_mode == "name" and (self.cmb_target.currentData() == "auto") and eff_targets is not None:
                pairs = pose_paste._resolve_target_pairs(
                    snap, None, match_mode=match_mode, mirror_axis=mirror_ax, mirror_names=mirror_nm
                )
            if not pairs:
                return
            nds = [nd for _it, nd in pairs]
            self._scrub_nodes = nds
            self._scrub_base_snap = pose_paste.capture_pose_snapshot(nds)
            self._scrub_active_idx = idx
        frame_snap = self._extract_scrub_snapshot_at_u(snap, u)
        with pymxs.undo(False):
            pose_paste.apply_pose_snapshot(
                frame_snap,
                target_nodes=self._scrub_nodes,
                space=self.cmb_space.currentData() or "world",
                match_mode=match_mode,
                paste_rot=self.chk_rot.isChecked(),
                paste_pos=self.chk_pos.isChecked(),
                mirror_axis=mirror_ax,
                mirror_names=mirror_nm,
                blend=self.sl_blend.value() / 100.0,
                set_key=False,
                ignore_root_pos=self.chk_ignore_root_pos.isChecked(),
            )
        rt.redrawViews()

    def _on_hover_leave(self):
        if self._scrub_base_snap is not None and self._scrub_nodes:
            with pymxs.undo(False):
                pose_paste.apply_pose_snapshot(
                    self._scrub_base_snap,
                    target_nodes=self._scrub_nodes,
                    space="world",
                    match_mode="order",
                    paste_rot=True,
                    paste_pos=self.chk_pos.isChecked(),
                    blend=1.0,
                    set_key=False,
                )
            rt.redrawViews()
        self._scrub_base_snap = None
        self._scrub_nodes = None
        self._scrub_active_idx = -1

    def _restore_blend_base_safe(self):
        if self._blend_base_snap is not None and self._blend_nodes:
            try:
                with pymxs.undo(False):
                    pose_paste.apply_pose_snapshot(
                        self._blend_base_snap, target_nodes=self._blend_nodes, space="world", match_mode="order",
                        paste_rot=True, paste_pos=self.chk_pos.isChecked(), blend=1.0, set_key=False,
                    )
                rt.redrawViews()
            except Exception:
                pass
        self._blend_base_snap = None
        self._blend_nodes = None

    def _on_blend_drag_start(self):
        self._on_hover_leave()
        # 仅当用户真正按住滑块拖动时才启用实时混合预览（双击标签归 100% 仅改数值不写场景）
        if not self.sl_blend.slider.isSliderDown():
            self._blend_base_snap = None
            self._blend_nodes = None
            return
        snap = self._active_snap()
        if not snap or str(snap.get("kind", "pose")) != "pose" or self._is_live_active():
            self._blend_base_snap = None
            self._blend_nodes = None
            return
        target_nodes = self._target_nodes()
        match_mode = self.cmb_match.currentData() or "name"
        mirror_ax = self.cmb_mirror.currentData() or "none"
        mirror_nm = bool(self.chk_mirror_names.isChecked())
        eff_targets = target_nodes or None
        pairs = pose_paste._resolve_target_pairs(
            snap, eff_targets, match_mode=match_mode, mirror_axis=mirror_ax, mirror_names=mirror_nm,
        )
        if not pairs and match_mode == "name" and (self.cmb_target.currentData() == "auto") and eff_targets is not None:
            pairs = pose_paste._resolve_target_pairs(
                snap, None, match_mode=match_mode, mirror_axis=mirror_ax, mirror_names=mirror_nm,
            )
        if not pairs:
            self._blend_base_snap = None
            self._blend_nodes = None
            return
        nds = [nd for _it, nd in pairs]
        self._blend_nodes = nds
        self._blend_base_snap = pose_paste.capture_pose_snapshot(nds)

    def _on_blend_drag_move(self, val):
        if self._blend_base_snap is None or not self._blend_nodes:
            return
        snap = self._active_snap()
        if not snap:
            return
        with pymxs.undo(False):
            pose_paste.apply_pose_snapshot(
                self._blend_base_snap, target_nodes=self._blend_nodes, space="world", match_mode="order",
                paste_rot=True, paste_pos=self.chk_pos.isChecked(), blend=1.0, set_key=False,
            )
            pose_paste.apply_pose_snapshot(
                snap, target_nodes=self._blend_nodes,
                space=self.cmb_space.currentData() or "world",
                match_mode=self.cmb_match.currentData() or "name",
                paste_rot=self.chk_rot.isChecked(), paste_pos=self.chk_pos.isChecked(),
                mirror_axis=self.cmb_mirror.currentData() or "none",
                mirror_names=self.chk_mirror_names.isChecked(),
                blend=float(val) / 100.0, set_key=False,
                ignore_root_pos=self.chk_ignore_root_pos.isChecked(),
            )
        rt.redrawViews()

    def _on_blend_drag_finish(self):
        if self._blend_base_snap is None or not self._blend_nodes:
            return
        base_s, nds = self._blend_base_snap, self._blend_nodes
        self._blend_base_snap = None
        self._blend_nodes = None
        snap = self._active_snap()
        try:
            with pymxs.undo(False):
                pose_paste.apply_pose_snapshot(
                    base_s, target_nodes=nds, space="world", match_mode="order",
                    paste_rot=True, paste_pos=self.chk_pos.isChecked(), blend=1.0, set_key=False,
                )
            if not snap or str(snap.get("kind", "pose")) != "pose":
                rt.redrawViews()
                return
            if not self._confirm_al_write("动作库实时混合", target_nodes=nds):
                rt.redrawViews()
                return
            anim_layer_manager.ensure_active_layer_unmuted(nds)
            with pymxs.undo(True, "PiaoDai Library Blend Pose"):
                pose_paste.apply_pose_snapshot(
                    snap, target_nodes=nds,
                    space=self.cmb_space.currentData() or "world",
                    match_mode=self.cmb_match.currentData() or "name",
                    paste_rot=self.chk_rot.isChecked(), paste_pos=self.chk_pos.isChecked(),
                    mirror_axis=self.cmb_mirror.currentData() or "none",
                    mirror_names=self.chk_mirror_names.isChecked(),
                    blend=self.sl_blend.value() / 100.0,
                    set_key=self.chk_auto_key.isChecked(),
                    ignore_root_pos=self.chk_ignore_root_pos.isChecked(),
                )
            rt.redrawViews()
            self.lbl_status.setText("已实时混合应用（权重 {:.0f}%）。".format(self.sl_blend.value()))
        except Exception as exc:
            try:
                with pymxs.undo(False):
                    pose_paste.apply_pose_snapshot(
                        base_s, target_nodes=nds, space="world", match_mode="order",
                        paste_rot=True, paste_pos=self.chk_pos.isChecked(), blend=1.0, set_key=False,
                    )
                rt.redrawViews()
            except Exception:
                pass
            self.lbl_status.setText("实时混合应用失败：{}".format(exc))

    def on_apply_selected(self):
        self._on_hover_leave()
        snap = self._active_snap()
        if not snap:
            self.lbl_status.setText("请先在右侧选择一个条目。")
            return
        kind = str(snap.get("kind", "pose"))
        if kind == "selset":
            self.on_select_item_bones()
            return

        self._stop_live_if_needed(clear_base_cache=False, restore_initial_pose=False)
        target_nodes = self._target_nodes()
        if not self._confirm_al_write("动作库应用", target_nodes=target_nodes or None):
            return
        if target_nodes:
            anim_layer_manager.ensure_active_layer_unmuted(target_nodes)
        match_mode = self.cmb_match.currentData() or "name"
        if match_mode == "name" and (self.cmb_target.currentData() == "auto") and target_nodes:
            snap_names = {it["name"] for it in (snap.get("items") or [])}
            if not any(str(n.name) in snap_names for n in target_nodes):
                target_nodes = None
        mirror_ax = self.cmb_mirror.currentData() or "none"
        mirror_nm = bool(self.chk_mirror_names.isChecked())
        ign_root = bool(self.chk_ignore_root_pos.isChecked())

        if kind == "anim" and (snap.get("frames") or snap.get("tracks")):
            cur_f = float(rt.currentTime.frame)
            t_sc = float(self.spn_time_scale.value())
            with pymxs.undo(True, "PiaoDai Library Paste Anim"):
                applied, n_w, end_f = pose_paste.apply_anim_clip(
                    snap,
                    target_nodes=target_nodes,
                    insert_frame=cur_f,
                    space=self.cmb_space.currentData() or "world",
                    match_mode=match_mode,
                    paste_rot=self.chk_rot.isChecked(),
                    paste_pos=self.chk_pos.isChecked(),
                    mirror_axis=mirror_ax,
                    mirror_names=mirror_nm,
                    blend=self.sl_blend.value() / 100.0,
                    time_scale=t_sc,
                    unwrap_euler=True,
                    decimate_extremum=self.chk_anim_decimate.isChecked(),
                    ignore_root_pos=ign_root,
                )
            rt.redrawViews()
            self.lbl_status.setText("已插入动画至 F{:.1f}~F{:.1f}（{}骨 · {}帧）。".format(cur_f, end_f, applied, n_w))
            return

        with pymxs.undo(True, "PiaoDai Library Paste Pose"):
            applied = pose_paste.apply_pose_snapshot(
                snap,
                target_nodes=target_nodes,
                space=self.cmb_space.currentData() or "world",
                match_mode=match_mode,
                paste_rot=self.chk_rot.isChecked(),
                paste_pos=self.chk_pos.isChecked(),
                mirror_axis=mirror_ax,
                mirror_names=mirror_nm,
                blend=self.sl_blend.value() / 100.0,
                set_key=self.chk_auto_key.isChecked(),
                ignore_root_pos=ign_root,
            )
        rt.redrawViews()
        self.lbl_status.setText("已应用姿态「{}」（{}骨）。".format(snap.get("label", ""), applied))

    def on_paste_range(self):
        self._on_hover_leave()
        snap = self._active_snap()
        if not snap or not snap.get("items"):
            self.lbl_status.setText("请先选择一条姿态或动画。")
            return
        if str(snap.get("kind", "pose")) == "selset":
            self.on_select_item_bones()
            return
        self._stop_live_if_needed(clear_base_cache=True)
        sf, ef = self._get_anim_range()
        if ef < sf:
            sf, ef = ef, sf
        target_nodes = self._target_nodes()
        match_mode = self.cmb_match.currentData() or "name"
        if match_mode == "name" and (self.cmb_target.currentData() == "auto") and target_nodes:
            snap_names = {it["name"] for it in snap["items"]}
            if not any(str(n.name) in snap_names for n in target_nodes):
                target_nodes = None
        eff_check = target_nodes or [
            nd for it in snap["items"] for nd in [rt.getNodeByName(it["name"], exact=True)] if is_valid_node(nd)
        ]
        if not self._confirm_al_write("动作库区间粘贴", target_nodes=eff_check or None):
            return
        if eff_check:
            anim_layer_manager.ensure_active_layer_unmuted(eff_check)
        cur_t = rt.currentTime
        applied = 0
        with safe_redraw_off(), pymxs.undo(True, "PiaoDai Library Paste Range"):
            for f in range(sf, ef + 1):
                rt.sliderTime = f
                applied = pose_paste.apply_pose_snapshot(
                    snap,
                    target_nodes=target_nodes,
                    space=self.cmb_space.currentData() or "world",
                    match_mode=match_mode,
                    paste_rot=self.chk_rot.isChecked(),
                    paste_pos=self.chk_pos.isChecked(),
                    mirror_axis=self.cmb_mirror.currentData() or "none",
                    mirror_names=self.chk_mirror_names.isChecked(),
                    blend=self.sl_blend.value() / 100.0,
                    set_key=True,
                    ignore_root_pos=self.chk_ignore_root_pos.isChecked(),
                )
            if applied > 0 and self.chk_rot.isChecked() and eff_check:
                unwrap_prs_euler_range(eff_check, sf, ef)
        rt.sliderTime = cur_t
        ensure_scene_redraw_enabled(redraw_views=True)
        self.lbl_status.setText("已将静态姿态贴满 F{}~F{}（每帧 {} 骨）。".format(sf, ef, applied))

    def on_transfer_item_to_folder(self, copy_only=False):
        sid, idxs = self._selected_item_indices()
        if not sid or not idxs:
            return
        snaps = self._snaps_store().get(sid) or []
        valid_idxs = sorted({i for i in idxs if 0 <= i < len(snaps)})
        if not valid_idxs:
            return
        all_dirs = sorted(set(self._all_slot_ids()) | {"默认库"})
        act_cn = "复制" if copy_only else "移动"
        dlg_title = "批量{} {} 项到目录".format(act_cn, len(valid_idxs)) if len(valid_idxs) > 1 else ("{}到目录".format(act_cn))
        target_dir, ok = QtWidgets.QInputDialog.getItem(
            self,
            dlg_title,
            "选择或输入目标目录路径（支持用 / 建子目录）：",
            all_dirs,
            all_dirs.index(sid) if sid in all_dirs else 0,
            True,
        )
        if not ok or not str(target_dir).strip():
            return
        dst = _norm_folder_path(target_dir)
        if not dst or (not copy_only and dst == sid):
            return
        dst_list = self._snaps_store().setdefault(dst, [])
        ts_ms = int(time.time() * 1000)
        moved_labels = []
        for seq, idx in enumerate(valid_idxs):
            item_copy = copy.deepcopy(snaps[idx])
            moved_labels.append(str(item_copy.get("label", "")))
            if copy_only:
                orig_tfn = item_copy.get("thumb_file")
                if orig_tfn:
                    src_tp = _safe_thumb_path(self._thumbs_dir(), orig_tfn)
                    if src_tp is not None and src_tp.is_file():
                        new_tfn = "copy_{}_{}_{}".format(ts_ms, seq, src_tp.name)
                        dst_tp = _safe_thumb_path(self._thumbs_dir(), new_tfn)
                        if dst_tp is not None:
                            try:
                                shutil.copy2(str(src_tp), str(dst_tp))
                                item_copy["thumb_file"] = new_tfn
                            except OSError:
                                item_copy.pop("thumb_file", None)
                        else:
                            item_copy.pop("thumb_file", None)
            dst_list.append(item_copy)
            self._slots_store()[dst] = item_copy
        if not copy_only:
            for idx in reversed(valid_idxs):
                snaps.pop(idx)
            if snaps:
                self._slots_store()[sid] = snaps[-1]
            else:
                self._slots_store().pop(sid, None)
        self._save_to_disk()
        self._rebuild_tree(select_sid=dst)
        if len(valid_idxs) == 1:
            self._set_status("已将「{}」{}至目录「{}」。".format(moved_labels[0], act_cn, dst))
        else:
            self._set_status("已将 {} 条记录批量{}至目录「{}」。".format(len(valid_idxs), act_cn, dst))

    def _sync_theme_from_cache_if_needed(self):
        from . import mw_theme
        cur_ver = mw_theme.get_theme_version()
        if cur_ver == getattr(self, "_synced_theme_ver", -1):
            return
        self._synced_theme_ver = cur_ver
        m = self._live_mw()
        if m is not None and hasattr(m, "styleSheet"):
            self.setStyleSheet(m.styleSheet())
        else:
            cfg = mw_theme.get_cached_theme_config()
            t_nm = mw_theme._normalize_theme_name(cfg.get("theme", mw_theme.DEFAULT_THEME_NAME))
            c_acc = cfg.get("custom_accent")
            f_px = int(cfg.get("font_px", 12))
            has_bg = bool(mw_theme.resolve_theme_bg_path(t_nm, bool(cfg.get("bg_enabled", True)), str(cfg.get("custom_bg_path", "") or "")))
            self.setStyleSheet(mw_theme._build_theme_stylesheet(t_nm, c_acc, f_px, has_bg_img=has_bg))
        self.update()

    def paintEvent(self, event):
        try:
            from . import mw_theme
            m = self._live_mw()
            if m is not None:
                mw_theme.paint_themed_background(
                    self,
                    theme_name=getattr(m, "_theme_name", mw_theme.DEFAULT_THEME_NAME),
                    bg_enabled=getattr(m, "_bg_enabled", True),
                    bg_opacity=getattr(m, "_bg_opacity", 0.34),
                    custom_bg_path=getattr(m, "_custom_bg_path", ""),
                    banner_height=48,
                )
            else:
                cfg = mw_theme.get_cached_theme_config()
                mw_theme.paint_themed_background(
                    self,
                    theme_name=cfg.get("theme", mw_theme.DEFAULT_THEME_NAME),
                    bg_enabled=bool(cfg.get("bg_enabled", True)),
                    bg_opacity=float(cfg.get("bg_opacity", 0.34)),
                    custom_bg_path=str(cfg.get("custom_bg_path", "") or ""),
                    banner_height=48,
                )
        except Exception:
            super().paintEvent(event)

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.ActivationChange and self.isActiveWindow():
            try:
                self._sync_theme_from_cache_if_needed()
            except Exception:
                pass
            try:
                if self._sync_from_disk_if_changed(force=False):
                    self._rebuild_tree(select_sid=self._current_folder_id())
            except Exception:
                pass
        super().changeEvent(event)

    def closeEvent(self, event):
        global _ACTIVE_ANIM_LIB
        self._on_hover_leave()
        self._restore_blend_base_safe()
        self._save_layout_to_cfg()
        if _ACTIVE_ANIM_LIB is self:
            _ACTIVE_ANIM_LIB = None
        super().closeEvent(event)
