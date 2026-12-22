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
        "bg": "#151426", "panel": "#1d1c36", "input": "#100f1f", "btn": "#28274a",
        "btn_hover": "#353463", "border": "#3c3b6e", "text": "#ebe9fc", "muted": "#a19ec9",
        "accent": "#8b7cff", "primary_bg": "#5b4bd6", "primary_border": "#e879f9",
        "bg_img": "gemini.png",
    },
    "DeepSeek 肥鱼蓝": {
        "bg": "#101a2c", "panel": "#172540", "input": "#0c1422", "btn": "#203459",
        "btn_hover": "#2b4575", "border": "#2e4a7a", "text": "#e3eefc", "muted": "#8faad1",
        "accent": "#4d6bfe", "primary_bg": "#2b4dd4", "primary_border": "#60a5fa",
        "bg_img": "deepseek.png",
    },
    "GPT 白龙娘": {
        "bg": "#161824", "panel": "#1e2130", "input": "#10121c", "btn": "#2b2f45",
        "btn_hover": "#393e59", "border": "#414763", "text": "#eff2fa", "muted": "#9fa7bd",
        "accent": "#cbd5e1", "primary_bg": "#475569", "primary_border": "#ddd6fe",
        "bg_img": "gpt.png",
    },
    "Claude 圣女橙": {
        "bg": "#211915", "panel": "#2e231d", "input": "#191310", "btn": "#403028",
        "btn_hover": "#544035", "border": "#543f34", "text": "#f7efe8", "muted": "#c4afa0",
        "accent": "#d97757", "primary_bg": "#a65136", "primary_border": "#f3c69f",
        "bg_img": "claude.png",
    },
    "Kimi 月之暗面": {
        "bg": "#121521", "panel": "#1a1e30", "input": "#0d0f18", "btn": "#252b42",
        "btn_hover": "#323a59", "border": "#384163", "text": "#e9edf7", "muted": "#98a2bd",
        "accent": "#b8a9f5", "primary_bg": "#3d426b", "primary_border": "#e2e8f0",
        "bg_img": "kimi.png",
    },
    "Qwen 通义千问": {
        "bg": "#17162a", "panel": "#211f3d", "input": "#111020", "btn": "#2f2c54",
        "btn_hover": "#3e3a6e", "border": "#433e75", "text": "#edeafd", "muted": "#a8a1d1",
        "accent": "#7b68ee", "primary_bg": "#4e3ec2", "primary_border": "#66b2ff",
        "bg_img": "qwen.png",
    },
    "Seed 豆包": {
        "bg": "#131b2e", "panel": "#1b2640", "input": "#0e1524", "btn": "#263659",
        "btn_hover": "#334875", "border": "#374e7d", "text": "#e8f2fc", "muted": "#93afd6",
        "accent": "#38bdf8", "primary_bg": "#3b5bdb", "primary_border": "#a78bfa",
        "bg_img": "seed.png",
    },
    "Grok 暗金": {
        "bg": "#151317", "panel": "#1f1c22", "input": "#0f0e11", "btn": "#2e2933",
        "btn_hover": "#3d3644", "border": "#463e4d", "text": "#f5f0f7", "muted": "#aba0b3",
        "accent": "#eab308", "primary_bg": "#9a6b12", "primary_border": "#f87171",
        "bg_img": "grok.png",
    },
    "GLM 智谱狐娘": {
        "bg": "#131722", "panel": "#1b2130", "input": "#0e111a", "btn": "#273045",
        "btn_hover": "#34405c", "border": "#3a4766", "text": "#e8eef7", "muted": "#97a4bd",
        "accent": "#5b8cff", "primary_bg": "#3352b8", "primary_border": "#cbd5e1",
        "bg_img": "glm.png",
    },
    "MiniMax 蜜桃粉": {
        "bg": "#22161b", "panel": "#2f1e25", "input": "#1a1014", "btn": "#422a34",
        "btn_hover": "#573744", "border": "#593846", "text": "#faecf0", "muted": "#c9a3b0",
        "accent": "#fb7185", "primary_bg": "#be3a56", "primary_border": "#fde68a",
        "bg_img": "minimax.png",
    },
    "Mistral 炽红法师": {
        "bg": "#231514", "panel": "#301d1b", "input": "#1a0f0e", "btn": "#452926",
        "btn_hover": "#593632", "border": "#5c3834", "text": "#faeae6", "muted": "#c9a39b",
        "accent": "#f97316", "primary_bg": "#b93815", "primary_border": "#facc15",
        "bg_img": "mistral.png",
    },
    "Perplexity 翠绿法师": {
        "bg": "#0f2120", "panel": "#162e2d", "input": "#0b1817", "btn": "#1f403e",
        "btn_hover": "#295452", "border": "#2d5c59", "text": "#e4f5f3", "muted": "#8ebbb6",
        "accent": "#22c98a", "primary_bg": "#147d64", "primary_border": "#5eead4",
        "bg_img": "perplexity.png",
    },
    "Llama 羊驼白蓝": {
        "bg": "#151b26", "panel": "#1d2636", "input": "#0f141d", "btn": "#28354b",
        "btn_hover": "#344562", "border": "#3c5070", "text": "#f2f5fa", "muted": "#a3b2cc",
        "accent": "#5ea0ff", "primary_bg": "#2b60b8", "primary_border": "#f3eadc",
        "bg_img": "llama.png",
    },
    "文心 钴蓝": {
        "bg": "#10172b", "panel": "#172240", "input": "#0b1121", "btn": "#203059",
        "btn_hover": "#2b4075", "border": "#314985", "text": "#e9f0fc", "muted": "#96abdb",
        "accent": "#4b7bff", "primary_bg": "#2649c9", "primary_border": "#ef5372",
        "bg_img": "wenxin.png",
    },
    "JEV 绯红天平": {
        "bg": "#19121a", "panel": "#241a26", "input": "#120d13", "btn": "#352538",
        "btn_hover": "#47314b", "border": "#543a59", "text": "#f7edf5", "muted": "#bfa4ba",
        "accent": "#eb52a8", "primary_bg": "#a8246e", "primary_border": "#d5dde8",
        "bg_img": "jev.png",
    },
    "豆包 红围巾 (3D)": {
        "bg": "#1c1415", "panel": "#281d1e", "input": "#140f10", "btn": "#3a2a2c",
        "btn_hover": "#4d383a", "border": "#594043", "text": "#f8efee", "muted": "#c4a8a6",
        "accent": "#ef4444", "primary_bg": "#b91c1c", "primary_border": "#fca5a5",
        "bg_img": "doubao3d.png",
    },
    "深灰专业": {
        "bg": "#2b2f35", "panel": "#2f343b", "input": "#22262b", "btn": "#3a4049",
        "btn_hover": "#48505c", "border": "#3f454e", "text": "#dde2e8", "muted": "#9ba4ae",
        "accent": "#5bb8d9", "primary_bg": "#2d556b", "primary_border": "#59a8c9",
        "bg_img": None,
    },
    "浅色日间": {
        "bg": "#eef1f5", "panel": "#f8fafc", "input": "#ffffff", "btn": "#e2e8f0",
        "btn_hover": "#cbd5e1", "border": "#cbd5e1", "text": "#1e293b", "muted": "#64748b",
        "accent": "#0284c7", "primary_bg": "#0284c7", "primary_border": "#0369a1",
        "bg_img": None,
    },
}

