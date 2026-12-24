# -*- coding: utf-8 -*-
"""飘带插件 · 多层衣摆队列独立窗口 (v2.6.3)。"""

from . import mw_theme
from .qt_compat import QtCore, QtWidgets, exec_menu, get_max_main_window

_ACTIVE_LAYER_QUEUE = None


class LayerQueueDialog(QtWidgets.QDialog):
    """道袍/汉服多层分片衣摆平级独立窗口：最小化或关闭主面板时均不受联动影响。"""

    def __init__(self, main_win, parent=None):
        super().__init__(parent or get_max_main_window())
        global _ACTIVE_LAYER_QUEUE
        self.main_win = main_win
        _ACTIVE_LAYER_QUEUE = self
        self.setObjectName("PiaoDaiLayerQueueWindow")
        self.setWindowTitle("飘带插件 · 多层衣摆队列（由里到外一键算）")
        self.setWindowFlags(
            self.windowFlags()
            | QtCore.Qt.Window
            | QtCore.Qt.WindowMinimizeButtonHint
            | QtCore.Qt.WindowMaximizeButtonHint
            | QtCore.Qt.WindowCloseButtonHint
        )
        self.resize(520, 410)
        self.setMinimumSize(450, 320)
        if main_win is not None and hasattr(main_win, "styleSheet"):
            self.setStyleSheet(main_win.styleSheet())
            self._synced_theme_ver = mw_theme.get_theme_version()
        else:
            cfg = mw_theme.get_cached_theme_config()
            self._synced_theme_ver = mw_theme.get_theme_version()
            t_nm = mw_theme._normalize_theme_name(cfg.get("theme", mw_theme.DEFAULT_THEME_NAME))
            c_acc = cfg.get("custom_accent")
            f_px = int(cfg.get("font_px", 12))
            has_bg = bool(mw_theme.resolve_theme_bg_path(t_nm, bool(cfg.get("bg_enabled", True)), str(cfg.get("custom_bg_path", "") or "")))
            self.setStyleSheet(mw_theme._build_theme_stylesheet(t_nm, c_acc, f_px, has_bg_img=has_bg))
        self._build_ui()
        self._restore_geometry_from_cfg()
        if main_win is not None:
            main_win._layer_queue_dlg = self
        self.refresh_ui()

    def _live_mw(self, auto_open=False):
        mw_obj = self.main_win
        if mw_obj is not None:
            try:
                _ = mw_obj.isVisible()
                return mw_obj
            except RuntimeError:
                self.main_win = None
        if auto_open:
            try:
                from . import main_window as mw_mod
                self.main_win = mw_mod.show_window()
                return self.main_win
            except Exception:
                return None
        return None

    def _call_mw(self, method_name, *args):
        m = self._live_mw(auto_open=True)
        if m is not None and hasattr(m, method_name):
            return getattr(m, method_name)(*args)
        return None

    def _restore_geometry_from_cfg(self):
        try:
            cfg = mw_theme._load_theme_config_from_docs()
            geo = cfg.get("layer_queue_geo")
            if isinstance(geo, (list, tuple)) and len(geo) == 4:
                self.setGeometry(int(geo[0]), int(geo[1]), max(400, int(geo[2])), max(300, int(geo[3])))
        except Exception:
            pass

    def _save_geometry_to_cfg(self):
        try:
            cfg = mw_theme._load_theme_config_from_docs()
            g = self.geometry()
            cfg["layer_queue_geo"] = [int(g.x()), int(g.y()), int(g.width()), int(g.height())]
            mw_theme._save_theme_config_to_docs(cfg)
            self._synced_theme_ver = mw_theme.get_theme_version()
        except Exception:
            pass

    def _build_ui(self):
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 10)
        lay.setSpacing(6)

        hdr_w = QtWidgets.QWidget()
        hdr_w.setFixedHeight(46)
        hdr_lay = QtWidgets.QHBoxLayout(hdr_w)
        hdr_lay.setContentsMargins(2, 0, 2, 0)
        hdr_lay.setSpacing(6)
        lbl_hdr = QtWidgets.QLabel("多层衣摆队列")
        lbl_hdr.setObjectName("headerTitle")
        lbl_sub = QtWidgets.QLabel("由里到外串行烘焙")
        lbl_sub.setObjectName("headerVersion")
        hdr_lay.addWidget(lbl_hdr)
        hdr_lay.addWidget(lbl_sub)
        hdr_lay.addStretch(1)
        lay.addWidget(hdr_w)

        lbl_tip = QtWidgets.QLabel("从上到下(由里到外)依次烘焙；支持 Ctrl/Shift 多选批量删层/选骨/切碰撞，双击载入，右键快捷操作。")
        lbl_tip.setWordWrap(True)
        lbl_tip.setToolTip("多层衣摆按列表从里到外依次烘焙：外层会自动把刚烘好的里层蒙皮模型当作单面片碰撞体，同时保留你场景里配好的角色身体碰撞体。")
        lay.addWidget(lbl_tip)

        self.lst_layer_queue = QtWidgets.QListWidget()
        self.lst_layer_queue.setMinimumHeight(176)
        self.lst_layer_queue.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.lst_layer_queue.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.lst_layer_queue.setToolTip("多层衣摆队列（支持 Ctrl / Shift 多选、Delete 批量删层）：双击某行载入该层链条与物理参数，右键可批量合并选骨骼或开关碰撞。")
        self.lst_layer_queue.itemDoubleClicked.connect(lambda _it: self._call_mw("on_load_layer_queue_item"))
        self.lst_layer_queue.customContextMenuRequested.connect(self._on_list_context_menu)
        self.lst_layer_queue.installEventFilter(self)
        lay.addWidget(self.lst_layer_queue, 1)

        r1 = QtWidgets.QHBoxLayout()
        r1.setSpacing(4)
        self.btn_lq_add = QtWidgets.QPushButton("存为新层")
        self.btn_lq_update = QtWidgets.QPushButton("更新当前")
        self.btn_lq_load = QtWidgets.QPushButton("载入")
        self.btn_lq_retake = QtWidgets.QPushButton("重拍图")
        self.btn_lq_up = QtWidgets.QPushButton("↑")
        self.btn_lq_down = QtWidgets.QPushButton("↓")
        self.btn_lq_del = QtWidgets.QPushButton("删层")
        self.btn_lq_add.setMinimumWidth(78)
        self.btn_lq_update.setMinimumWidth(78)
        self.btn_lq_load.setMinimumWidth(56)
        self.btn_lq_retake.setMinimumWidth(68)
        self.btn_lq_del.setMinimumWidth(56)
        for b in (self.btn_lq_up, self.btn_lq_down):
            b.setFixedWidth(36)
            b.setStyleSheet("padding: 2px 3px;")
        self.btn_lq_add.setToolTip("把当前绑定的飘带链、物理参数与蒙皮模型存为队列新一层，并自动抓拍视口缩略图（建议由里到外依次添加）。")
        self.btn_lq_update.setToolTip("用主面板当前链条和参数覆盖更新队列里选中的这一层，并刷新它的视口缩略图。")
        self.btn_lq_load.setToolTip("把队列中选中的这一层重新载入主面板（保留当前场景身体碰撞体与碰撞总开关，不会擅自关掉碰撞）。")
        self.btn_lq_retake.setToolTip("重新抓拍当前 3ds Max 视口画面作为选中衣摆层的预览缩略图（存在插件文档目录，不写入场景文件）。")
        self.btn_lq_up.setToolTip("将选中层上移一位（越靠上越先烘焙，作为里层）。")
        self.btn_lq_down.setToolTip("将选中层下移一位（越靠下越后烘焙，作为外层）。")
        self.btn_lq_del.setToolTip("从队列中移除选中的一层或多层（支持 Ctrl / Shift 多选及 Delete 键，不会删除场景骨骼或碰撞体）。")
        self.btn_lq_add.clicked.connect(lambda: self._call_mw("on_add_layer_queue_item"))
        self.btn_lq_update.clicked.connect(lambda: self._call_mw("on_update_layer_queue_item"))
        self.btn_lq_load.clicked.connect(lambda: self._call_mw("on_load_layer_queue_item"))
        self.btn_lq_retake.clicked.connect(lambda: self._call_mw("on_retake_layer_queue_thumb"))
        self.btn_lq_up.clicked.connect(lambda: self._call_mw("on_move_layer_queue_item", -1))
        self.btn_lq_down.clicked.connect(lambda: self._call_mw("on_move_layer_queue_item", 1))
        self.btn_lq_del.clicked.connect(lambda: self._call_mw("on_delete_layer_queue_item"))
        r1.addWidget(self.btn_lq_add, 1)
        r1.addWidget(self.btn_lq_update, 1)
        r1.addWidget(self.btn_lq_load)
        r1.addWidget(self.btn_lq_retake)
        r1.addWidget(self.btn_lq_up)
        r1.addWidget(self.btn_lq_down)
        r1.addWidget(self.btn_lq_del)
        lay.addLayout(r1)

        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(6)
        self.chk_lq_auto_prev = QtWidgets.QCheckBox("外层自动碰前层蒙皮模型")
        self.chk_lq_auto_prev.setChecked(True)
        self.lbl_lq_gap = QtWidgets.QLabel("层间间距:")
        self.lbl_lq_gap.setToolTip("自动生成的里层衣摆碰撞体与外层之间保持的薄层间距（独立于大腿大边距，默认 0.15，厘米模型建议 0.10~0.25，米制建议 0.002~0.01）。")
        self.spn_lq_layer_gap = QtWidgets.QDoubleSpinBox()
        self.spn_lq_layer_gap.setRange(0.0, 5.0)
        self.spn_lq_layer_gap.setSingleStep(0.05)
        self.spn_lq_layer_gap.setDecimals(3)
        init_gap = 0.15
        if self.main_win is not None and hasattr(self.main_win, "_lq_layer_gap"):
            try:
                init_gap = max(0.0, min(5.0, float(self.main_win._lq_layer_gap)))
            except Exception:
                init_gap = 0.15
        self.spn_lq_layer_gap.setValue(init_gap)
        self.spn_lq_layer_gap.setMinimumWidth(86)
        self.spn_lq_layer_gap.setToolTip("里层衣摆碰撞体专属的薄层安全间距（默认 0.15；自动净化双面内衬并柔滑法线，不抢主面板身体碰撞体的大安全边距）。")
        self.spn_lq_layer_gap.valueChanged.connect(lambda v: self._call_mw("_on_lq_layer_gap_changed", float(v)))
        r2.addWidget(self.chk_lq_auto_prev)
        r2.addStretch(1)
        r2.addWidget(self.lbl_lq_gap)
        r2.addWidget(self.spn_lq_layer_gap)
        lay.addLayout(r2)

        r2a = QtWidgets.QHBoxLayout()
        r2a.setSpacing(6)
        self.lbl_lq_loop = QtWidgets.QLabel("循环:")
        self.lbl_lq_loop.setToolTip("批量烘焙全部层时的无缝循环镜头覆盖（按各层 / 全开 / 全关），烘完自动还原主面板。")
        self.cmb_lq_loop_override = QtWidgets.QComboBox()
        self.cmb_lq_loop_override.addItem("按各层", "layer")
        self.cmb_lq_loop_override.addItem("全开", "on")
        self.cmb_lq_loop_override.addItem("全关", "off")
        self.cmb_lq_loop_override.setMinimumWidth(84)
        self.cmb_lq_loop_override.setToolTip("批量烘焙全部层时是否统一开启/关闭「无缝循环」：按各层（保留各层存下时的设置）/ 全开 / 全关，绝不修改主面板原勾选。")
        init_loop_ovr = str(getattr(self.main_win, "_lq_loop_override", "layer") or "layer") if self.main_win is not None else "layer"
        idx_lo = self.cmb_lq_loop_override.findData(init_loop_ovr)
        if idx_lo >= 0:
            self.cmb_lq_loop_override.setCurrentIndex(idx_lo)

        self.lbl_lq_align = QtWidgets.QLabel("对齐:")
        self.lbl_lq_align.setToolTip("批量烘焙全部层时的锚点对齐覆盖，可与无缝循环同时开启（例如 全开 + 仅首尾 = 所有层无缝循环且首尾柔顺贴合 F0）。")
        self.cmb_lq_align_override = QtWidgets.QComboBox()
        self.cmb_lq_align_override.addItem("按各层", "layer")
        self.cmb_lq_align_override.addItem("自由跟随", "free")
        self.cmb_lq_align_override.addItem("趋近K帧", "guide_keys")
        self.cmb_lq_align_override.addItem("仅首尾", "pin_ends")
        self.cmb_lq_align_override.setMinimumWidth(98)
        self.cmb_lq_align_override.setToolTip("批量烘焙全部层时的锚点对齐模式镜头覆盖：可与无缝循环同时生效（如 全开 + 仅首尾 = 首尾平滑闭环并锁回 F0 原姿），烘完自动还原主面板。")
        init_align_ovr = str(getattr(self.main_win, "_lq_align_override", "layer") or "layer") if self.main_win is not None else "layer"
        idx_ao = self.cmb_lq_align_override.findData(init_align_ovr)
        if idx_ao >= 0:
            self.cmb_lq_align_override.setCurrentIndex(idx_ao)

        self.cmb_lq_loop_override.currentIndexChanged.connect(
            lambda _i: self._call_mw("_on_lq_loop_override_changed", self.cmb_lq_loop_override.currentData() or "layer")
        )
        self.cmb_lq_align_override.currentIndexChanged.connect(
            lambda _i: self._call_mw("_on_lq_align_override_changed", self.cmb_lq_align_override.currentData() or "layer")
        )
        r2a.addWidget(self.lbl_lq_loop)
        r2a.addWidget(self.cmb_lq_loop_override, 1)
        r2a.addWidget(self.lbl_lq_align)
        r2a.addWidget(self.cmb_lq_align_override, 1)
        lay.addLayout(r2a)

        r2b = QtWidgets.QHBoxLayout()
        r2b.setSpacing(6)
        self.btn_lq_bake_all = QtWidgets.QPushButton("由里到外一键烘焙全部层")
        self.btn_lq_bake_all.setObjectName("primaryBtn")
        self.btn_lq_bake_all.setMinimumHeight(32)
        self.btn_lq_bake_all.clicked.connect(lambda: self._call_mw("on_bake_layer_queue"))
        r2b.addWidget(self.btn_lq_bake_all, 1)
        lay.addLayout(r2b)

        r3 = QtWidgets.QHBoxLayout()
        r3.setSpacing(4)
        self.cmb_lq_plans = QtWidgets.QComboBox()
        self.cmb_lq_plans.setToolTip("跨 .max 镜头的多层衣摆方案（自动按名称重新匹配骨骼与模型）。")
        self.btn_lq_save_plan = QtWidgets.QPushButton("存方案")
        self.btn_lq_load_plan = QtWidgets.QPushButton("载方案")
        self.chk_lq_auto_prev.setToolTip("勾上后，烘外层衣摆时会自动把前面刚烘好的里层蒙皮模型净化双面内衬、柔滑法线后当作柔顺单向碰撞体（无蒙皮则自动生成骨骼胶囊兜底）。")
        self.btn_lq_bake_all.setToolTip("按列表从上到下（由里到外）顺序依次自动解算并烘焙全部衣摆层。")
        self.btn_lq_save_plan.setToolTip("把当前多层队列存为跨镜头方案（保存在本地文档目录，换镜头按名称自动匹配）。")
        self.btn_lq_load_plan.setToolTip("载入下拉框里选中的多层衣摆方案。")
        self.btn_lq_save_plan.setMinimumWidth(62)
        self.btn_lq_load_plan.setMinimumWidth(62)
        self.btn_lq_del_plan = QtWidgets.QPushButton("删")
        self.btn_lq_del_plan.setFixedWidth(42)
        self.btn_lq_del_plan.setStyleSheet("padding: 2px 4px;")
        self.btn_lq_del_plan.setToolTip("从本地配置中永久删除当前下拉框里选中的多层衣摆方案。")
        self.btn_lq_save_plan.clicked.connect(lambda: self._call_mw("on_save_layer_queue_plan"))
        self.btn_lq_load_plan.clicked.connect(lambda: self._call_mw("on_load_layer_queue_plan"))
        self.btn_lq_del_plan.clicked.connect(lambda: self._call_mw("on_delete_layer_queue_plan"))
        r3.addWidget(QtWidgets.QLabel("方案:"))
        r3.addWidget(self.cmb_lq_plans, 1)
        r3.addWidget(self.btn_lq_save_plan)
        r3.addWidget(self.btn_lq_load_plan)
        r3.addWidget(self.btn_lq_del_plan)
        lay.addLayout(r3)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "lst_layer_queue", None) and event.type() == QtCore.QEvent.KeyPress:
            if event.key() == QtCore.Qt.Key_Delete:
                self._call_mw("on_delete_layer_queue_item")
                return True
        return super().eventFilter(obj, event)

    def _on_list_context_menu(self, pos):
        item = self.lst_layer_queue.itemAt(pos)
        if item is None:
            return
        row = self.lst_layer_queue.row(item)
        if row < 0:
            return
        if not item.isSelected():
            self.lst_layer_queue.clearSelection()
            self.lst_layer_queue.setCurrentRow(row)
        sel_rows = sorted(
            {self.lst_layer_queue.row(it) for it in self.lst_layer_queue.selectedItems() if self.lst_layer_queue.row(it) >= 0}
        )
        if not sel_rows:
            sel_rows = [row]

        menu = QtWidgets.QMenu(self)
        if len(sel_rows) > 1:
            act_sel_multi = menu.addAction("在视口合并选中这 {} 层全部骨骼".format(len(sel_rows)))
            act_col_on = menu.addAction("批量开启碰撞（这 {} 层）".format(len(sel_rows)))
            act_col_off = menu.addAction("批量跳过碰撞（这 {} 层）".format(len(sel_rows)))
            menu.addSeparator()
            act_del_multi = menu.addAction("批量删除这 {} 层 (Del)".format(len(sel_rows)))
            chosen = exec_menu(menu, self.lst_layer_queue.viewport().mapToGlobal(pos))
            if chosen == act_sel_multi:
                self._call_mw("on_select_layer_queue_bones", sel_rows)
            elif chosen == act_col_on:
                self._call_mw("on_toggle_layer_queue_col_enabled", sel_rows, False)
            elif chosen == act_col_off:
                self._call_mw("on_toggle_layer_queue_col_enabled", sel_rows, True)
            elif chosen == act_del_multi:
                self._call_mw("on_delete_layer_queue_item")
            return

        act_load = menu.addAction("载入该层链条与参数")
        act_sel = menu.addAction("在视口选中该层骨骼")
        act_thumb = menu.addAction("重拍该层缩略图")
        act_col = menu.addAction("切换该层碰撞 开 / 关")
        menu.addSeparator()
        act_del = menu.addAction("删除该层 (Del)")
        chosen = exec_menu(menu, self.lst_layer_queue.viewport().mapToGlobal(pos))
        if chosen == act_load:
            self._call_mw("on_load_layer_queue_item")
        elif chosen == act_sel:
            self._call_mw("on_select_layer_queue_bones", row)
        elif chosen == act_thumb:
            self._call_mw("on_retake_layer_queue_thumb", row)
        elif chosen == act_col:
            self._call_mw("on_toggle_layer_queue_col_enabled", row)
        elif chosen == act_del:
            self._call_mw("on_delete_layer_queue_item")

    def _sync_theme_from_cache_if_needed(self):
        cur_ver = mw_theme.get_theme_version()
        if cur_ver == getattr(self, "_synced_theme_ver", -1):
            return
        self._synced_theme_ver = cur_ver
        m = self._live_mw(auto_open=False)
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
            m = self._live_mw(auto_open=False)
            if m is not None:
                mw_theme.paint_themed_background(
                    self,
                    theme_name=getattr(m, "_theme_name", mw_theme.DEFAULT_THEME_NAME),
                    bg_enabled=getattr(m, "_bg_enabled", True),
                    bg_opacity=getattr(m, "_bg_opacity", 0.34),
                    custom_bg_path=getattr(m, "_custom_bg_path", ""),
                    banner_height=46,
                )
            else:
                cfg = mw_theme.get_cached_theme_config()
                mw_theme.paint_themed_background(
                    self,
                    theme_name=cfg.get("theme", mw_theme.DEFAULT_THEME_NAME),
                    bg_enabled=bool(cfg.get("bg_enabled", True)),
                    bg_opacity=float(cfg.get("bg_opacity", 0.34)),
                    custom_bg_path=str(cfg.get("custom_bg_path", "") or ""),
                    banner_height=46,
                )
        except Exception:
            super().paintEvent(event)

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.ActivationChange and self.isActiveWindow():
            try:
                self._sync_theme_from_cache_if_needed()
            except Exception:
                pass
        super().changeEvent(event)

    def refresh_ui(self, select_row=None):
        m = self._live_mw(auto_open=False)
        if m is not None:
            m._refresh_layer_queue_ui(select_row=select_row)
            m._rebuild_layer_queue_plans_combo()

    def closeEvent(self, event):
        global _ACTIVE_LAYER_QUEUE
        self._save_geometry_to_cfg()
        m = self._live_mw(auto_open=False)
        if m is not None:
            try:
                if getattr(m, "_layer_queue_dlg", None) is self:
                    m._layer_queue_dlg = None
            except RuntimeError:
                pass
        if _ACTIVE_LAYER_QUEUE is self:
            _ACTIVE_LAYER_QUEUE = None
        super().closeEvent(event)
