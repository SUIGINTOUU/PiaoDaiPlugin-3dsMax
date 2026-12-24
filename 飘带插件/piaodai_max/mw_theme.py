# -*- coding: utf-8 -*-
"""飘带插件 · 主题预设、样式表与零读盘背景绘制叶子模块。"""

from collections import OrderedDict
import ctypes
import json
import os
from pathlib import Path
import time

from .qt_compat import QtCore, QtGui

DEFAULT_THEME_NAME = "Gemini 星辉"

THEME_LEGACY_ALIASES = {
    "肥鱼蓝": "DeepSeek 肥鱼蓝",
    "月之黑": "Kimi 月之暗面",
    "元宝绿": "Perplexity 翠绿法师",
    "腾讯元宝": "Perplexity 翠绿法师",
    "豆包红": "豆包 红围巾 (3D)",
    "豆包 Seed": "Seed 豆包",
    "克劳德橙": "Claude 圣女橙",
    "千问紫": "Qwen 通义千问",
    "通义千问 · 文昭": "Qwen 通义千问",
}

THEME_PRESETS = {
    "Gemini 星辉": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#8A82D6", "primary_bg": "#5B54A3", "primary_border": "#7A72C4",
        "bg_img": "gemini.png",
    },
    "DeepSeek 肥鱼蓝": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#6088C6", "primary_bg": "#3B5C8F", "primary_border": "#5A80BA",
        "bg_img": "deepseek.png",
    },
    "GPT 白龙娘": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#B0B8C4", "primary_bg": "#555D69", "primary_border": "#7E8794",
        "bg_img": "gpt.png",
    },
    "Claude 圣女橙": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#C68368", "primary_bg": "#8E553E", "primary_border": "#B37258",
        "bg_img": "claude.png",
    },
    "Kimi 月之暗面": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#9C92C9", "primary_bg": "#59537D", "primary_border": "#8179AD",
        "bg_img": "kimi.png",
    },
    "Qwen 通义千问": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#8378CC", "primary_bg": "#534A94", "primary_border": "#7369B8",
        "bg_img": "qwen.png",
    },
    "Seed 豆包": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#5DA7C9", "primary_bg": "#37728F", "primary_border": "#5295B5",
        "bg_img": "seed.png",
    },
    "Grok 暗金": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#C4A052", "primary_bg": "#856A2F", "primary_border": "#AB8B43",
        "bg_img": "grok.png",
    },
    "GLM 智谱狐娘": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#6A8EC8", "primary_bg": "#3F5E94", "primary_border": "#5E81B8",
        "bg_img": "glm.png",
    },
    "MiniMax 蜜桃粉": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#C97A88", "primary_bg": "#8F4A58", "primary_border": "#B56A78",
        "bg_img": "minimax.png",
    },
    "Mistral 炽红法师": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#CC7A52", "primary_bg": "#914E2E", "primary_border": "#B86B46",
        "bg_img": "mistral.png",
    },
    "Perplexity 翠绿法师": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#52A88B", "primary_bg": "#32735D", "primary_border": "#4A947B",
        "bg_img": "perplexity.png",
    },
    "Llama 羊驼白蓝": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#6C97CC", "primary_bg": "#426694", "primary_border": "#5F88BA",
        "bg_img": "llama.png",
    },
    "文心 钴蓝": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#5F82C8", "primary_bg": "#3A5794", "primary_border": "#5576B8",
        "bg_img": "wenxin.png",
    },
    "JEV 绯红天平": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#BE6E9A", "primary_bg": "#824065", "primary_border": "#A85E87",
        "bg_img": "jev.png",
    },
    "豆包 红围巾 (3D)": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#C46262", "primary_bg": "#8C3D3D", "primary_border": "#B05555",
        "bg_img": "doubao3d.png",
    },
    "深灰专业": {
        "bg": "#242424", "panel": "#2B2B2B", "input": "#1E1E1E", "btn": "#323232",
        "btn_hover": "#3D3D3D", "border": "#3A3A3A", "text": "#E4E4E4", "muted": "#9A9A9A",
        "accent": "#6CA8BF", "primary_bg": "#3E6B7D", "primary_border": "#5B92A8",
        "bg_img": None,
    },
    "浅色日间": {
        "bg": "#E6E7E9", "panel": "#F0F1F3", "input": "#FFFFFF", "btn": "#DCDDE0",
        "btn_hover": "#CFD1D6", "border": "#C4C6CC", "text": "#222428", "muted": "#646870",
        "accent": "#3B7EA1", "primary_bg": "#2F6B8A", "primary_border": "#265973",
        "bg_img": None,
    },
}

_BG_PATH_CACHE = OrderedDict()
_BG_PIXMAP_CACHE = OrderedDict()
_BG_SCALED_PIXMAP_CACHE = OrderedDict()
_BG_BANNER_CACHE = OrderedDict()
_ICON_CACHE = OrderedDict()
_MAX_DOCS_PLUGIN_DIR_CACHE = None
_THEME_CFG_CACHE = None
_THEME_CFG_VERSION = 0