_BG_PATH_CACHE = OrderedDict()
_BG_PIXMAP_CACHE = OrderedDict()
_BG_SCALED_PIXMAP_CACHE = OrderedDict()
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


def paint_themed_background(widget, theme_name=DEFAULT_THEME_NAME, bg_enabled=True, bg_opacity=0.34, custom_bg_path=""):
    """在主窗口/子窗口背景轻量绘制 AI 娘主题透明立绘或自定义壁纸（PySide2/PySide6 通用，零读盘零崩溃风险）。"""
    if widget is None:
        return
    tn = _normalize_theme_name(theme_name)
    tp = THEME_PRESETS.get(tn, THEME_PRESETS[DEFAULT_THEME_NAME])
    base_col = QtGui.QColor(tp["bg"])
    acc_col = QtGui.QColor(tp.get("accent", "#7c9cff"))
    hi_col = QtGui.QColor(tp.get("primary_border", tp.get("accent", "#a78bfa")))
    w = int(widget.width())
    h = int(widget.height())
    if w <= 2 or h <= 2:
        return
    p = QtGui.QPainter(widget)
    try:
        p.fillRect(0, 0, w, h, base_col)
        bg_path = resolve_theme_bg_path(tn, bg_enabled=bg_enabled, custom_bg_path=custom_bg_path)
        if not bg_path:
            return
        pm = _get_cached_bg_pixmap(bg_path)
        if pm is None or pm.width() <= 0 or pm.height() <= 0:
            return
        dpr = float(widget.devicePixelRatioF()) if hasattr(widget, "devicePixelRatioF") else 1.0
        op = max(0.05, min(0.70, float(bg_opacity)))

        if pm.hasAlphaChannel():
            glow = QtGui.QRadialGradient(float(w) * 0.72, float(h) * 0.42, float(max(w, h)) * 0.68)
            g0 = QtGui.QColor(acc_col)
            g0.setAlpha(int(min(90, round(op * 155))))
            g1 = QtGui.QColor(hi_col)
            g1.setAlpha(int(min(48, round(op * 85))))
            g2 = QtGui.QColor(base_col)
            g2.setAlpha(0)
            glow.setColorAt(0.0, g0)
            glow.setColorAt(0.48, g1)
            glow.setColorAt(1.0, g2)
            p.fillRect(0, 0, w, h, glow)

            scale = min((float(h) * 0.94) / float(pm.height()), (float(w) * 0.86) / float(pm.width()))
            sw_i = max(1, int(round(float(pm.width()) * scale)))
            sh_i = max(1, int(round(float(pm.height()) * scale)))
            scaled_pm = _get_scaled_bg_pixmap(bg_path, sw_i, sh_i, dpr=dpr)
            if scaled_pm is not None:
                dx = float(w) - float(sw_i) - max(4.0, float(w) * 0.02)
                dy = float(h) - float(sh_i) - 4.0
                p.setOpacity(op)
                p.drawPixmap(QtCore.QPointF(dx, dy), scaled_pm)
                p.setOpacity(1.0)

            grad_h = QtGui.QLinearGradient(0.0, 0.0, float(w) * 0.65, 0.0)
            c_left = QtGui.QColor(base_col)
            c_left.setAlpha(120)
            c_right = QtGui.QColor(base_col)
            c_right.setAlpha(0)
            grad_h.setColorAt(0.0, c_left)
            grad_h.setColorAt(1.0, c_right)
            p.fillRect(0, 0, w, h, grad_h)
        else:
            scale = max(float(w) / float(pm.width()), float(h) / float(pm.height()))
            sw_i = max(1, int(round(float(pm.width()) * scale)))
            sh_i = max(1, int(round(float(pm.height()) * scale)))
            scaled_pm = _get_scaled_bg_pixmap(bg_path, sw_i, sh_i, dpr=dpr)
            if scaled_pm is not None:
                dx = (float(w) - float(sw_i)) * 0.62
                dy = (float(h) - float(sh_i)) * 0.16
                p.setOpacity(op)
                p.drawPixmap(QtCore.QPointF(dx, dy), scaled_pm)
                p.setOpacity(1.0)

            grad_h = QtGui.QLinearGradient(0.0, 0.0, float(w), 0.0)
            c_left = QtGui.QColor(base_col)
            c_left.setAlpha(155)
            c_mid = QtGui.QColor(base_col)
            c_mid.setAlpha(35)
            c_right = QtGui.QColor(base_col)
            c_right.setAlpha(0)
            grad_h.setColorAt(0.0, c_left)
            grad_h.setColorAt(0.45, c_mid)
            grad_h.setColorAt(1.0, c_right)
            p.fillRect(0, 0, w, h, grad_h)

            grad_v = QtGui.QLinearGradient(0.0, float(h) * 0.62, 0.0, float(h))
            c_top = QtGui.QColor(base_col)
            c_top.setAlpha(0)
            c_bot = QtGui.QColor(base_col)
            c_bot.setAlpha(185)
            grad_v.setColorAt(0.0, c_top)
            grad_v.setColorAt(1.0, c_bot)
            p.fillRect(0, 0, w, h, grad_v)
    finally:
        p.end()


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
    dlg_bg = "transparent" if has_bg_img else bg
    scroll_bg = "transparent" if has_bg_img else bg
    pane_bg = _hex_to_rgba(panel, 212 if is_light else 178) if has_bg_img else panel
    grp_bg = _hex_to_rgba(panel, 175 if is_light else 128) if has_bg_img else "transparent"
    tab_bg = _hex_to_rgba(inp, 215 if is_light else 188) if has_bg_img else inp
    tab_sel_bg = _hex_to_rgba(panel, 228 if is_light else 208) if has_bg_img else panel
    btn_bg = _hex_to_rgba(btn, 228 if is_light else 214) if has_bg_img else btn
    inp_bg = _hex_to_rgba(inp, 232 if is_light else 212) if has_bg_img else inp
    bar_bg = _hex_to_rgba(inp, 226 if is_light else 210) if has_bg_img else inp
    dis_box = "#e2e5ea" if is_light else "#232427"
    dis_bg = "#dcdfe5" if is_light else "#2b2c30"
    dis_inp = "#eaedf1" if is_light else "#1f2023"
    dis_bdr = "#c8cdd5" if is_light else "#3c404a"
    dis_txt = "#949aa4" if is_light else "#828996"
    dis_hdl = "#b5bbc5" if is_light else "#5c6270"
    return f"""
QDialog {{
    background-color: {dlg_bg};
    color: {txt};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: {fp}px;
}}
QScrollArea, QWidget#scrollContent, QScrollArea > QWidget > QWidget {{
    background-color: {scroll_bg};
    border: none;
}}
QGroupBox {{
    background-color: {grp_bg};
    border: 1px solid {bdr};
    border-radius: 7px;
    margin-top: 12px;
    padding: 10px 9px 8px 9px;
    font-weight: bold;
    color: {txt};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}}
QPushButton {{
    background-color: {btn_bg};
    border: 1px solid {bdr};
    border-radius: 5px;
    padding: 5px 10px;
    min-height: 20px;
    color: {txt};
}}
QPushButton:hover {{
    background-color: {btn_h};
    border-color: {acc};
}}
QPushButton:pressed {{
    background-color: {pbg};
}}
QPushButton#primaryBtn {{
    background-color: {pbg};
    border: 1px solid {pbdr};
    font-weight: bold;
    color: #ffffff;
}}
QPushButton#primaryBtn:hover {{
    background-color: {acc};
    color: #ffffff;
}}
QPushButton#modePillBtn:checked {{
    background-color: {pbg};
    border: 1px solid {pbdr};
    font-weight: bold;
    color: #ffffff;
}}
QPushButton#modePillBtn:checked:hover {{
    background-color: {acc};
    color: #ffffff;
}}
QPushButton#liveToggle {{
    background-color: #2c4a3e;
    border: 1px solid #53a682;
    font-weight: bold;
    color: #ffffff;
}}
QPushButton#liveToggle:hover {{
    background-color: #355c4c;
}}
QPushButton#liveToggle:checked {{
    background-color: #8c3d2b;
    border: 1px solid #e07b62;
    color: #ffffff;
}}
QTabWidget::pane {{
    border: 1px solid {bdr};
    border-radius: 5px;
    top: -1px;
    background-color: {pane_bg};
}}
QTabBar::tab {{
    background-color: {tab_bg};
    color: {muted};
    border: 1px solid {bdr};
    padding: 6px 12px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    margin-right: 3px;
}}
QSplitter::handle {{
    background-color: {bdr};
    height: 5px;
    border-radius: 2px;
    margin: 2px 32px;
}}
QSplitter::handle:hover {{
    background-color: {acc};
}}
QTabBar::tab:selected {{
    background-color: {tab_sel_bg};
    color: {txt};
    border-bottom-color: {tab_sel_bg};
    font-weight: bold;
}}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QListWidget, QTreeWidget {{
    background-color: {inp_bg};
    border: 1px solid {bdr};
    border-radius: 4px;
    padding: 3px 6px;
    color: {txt};
    selection-background-color: {acc};
}}
QComboBox QAbstractItemView, QMenu {{
    background-color: {inp};
    color: {txt};
    border: 1px solid {bdr};
    selection-background-color: {pbg};
    selection-color: #ffffff;
}}
QCheckBox {{
    color: {txt};
    spacing: 5px;
}}
QLabel {{
    color: {txt};
    background-color: transparent;
}}
QLabel#chainBanner, QLabel#keysBanner {{
    background-color: {bar_bg};
    border: 1px solid {bdr};
    border-radius: 4px;
    padding: 3px 6px;
}}
QSlider::groove:horizontal {{
    height: 5px;
    background: {inp_bg};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    width: 13px;
    height: 13px;
    margin: -4px 0;
    border-radius: 6px;
    background: {acc};
}}
QLabel#statusBar {{
    background-color: {bar_bg};
    border: 1px solid {bdr};
    border-radius: 4px;
    padding: 5px 8px;
    color: {muted};
    font-size: {sp}px;
}}
QWidget#colSettingsBox:disabled {{
    background-color: {dis_box};
    border-radius: 7px;
}}
QGroupBox:disabled {{
    border: 1px solid {dis_bdr};
    color: {dis_txt};
    background-color: {dis_box};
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
}}
QSlider::handle:horizontal:disabled {{
    background: {dis_hdl};
}}
"""
