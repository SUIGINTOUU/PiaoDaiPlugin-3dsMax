# -*- coding: utf-8 -*-
"""专业动画操控控件：2D 图形拖拽板、实时双视图链条轮廓预览、高精度滑块、RGB 色轮拾色器。"""

import colorsys
import math
from .qt_compat import QtCore, QtGui, QtWidgets


def _event_pos(event):
    if hasattr(event, "position"):
        return event.position().toPoint()
    return event.pos()


class Interactive2DPad(QtWidgets.QWidget):
    """仿 Bend Show 2D 十字拖拽板：X=左右弯曲, Y=前后弯曲。
    支持：左键拖拽、Shift 锁单轴、Ctrl 精细微调、双击归零。
    """

    valueChanged = QtCore.Signal(float, float)
    dragStarted = QtCore.Signal()
    dragFinished = QtCore.Signal()

    def __init__(self, title="Bend", max_range=180.0, accent="#5bb8d9", parent=None):
        super().__init__(parent)
        self.title = title
        self.max_range = float(max_range)
        self.accent = QtGui.QColor(accent)
        self._x = 0.0
        self._y = 0.0
        self._dragging = False
        self._drag_origin = None
        self._start_xy = (0.0, 0.0)
        self._pad_mode = "none"
        self._light_mode = False
        self.setMinimumSize(136, 136)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.setCursor(QtCore.Qt.CrossCursor)
        self.setToolTip(
            "按住左键直接拖：上下控前后弯、左右控左右弯。\n"
            "Shift 吸附 45° | Ctrl 慢速微调 | 双击归零"
        )

    def set_light_mode(self, is_light):
        self._light_mode = bool(is_light)
        self.update()

    def set_pad_mode(self, mode):
        if mode in ("none", "quad4", "oct8", "fine"):
            self._pad_mode = mode
            self.update()

    def pad_mode(self):
        return self._pad_mode

    def set_title(self, title):
        self.title = title
        self.update()

    def set_values(self, x_val, y_val, emit=False):
        nx = max(-self.max_range, min(self.max_range, float(x_val)))
        ny = max(-self.max_range, min(self.max_range, float(y_val)))
        if abs(nx - self._x) < 1e-6 and abs(ny - self._y) < 1e-6:
            return
        self._x = nx
        self._y = ny
        self.update()
        if emit:
            self.valueChanged.emit(self._x, self._y)

    def values(self):
        return self._x, self._y

    def _pad_rect(self):
        m = 10
        w = max(40, self.width() - 2 * m)
        h = max(40, self.height() - 2 * m)
        side = min(w, h)
        left = (self.width() - side) * 0.5
        top = (self.height() - side) * 0.5
        return QtCore.QRectF(left, top, side, side)

    @staticmethod
    def _snap_oct8(vx, vy):
        mag = math.hypot(vx, vy)
        if mag < 1e-6:
            return 0.0, 0.0
        ang = math.atan2(vy, vx)
        step = math.pi / 4.0
        snapped = round(ang / step) * step
        return math.cos(snapped) * mag, math.sin(snapped) * mag

    def _pos_to_val(self, pos, modifiers):
        rect = self._pad_rect()
        cx, cy = rect.center().x(), rect.center().y()
        half = rect.width() * 0.5
        if half <= 1.0:
            return 0.0, 0.0
        fine_active = bool(modifiers & QtCore.Qt.ControlModifier) or (self._pad_mode == "fine")
        if fine_active and self._drag_origin is not None:
            dx = (pos.x() - self._drag_origin.x()) * 0.25 / half * self.max_range
            dy = -(pos.y() - self._drag_origin.y()) * 0.25 / half * self.max_range
            vx = self._start_xy[0] + dx
            vy = self._start_xy[1] + dy
        else:
            vx = ((pos.x() - cx) / half) * self.max_range
            vy = -((pos.y() - cy) / half) * self.max_range

        shift_active = bool(modifiers & QtCore.Qt.ShiftModifier)
        if shift_active or self._pad_mode == "oct8":
            vx, vy = self._snap_oct8(vx, vy)
        elif self._pad_mode == "quad4":
            if abs(vx) >= abs(vy):
                vy = self._start_xy[1] if self._drag_origin is not None else 0.0
            else:
                vx = self._start_xy[0] if self._drag_origin is not None else 0.0

        return (
            max(-self.max_range, min(self.max_range, vx)),
            max(-self.max_range, min(self.max_range, vy)),
        )

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            pos = _event_pos(event)
            self._dragging = True
            self._drag_origin = pos
            self._start_xy = (self._x, self._y)
            self.dragStarted.emit()
            vx, vy = self._pos_to_val(pos, event.modifiers())
            self.set_values(vx, vy, emit=True)
            event.accept()

    def mouseMoveEvent(self, event):
        if self._dragging:
            vx, vy = self._pos_to_val(_event_pos(event), event.modifiers())
            self.set_values(vx, vy, emit=True)
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self._dragging:
            self._dragging = False
            self._drag_origin = None
            self.dragFinished.emit()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.dragStarted.emit()
            self.set_values(0.0, 0.0, emit=True)
            self.dragFinished.emit()
            event.accept()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            rect = self._pad_rect()
            cx, cy = rect.center().x(), rect.center().y()
            half = rect.width() * 0.5

            is_l = getattr(self, "_light_mode", False)
            painter.setPen(QtGui.QPen(QtGui.QColor("#C4C6CC" if is_l else "#3A3A3A"), 1.0))
            painter.setBrush(QtGui.QColor("#FFFFFF" if is_l else "#1E1E1E"))
            painter.drawRoundedRect(rect, 3, 3)

            grid_pen = QtGui.QPen(QtGui.QColor("#DDE0E5" if is_l else "#2E2E2E"), 1.0, QtCore.Qt.DashLine)
            painter.setPen(grid_pen)
            painter.drawEllipse(QtCore.QPointF(cx, cy), half * 0.5, half * 0.5)
            painter.drawLine(QtCore.QPointF(rect.left() + 4, cy), QtCore.QPointF(rect.right() - 4, cy))
            painter.drawLine(QtCore.QPointF(cx, rect.top() + 4), QtCore.QPointF(cx, rect.bottom() - 4))

            painter.setPen(QtGui.QColor("#5A606B" if is_l else "#9aa3ad"))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            painter.drawText(rect.adjusted(6, 4, -6, -4), QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft, self.title)
            val_text = "{:.0f}°, {:.0f}°".format(self._y, self._x)
            painter.drawText(rect.adjusted(6, 4, -6, -4), QtCore.Qt.AlignBottom | QtCore.Qt.AlignRight, val_text)

            px = cx + (self._x / self.max_range) * (half - 7)
            py = cy - (self._y / self.max_range) * (half - 7)
            line_pen = QtGui.QPen(self.accent, 2.0)
            painter.setPen(line_pen)
            painter.drawLine(QtCore.QPointF(cx, cy), QtCore.QPointF(px, py))

            painter.setBrush(self.accent if self._dragging else QtGui.QColor("#e8f4f8"))
            painter.setPen(QtGui.QPen(self.accent, 2.0))
            painter.drawEllipse(QtCore.QPointF(px, py), 6.0, 6.0)
        finally:
            painter.end()