def get_theme_version():
    return _THEME_CFG_VERSION


def invalidate_theme_caches(clear_config=False, clear_paths=True, clear_pixmaps=True, clear_docs_dir=False):
    global _THEME_CFG_CACHE, _THEME_CFG_VERSION, _MAX_DOCS_PLUGIN_DIR_CACHE
    if clear_paths:
        _BG_PATH_CACHE.clear()
    if clear_pixmaps:
        _BG_PIXMAP_CACHE.clear()
        _BG_SCALED_PIXMAP_CACHE.clear()
        _BG_BANNER_CACHE.clear()
    if clear_config:
        _THEME_CFG_CACHE = None
    if clear_docs_dir:
        _MAX_DOCS_PLUGIN_DIR_CACHE = None
    _THEME_CFG_VERSION += 1
    return _THEME_CFG_VERSION


def _normalize_theme_name(name):
    s = str(name or DEFAULT_THEME_NAME)
    if s in THEME_LEGACY_ALIASES:
        s = THEME_LEGACY_ALIASES[s]
    if s in THEME_PRESETS:
        return s
    return DEFAULT_THEME_NAME


def _hex_to_rgba(hex_str, alpha=255):
    h = str(hex_str or "#141829").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        r, g, b = 20, 24, 41
    a = max(0, min(255, int(alpha)))
    return "rgba({}, {}, {}, {})".format(r, g, b, a)


def _mix_hex(hex_a, hex_b, t):
    ha = str(hex_a or "#242424").strip().lstrip("#")
    hb = str(hex_b or "#8A82D6").strip().lstrip("#")
    if len(ha) == 3:
        ha = "".join(c * 2 for c in ha)
    if len(hb) == 3:
        hb = "".join(c * 2 for c in hb)
    try:
        ra, ga, ba = int(ha[0:2], 16), int(ha[2:4], 16), int(ha[4:6], 16)
    except Exception:
        ra, ga, ba = 36, 36, 36
    try:
        rb, gb, bb = int(hb[0:2], 16), int(hb[2:4], 16), int(hb[4:6], 16)
    except Exception:
        rb, gb, bb = 138, 130, 214
    u = max(0.0, min(1.0, float(t)))
    r = int(round(ra + (rb - ra) * u))
    g = int(round(ga + (gb - ga) * u))
    b = int(round(ba + (bb - ba) * u))
    return "#{:02x}{:02x}{:02x}".format(r, g, b)


def resolve_theme_bg_path(theme_name=DEFAULT_THEME_NAME, bg_enabled=True, custom_bg_path="", force_check=False):
    if not bg_enabled:
        return None
    cp = str(custom_bg_path or "").strip()
    tn = _normalize_theme_name(theme_name)
    key = (tn, True, cp)
    if not force_check and key in _BG_PATH_CACHE:
        _BG_PATH_CACHE.move_to_end(key)
        return _BG_PATH_CACHE[key]

    resolved = None
    if cp:
        try:
            p = Path(cp)
            if p.is_file():
                resolved = str(p)
        except Exception:
            resolved = None
    if resolved is None:
        fname = THEME_PRESETS.get(tn, {}).get("bg_img")
        if fname:
            cand = Path(__file__).resolve().parent / "themes" / str(fname)
            try:
                if cand.is_file():
                    resolved = str(cand)
            except Exception:
                resolved = None

    _BG_PATH_CACHE[key] = resolved
    while len(_BG_PATH_CACHE) > 64:
        _BG_PATH_CACHE.popitem(last=False)
    return resolved


def _get_cached_bg_pixmap(path_str, force_reload=False):
    if not path_str:
        return None
    key = str(path_str)
    if not force_reload and key in _BG_PIXMAP_CACHE:
        _BG_PIXMAP_CACHE.move_to_end(key)
        return _BG_PIXMAP_CACHE[key]
    pm = QtGui.QPixmap(key)
    if pm.isNull():
        _BG_PIXMAP_CACHE[key] = None
        while len(_BG_PIXMAP_CACHE) > 16:
            _BG_PIXMAP_CACHE.popitem(last=False)
        return None
    _BG_PIXMAP_CACHE[key] = pm
    while len(_BG_PIXMAP_CACHE) > 16:
        _BG_PIXMAP_CACHE.popitem(last=False)
    return pm