class _ClickableLabel(QtWidgets.QLabel):
    """支持左键单击/双击信号的轻量标签子类（替代实例方法覆写，100% 兼容 PySide6 Shiboken6 且无循环引用）。"""

    clicked = QtCore.Signal()
    doubleClicked = QtCore.Signal()

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _ResettableSlider(QtWidgets.QSlider):
    """支持双击快速归零的紧凑边条滑块。"""

    doubleClicked = QtCore.Signal()

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class BendPadControl(QtWidgets.QWidget):
    """带圆盘四周同步滑块与紧凑数字框的 2D 弯曲控制器（左竖条=前后，底横条=左右，顶部直输角度）。"""

    valueChanged = QtCore.Signal(float, float)  # (side_x, fb_y)
    dragStarted = QtCore.Signal()
    dragFinished = QtCore.Signal()

    def __init__(self, title="C 弯", pad_range=180.0, spin_range=360.0, accent="#5bb8d9", parent=None):
        super().__init__(parent)
        self._pad_range = float(pad_range)
        self._spin_range = float(spin_range)
        self._scale = 10.0
        self._side = 0.0
        self._fb = 0.0
        self._updating = False

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(3)

        # 顶行：紧凑数字框（前后 / 左右） + 单键归零
        top_row = QtWidgets.QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(3)

        self.lbl_fb = _ClickableLabel("前")
        self.lbl_fb.setToolTip("前后方向弯曲角度（双击「前」字快速归零）。")
        self.lbl_fb.doubleClicked.connect(lambda: self._reset_single("fb"))

        self.spn_fb = QtWidgets.QDoubleSpinBox()
        self.spn_fb.setRange(-self._spin_range, self._spin_range)
        self.spn_fb.setSingleStep(1.0)
        self.spn_fb.setDecimals(1)
        self.spn_fb.setSuffix("°")
        self.spn_fb.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        self.spn_fb.setAlignment(QtCore.Qt.AlignCenter)
        self.spn_fb.setFixedWidth(78)
        self.spn_fb.setToolTip("直接输入或滚轮微调前后弯角度（支持到 ±360°）")

        self.lbl_side = _ClickableLabel("左")
        self.lbl_side.setToolTip("左右方向弯曲角度（双击「左」字快速归零）。")
        self.lbl_side.doubleClicked.connect(lambda: self._reset_single("side"))

        self.spn_side = QtWidgets.QDoubleSpinBox()
        self.spn_side.setRange(-self._spin_range, self._spin_range)
        self.spn_side.setSingleStep(1.0)
        self.spn_side.setDecimals(1)
        self.spn_side.setSuffix("°")
        self.spn_side.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        self.spn_side.setAlignment(QtCore.Qt.AlignCenter)
        self.spn_side.setFixedWidth(78)
        self.spn_side.setToolTip("直接输入或滚轮微调左右弯角度（支持到 ±360°）")

        self.btn_zero = QtWidgets.QPushButton("↺")
        self.btn_zero.setFixedSize(28, 24)
        self.btn_zero.setStyleSheet("padding: 0px;")
        self.btn_zero.setToolTip("一键将这组圆盘的前后与左右弯曲角度同时归零。")

        top_row.addStretch()
        top_row.addWidget(self.lbl_fb)
        top_row.addWidget(self.spn_fb)
        top_row.addWidget(self.lbl_side)
        top_row.addWidget(self.spn_side)
        top_row.addWidget(self.btn_zero)
        top_row.addStretch()
        root.addLayout(top_row)

        # 主网格：左竖条(前后) + 中间2D圆盘 + 底横条(左右)
        grid = QtWidgets.QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(3)

        lim_i = int(round(self._pad_range * self._scale))
        self.sld_fb = _ResettableSlider(QtCore.Qt.Vertical)
        self.sld_fb.setRange(-lim_i, lim_i)
        self.sld_fb.setValue(0)
        self.sld_fb.setFixedWidth(16)
        self.sld_fb.setToolTip("只调前后弯，不动左右（双击归零）")

        self.pad = Interactive2DPad(title, max_range=self._pad_range, accent=accent)
        self.pad.setMinimumSize(122, 122)

        self.sld_side = _ResettableSlider(QtCore.Qt.Horizontal)
        self.sld_side.setRange(-lim_i, lim_i)
        self.sld_side.setValue(0)
        self.sld_side.setFixedHeight(16)
        self.sld_side.setToolTip("只调左右弯，不动前后（双击归零）")

        grid.addWidget(self.sld_fb, 0, 0)
        grid.addWidget(self.pad, 0, 1)
        grid.addWidget(self.sld_side, 1, 1)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(0, 1)
        root.addLayout(grid, 1)

        # 内部三方联动
        self.pad.dragStarted.connect(self.dragStarted.emit)
        self.pad.dragFinished.connect(self.dragFinished.emit)
        self.pad.valueChanged.connect(self._on_pad)

        self.sld_fb.sliderPressed.connect(self.dragStarted.emit)
        self.sld_fb.sliderReleased.connect(self.dragFinished.emit)
        self.sld_fb.valueChanged.connect(self._on_sld_fb)
        self.sld_fb.doubleClicked.connect(lambda: self._reset_single("fb"))

        self.sld_side.sliderPressed.connect(self.dragStarted.emit)
        self.sld_side.sliderReleased.connect(self.dragFinished.emit)
        self.sld_side.valueChanged.connect(self._on_sld_side)
        self.sld_side.doubleClicked.connect(lambda: self._reset_single("side"))

        self.spn_fb.valueChanged.connect(self._on_spn_fb)
        self.spn_side.valueChanged.connect(self._on_spn_side)
        self.btn_zero.clicked.connect(self._reset_both)

    def _clamp_spin(self, v):
        return max(-self._spin_range, min(self._spin_range, float(v)))

    def _clamp_pad(self, v):
        return max(-self._pad_range, min(self._pad_range, float(v)))

    def _sync_widgets(self):
        self._updating = True
        self.spn_fb.setValue(self._fb)
        self.spn_side.setValue(self._side)
        self.sld_fb.setValue(int(round(self._clamp_pad(self._fb) * self._scale)))
        self.sld_side.setValue(int(round(self._clamp_pad(self._side) * self._scale)))
        self.pad.set_values(self._clamp_pad(self._side), self._clamp_pad(self._fb), emit=False)
        self._updating = False

    def _reset_single(self, which):
        self.dragStarted.emit()
        if which == "fb":
            self.set_values(self._side, 0.0, emit=True)
        else:
            self.set_values(0.0, self._fb, emit=True)
        self.dragFinished.emit()

    def _reset_both(self):
        self.dragStarted.emit()
        self.set_values(0.0, 0.0, emit=True)
        self.dragFinished.emit()

    def _on_pad(self, x_val, y_val):
        if self._updating:
            return
        self._side = self._clamp_spin(x_val)
        self._fb = self._clamp_spin(y_val)
        self._sync_widgets()
        self.valueChanged.emit(self._side, self._fb)

    def _on_sld_fb(self, iv):
        if self._updating:
            return
        self._fb = self._clamp_spin(float(iv) / self._scale)
        self._sync_widgets()
        self.valueChanged.emit(self._side, self._fb)

    def _on_sld_side(self, iv):
        if self._updating:
            return
        self._side = self._clamp_spin(float(iv) / self._scale)
        self._sync_widgets()
        self.valueChanged.emit(self._side, self._fb)

    def _on_spn_fb(self, fv):
        if self._updating:
            return
        self._fb = self._clamp_spin(fv)
        self._sync_widgets()
        self.valueChanged.emit(self._side, self._fb)

    def _on_spn_side(self, fv):
        if self._updating:
            return
        self._side = self._clamp_spin(fv)
        self._sync_widgets()
        self.valueChanged.emit(self._side, self._fb)

    def set_values(self, side_val, fb_val, emit=False):
        ns = self._clamp_spin(side_val)
        nf = self._clamp_spin(fb_val)
        self._side = ns
        self._fb = nf
        self._sync_widgets()
        if emit:
            self.valueChanged.emit(self._side, self._fb)

    def values(self):
        return self._side, self._fb

    def fb_value(self):
        return self._fb

    def side_value(self):
        return self._side

    def set_pad_mode(self, mode):
        self.pad.set_pad_mode(mode)

    def set_accent(self, color_hex):
        self.pad.accent = QtGui.QColor(color_hex)
        self.pad.update()

    def set_light_mode(self, is_light):
        self.pad.set_light_mode(is_light)


class ChainPreviewWidget(QtWidgets.QWidget):
    """双视图方形实时轮廓预览（支持单链与多条子链同时绘制：左=前后侧视 YZ；右=左右顶视 XZ，1:1 正方形大视图）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._chains_points = [[(0.0, 0.0, i / 6.0) for i in range(7)]]
        self._labels = ("前后视图 (FB)", "左右视图 (Side)")
        self._light_mode = False
        self.setMinimumHeight(110)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def sizeHint(self):
        return QtCore.QSize(440, 212)

    def set_light_mode(self, is_light):
        self._light_mode = bool(is_light)
        self.update()

    def set_labels(self, left_label, right_label):
        self._labels = (left_label, right_label)
        self.update()

    def set_points(self, points):
        valid = [p for p in (points or []) if len(p) >= 3]
        if len(valid) >= 2:
            self._chains_points = [valid]
            self.update()

    def set_multi_points(self, chains_points):
        valid = []
        for pts in (chains_points or []):
            clean = [p for p in (pts or []) if len(p) >= 3]
            if len(clean) >= 2:
                valid.append(clean)
        if valid:
            self._chains_points = valid
            self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)

            w, h = self.width(), self.height()
            gap = 12
            max_pane_w = max(60.0, (w - gap) * 0.5)
            side = max(60.0, min(max_pane_w, float(h) - 2.0))
            total_w = side * 2.0 + gap
            left_x = max(0.0, (w - total_w) * 0.5)
            top_y_box = max(0.0, (h - side) * 0.5)
            rects = [
                QtCore.QRectF(left_x, top_y_box, side, side),
                QtCore.QRectF(left_x + side + gap, top_y_box, side, side),
            ]

            scale_ref = 1e-4
            for pts in self._chains_points:
                total_len = 0.0
                for i in range(len(pts) - 1):
                    a, b = pts[i], pts[i + 1]
                    total_len += math.sqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2)
                if total_len > scale_ref:
                    scale_ref = total_len

            is_l = getattr(self, "_light_mode", False)
            num_c = len(self._chains_points)
            for idx, rect in enumerate(rects):
                painter.setPen(QtGui.QPen(QtGui.QColor("#C4C6CC" if is_l else "#3A3A3A"), 1.0))
                painter.setBrush(QtGui.QColor("#FFFFFF" if is_l else "#1E1E1E"))
                painter.drawRoundedRect(rect, 3, 3)

                painter.setPen(QtGui.QPen(QtGui.QColor("#DDE0E5" if is_l else "#2E2E2E"), 1.0, QtCore.Qt.DotLine))
                base_x = rect.center().x()
                base_y = rect.bottom() - 15
                top_y = rect.top() + 19
                avail = max(20.0, min(base_y - top_y, rect.width() * 0.42))
                painter.drawLine(QtCore.QPointF(base_x, base_y), QtCore.QPointF(base_x, top_y))

                for c_idx, pts in enumerate(self._chains_points):
                    spread = 0.0
                    if num_c > 1:
                        spread = ((c_idx / float(num_c - 1)) - 0.5) * min(28.0, avail * 0.35)

                    qpts = []
                    for p in pts:
                        horiz = p[1] if idx == 0 else p[0]
                        vert = p[2]
                        sx = base_x + spread + (horiz / scale_ref) * avail
                        sy = base_y - (vert / scale_ref) * avail
                        qpts.append(QtCore.QPointF(sx, sy))

                    base_hex = "#62c4e6" if idx == 0 else "#f0a35e"
                    curve_color = QtGui.QColor(base_hex)
                    if num_c > 1 and c_idx > 0:
                        curve_color = curve_color.lighter(100 + min(30, c_idx * 8))
                    painter.setPen(QtGui.QPen(curve_color, 2.0 if num_c == 1 else 1.6))
                    for i in range(len(qpts) - 1):
                        painter.drawLine(qpts[i], qpts[i + 1])

                    painter.setPen(QtCore.Qt.NoPen)
                    for i, qp in enumerate(qpts):
                        if i == 0:
                            painter.setBrush(QtGui.QColor("#222428" if is_l else "#ffffff"))
                            painter.drawEllipse(qp, 3.3, 3.3)
                        elif i == len(qpts) - 1:
                            painter.setBrush(QtGui.QColor("#ffcf56"))
                            painter.drawEllipse(qp, 3.3, 3.3)
                        else:
                            painter.setBrush(curve_color)
                            painter.drawEllipse(qp, 2.2, 2.2)

                painter.setPen(QtGui.QColor("#5A606B" if is_l else "#8d96a0"))
                font = painter.font()
                font.setPointSize(8)
                painter.setFont(font)
                painter.drawText(rect.adjusted(7, 4, -6, -4), QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft, self._labels[idx])
        finally:
            painter.end()


class SpinSlider(QtWidgets.QWidget):
    """标签 + 滑块 + 双精度数值框，支持双击标签快速复位默认值。"""

    valueChanged = QtCore.Signal(float)
    dragStarted = QtCore.Signal()
    dragFinished = QtCore.Signal()

    def __init__(
        self,
        label,
        min_val,
        max_val,
        default=0.0,
        step=1.0,
        decimals=1,
        suffix="",
        parent=None,
        label_min_width=94,
        spin_width=84,
        spin_max=None,
        spin_min=None,
    ):
        super().__init__(parent)
        self.default = float(default)
        self._slider_min = float(min_val)
        self._slider_max = float(max_val)
        self._spin_min = float(spin_min) if (spin_min is not None and float(spin_min) <= float(min_val)) else float(min_val)
        self._spin_max = float(spin_max) if (spin_max is not None and float(spin_max) >= float(max_val)) else float(max_val)
        self._scale = 100.0 if decimals >= 2 else (10.0 if decimals == 1 else 1.0)
        self._updating = False

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6 if label_min_width < 60 else 8)

        self.label = _ClickableLabel(label)
        self.label.setMinimumWidth(int(label_min_width))
        self.label.setToolTip("双击参数名字可一键恢复默认初始值。")
        self.label.doubleClicked.connect(self._reset_on_dblclick)
        layout.addWidget(self.label)

        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(int(round(min_val * self._scale)), int(round(max_val * self._scale)))
        self.slider.setValue(int(round(max(self._slider_min, min(self._slider_max, float(default))) * self._scale)))
        layout.addWidget(self.slider, 1)

        self.spin = QtWidgets.QDoubleSpinBox()
        self.spin.setRange(self._spin_min, self._spin_max)
        self.spin.setSingleStep(step)
        self.spin.setDecimals(decimals)
        self.spin.setSuffix(suffix)
        self.spin.setValue(default)
        self.spin.setFixedWidth(int(spin_width))
        layout.addWidget(self.spin)

        self.slider.sliderPressed.connect(self.dragStarted.emit)
        self.slider.sliderReleased.connect(self.dragFinished.emit)
        self.slider.valueChanged.connect(self._on_slider)
        self.spin.valueChanged.connect(self._on_spin)

    def _reset_on_dblclick(self, _event=None):
        self.dragStarted.emit()
        self.set_value(self.default, emit=True)
        self.dragFinished.emit()

    def _on_slider(self, iv):
        if self._updating:
            return
        self._updating = True
        val = iv / self._scale
        self.spin.setValue(val)
        self._updating = False
        self.valueChanged.emit(val)

    def _on_spin(self, fv):
        if self._updating:
            return
        self._updating = True
        s_clamped = max(self._slider_min, min(self._slider_max, float(fv)))
        self.slider.setValue(int(round(s_clamped * self._scale)))
        self._updating = False
        self.valueChanged.emit(float(fv))

    def value(self):
        return float(self.spin.value())

    def set_value(self, val, emit=False):
        self._updating = True
        self.spin.setValue(float(val))
        s_clamped = max(self._slider_min, min(self._slider_max, float(val)))
        self.slider.setValue(int(round(s_clamped * self._scale)))
        self._updating = False
        if emit:
            self.valueChanged.emit(float(val))

    def setToolTip(self, tip):
        tip_s = str(tip or "").strip()
        super().setToolTip(tip_s)
        if hasattr(self, "slider"):
            self.slider.setToolTip(tip_s)
        if hasattr(self, "spin"):
            self.spin.setToolTip(tip_s)
        if hasattr(self, "label"):
            if tip_s:
                lbl_tip = tip_s if ("双击" in tip_s) else (tip_s + "\n（双击名字恢复默认）")
            else:
                lbl_tip = "双击名字恢复默认值"
            self.label.setToolTip(lbl_tip)


def rgb_to_hsv_norm(r, g, b):
    return colorsys.rgb_to_hsv(
        max(0, min(255, int(r))) / 255.0,
        max(0, min(255, int(g))) / 255.0,
        max(0, min(255, int(b))) / 255.0,
    )


def hsv_norm_to_rgb(h, s, v):
    rf, gf, bf = colorsys.hsv_to_rgb(
        float(h) % 1.0,
        max(0.0, min(1.0, float(s))),
        max(0.0, min(1.0, float(v))),
    )
    return (
        int(round(rf * 255.0)),
        int(round(gf * 255.0)),
        int(round(bf * 255.0)),
    )


def build_wheel_image(diameter):
    """生成全亮度 (V=1.0) 平滑抗锯齿 HSV 色轮 QImage。"""
    d = max(32, int(diameter))
    img = QtGui.QImage(d, d, QtGui.QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    cx = (d - 1) * 0.5
    cy = (d - 1) * 0.5
    radius = max(1.0, d * 0.5 - 1.5)
    inv_2pi = 1.0 / (2.0 * math.pi)

    for py in range(d):
        dy = py - cy
        for px in range(d):
            dx = px - cx
            dist = math.hypot(dx, dy)
            if dist > radius + 1.0:
                continue
            sat = min(1.0, dist / radius)
            ang = math.atan2(-dy, dx)
            if ang < 0.0:
                ang += 2.0 * math.pi
            hue = ang * inv_2pi
            rf, gf, bf = colorsys.hsv_to_rgb(hue, sat, 1.0)
            alpha = 1.0 if dist <= radius else max(0.0, 1.0 - (dist - radius))
            a = int(round(alpha * 255.0))
            r = int(round(rf * alpha * 255.0))
            g = int(round(gf * alpha * 255.0))
            b = int(round(bf * alpha * 255.0))
            img.setPixel(px, py, (a << 24) | (r << 16) | (g << 8) | b)
    return img


class RgbColorWheelWidget(QtWidgets.QWidget):
    """圆形 RGB/HSV 色轮 + 右侧明度 (Value) 滑条。"""

    hsvChanged = QtCore.Signal(float, float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._h = 0.54
        self._s = 0.84
        self._v = 1.0
        self._drag_target = None
        self._cached_d = 0
        self._cached_img = None
        self.setMinimumSize(235, 195)
        self.setCursor(QtCore.Qt.CrossCursor)

    def set_hsv(self, h, s, v, emit=False):
        self._h = float(h) % 1.0
        self._s = max(0.0, min(1.0, float(s)))
        self._v = max(0.0, min(1.0, float(v)))
        self.update()
        if emit:
            self.hsvChanged.emit(self._h, self._s, self._v)

    def hsv(self):
        return self._h, self._s, self._v

    def _layout_rects(self):
        pad = 8
        bar_w = 22
        gap = 12
        avail_w = max(80, self.width() - 2 * pad - bar_w - gap)
        avail_h = max(80, self.height() - 2 * pad)
        d = min(avail_w, avail_h)
        total_w = d + gap + bar_w
        left = (self.width() - total_w) * 0.5
        top = (self.height() - d) * 0.5
        wheel_rect = QtCore.QRectF(left, top, d, d)
        bar_rect = QtCore.QRectF(left + d + gap, top + 4, bar_w, max(20.0, d - 8))
        return wheel_rect, bar_rect

    def _update_from_wheel_pos(self, pos):
        w_rect, _ = self._layout_rects()
        cx, cy = w_rect.center().x(), w_rect.center().y()
        radius = max(1.0, w_rect.width() * 0.5 - 2.0)
        dx = pos.x() - cx
        dy = pos.y() - cy
        dist = math.hypot(dx, dy)
        sat = min(1.0, dist / radius)
        ang = math.atan2(-dy, dx)
        if ang < 0.0:
            ang += 2.0 * math.pi
        hue = ang / (2.0 * math.pi)
        self.set_hsv(hue, sat, self._v, emit=True)

    def _update_from_bar_pos(self, pos):
        _, b_rect = self._layout_rects()
        ratio = (pos.y() - b_rect.top()) / max(1.0, b_rect.height())
        val = 1.0 - max(0.0, min(1.0, ratio))
        self.set_hsv(self._h, self._s, val, emit=True)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            pos = _event_pos(event)
            w_rect, b_rect = self._layout_rects()
            if b_rect.adjusted(-4, -4, 4, 4).contains(QtCore.QPointF(pos)):
                self._drag_target = "val"
                self._update_from_bar_pos(pos)
            else:
                self._drag_target = "wheel"
                self._update_from_wheel_pos(pos)
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_target == "wheel":
            self._update_from_wheel_pos(_event_pos(event))
            event.accept()
        elif self._drag_target == "val":
            self._update_from_bar_pos(_event_pos(event))
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self._drag_target is not None:
            self._drag_target = None
            event.accept()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            w_rect, b_rect = self._layout_rects()
            d = int(round(w_rect.width()))

            if d != self._cached_d or self._cached_img is None:
                self._cached_d = d
                self._cached_img = build_wheel_image(d)

            painter.drawImage(w_rect.topLeft(), self._cached_img)

            if self._v < 0.999:
                painter.setPen(QtCore.Qt.NoPen)
                painter.setBrush(QtGui.QColor(0, 0, 0, int(round((1.0 - self._v) * 255.0))))
                painter.drawEllipse(w_rect.adjusted(1.5, 1.5, -1.5, -1.5))

            painter.setPen(QtGui.QPen(QtGui.QColor("#3A3A3A"), 1.2))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(w_rect.adjusted(1.0, 1.0, -1.0, -1.0))

            radius = max(1.0, w_rect.width() * 0.5 - 2.0)
            ang = self._h * 2.0 * math.pi
            kx = w_rect.center().x() + math.cos(ang) * self._s * radius
            ky = w_rect.center().y() - math.sin(ang) * self._s * radius
            painter.setPen(QtGui.QPen(QtGui.QColor("#111317"), 2.6))
            painter.drawEllipse(QtCore.QPointF(kx, ky), 6.0, 6.0)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffffff"), 1.6))
            painter.drawEllipse(QtCore.QPointF(kx, ky), 6.0, 6.0)

            top_rgb = hsv_norm_to_rgb(self._h, self._s, 1.0)
            grad = QtGui.QLinearGradient(b_rect.topLeft(), b_rect.bottomLeft())
            grad.setColorAt(0.0, QtGui.QColor(*top_rgb))
            grad.setColorAt(1.0, QtGui.QColor(0, 0, 0))
            painter.setPen(QtGui.QPen(QtGui.QColor("#3A3A3A"), 1.0))
            painter.setBrush(grad)
            painter.drawRoundedRect(b_rect, 4, 4)

            vy = b_rect.top() + (1.0 - self._v) * b_rect.height()
            ind_rect = QtCore.QRectF(b_rect.left() - 2.5, vy - 3.0, b_rect.width() + 5.0, 6.0)
            painter.setPen(QtGui.QPen(QtGui.QColor("#111317"), 2.0))
            painter.setBrush(QtGui.QColor("#ffffff"))
            painter.drawRoundedRect(ind_rect, 2, 2)
        finally:
            painter.end()


class ColorSwatchButton(QtWidgets.QPushButton):
    """显示当前自定义 RGB 颜色的小色块按钮，点击弹出 RGB 色轮对话框。"""

    def __init__(self, rgb=(40, 200, 255), tooltip="", parent=None):
        super().__init__(parent)
        self._rgb = tuple(int(c) for c in rgb)
        self.setFixedSize(34, 22)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_style()

    def set_rgb(self, rgb):
        self._rgb = tuple(max(0, min(255, int(c))) for c in rgb)
        self._refresh_style()

    def rgb(self):
        return self._rgb

    def _refresh_style(self):
        r, g, b = self._rgb
        self.setStyleSheet(
            "QPushButton {{"
            "  background-color: rgb({},{},{});"
            "  border: 1.5px solid #cfd6df;"
            "  border-radius: 4px;"
            "  padding: 0px;"
            "}}"
            "QPushButton:hover {{"
            "  border: 2px solid #ffffff;"
            "}}"
            "QPushButton:disabled {{"
            "  background-color: #55585f;"
            "  border: 1.5px solid #42454b;"
            "}}".format(r, g, b)
        )


class ColorWheelDialog(QtWidgets.QDialog):
    """RGB 色轮拾色弹窗：拖拽色轮时实时发射 colorChanged 信号同步更新视口，点取消可还原。"""

    colorChanged = QtCore.Signal(tuple)

    PRESETS = [
        ("天青蓝", (40, 200, 255)),
        ("琥珀金", (255, 200, 75)),
        ("珊瑚红", (255, 90, 90)),
        ("荧光绿", (80, 255, 140)),
        ("紫罗兰", (180, 110, 255)),
        ("品红", (255, 85, 200)),
        ("冰蓝", (150, 230, 255)),
        ("纯白", (255, 255, 255)),
    ]

    def __init__(self, title="RGB 色轮拾色器", initial_rgb=(40, 200, 255), lang="zh", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.resize(300, 360)
        self._orig_rgb = tuple(int(c) for c in initial_rgb)
        self._cur_rgb = self._orig_rgb
        self._updating = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.wheel = RgbColorWheelWidget()
        self.wheel.setToolTip("拖拽色轮调整色相与饱和度，拖拽右侧滑条调整明暗亮度。" if lang == "zh" else "Drag wheel for hue/saturation, bar for brightness.")
        layout.addWidget(self.wheel, 1)

        mid_row = QtWidgets.QHBoxLayout()
        self.lbl_old = _ClickableLabel()
        self.lbl_old.setFixedSize(44, 24)
        self.lbl_old.setToolTip("原颜色 (点击恢复)" if lang == "zh" else "Original color (click to revert)")
        self.lbl_old.setStyleSheet("background-color: rgb({},{},{}); border: 1px solid #666; border-radius: 3px;".format(*self._orig_rgb))
        self.lbl_old.clicked.connect(lambda: self.set_rgb(self._orig_rgb, emit=True))

        self.lbl_new = QtWidgets.QLabel()
        self.lbl_new.setFixedSize(56, 24)

        self.edt_hex = QtWidgets.QLineEdit()
        self.edt_hex.setMaxLength(7)
        self.edt_hex.setFixedWidth(84)
        self.edt_hex.setToolTip("直接输入十六进制颜色值，如 #5AE6FF" if lang == "zh" else "Hex color code")
        self.edt_hex.setAlignment(QtCore.Qt.AlignCenter)

        mid_row.addWidget(QtWidgets.QLabel("对比:" if lang == "zh" else "Preview:"))
        mid_row.addWidget(self.lbl_old)
        mid_row.addWidget(self.lbl_new)
        mid_row.addStretch()
        mid_row.addWidget(QtWidgets.QLabel("HEX:"))
        mid_row.addWidget(self.edt_hex)
        layout.addLayout(mid_row)

        rgb_row = QtWidgets.QHBoxLayout()
        self.spn_r = QtWidgets.QSpinBox()
        self.spn_g = QtWidgets.QSpinBox()
        self.spn_b = QtWidgets.QSpinBox()
        for ch_lbl, spn in (("R", self.spn_r), ("G", self.spn_g), ("B", self.spn_b)):
            spn.setRange(0, 255)
            spn.setFixedWidth(62)
            spn.setToolTip("{} 通道值 (0~255)".format(ch_lbl) if lang == "zh" else "{} channel (0-255)".format(ch_lbl))
            rgb_row.addWidget(QtWidgets.QLabel(ch_lbl + ":"))
            rgb_row.addWidget(spn)
        layout.addLayout(rgb_row)

        preset_row = QtWidgets.QHBoxLayout()
        preset_row.setSpacing(4)
        for name, rgb in self.PRESETS:
            btn = QtWidgets.QPushButton()
            btn.setFixedSize(26, 20)
            btn.setToolTip(name)
            btn.setStyleSheet(
                "background-color: rgb({},{},{}); border: 1px solid #555; border-radius: 3px; padding: 0px;".format(*rgb)
            )
            btn.clicked.connect(lambda _chk=False, c=rgb: self.set_rgb(c, emit=True))
            preset_row.addWidget(btn)
        preset_row.addStretch()
        layout.addLayout(preset_row)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        self.btn_cancel = QtWidgets.QPushButton("取消" if lang == "zh" else "Cancel")
        self.btn_cancel.setToolTip("放弃修改并恢复原颜色" if lang == "zh" else "Cancel and revert color")
        self.btn_ok = QtWidgets.QPushButton("确定" if lang == "zh" else "OK")
        self.btn_ok.setToolTip("确认并保存当前所选颜色" if lang == "zh" else "Apply selected color")
        self.btn_ok.setObjectName("primaryBtn")
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_ok)
        layout.addLayout(btn_row)

        self.wheel.hsvChanged.connect(self._on_wheel_hsv)
        self.spn_r.valueChanged.connect(self._on_rgb_spin)
        self.spn_g.valueChanged.connect(self._on_rgb_spin)
        self.spn_b.valueChanged.connect(self._on_rgb_spin)
        self.edt_hex.editingFinished.connect(self._on_hex_edited)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel.clicked.connect(self._on_cancel)

        self.set_rgb(self._orig_rgb, emit=False)

    def rgb(self):
        return self._cur_rgb

    def set_rgb(self, rgb, emit=True, update_wheel=True):
        r, g, b = (max(0, min(255, int(c))) for c in rgb)
        self._cur_rgb = (r, g, b)
        self._updating = True
        self.spn_r.setValue(r)
        self.spn_g.setValue(g)
        self.spn_b.setValue(b)
        self.edt_hex.setText("#{:02X}{:02X}{:02X}".format(r, g, b))
        self.lbl_new.setStyleSheet(
            "background-color: rgb({},{},{}); border: 1.5px solid #dce3ec; border-radius: 3px;".format(r, g, b)
        )
        if update_wheel:
            h, s, v = rgb_to_hsv_norm(r, g, b)
            self.wheel.set_hsv(h, s, v, emit=False)
        self._updating = False
        if emit:
            self.colorChanged.emit(self._cur_rgb)

    def _on_wheel_hsv(self, h, s, v):
        if self._updating:
            return
        rgb = hsv_norm_to_rgb(h, s, v)
        self.set_rgb(rgb, emit=True, update_wheel=False)

    def _on_rgb_spin(self, _val):
        if self._updating:
            return
        self.set_rgb((self.spn_r.value(), self.spn_g.value(), self.spn_b.value()), emit=True, update_wheel=True)

    def _on_hex_edited(self):
        if self._updating:
            return
        raw = self.edt_hex.text().strip().lstrip("#")
        if len(raw) == 6:
            try:
                r = int(raw[0:2], 16)
                g = int(raw[2:4], 16)
                b = int(raw[4:6], 16)
                self.set_rgb((r, g, b), emit=True, update_wheel=True)
                return
            except ValueError:
                pass
        self.set_rgb(self._cur_rgb, emit=False, update_wheel=False)

    def _on_cancel(self):
        self.set_rgb(self._orig_rgb, emit=True, update_wheel=True)
        self.reject()

    def reject(self):
        if self._cur_rgb != self._orig_rgb:
            self.set_rgb(self._orig_rgb, emit=True, update_wheel=True)
        super().reject()
class ZoneCardListWidget(QtWidgets.QListWidget):
    """方案 1B 分区双击 + 悬停搓帧列表控件（兼容 PySide2 / PySide6）：
    - 卡片视图 (IconMode)：双击缩略图区域发射 cardApplyRequested；双击下方文字标题进入内联重命名。
    - 列表视图 (ListMode)：双击任意位置进入内联重命名。
    - 快捷键：Enter/Return 应用当前项，F2 重命名当前项。
    - 鼠标在卡片上水平移动发射 hoverScrub(idx, u)，移出时发射 hoverLeave。
    """

    cardApplyRequested = QtCore.Signal(object)
    deleteRequested = QtCore.Signal()
    hoverScrub = QtCore.Signal(int, float)
    hoverLeave = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setEditTriggers(QtWidgets.QAbstractItemView.EditKeyPressed)
        self._last_hover_idx = -1
        self._last_u = -1.0

    def _is_in_icon_zone(self, item, pos):
        if self.viewMode() != QtWidgets.QListView.IconMode:
            return False
        rect = self.visualItemRect(item)
        if rect.height() <= 0:
            return False
        icon_h = self.iconSize().height()
        split_y = rect.top() + min(rect.height() - 18, max(24, icon_h + 8))
        return pos.y() <= split_y

    def mouseDoubleClickEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            pos = _event_pos(event)
            item = self.itemAt(pos)
            if item is not None:
                if self._is_in_icon_zone(item, pos):
                    self.cardApplyRequested.emit(item)
                else:
                    self.editItem(item)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            if self.state() != QtWidgets.QAbstractItemView.EditingState:
                it = self.currentItem()
                if it is not None:
                    self.cardApplyRequested.emit(it)
                    event.accept()
                    return
        elif key == QtCore.Qt.Key_F2:
            it = self.currentItem()
            if it is not None:
                self.editItem(it)
                event.accept()
                return
        elif key == QtCore.Qt.Key_Delete:
            if self.state() != QtWidgets.QAbstractItemView.EditingState:
                if self.selectedItems() or self.currentItem() is not None:
                    self.deleteRequested.emit()
                    event.accept()
                    return
        super().keyPressEvent(event)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        pos = _event_pos(event)
        item = self.itemAt(pos)
        if item is None:
            if self._last_hover_idx != -1:
                self._last_hover_idx = -1
                self._last_u = -1.0
                self.hoverLeave.emit()
            return
        idx = item.data(QtCore.Qt.UserRole)
        if not isinstance(idx, int):
            return
        rect = self.visualItemRect(item)
        if rect.width() > 4:
            u = max(0.0, min(1.0, float(pos.x() - rect.left()) / float(rect.width())))
        else:
            u = 0.0
        if idx != self._last_hover_idx or abs(u - self._last_u) >= 0.03:
            self._last_hover_idx = idx
            self._last_u = u
            self.hoverScrub.emit(idx, u)

    def leaveEvent(self, event):
        if self._last_hover_idx != -1:
            self._last_hover_idx = -1
            self._last_u = -1.0
            self.hoverLeave.emit()
        super().leaveEvent(event)