def _get_scaled_bg_pixmap(path_str, target_w, target_h, dpr=1.0):
    if not path_str or target_w <= 0 or target_h <= 0:
        return None
    dpr_v = max(1.0, min(4.0, float(dpr or 1.0)))
    key = (str(path_str), int(target_w), int(target_h), round(dpr_v, 2))
    if key in _BG_SCALED_PIXMAP_CACHE:
        _BG_SCALED_PIXMAP_CACHE.move_to_end(key)
        return _BG_SCALED_PIXMAP_CACHE[key]

    pm = _get_cached_bg_pixmap(path_str)
    if pm is None or pm.isNull():
        return None

    pw = max(1, int(round(float(target_w) * dpr_v)))
    ph = max(1, int(round(float(target_h) * dpr_v)))
    scaled = pm.scaled(pw, ph, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
    if scaled.isNull():
        return None
    if hasattr(scaled, "setDevicePixelRatio"):
        try:
            scaled.setDevicePixelRatio(dpr_v)
        except Exception:
            pass
    _BG_SCALED_PIXMAP_CACHE[key] = scaled
    while len(_BG_SCALED_PIXMAP_CACHE) > 24:
        _BG_SCALED_PIXMAP_CACHE.popitem(last=False)
    return scaled


def _get_cached_banner_pixmap(path_str, width, banner_h, opacity, dpr=1.0, right_inset=0, align="right"):
    if not path_str or width <= 2 or banner_h <= 2:
        return None
    dpr_v = max(1.0, min(4.0, float(dpr or 1.0)))
    op_v = round(max(0.05, min(0.70, float(opacity))), 2)
    ri_v = max(0, int(right_inset))
    al_v = "left" if str(align) == "left" else "right"
    key = (str(path_str), int(width), int(banner_h), op_v, round(dpr_v, 2), ri_v, al_v)
    if key in _BG_BANNER_CACHE:
        _BG_BANNER_CACHE.move_to_end(key)
        return _BG_BANNER_CACHE[key]

    pm = _get_cached_bg_pixmap(path_str)
    if pm is None or pm.isNull() or pm.width() <= 0 or pm.height() <= 0:
        return None

    pw = max(1, int(round(float(width) * dpr_v)))
    ph = max(1, int(round(float(banner_h) * dpr_v)))
    out = QtGui.QPixmap(pw, ph)
    out.fill(QtCore.Qt.transparent)
    if hasattr(out, "setDevicePixelRatio"):
        try:
            out.setDevicePixelRatio(dpr_v)
        except Exception:
            pass

    if pm.hasAlphaChannel() and pm.height() > pm.width():
        top_y = 0
        try:
            img = pm.toImage()
            ih = img.height()
            iw = img.width()
            step_x = max(1, iw // 24)
            found = False
            for y in range(0, ih, 4):
                for x in range(0, iw, step_x):
                    if QtGui.qAlpha(img.pixel(x, y)) > 16:
                        top_y = max(0, y - 4)
                        found = True
                        break
                if found:
                    break
        except Exception:
            top_y = 0
        src_h = max(32, min(pm.height() - top_y, int(round(pm.height() * 0.34))))
        cropped = pm.copy(0, top_y, pm.width(), src_h)
        target_h = max(1, int(round(ph * 1.12)))
        art_pm = cropped.scaledToHeight(target_h, QtCore.Qt.SmoothTransformation)
        art_w_logical = float(art_pm.width()) / dpr_v
        if al_v == "left":
            draw_x = 4.0
        else:
            draw_x = max(80.0, float(width) - art_w_logical - float(ri_v) - 6.0)
        draw_y = 0.0
    else:
        if al_v == "left":
            max_w_log = min(float(width) * 0.56, max(120.0, float(width) - 190.0))
            max_art_w = max(1, int(round(max_w_log * dpr_v)))
            art_pm = pm.scaled(max_art_w, ph, QtCore.Qt.KeepAspectRatioByExpanding, QtCore.Qt.SmoothTransformation)
            art_w_logical = min(max_w_log, float(art_pm.width()) / dpr_v)
            draw_x = 0.0
        else:
            max_art_w = max(1, int(round(float(width) * 0.58 * dpr_v)))
            art_pm = pm.scaled(max_art_w, ph, QtCore.Qt.KeepAspectRatioByExpanding, QtCore.Qt.SmoothTransformation)
            art_w_logical = min(float(width) * 0.58, float(art_pm.width()) / dpr_v)
            draw_x = max(80.0, float(width) - art_w_logical - float(ri_v))
        draw_y = 0.0

    eff_op = min(0.92, max(0.12, op_v * 1.75))
    bp = QtGui.QPainter(out)
    try:
        bp.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        bp.setOpacity(eff_op)
        bp.drawPixmap(QtCore.QPointF(draw_x, draw_y), art_pm)
        bp.setOpacity(1.0)
        bp.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
        if al_v == "left":
            fade_left = max(0.0, draw_x)
            fade_right = min(float(width), draw_x + art_w_logical)
            grad = QtGui.QLinearGradient(fade_left, 0.0, max(fade_left + 24.0, fade_right), 0.0)
            grad.setColorAt(0.0, QtGui.QColor(0, 0, 0, 255))
            grad.setColorAt(0.55, QtGui.QColor(0, 0, 0, 240))
            grad.setColorAt(1.0, QtGui.QColor(0, 0, 0, 0))
        else:
            fade_left = max(0.0, draw_x)
            fade_right = min(float(width), draw_x + art_w_logical)
            grad = QtGui.QLinearGradient(fade_left, 0.0, max(fade_left + 24.0, fade_right), 0.0)
            grad.setColorAt(0.0, QtGui.QColor(0, 0, 0, 0))
            grad.setColorAt(0.38, QtGui.QColor(0, 0, 0, 235))
            if ri_v > 0:
                grad.setColorAt(0.78, QtGui.QColor(0, 0, 0, 255))
                grad.setColorAt(1.0, QtGui.QColor(0, 0, 0, 110))
            else:
                grad.setColorAt(1.0, QtGui.QColor(0, 0, 0, 255))
        bp.fillRect(QtCore.QRectF(0.0, 0.0, float(width), float(banner_h)), grad)
    finally:
        bp.end()

    _BG_BANNER_CACHE[key] = out
    while len(_BG_BANNER_CACHE) > 24:
        _BG_BANNER_CACHE.popitem(last=False)
    return out


def paint_themed_background(widget, theme_name=DEFAULT_THEME_NAME, bg_enabled=True, bg_opacity=0.34, custom_bg_path="", banner_height=56, right_inset=0, align="right"):
    """在主窗口/子窗口顶部绘制超薄渐隐立绘横幅，下方保持 100% 纯中性色极简工作区（零读盘）。"""
    if widget is None:
        return
    tn = _normalize_theme_name(theme_name)
    tp = THEME_PRESETS.get(tn, THEME_PRESETS[DEFAULT_THEME_NAME])
    base_col = QtGui.QColor(tp["bg"])
    hdr_hex = tp.get("input", "#1E1E1E") if tn == "浅色日间" else _mix_hex(tp.get("input", "#1E1E1E"), tp.get("accent", "#8A82D6"), 0.08)
    hdr_col = QtGui.QColor(hdr_hex)
    bdr_col = QtGui.QColor(tp.get("border", "#3A3A3A"))
    acc_col = QtGui.QColor(tp.get("accent", "#8A82D6"))
    w = int(widget.width())
    h = int(widget.height())
    if w <= 2 or h <= 2:
        return
    p = QtGui.QPainter(widget)
    try:
        p.fillRect(0, 0, w, h, base_col)
        bh = min(max(0, int(banner_height)), h)
        if bh > 0:
            p.fillRect(0, 0, w, bh, hdr_col)
            if tn != "浅色日间":
                wash_x = float(w) * (0.14 if str(align) == "left" else 0.85)
                wash = QtGui.QRadialGradient(wash_x, float(bh) * 0.5, float(max(w, bh)) * 0.55)
                w0 = QtGui.QColor(acc_col)
                w0.setAlpha(32)
                w1 = QtGui.QColor(acc_col)
                w1.setAlpha(0)
                wash.setColorAt(0.0, w0)
                wash.setColorAt(1.0, w1)
                p.fillRect(0, 0, w, bh, wash)
            bg_path = resolve_theme_bg_path(tn, bg_enabled=bg_enabled, custom_bg_path=custom_bg_path)
            if bg_path:
                dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
                banner_pm = _get_cached_banner_pixmap(bg_path, w, bh, bg_opacity, dpr=dpr, right_inset=right_inset, align=align)
                if banner_pm is not None and not banner_pm.isNull():
                    p.drawPixmap(0, 0, banner_pm)
            p.setPen(QtGui.QPen(bdr_col, 1.0))
            p.drawLine(0, bh - 1, w, bh - 1)
            line_grad = QtGui.QLinearGradient(0.0, 0.0, float(w) * 0.65, 0.0)
            lc0 = QtGui.QColor(acc_col)
            lc0.setAlpha(160)
            lc1 = QtGui.QColor(acc_col)
            lc1.setAlpha(0)
            line_grad.setColorAt(0.0, lc0)
            line_grad.setColorAt(1.0, lc1)
            p.setPen(QtGui.QPen(QtGui.QBrush(line_grad), 1.0))
            p.drawLine(0, bh - 1, int(w * 0.65), bh - 1)
    finally:
        p.end()


def make_ui_icon(name, color_hex="#E4E4E4", size=14, dpr=2.0):
    """生成高 DPI 单色矢量工业图标（带内存缓存，QPainter 严格 try/finally end）。"""
    sz = max(10, min(32, int(size)))
    dpr_v = max(1.0, min(4.0, float(dpr or 1.0)))
    key = (str(name), str(color_hex), sz, round(dpr_v, 2))
    if key in _ICON_CACHE:
        _ICON_CACHE.move_to_end(key)
        return _ICON_CACHE[key]

    px = max(1, int(round(sz * dpr_v)))
    pm = QtGui.QPixmap(px, px)
    pm.fill(QtCore.Qt.transparent)
    if hasattr(pm, "setDevicePixelRatio"):
        try:
            pm.setDevicePixelRatio(dpr_v)
        except Exception:
            pass

    col = QtGui.QColor(color_hex)
    p = QtGui.QPainter(pm)
    try:
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        pen = QtGui.QPen(col, 1.55, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        s = float(sz)
        c = s * 0.5
        if name == "settings":
            import math
            r_in = s * 0.16
            r_out = s * 0.36
            p.drawEllipse(QtCore.QPointF(c, c), r_in, r_in)
            p.drawEllipse(QtCore.QPointF(c, c), r_out, r_out)
            for k in range(8):
                ang = k * (math.pi / 4.0)
                x1 = c + math.cos(ang) * (r_out - 0.3)
                y1 = c + math.sin(ang) * (r_out - 0.3)
                x2 = c + math.cos(ang) * (s * 0.47)
                y2 = c + math.sin(ang) * (s * 0.47)
                p.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))
        elif name == "layers":
            for dy in (-s * 0.22, 0.0, s * 0.22):
                pts = [
                    QtCore.QPointF(c, c + dy - s * 0.12),
                    QtCore.QPointF(c + s * 0.40, c + dy),
                    QtCore.QPointF(c, c + dy + s * 0.12),
                    QtCore.QPointF(c - s * 0.40, c + dy),
                ]
                p.drawPolygon(QtGui.QPolygonF(pts))
        elif name == "library":
            folder_pts = [
                QtCore.QPointF(s * 0.10, s * 0.22),
                QtCore.QPointF(s * 0.40, s * 0.22),
                QtCore.QPointF(s * 0.48, s * 0.32),
                QtCore.QPointF(s * 0.90, s * 0.32),
                QtCore.QPointF(s * 0.90, s * 0.80),
                QtCore.QPointF(s * 0.10, s * 0.80),
            ]
            p.drawPolygon(QtGui.QPolygonF(folder_pts))
            p.drawLine(QtCore.QPointF(s * 0.10, s * 0.44), QtCore.QPointF(s * 0.90, s * 0.44))
        elif name == "undo":
            p.drawArc(QtCore.QRectF(s * 0.22, s * 0.30, s * 0.56, s * 0.48), 0 * 16, 180 * 16)
            p.drawLine(QtCore.QPointF(s * 0.22, s * 0.52), QtCore.QPointF(s * 0.14, s * 0.36))
            p.drawLine(QtCore.QPointF(s * 0.22, s * 0.52), QtCore.QPointF(s * 0.36, s * 0.44))
        elif name == "redo":
            p.drawArc(QtCore.QRectF(s * 0.22, s * 0.30, s * 0.56, s * 0.48), 0 * 16, 180 * 16)
            p.drawLine(QtCore.QPointF(s * 0.78, s * 0.52), QtCore.QPointF(s * 0.86, s * 0.36))
            p.drawLine(QtCore.QPointF(s * 0.78, s * 0.52), QtCore.QPointF(s * 0.64, s * 0.44))
        elif name == "play":
            p.setBrush(col)
            p.setPen(QtCore.Qt.NoPen)
            tri = QtGui.QPolygonF([
                QtCore.QPointF(s * 0.30, s * 0.22),
                QtCore.QPointF(s * 0.78, s * 0.50),
                QtCore.QPointF(s * 0.30, s * 0.78),
            ])
            p.drawPolygon(tri)
        elif name == "stop":
            p.setBrush(col)
            p.setPen(QtCore.Qt.NoPen)
            p.drawRoundedRect(QtCore.QRectF(s * 0.26, s * 0.26, s * 0.48, s * 0.48), 1.0, 1.0)
    finally:
        p.end()

    ico = QtGui.QIcon(pm)
    _ICON_CACHE[key] = ico
    while len(_ICON_CACHE) > 128:
        _ICON_CACHE.popitem(last=False)
    return ico


def _resolve_max_docs_plugin_dir(force_refresh=False):
    """定位当前 3ds Max 文档目录下的 PiaoDaiPlugin 目录（进程内缓存，重装插件不丢失）。"""
    global _MAX_DOCS_PLUGIN_DIR_CACHE
    if not force_refresh and _MAX_DOCS_PLUGIN_DIR_CACHE is not None:
        return _MAX_DOCS_PLUGIN_DIR_CACHE

    docs_root = Path.home() / "Documents"
    try:
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            docs_root = Path(buf.value)
    except Exception:
        pass

    max_year = None
    try:
        from pymxs import runtime as rt
        ver_info = rt.maxVersion()
        major = int(ver_info[0]) if ver_info else 0
        if major >= 20000:
            max_year = 1998 + (major // 1000)
    except Exception:
        pass

    resolved = None
    if max_year is not None:
        max_doc_dir = docs_root / f"3ds Max {max_year}"
        if max_doc_dir.is_dir():
            resolved = max_doc_dir / "PiaoDaiPlugin"

    if resolved is None and docs_root.is_dir():
        existing_max_dirs = sorted(
            [p for p in docs_root.iterdir() if p.is_dir() and p.name.startswith("3ds Max ")],
            key=lambda p: p.name,
            reverse=True,
        )
        if existing_max_dirs:
            resolved = existing_max_dirs[0] / "PiaoDaiPlugin"

    if resolved is None:
        resolved = docs_root / "PiaoDaiPlugin"

    _MAX_DOCS_PLUGIN_DIR_CACHE = resolved
    return resolved


def _resolve_max_docs_theme_config_path():
    return _resolve_max_docs_plugin_dir() / "ui_theme_config.json"


def _default_theme_config():
    return {
        "theme": DEFAULT_THEME_NAME,
        "custom_accent": None,
        "font_px": 12,
        "bg_enabled": True,
        "bg_opacity": 0.34,
        "custom_bg_path": "",
        "win_size": [540, 940],
        "main_splitter": [190, 560],
        "shape_splitter": [185, 320],
        "custom_themes": {},
    }


def _load_theme_config_from_docs(force_reload=False):
    global _THEME_CFG_CACHE, _THEME_CFG_VERSION
    if not force_reload and _THEME_CFG_CACHE is not None:
        return dict(_THEME_CFG_CACHE)

    path = _resolve_max_docs_theme_config_path()
    loaded = None
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                ct = data.get("custom_themes")
                if isinstance(ct, dict):
                    for k, v in ct.items():
                        if isinstance(v, dict) and "bg" in v and "accent" in v:
                            THEME_PRESETS[str(k)] = v
                loaded = data
    except Exception:
        loaded = None

    if loaded is None:
        loaded = _default_theme_config()
    _THEME_CFG_CACHE = dict(loaded)
    _THEME_CFG_VERSION += 1
    return dict(_THEME_CFG_CACHE)


def get_cached_theme_config():
    return _load_theme_config_from_docs(force_reload=False)


def _atomic_write_text(path, text, encoding="utf-8"):
    """先写同目录临时文件并 fsync，再原子替换目标文件，防止断电/加密盘截断成 0 字节。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.parent / f".{p.name}.tmp.{os.getpid()}.{time.time_ns()}"
    try:
        with open(tmp, "w", encoding=encoding) as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        delays = (0.02, 0.05)
        for attempt in range(len(delays) + 1):
            try:
                os.replace(str(tmp), str(p))
                return
            except (PermissionError, OSError):
                if attempt >= len(delays):
                    raise
                time.sleep(delays[attempt])
    except Exception:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        raise


def atomic_write_json(path, payload):
    """先序列化 JSON 再原子落盘，失败绝不破坏原文件且不留 .tmp 残留。"""
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    _atomic_write_text(path, text, encoding="utf-8")


def _save_theme_config_to_docs(cfg):
    global _THEME_CFG_CACHE, _THEME_CFG_VERSION
    path = _resolve_max_docs_theme_config_path()
    try:
        payload = dict(cfg) if isinstance(cfg, dict) else _default_theme_config()
        payload.setdefault("custom_themes", {})
        ct = payload.get("custom_themes")
        if isinstance(ct, dict):
            for k, v in ct.items():
                if isinstance(v, dict) and "bg" in v and "accent" in v:
                    THEME_PRESETS[str(k)] = v
        atomic_write_json(path, payload)
        _THEME_CFG_CACHE = dict(payload)
        _BG_PATH_CACHE.clear()
        _BG_SCALED_PIXMAP_CACHE.clear()
        _BG_BANNER_CACHE.clear()
        _THEME_CFG_VERSION += 1
        return True
    except Exception:
        return False


def _build_stylesheet(font_px=12):
    return _build_theme_stylesheet(DEFAULT_THEME_NAME, None, font_px)


def _build_theme_stylesheet(theme_name=DEFAULT_THEME_NAME, custom_accent=None, font_px=12, has_bg_img=False):
    tn = _normalize_theme_name(theme_name)
    tp = dict(THEME_PRESETS.get(tn, THEME_PRESETS[DEFAULT_THEME_NAME]))
    if custom_accent:
        tp["accent"] = str(custom_accent)
        if tn != "浅色日间":
            tp["primary_border"] = str(custom_accent)
    fp = max(10, min(16, int(font_px)))
    sp = max(9, fp - 1)
    bg, panel, inp, btn, btn_h = tp["bg"], tp["panel"], tp["input"], tp["btn"], tp["btn_hover"]
    bdr, txt, muted, acc, pbg, pbdr = tp["border"], tp["text"], tp["muted"], tp["accent"], tp["primary_bg"], tp["primary_border"]
    is_light = (tn == "浅色日间")
    bdr_hover = _mix_hex("#A8ACB4" if is_light else "#525252", acc, 0.35)
    item_hover = _hex_to_rgba(acc, 24 if is_light else 28)
    item_sel_active = _hex_to_rgba(pbg, 165 if is_light else 150)
    item_sel_inactive = _hex_to_rgba(pbg, 95 if is_light else 88)
    tab_sel_wash = _hex_to_rgba(acc, 18)
    ver_col = _mix_hex(muted, acc, 0.45)
    thumb_col = "#4A4E57" if is_light else "#D0D0D0"
    scroll_h = "#B5B9C2" if is_light else "#484848"
    dis_box = "#DFE1E5" if is_light else "#212121"
    dis_bg = "#D6D8DD" if is_light else "#292929"
    dis_inp = "#ECEEF2" if is_light else "#1C1C1C"
    dis_bdr = "#C2C5CC" if is_light else "#333333"
    dis_txt = "#6E737D" if is_light else "#6E6E6E"
    dis_hdl = "#B0B4BC" if is_light else "#4D4D4D"
    live_chk_bg = _hex_to_rgba(pbg, 195)
    hdr_hov = _hex_to_rgba("#000000", 22) if is_light else _hex_to_rgba("#ffffff", 22)
    hdr_chk = _hex_to_rgba(acc, 48)
    hdr_capsule = "rgba(235, 236, 239, 225)" if is_light else "rgba(26, 26, 26, 205)"
    return f"""
QDialog {{
    background-color: {bg};
    color: {txt};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: {fp}px;
}}
QDialog#PiaoDaiMaxMainWindow, QDialog#PiaoDaiAnimLibraryWindow, QDialog#PiaoDaiLayerQueueWindow {{
    background-color: transparent;
}}
QLabel, QPushButton, QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QCheckBox, QTabBar::tab, QListWidget, QTreeWidget {{
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: {fp}px;
}}
QScrollArea, QWidget#scrollContent, QScrollArea > QWidget > QWidget {{
    background-color: {bg};
    border: none;
}}
QLabel#headerTitle {{
    color: {txt};
    font-size: {fp + 1}px;
    font-weight: 700;
    background: transparent;
}}
QLabel#headerVersion {{
    color: {ver_col};
    font-size: {sp}px;
    background: transparent;
}}
QFrame#sectionDivider {{
    background-color: {bdr};
    border: none;
    max-height: 1px;
    min-height: 1px;
}}
QGroupBox {{
    background-color: transparent;
    border: none;
    border-top: 1px solid {bdr};
    border-radius: 0px;
    margin-top: 11px;
    padding: 9px 2px 3px 2px;
    font-weight: 600;
    color: {muted};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 0px;
    padding: 0 6px 0 0;
    background-color: {bg};
    color: {muted};
}}
QPushButton {{
    background-color: {btn};
    border: 1px solid {bdr};
    border-radius: 3px;
    padding: 4px 9px;
    min-height: 20px;
    color: {txt};
}}
QPushButton:hover {{
    background-color: {btn_h};
    border-color: {bdr_hover};
}}
QPushButton:pressed {{
    background-color: {inp};
}}
QPushButton#headerIconBtn, QPushButton#ghostBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 2px 4px;
    color: {txt};
}}
QPushButton#headerIconBtn:hover, QPushButton#ghostBtn:hover {{
    background-color: {hdr_hov};
    border-color: {bdr};
}}
QPushButton#headerIconBtn:checked, QPushButton#ghostBtn:checked {{
    background-color: {hdr_chk};
    border-color: {acc};
    color: {txt};
}}
QPushButton#primaryBtn {{
    background-color: {pbg};
    border: 1px solid {pbdr};
    border-radius: 3px;
    font-weight: 600;
    color: #ffffff;
}}
QPushButton#primaryBtn:hover {{
    background-color: {acc};
    color: #ffffff;
}}
QPushButton#modePillBtn:checked {{
    background-color: {pbg};
    border: 1px solid {pbdr};
    font-weight: 600;
    color: #ffffff;
}}
QPushButton#modePillBtn:checked:hover {{
    background-color: {acc};
    color: #ffffff;
}}
QPushButton#liveToggle {{
    background-color: {btn};
    border: 1px solid {bdr};
    border-radius: 3px;
    color: {txt};
}}
QPushButton#liveToggle:hover {{
    background-color: {btn_h};
    border-color: {bdr_hover};
}}
QPushButton#liveToggle:checked {{
    background-color: {live_chk_bg};
    border: 1px solid {acc};
    font-weight: 600;
    color: #ffffff;
}}
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {bdr};
    top: -1px;
    background-color: {bg};
}}
QTabBar::tab {{
    background-color: transparent;
    color: {muted};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 6px 11px;
    margin-right: 2px;
}}
QTabBar::tab:hover {{
    color: {txt};
}}
QTabBar::tab:selected {{
    background-color: {tab_sel_wash};
    color: {txt};
    border-bottom: 2px solid {acc};
    font-weight: 600;
}}
QSplitter::handle {{
    background-color: {bdr};
    height: 3px;
    border-radius: 1px;
    margin: 2px 36px;
}}
QSplitter::handle:hover {{
    background-color: {acc};
}}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QListWidget, QTreeWidget {{
    background-color: {inp};
    border: 1px solid {bdr};
    border-radius: 2px;
    padding: 3px 6px;
    color: {txt};
    selection-background-color: {pbg};
    selection-color: #ffffff;
}}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{
    border-color: {acc};
}}
QComboBox QAbstractItemView, QMenu {{
    background-color: {inp};
    color: {txt};
    border: 1px solid {bdr};
    selection-background-color: {pbg};
    selection-color: #ffffff;
}}
QComboBox QAbstractItemView::item:selected {{
    background-color: {pbg};
    color: #ffffff;
}}
QListWidget::item, QTreeWidget::item {{
    padding: 2px 4px;
    border-radius: 2px;
    border: 1px solid transparent;
}}
QListWidget::item:hover, QTreeWidget::item:hover {{
    background-color: {item_hover};
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background-color: {item_sel_inactive};
    color: {txt};
    border: 1px solid {pbdr};
}}
QListWidget::item:selected:active, QTreeWidget::item:selected:active {{
    background-color: {item_sel_active};
    color: #ffffff;
    border: 1px solid {acc};
}}
QListWidget::item:selected:!active, QTreeWidget::item:selected:!active {{
    background-color: {item_sel_inactive};
    color: {txt};
    border: 1px solid {pbdr};
}}
QListWidget::item:focus, QTreeWidget::item:focus {{
    outline: none;
}}
QCheckBox {{
    color: {txt};
    spacing: 5px;
}}
QCheckBox::indicator, QListWidget::indicator, QTreeWidget::indicator {{
    width: 13px;
    height: 13px;
    border-radius: 2px;
    background-color: {inp};
    border: 1px solid {bdr_hover};
}}
QCheckBox::indicator:hover, QListWidget::indicator:hover, QTreeWidget::indicator:hover {{
    border-color: {acc};
}}
QCheckBox::indicator:checked, QListWidget::indicator:checked, QTreeWidget::indicator:checked {{
    background-color: {acc};
    border: 2px solid {inp};
}}
QCheckBox::indicator:disabled, QListWidget::indicator:disabled, QTreeWidget::indicator:disabled {{
    background-color: {dis_inp};
    border: 1px solid {dis_bdr};
}}
QCheckBox::indicator:checked:disabled, QListWidget::indicator:checked:disabled, QTreeWidget::indicator:checked:disabled {{
    background-color: {dis_hdl};
    border: 2px solid {dis_inp};
}}
QLabel {{
    color: {txt};
    background-color: transparent;
}}
QLabel#chainBanner {{
    background-color: {inp};
    border: 1px solid {bdr};
    border-left: 2px solid {acc};
    border-radius: 2px;
    padding: 3px 6px;
}}
QLabel#keysBanner {{
    background-color: {inp};
    border: 1px solid {bdr};
    border-radius: 2px;
    padding: 3px 6px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {inp};
    border: 1px solid {bdr};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {acc};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 10px;
    height: 14px;
    margin: -5px 0;
    border-radius: 2px;
    background: {thumb_col};
    border: 1.5px solid {acc};
}}
QSlider::handle:horizontal:hover {{
    background: #ffffff;
    border-color: {pbdr};
}}
QSlider::groove:vertical {{
    width: 4px;
    background: {inp};
    border: 1px solid {bdr};
    border-radius: 2px;
}}
QSlider::add-page:vertical {{
    background: {acc};
    border-radius: 2px;
}}
QSlider::sub-page:vertical {{
    background: {inp};
    border-radius: 2px;
}}
QSlider::handle:vertical {{
    width: 14px;
    height: 10px;
    margin: 0 -5px;
    border-radius: 2px;
    background: {thumb_col};
    border: 1.5px solid {acc};
}}
QSlider::handle:vertical:hover {{
    background: #ffffff;
    border-color: {pbdr};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background: {scroll_h};
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 7px;
    margin: 0px;
}}
QScrollBar::handle:horizontal {{
    background: {scroll_h};
    border-radius: 3px;
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QLabel#statusBar {{
    background-color: {inp};
    border: 1px solid {bdr};
    border-radius: 2px;
    padding: 4px 8px;
    color: {muted};
    font-size: {sp}px;
}}
QWidget#colSettingsBox:disabled {{
    background-color: {dis_box};
    border-radius: 2px;
}}
QGroupBox:disabled {{
    border-top: 1px solid {dis_bdr};
    color: {dis_txt};
    background-color: transparent;
}}
QGroupBox::title:disabled {{
    color: {dis_txt};
}}
QPushButton:disabled, QPushButton#primaryBtn:disabled, QPushButton#liveToggle:disabled {{
    background-color: {dis_bg};
    border: 1px solid {dis_bdr};
    color: {dis_txt};
    font-weight: normal;
}}
QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled, QListWidget:disabled, QTreeWidget:disabled {{
    background-color: {dis_inp};
    border: 1px solid {dis_bdr};
    color: {dis_txt};
}}
QCheckBox:disabled, QLabel:disabled {{
    color: {dis_txt};
}}
QSlider::groove:horizontal:disabled {{
    background: {dis_inp};
    border-color: {dis_bdr};
}}
QSlider::sub-page:horizontal:disabled {{
    background: {dis_hdl};
}}
QSlider::handle:horizontal:disabled {{
    background: {dis_hdl};
    border-color: {dis_bdr};
}}
QSlider::groove:vertical:disabled {{
    background: {dis_inp};
    border-color: {dis_bdr};
}}
QSlider::add-page:vertical:disabled {{
    background: {dis_hdl};
}}
QSlider::handle:vertical:disabled {{
    background: {dis_hdl};
    border-color: {dis_bdr};
}}
"""
