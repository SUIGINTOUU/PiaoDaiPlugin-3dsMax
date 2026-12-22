# -*- coding: utf-8 -*-
"""飘带插件 · 3ds Max 2022–2027 主面板 (v2.6.2)。"""

import json
import re
import os
import time
import zipfile
from datetime import datetime
from pathlib import Path
from pymxs import runtime as rt
import pymxs

from . import ENABLE_COLLISION, __edition__, __version__, native_bridge
from .qt_compat import QtCore, QtGui, QtWidgets, exec_dialog, exec_menu, get_max_main_window
from .max_rig_adapter import (
    ChainSession,
    apply_prs_world_rot_only,
    auto_pick_multi_chains,
    clear_biped_rot_keys_range,
    clear_prs_rot_keys_range,
    ensure_scene_redraw_enabled,
    get_matrix_components,
    get_node_rot_key_times,
    is_biped_node,
    is_valid_node,
    partition_selected_chains,
    safe_animate,
    safe_redraw_off,
    scan_chain_keyframe_numbers,
    scan_node_keyframe_numbers,
    unwrap_prs_euler_range,
)
from .math_core import m_mul
from .shape_solver import solve_chain_shape
from .wave_follow_solver import (
    blend_partial_solved_frames,
    build_bake_frame_list,
    compute_relative_wind_vector,
    compute_wave_deltas,
    select_keyframe_frames,
    solve_dynamic_follow,
    solve_spring_magic_coupled,
    solve_spring_magic_partial_continuation,
)
from .bk_tools import BKToolsWidget
from . import anim_layer_manager
from .live_preview import LivePreviewController
from . import pose_paste
from .widgets import (
    BendPadControl,
    ChainPreviewWidget,
    ColorSwatchButton,
    ColorWheelDialog,
    SpinSlider,
)

if ENABLE_COLLISION:
    from . import collision_solver


_ACTIVE_WINDOW = None
_PREFS_PATH = Path(__file__).resolve().parent / "user_prefs.json"

BASE_WIN_W = 528
BASE_WIN_H = 960

BUILTIN_FOLLOW_PRESETS = [
    ("标准飘带 (默认)", {
        "sm_spring": 0.35, "sm_xspring": 0.32, "sm_scale_motion": 1.00, "sm_subs": 2,
        "delay": 1.65, "weight": 0.85, "stiff": 0.48, "damp": 0.66,
        "tip": 1.32, "grav": 0.06, "stagger": 0.08, "ramp": 5.0, "end_ramp": 12.0,
        "z_amp": 0.92, "z_trans": 0.72,
        "spring": True, "loop": False, "root": False,
    }),
    ("丝绸长发 (柔顺大拖尾)", {
        "sm_spring": 0.20, "sm_xspring": 0.22, "sm_scale_motion": 1.15, "sm_subs": 3,
        "delay": 2.95, "weight": 0.94, "stiff": 0.28, "damp": 0.56,
        "tip": 1.68, "grav": 0.12, "stagger": 0.20, "ramp": 6.0, "end_ramp": 14.0,
        "z_amp": 1.12, "z_trans": 0.55,
        "spring": True, "loop": False, "root": False,
    }),
    ("硬质饰带 / 盔甲挂件", {
        "sm_spring": 0.62, "sm_xspring": 0.65, "sm_scale_motion": 0.80, "sm_subs": 2,
        "delay": 0.75, "weight": 0.62, "stiff": 0.78, "damp": 0.84,
        "tip": 1.06, "grav": 0.26, "stagger": 0.0, "ramp": 3.0, "end_ramp": 8.0,
        "z_amp": 0.58, "z_trans": 0.82,
        "spring": True, "loop": False, "root": False,
    }),
    ("水下 / 失重飘浮", {
        "sm_spring": 0.14, "sm_xspring": 0.18, "sm_scale_motion": 1.25, "sm_subs": 2,
        "delay": 4.20, "weight": 0.95, "stiff": 0.20, "damp": 0.85,
        "tip": 1.78, "grav": -0.28, "stagger": 0.30, "ramp": 7.0, "end_ramp": 16.0,
        "z_amp": 1.25, "z_trans": 0.42,
        "spring": False, "loop": False, "root": False,
    }),
    ("走跑循环 (无缝衔接)", {
        "sm_spring": 0.36, "sm_xspring": 0.35, "sm_scale_motion": 0.95, "sm_subs": 2,
        "delay": 1.85, "weight": 0.82, "stiff": 0.52, "damp": 0.68,
        "tip": 1.36, "grav": 0.10, "stagger": 0.14, "ramp": 4.0, "end_ramp": 10.0,
        "z_amp": 0.85, "z_trans": 0.65,
        "spring": True, "loop": True, "root": False,
    }),
    ("战斗挥砍 (跟手利落)", {
        "sm_spring": 0.48, "sm_xspring": 0.45, "sm_scale_motion": 1.05, "sm_subs": 3,
        "delay": 1.10, "weight": 0.84, "stiff": 0.68, "damp": 0.76,
        "tip": 1.26, "grav": 0.04, "stagger": 0.10, "ramp": 3.0, "end_ramp": 8.0,
        "z_amp": 0.88, "z_trans": 0.78,
        "spring": True, "loop": False, "root": False,
    }),
    ("受击 / 落地反冲", {
        "sm_spring": 0.26, "sm_xspring": 0.28, "sm_scale_motion": 1.20, "sm_subs": 3,
        "delay": 2.25, "weight": 0.92, "stiff": 0.42, "damp": 0.52,
        "tip": 1.56, "grav": 0.16, "stagger": 0.16, "ramp": 4.0, "end_ramp": 12.0,
        "z_amp": 1.05, "z_trans": 0.68,
        "spring": True, "loop": False, "root": False,
    }),
    ("裙摆防穿 (贴身稳重)", {
        "sm_spring": 0.44, "sm_xspring": 0.50, "sm_scale_motion": 0.85, "sm_subs": 3,
        "delay": 1.25, "weight": 0.72, "stiff": 0.62, "damp": 0.80,
        "tip": 1.14, "grav": 0.24, "stagger": 0.06, "ramp": 4.0, "end_ramp": 10.0,
        "z_amp": 0.62, "z_trans": 0.74,
        "spring": True, "loop": False, "root": False,
    }),
    ("呼吸待机 (轻柔微动)", {
        "sm_spring": 0.30, "sm_xspring": 0.40, "sm_scale_motion": 0.75, "sm_subs": 2,
        "delay": 2.10, "weight": 0.50, "stiff": 0.50, "damp": 0.78,
        "tip": 1.12, "grav": 0.08, "stagger": 0.10, "ramp": 6.0, "end_ramp": 14.0,
        "z_amp": 0.78, "z_trans": 0.50,
        "spring": True, "loop": True, "root": False,
    }),
]


HELP_HTML_ZH_BASE = """
<h2 style="color:#7dd3f5; margin-bottom:4px;">飘带插件 v2.6.2 · 上手指南</h2>
<p style="color:#aeb8c4;">支持 3ds Max 2022 ~ 2027，普通 Bone、FK 控制器和 Biped (CS) 骨骼都能直接用。</p>
<hr/>

<h3 style="color:#f5c26b;">一、三步出效果</h3>
<ol>
  <li><b>选骨骼链</b>：在视口里选一条或多条飘带的第一节根骨，点<b>「自动拾取子链」</b>就会把整串子骨一起抓进来。</li>
  <li><b>开实时预览</b>：点<b>「▶ 开启实时预览」</b>，直接播放时间轴或拖角色身体，飘带会边拖边动；按住底栏<b>「原画」</b>可随时对比未加飘带前的原姿态。</li>
  <li><b>烘焙交付</b>：调顺眼了点<b>「烘焙惯性跟随到骨骼」</b>即可把旋转写进关键帧（绝不打乱位置和缩放轨道）。</li>
</ol>

<h3 style="color:#f5c26b;">二、常用页签说明</h3>
<ul>
  <li><b>跟随 (Follow)</b>：默认用原版手感 SpringMagic 子帧追踪，调<b>跟随硬度</b>和<b>首节摆幅</b>就能出大部分效果；动作特别快时把<b>子帧细分 (Subs)</b> 调到 2~4，弧线更圆顺。走跑循环直接勾<b>「无缝循环」</b>；需要微风可展开<b>「进阶微调」</b>调风力和风向。</li>
  <li><b>多层衣摆队列</b>：做道袍、汉服等里外多层分片裙摆时，可点跟随页底部<b>「多层衣摆队列 ↗」</b>打开平级独立窗口（最小化或关闭主面板均不受影响），按里→中→外存好各层，点一次由里到外依次烘焙，外层会自动避开刚烘好的里层蒙皮模型。</li>
  <li><b>造型 (Shape)</b>：拖圆盘可以快速拗出 C 弯/S 弯，拖圆盘左侧竖条只调前后、底边横条只调左右，上面框里可以直接敲度数。</li>
  <li><b>波浪 (Wave)</b>：做风吹起伏循环，支持首帧渐入、中间手 K 对齐和多链错开。</li>
  <li><b>曲线精修（独立页签）</b>：针对烘焙后满帧或稀疏曲线（Bone/FK 与 Biped 通用），提供 ① 总幅度 + X/Y/Z 三轴独立旋转倍率 (默认 1.0，支持压平/放大/反向) + 末梢递进 + 3D 平滑去抖（默认父骨骼局部空间，角色转身不甩炸）；② 整段重采样错帧（整体偏移 + 逐节阶梯 + 循环卷绕）；③ 默认「保原帧」三选一模式（保原帧 / 自动抽帧 / 逐帧）+ 红X/绿Y/蓝Z 色标 + ◄ ► 推拉错帧；完整接入底栏「实时预览」与「原画」对比，全面兼容 CS (Biped) 共用轨道脊椎与普通 Bone/FK。</li>
  <li><b>动作与姿态库（顶栏「库」或独立工具栏「飘带动作库」）</b>：完全脱离主面板运行的 Studio Library 风格窗口，支持目录树、卡片尺寸调节、右键移动/复制到目录、Anim 悬停搓帧与质心镜像。</li>
</ul>
"""

HELP_HTML_ZH_COLLISION = """
<h3 style="color:#f5c26b;">三、防穿模（局部蒙皮 / 贴身不炸开 / 所见即所得力场）</h3>
<ul>
  <li><b>从骨骼抓蒙皮</b>：在碰撞页选中 CS 大腿/小腿或里裙骨骼，点<b>「+ 从骨骼抓蒙皮」</b>，即使角色模型被冻结，也能自动只截取这些骨骼驱动的局部皮肤面片当作精确变形碰撞体。</li>
  <li><b>全 7 种代理体 + 容纳与独立边距</b>：支持球、胶囊、锥台胶囊、椭球、盒体 (OBB)、容纳套筒与单向挡板；每条碰撞体均可独立切换<b>「内凹容纳」</b>（紫色示意壳，把飘带锁在套筒/腔体内部）与<b>「独立边距」</b>。</li>
  <li><b>紧贴初始不炸开</b>：默认勾选，第 0 帧本来就紧贴身体的裙子/衣袖不会猛地鼓包炸开，但腿踢过来时照样零穿模挡住。</li>
  <li><b>所见即所得边距壳</b>：半透明壳画到哪，碰撞力场就只作用到哪（壳外零隐形推力）；调大<b>「软缓冲」</b>是在壳内提前柔和滑开。</li>
  <li><b>双链中间不穿帮</b>：点<b>「拾取飘带模型 (Skin)」</b>（冻结时选着骨骼也能自动反查），两条骨链中间的布面会一起算避让；勾<b>「显布面点」</b>可直观检查采样点。</li>
  <li><b>拖地道袍 / 汉服</b>：勾上<b>「地面防穿」</b>后会展开<b>下蹲自动外铺</b>、<b>拖地摩擦</b>和<b>分层抬高</b>，蹲下不内折、走路顺滑拖地、多层落地不叠穿。</li>
</ul>
"""

HELP_HTML_ZH_TIPS = """
<h3 style="color:#f5c26b;">小技巧</h3>
<ul>
  <li>鼠标停在任何按钮或滑块上都有白话说明；<b>双击滑块名字</b>恢复默认；<b>双击圆盘或边条</b>直接归零。</li>
  <li>碰撞体列表、多层衣摆队列以及动作库的目录树/卡片全部支持 <b>Ctrl / Shift 多选</b>、<b>Delete 批量删除</b>与右键批量操作。</li>
  <li><b>「无缝循环」</b>可与底栏<b>「仅首尾 / 趋近K帧」</b>同时开启，多层衣摆队列窗内也支持镜头级一键覆盖。</li>
  <li>顶栏<b>「字」</b>可调文字大小，<b>「设」</b>可切换 16 套 AI 娘主题立绘背景（另含 2 套纯色主题）、调节可见度或自选背景图，窗口和分界线拖完会自动记住。</li>
  <li>想做非破坏修改，可以点顶栏<b>「层」</b>展开骨骼动画层新建一层再烘焙，不满意随时删层或回 Base 层对比。</li>
</ul>
"""


class HelpManualDialog(QtWidgets.QDialog):
    """内置功能说明弹窗。"""

    def __init__(self, has_collision=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("飘带插件 · 功能说明")
        self.resize(510, 540)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)

        viewer = QtWidgets.QTextBrowser()
        viewer.setOpenExternalLinks(False)
        viewer.setStyleSheet(
            "QTextBrowser { background-color: #202429; color: #dde3ea; border: 1px solid #3f454e; "
            "border-radius: 6px; padding: 10px; line-height: 1.5; }"
        )
        html = HELP_HTML_ZH_BASE + (HELP_HTML_ZH_COLLISION if has_collision else "") + HELP_HTML_ZH_TIPS
        viewer.setHtml(html)
        lay.addWidget(viewer, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QtWidgets.QPushButton("关闭")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.setMinimumWidth(72)
        btn_ok.setToolTip("关闭当前功能上手指南窗口，返回主面板继续操作。")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)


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

_BG_PIXMAP_CACHE = {}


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


def resolve_theme_bg_path(theme_name=DEFAULT_THEME_NAME, bg_enabled=True, custom_bg_path=""):
    if not bg_enabled:
        return None
    cp = str(custom_bg_path or "").strip()
    if cp:
        try:
            p = Path(cp)
            if p.is_file():
                return str(p)
        except Exception:
            pass
    tn = _normalize_theme_name(theme_name)
    fname = THEME_PRESETS.get(tn, {}).get("bg_img")
    if not fname:
        return None
    cand = Path(__file__).resolve().parent / "themes" / str(fname)
    return str(cand) if cand.is_file() else None


def _get_cached_bg_pixmap(path_str):
    if not path_str:
        return None
    try:
        st = os.stat(path_str)
        sig = (path_str, int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None
    cached = _BG_PIXMAP_CACHE.get(sig)
    if cached is not None:
        return cached
    pm = QtGui.QPixmap(path_str)
    if pm.isNull():
        return None
    if len(_BG_PIXMAP_CACHE) >= 16:
        _BG_PIXMAP_CACHE.clear()
    _BG_PIXMAP_CACHE[sig] = pm
    return pm


def paint_themed_background(widget, theme_name=DEFAULT_THEME_NAME, bg_enabled=True, bg_opacity=0.34, custom_bg_path=""):
    """在主窗口/子窗口背景轻量绘制 AI 娘主题透明立绘或自定义壁纸（PySide2/PySide6 通用，零样式重载崩溃风险）。"""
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
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        op = max(0.05, min(0.70, float(bg_opacity)))

        if pm.hasAlphaChannel():
            # 透明通道官方全身立绘：先铺一层柔和的主题印象色光晕渐变，再靠右下完整等比绘制角色（头脚俱全不裁头）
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
            sw = float(pm.width()) * scale
            sh = float(pm.height()) * scale
            dx = float(w) - sw - max(4.0, float(w) * 0.02)
            dy = float(h) - sh - 4.0
            p.setOpacity(op)
            p.drawPixmap(QtCore.QRectF(dx, dy, sw, sh), pm, QtCore.QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
            p.setOpacity(1.0)

            # 轻量左侧与底部文字护眼暗角
            grad_h = QtGui.QLinearGradient(0.0, 0.0, float(w) * 0.65, 0.0)
            c_left = QtGui.QColor(base_col)
            c_left.setAlpha(120)
            c_right = QtGui.QColor(base_col)
            c_right.setAlpha(0)
            grad_h.setColorAt(0.0, c_left)
            grad_h.setColorAt(1.0, c_right)
            p.fillRect(0, 0, w, h, grad_h)
        else:
            # 用户自定义整张壁纸：等比铺满 + 左侧与底部防干扰暗角
            scale = max(float(w) / float(pm.width()), float(h) / float(pm.height()))
            sw = float(pm.width()) * scale
            sh = float(pm.height()) * scale
            dx = (float(w) - sw) * 0.62
            dy = (float(h) - sh) * 0.16
            p.setOpacity(op)
            p.drawPixmap(QtCore.QRectF(dx, dy, sw, sh), pm, QtCore.QRectF(0.0, 0.0, float(pm.width()), float(pm.height())))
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


def _resolve_max_docs_theme_config_path():
    return _resolve_max_docs_preset_path().parent / "ui_theme_config.json"


def _load_theme_config_from_docs():
    path = _resolve_max_docs_theme_config_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                ct = data.get("custom_themes")
                if isinstance(ct, dict):
                    for k, v in ct.items():
                        if isinstance(v, dict) and "bg" in v and "accent" in v:
                            THEME_PRESETS[str(k)] = v
                return data
    except Exception:
        pass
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


def _save_theme_config_to_docs(cfg):
    path = _resolve_max_docs_theme_config_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(cfg)
        payload.setdefault("custom_themes", {})
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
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


def _load_user_prefs():
    try:
        if _PREFS_PATH.is_file():
            data = json.loads(_PREFS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    try:
        portable_path = _resolve_max_docs_preset_path().parent / "user_prefs_portable.json"
        if portable_path.is_file():
            data = json.loads(portable_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_user_prefs(data):
    try:
        _PREFS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _resolve_max_docs_preset_path():
    """定位当前 3ds Max 文档目录下的自定义预设 JSON 路径（重装插件不丢失）。"""
    docs_root = Path.home() / "Documents"
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        # CSIDL_PERSONAL = 5 (我的文档)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
            docs_root = Path(buf.value)
    except Exception:
        pass

    max_year = None
    try:
        from pymxs import runtime as rt
        ver_info = rt.maxVersion()
        # 3ds Max 2022=24000, 2023=25000, 2024=26000, 2025=27000, 2026=28000, 2027=29000
        major = int(ver_info[0]) if ver_info else 0
        if major >= 20000:
            max_year = 1998 + (major // 1000)
    except Exception:
        pass

    if max_year is not None:
        max_doc_dir = docs_root / f"3ds Max {max_year}"
        if max_doc_dir.is_dir():
            return max_doc_dir / "PiaoDaiPlugin" / "follow_presets.json"

    # 若未检测到对应年份目录，查找已存在的 3ds Max <年份> 文档目录，否则落在 Documents\PiaoDaiPlugin
    if docs_root.is_dir():
        existing_max_dirs = sorted(
            [p for p in docs_root.iterdir() if p.is_dir() and p.name.startswith("3ds Max ")],
            key=lambda p: p.name,
            reverse=True,
        )
        if existing_max_dirs:
            return existing_max_dirs[0] / "PiaoDaiPlugin" / "follow_presets.json"

    return docs_root / "PiaoDaiPlugin" / "follow_presets.json"


def _load_custom_presets_from_docs(legacy_prefs=None):
    target = _resolve_max_docs_preset_path()
    presets = {}
    try:
        if target.is_file():
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                if isinstance(raw.get("presets"), dict):
                    presets = dict(raw["presets"])
                else:
                    presets = {k: v for k, v in raw.items() if isinstance(v, dict)}
    except Exception:
        pass

    # 兼容迁移旧版 user_prefs.json 中的自定义预设
    if isinstance(legacy_prefs, dict):
        old_p = legacy_prefs.get("custom_follow_presets")
        if isinstance(old_p, dict) and old_p:
            merged = dict(old_p)
            merged.update(presets)
            if merged != presets:
                presets = merged
                _save_custom_presets_to_docs(presets)

    return presets


def _save_custom_presets_to_docs(presets):
    target = _resolve_max_docs_preset_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 1,
            "presets": dict(presets or {}),
        }
        target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception:
        return False


def _resolve_max_docs_layer_queues_path():
    """定位当前 3ds Max 文档目录下的多层衣摆队列方案 JSON 路径（跨镜头、跨重装持久保留）。"""
    return _resolve_max_docs_preset_path().parent / "layer_queues.json"


def _load_layer_queue_plans_from_docs():
    target = _resolve_max_docs_layer_queues_path()
    try:
        if target.is_file():
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items() if isinstance(v, list)}
    except Exception:
        pass
    return {}


def _save_layer_queue_plans_to_docs(plans_dict):
    target = _resolve_max_docs_layer_queues_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(plans_dict, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception:
        return False


def _resolve_max_docs_pose_slots_path():
    return _resolve_max_docs_preset_path().parent / "pose_slots.json"


def _resolve_max_docs_pose_thumbs_dir():
    return _resolve_max_docs_preset_path().parent / "pose_thumbs"



def _index_to_slot_label(idx):
    n = int(idx)
    if n < 0:
        n = 0
    chars = []
    while True:
        chars.append(chr(ord("A") + (n % 26)))
        n = (n // 26) - 1
        if n < 0:
            break
    return "".join(reversed(chars))


def _next_incremental_slot_id(slots):
    used = set()
    for k, v in (slots or {}).items():
        if v and isinstance(v, dict) and v.get("items"):
            used.add(str(k))
    i = 0
    while True:
        cand = _index_to_slot_label(i)
        if cand not in used:
            return cand
        i += 1


def _ser_item_list(raw_items):
    ser = []
    for it in (raw_items or []):
        if not isinstance(it, dict):
            continue
        ser.append({
            "name": str(it.get("name", "")),
            "handle": it.get("handle"),
            "is_biped": bool(it.get("is_biped", False)),
            "world_rot": [list(r) for r in (it.get("world_rot") or [])],
            "world_pos": list(it.get("world_pos") or (0.0, 0.0, 0.0)),
            "world_scale": list(it.get("world_scale") or (1.0, 1.0, 1.0)),
            "local_rot": [list(r) for r in (it.get("local_rot") or [])],
            "local_pos": list(it.get("local_pos") or (0.0, 0.0, 0.0)),
            "bip_quat": None,
        })
    return ser


def _deser_item_list(raw_items):
    items = []
    for it in (raw_items or []):
        if not isinstance(it, dict):
            continue
        w_rot = tuple(tuple(float(v) for v in row) for row in (it.get("world_rot") or ()))
        l_rot = tuple(tuple(float(v) for v in row) for row in (it.get("local_rot") or ()))
        w_pos = tuple(float(v) for v in (it.get("world_pos") or (0.0, 0.0, 0.0)))[:3]
        w_sc = tuple(float(v) for v in (it.get("world_scale") or (1.0, 1.0, 1.0)))[:3]
        l_pos = tuple(float(v) for v in (it.get("local_pos") or (0.0, 0.0, 0.0)))[:3]
        if len(w_rot) == 3 and len(l_rot) == 3:
            items.append({
                "name": str(it.get("name", "")),
                "handle": it.get("handle"),
                "is_biped": bool(it.get("is_biped", False)),
                "world_rot": w_rot,
                "world_pos": w_pos,
                "world_scale": w_sc,
                "local_rot": l_rot,
                "local_pos": l_pos,
                "bip_quat": None,
            })
    return items


def _serialize_single_snap(snap):
    if not snap or not isinstance(snap, dict):
        return None
    ser_items = _ser_item_list(snap.get("items"))
    if not ser_items:
        return None
    kind = str(snap.get("kind") or ("anim" if (snap.get("frames") or snap.get("tracks")) else "pose"))
    out = {
        "kind": kind,
        "frame": int(snap.get("frame", 0)),
        "count": len(ser_items),
        "items": ser_items,
    }
    if kind == "anim":
        k_mode = str(snap.get("key_mode") or ("original" if snap.get("tracks") else "frame"))
        out["key_mode"] = k_mode
        out["start_frame"] = float(snap.get("start_frame", out["frame"]))
        out["end_frame"] = float(snap.get("end_frame", out["frame"]))
        out["step"] = float(snap.get("step", 1.0))
        if k_mode == "original" and isinstance(snap.get("tracks"), list):
            ser_tracks = []
            tot_k = 0
            for tr in snap["tracks"]:
                if not isinstance(tr, dict):
                    continue
                s_keys = []
                for ke in (tr.get("keys") or []):
                    if not isinstance(ke, dict):
                        continue
                    s_list = _ser_item_list([ke])
                    if s_list:
                        sk = s_list[0]
                        sk["offset"] = float(ke.get("offset", 0.0))
                        if isinstance(ke.get("tangents"), dict) and ke["tangents"]:
                            sk["tangents"] = {str(tk): [str(tv[0]), str(tv[1])] for tk, tv in ke["tangents"].items() if isinstance(tv, (list, tuple)) and len(tv) == 2}
                        s_keys.append(sk)
                        tot_k += 1
                if s_keys:
                    ser_tracks.append({
                        "name": str(tr.get("name", "")),
                        "handle": tr.get("handle"),
                        "is_biped": bool(tr.get("is_biped", False)),
                        "keys": s_keys,
                    })
            if ser_tracks:
                out["tracks"] = ser_tracks
                out["frame_count"] = int(snap.get("frame_count", len(ser_tracks)))
                out["total_keys"] = tot_k
        elif isinstance(snap.get("frames"), list):
            ser_frames = []
            for fe in snap["frames"]:
                if isinstance(fe, dict):
                    fi = _ser_item_list(fe.get("items"))
                    if fi:
                        ser_frames.append({"offset": float(fe.get("offset", 0.0)), "items": fi})
            if ser_frames:
                out["frames"] = ser_frames
                out["frame_count"] = len(ser_frames)
    if "label" in snap:
        out["label"] = str(snap.get("label", ""))
    if "timestamp" in snap:
        out["timestamp"] = str(snap.get("timestamp", ""))
    if snap.get("thumb_file"):
        out["thumb_file"] = str(snap.get("thumb_file"))
    return out


def _deserialize_single_snap(snap):
    if not isinstance(snap, dict):
        return None
    items = _deser_item_list(snap.get("items"))
    if not items:
        return None
    kind = str(snap.get("kind") or ("anim" if (snap.get("frames") or snap.get("tracks")) else "pose"))
    out = {
        "kind": kind,
        "frame": int(snap.get("frame", 0)),
        "count": len(items),
        "items": items,
    }
    if kind == "anim":
        k_mode = str(snap.get("key_mode") or ("original" if snap.get("tracks") else "frame"))
        out["key_mode"] = k_mode
        out["start_frame"] = float(snap.get("start_frame", out["frame"]))
        out["end_frame"] = float(snap.get("end_frame", out["frame"]))
        out["step"] = float(snap.get("step", 1.0))
        if k_mode == "original" and isinstance(snap.get("tracks"), list):
            deser_tracks = []
            tot_k = 0
            for tr in snap["tracks"]:
                if not isinstance(tr, dict):
                    continue
                d_keys = []
                for ke in (tr.get("keys") or []):
                    if not isinstance(ke, dict):
                        continue
                    d_list = _deser_item_list([ke])
                    if d_list:
                        dk = d_list[0]
                        dk["offset"] = float(ke.get("offset", 0.0))
                        if isinstance(ke.get("tangents"), dict) and ke["tangents"]:
                            dk["tangents"] = {str(tk): (str(tv[0]), str(tv[1])) for tk, tv in ke["tangents"].items() if isinstance(tv, (list, tuple)) and len(tv) == 2}
                        d_keys.append(dk)
                        tot_k += 1
                if d_keys:
                    deser_tracks.append({
                        "name": str(tr.get("name", "")),
                        "handle": tr.get("handle"),
                        "is_biped": bool(tr.get("is_biped", False)),
                        "keys": d_keys,
                    })
            if deser_tracks:
                out["tracks"] = deser_tracks
                out["frame_count"] = int(snap.get("frame_count", len(deser_tracks)))
                out["total_keys"] = tot_k
            else:
                out["kind"] = "pose"
        elif isinstance(snap.get("frames"), list):
            deser_frames = []
            for fe in snap["frames"]:
                if isinstance(fe, dict):
                    fi = _deser_item_list(fe.get("items"))
                    if fi:
                        deser_frames.append({"offset": float(fe.get("offset", 0.0)), "items": fi})
            if deser_frames:
                out["frames"] = deser_frames
                out["frame_count"] = len(deser_frames)
            else:
                out["kind"] = "pose"
        else:
            out["kind"] = "pose"
    if "label" in snap:
        out["label"] = str(snap.get("label", ""))
    if "timestamp" in snap:
        out["timestamp"] = str(snap.get("timestamp", ""))
    if snap.get("thumb_file"):
        _raw_tf = str(snap.get("thumb_file")).strip()
        if (
            _raw_tf
            and "/" not in _raw_tf and "\\" not in _raw_tf and ".." not in _raw_tf and ":" not in _raw_tf
            and "\x00" not in _raw_tf
            and not any(ch in _raw_tf for ch in ('*', '?', '"', '<', '>', '|'))
            and not any(ord(ch) < 32 for ch in _raw_tf)
            and Path(_raw_tf).name == _raw_tf
            and _raw_tf not in (".", "..")
        ):
            out["thumb_file"] = _raw_tf
    return out


def _serialize_pose_slots(slots):
    out = {}
    for sid, snap in (slots or {}).items():
        s = _serialize_single_snap(snap)
        if s is not None:
            out[str(sid)] = s
    return out


def _serialize_slot_snapshots(slot_snapshots):
    out = {}
    for sid, snap_list in (slot_snapshots or {}).items():
        if not isinstance(snap_list, list):
            continue
        ser_list = []
        for s in snap_list:
            ss = _serialize_single_snap(s)
            if ss is not None:
                ser_list.append(ss)
        out[str(sid)] = ser_list
    return out


def _deserialize_pose_slots(raw_data):
    base = {}
    if not isinstance(raw_data, dict):
        return base
    raw_slots = raw_data.get("slots") if isinstance(raw_data.get("slots"), dict) else raw_data
    for sid, snap in raw_slots.items():
        d = _deserialize_single_snap(snap)
        if d is not None:
            base[str(sid)] = d
    return base


def _deserialize_slot_snapshots(raw_data):
    out = {}
    if not isinstance(raw_data, dict):
        return out
    raw_snaps = raw_data.get("slot_snapshots")
    if not isinstance(raw_snaps, dict):
        return out
    for sid, snap_list in raw_snaps.items():
        if not isinstance(snap_list, list):
            continue
        items = []
        for s in snap_list:
            d = _deserialize_single_snap(s)
            if d is not None:
                items.append(d)
        out[str(sid)] = items
    return out


def _get_pose_slots_file_sig():
    path = _resolve_max_docs_pose_slots_path()
    try:
        if path.is_file():
            st = path.stat()
            return (int(st.st_mtime_ns), int(st.st_size))
    except Exception:
        pass
    return None


def _load_pose_slots_and_snapshots_from_docs():
    path = _resolve_max_docs_pose_slots_path()
    try:
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            return _deserialize_pose_slots(data), _deserialize_slot_snapshots(data)
    except Exception:
        pass
    return {}, {}


def _save_pose_slots_to_docs(slots, slot_snapshots=None):
    path = _resolve_max_docs_pose_slots_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 2,
            "slots": _serialize_pose_slots(slots),
            "slot_snapshots": _serialize_slot_snapshots(slot_snapshots or {}),
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return True
    except Exception:
        return False


class PiaoDaiMaxWindow(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent or get_max_main_window())
        self.setObjectName("PiaoDaiMaxMainWindow")
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.WindowMinimizeButtonHint)
        self.setMinimumSize(510, 520)

        prefs = _load_user_prefs()
        self._theme_cfg = _load_theme_config_from_docs()
        self._theme_name = _normalize_theme_name(self._theme_cfg.get("theme", DEFAULT_THEME_NAME))
        self._custom_accent = str(self._theme_cfg.get("custom_accent", "") or "")
        self._font_px = max(10, min(16, int(self._theme_cfg.get("font_px", 12))))
        self._bg_enabled = bool(self._theme_cfg.get("bg_enabled", True))
        try:
            self._bg_opacity = max(0.05, min(0.70, float(self._theme_cfg.get("bg_opacity", 0.34))))
        except Exception:
            self._bg_opacity = 0.34
        self._custom_bg_path = str(self._theme_cfg.get("custom_bg_path", "") or "")
        self._live_ribbon_width = 4.0
        self._wind_arrow_color = tuple(prefs.get("wind_arrow_color", (90, 230, 255)))[:3]
        self._rel_wind_arrow_color = (64, 240, 175)
        self._wind_arrow_width = max(0.05, min(20.0, float(prefs.get("wind_arrow_width", 2.0))))
        self._wind_arrow_visible = bool(prefs.get("wind_arrow_visible", True))
        self._pose_guides = {}
        self._layer_queue_dlg = None
        self._anim_lib_dlg = None
        self._block_sel_col_prop = False
        self._win_size_cfg = self._theme_cfg.get("win_size", [540, 940])
        self._main_splitter_sizes = self._theme_cfg.get("main_splitter", [190, 560])
        self._shape_splitter_sizes = self._theme_cfg.get("shape_splitter", [215, 290])
        self._cached_cols_by_frame = None
        self._cached_cols_key = None
        self._cached_cols_by_handle = {}
        self._cloth_mesh_node = None
        self._cloth_mesh_nodes = []
        self._cloth_mesh_info = None
        self._layer_queue = []
        self._layer_queue_plans = _load_layer_queue_plans_from_docs()
        self._lq_layer_gap = max(0.0, min(5.0, float(prefs.get("lq_layer_gap", 0.15))))
        _lo_raw = str(prefs.get("lq_loop_override", "layer") or "layer")
        self._lq_loop_override = _lo_raw if _lo_raw in ("layer", "on", "off") else "layer"
        _ao_raw = str(prefs.get("lq_align_override", "layer") or "layer")
        self._lq_align_override = _ao_raw if _ao_raw in ("layer", "free", "guide_keys", "pin_ends") else "layer"
        self._last_hit_jump_idx = -1
        self._last_recompute_ms = 0.0
        self._last_follow_hit_frames = set()

        self.session = None
        self.live = LivePreviewController()
        self.live.ribbon_color = tuple(prefs.get("ribbon_color", (40, 200, 255)))[:3]
        self.live.ribbon_opacity = float(prefs.get("ribbon_opacity", 55))
        default_col_rgb = tuple(prefs.get("default_collider_color", collision_solver.DEFAULT_COLLIDER_COLOR))[:3]
        default_mar_rgb = tuple(prefs.get("default_margin_color", (70, 215, 255)))[:3]
        self._default_collider_color = default_col_rgb
        self._default_margin_color = default_mar_rgb
        self._collider_color = tuple(prefs.get("collider_color", default_col_rgb))[:3]
        self._collider_opacity = int(max(5, min(100, int(prefs.get("collider_opacity", 50)))))
        self._collider_wire_box = bool(prefs.get("collider_wire_box", False))
        self._margin_color = tuple(prefs.get("margin_color", default_mar_rgb))[:3]
        self._margin_opacity = int(max(5, min(100, int(prefs.get("margin_opacity", 35)))))
        self._margin_wire_box = bool(prefs.get("margin_wire_box", False))

        self._custom_presets = _load_custom_presets_from_docs(legacy_prefs=prefs)
        self._cached_mid_keys = []

        self.collider_nodes = []
        self._collider_entries = []
        self._last_synced_col_ids = []
        self._submesh_cid_seq = 0
        self._collider_item_cfg = {}
        self._pose_slots, self._pose_slot_snapshots = _load_pose_slots_and_snapshots_from_docs()
        self._pose_file_sig = _get_pose_slots_file_sig()
        self._al_cb_registered = False
        self._vis_safety_cb_registered = False
        self._al_scene_ids = []
        self._live_source_tab = 2
        self._last_esc_poll_ts = 0.0
        self._undo_stack = []
        self._redo_stack = []
        self._max_history = 40
        self._in_history_restore = False
        self._drag_start_state = None
        self._is_dragging_param = False
        self._bake_cancel_requested = False
        self._esc_press_ts = None
        self._dragging_undo_active = False
        self._block_live = False
        self._block_opacity = False
        self._select_pick_mode = False
        self._in_auto_select = False
        self._sel_cb_registered = False

        self._live_recompute_timer = QtCore.QTimer(self)
        self._live_recompute_timer.setSingleShot(True)
        self._live_recompute_timer.setInterval(30)
        self._live_recompute_timer.timeout.connect(self._recompute_live_cache)

        self._full_recompute_timer = QtCore.QTimer(self)
        self._full_recompute_timer.setSingleShot(True)
        self._full_recompute_timer.setInterval(150)
        self._full_recompute_timer.timeout.connect(self._on_full_recompute_timeout)

        # 空闲交互物理检测（45ms，且播放动画期间自动跳过，不抢占帧率）
        self.live._on_collider_moved_cb = self._on_live_collider_transformed
        self.live._on_frame_rendered_cb = self._on_live_frame_rendered
        self._margin_time_cb_registered = False
        self._margin_follow_last_sig = None
        self._last_preferred_margin_cid = None
        self._margin_prefer_locked = False
        self._margin_follow_timer = QtCore.QTimer(self)
        self._margin_follow_timer.setInterval(120)
        self._margin_follow_timer.timeout.connect(self._tick_idle_margin_follow)
        self._sel_margin_sync_timer = QtCore.QTimer(self)
        self._sel_margin_sync_timer.setSingleShot(True)
        self._sel_margin_sync_timer.setInterval(35)
        self._sel_margin_sync_timer.timeout.connect(self._on_deferred_selection_margin_sync)
        self._idle_physics_timer = QtCore.QTimer(self)
        self._idle_physics_timer.setInterval(45)
        self._idle_physics_timer.timeout.connect(self.live.tick_idle_physics)

        self._shape_drag_apply_timer = QtCore.QTimer(self)
        self._shape_drag_apply_timer.setSingleShot(True)
        self._shape_drag_apply_timer.setInterval(24)
        self._shape_drag_apply_timer.timeout.connect(self._flush_shape_drag_apply)

        self._margin_recompute_timer = QtCore.QTimer(self)
        self._margin_recompute_timer.setSingleShot(True)
        self._margin_recompute_timer.setInterval(85)
        self._margin_recompute_timer.timeout.connect(self._recompute_live_cache)

        self._prefs_save_timer = QtCore.QTimer(self)
        self._prefs_save_timer.setSingleShot(True)
        self._prefs_save_timer.setInterval(350)
        self._prefs_save_timer.timeout.connect(self._flush_pending_saves)
        self._pending_persist_prefs = False
        self._pending_save_theme = False
        self._pending_save_scene = False

        self._build_ui()
        self._register_scene_anim_layer_cb()
        self._register_selection_cb()
        self._register_margin_time_cb()
        self._register_visual_safety_cb()
        self._apply_window_scale(self._font_px, persist=False, resize_win=True)
        self._sync_timeline_range()
        if hasattr(self, "bk_tab") and self.bk_tab is not None:
            self.bk_tab.sync_from_main_range_if_auto()
        self._apply_tooltips()
        if ENABLE_COLLISION:
            try:
                collision_solver.clear_margin_visualization()
                collision_solver.clear_cloth_samples_preview()
            except Exception:
                pass
        self._auto_detect_scene_colliders_on_open()
        self._load_scene_appdata()
        self._sync_bottom_bake_btn()
        self._refresh_chain_banner()
        self._update_preview_only()
        self._last_recorded_state = self._capture_plugin_state(include_scene=False)
        self._update_undo_redo_buttons()

    def _persist_prefs(self):
        payload = {
            "ribbon_color": list(self.live.ribbon_color),
            "ribbon_opacity": int(round(self.live.ribbon_opacity)),
            "collider_color": list(self._collider_color),
            "default_collider_color": list(getattr(self, "_default_collider_color", self._collider_color)),
            "collider_opacity": int(self._collider_opacity),
            "collider_wire_box": bool(self._collider_wire_box),
            "margin_color": list(self._margin_color),
            "default_margin_color": list(getattr(self, "_default_margin_color", self._margin_color)),
            "margin_opacity": int(self._margin_opacity),
            "margin_wire_box": bool(self._margin_wire_box),
            "font_px": int(self._font_px),
            "theme_name": str(self._theme_name),
            "custom_accent": str(self._custom_accent),
            "custom_follow_presets": self._custom_presets,
            "wind_arrow_color": list(getattr(self, "_wind_arrow_color", (90, 230, 255))),
            "wind_arrow_width": float(getattr(self, "_wind_arrow_width", 2.0)),
            "wind_arrow_visible": bool(getattr(self, "_wind_arrow_visible", True)),
            "lq_layer_gap": float(getattr(self, "_lq_layer_gap", 0.15)),
            "lq_loop_override": str(getattr(self, "_lq_loop_override", "layer")),
            "lq_align_override": str(getattr(self, "_lq_align_override", "layer")),
        }
        _save_user_prefs(payload)
        _save_custom_presets_to_docs(self._custom_presets)
        self._save_theme_cfg_now()
        try:
            portable_path = _resolve_max_docs_preset_path().parent / "user_prefs_portable.json"
            portable_path.parent.mkdir(parents=True, exist_ok=True)
            portable_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _has_active_bg_img(self):
        return bool(resolve_theme_bg_path(self._theme_name, bg_enabled=self._bg_enabled, custom_bg_path=self._custom_bg_path))

    def paintEvent(self, event):
        paint_themed_background(
            self,
            theme_name=self._theme_name,
            bg_enabled=self._bg_enabled,
            bg_opacity=self._bg_opacity,
            custom_bg_path=self._custom_bg_path,
        )

    def _apply_window_scale(self, font_px=None, persist=True, resize_win=False):
        if font_px is not None:
            self._font_px = max(10, min(16, int(font_px)))
        has_bg = self._has_active_bg_img()
        self.setStyleSheet(_build_theme_stylesheet(self._theme_name, self._custom_accent or None, self._font_px, has_bg_img=has_bg))
        self.update()
        if hasattr(self, "pad_c_ctrl"):
            acc = self._custom_accent or THEME_PRESETS.get(self._theme_name, THEME_PRESETS[DEFAULT_THEME_NAME])["accent"]
            self.pad_c_ctrl.set_accent(acc)
        elif hasattr(self, "pad_c"):
            acc = self._custom_accent or THEME_PRESETS.get(self._theme_name, THEME_PRESETS[DEFAULT_THEME_NAME])["accent"]
            self.pad_c.accent = QtGui.QColor(acc)
            self.pad_c.update()
        if resize_win and isinstance(self._win_size_cfg, (list, tuple)) and len(self._win_size_cfg) == 2:
            target_w = max(510, int(self._win_size_cfg[0]))
            target_h = max(620, int(self._win_size_cfg[1]))
            try:
                screen = QtWidgets.QApplication.primaryScreen()
                if screen is not None:
                    avail = screen.availableGeometry()
                    target_w = min(target_w, max(510, avail.width() - 40))
                    target_h = min(target_h, max(620, avail.height() - 60))
            except Exception:
                pass
            self.resize(target_w, target_h)
        if persist:
            self._save_theme_cfg_now()

    def _save_theme_cfg_now(self):
        if not hasattr(self, "_theme_cfg"):
            return
        disk_cfg = _load_theme_config_from_docs()
        merged = dict(disk_cfg) if isinstance(disk_cfg, dict) else {}
        merged["theme"] = self._theme_name
        merged["custom_accent"] = self._custom_accent or None
        merged["font_px"] = int(self._font_px)
        merged["bg_enabled"] = bool(getattr(self, "_bg_enabled", True))
        merged["bg_opacity"] = round(float(getattr(self, "_bg_opacity", 0.34)), 3)
        merged["custom_bg_path"] = str(getattr(self, "_custom_bg_path", "") or "")
        if self.width() >= 360 and self.height() >= 480:
            merged["win_size"] = [int(self.width()), int(self.height())]
        if hasattr(self, "main_splitter"):
            sz = self.main_splitter.sizes()
            if len(sz) == 2 and sum(sz) > 100:
                merged["main_splitter"] = [int(sz[0]), int(sz[1])]
        if hasattr(self, "shape_splitter"):
            sz = self.shape_splitter.sizes()
            if len(sz) == 2 and sum(sz) > 100:
                merged["shape_splitter"] = [int(sz[0]), int(sz[1])]
        if isinstance(self._theme_cfg.get("custom_themes"), dict):
            merged.setdefault("custom_themes", {}).update(self._theme_cfg["custom_themes"])
        self._theme_cfg = merged
        _save_theme_config_to_docs(merged)

    def _schedule_persist_prefs(self):
        self._pending_persist_prefs = True
        if hasattr(self, "_prefs_save_timer"):
            self._prefs_save_timer.start()

    def _schedule_save_theme_cfg(self):
        self._pending_save_theme = True
        if hasattr(self, "_prefs_save_timer"):
            self._prefs_save_timer.start()

    def _schedule_save_scene_cfg(self):
        self._pending_save_scene = True
        if hasattr(self, "_prefs_save_timer"):
            self._prefs_save_timer.start()

    def _flush_pending_saves(self):
        if hasattr(self, "_prefs_save_timer") and self._prefs_save_timer.isActive():
            self._prefs_save_timer.stop()
        do_prefs = self._pending_persist_prefs
        do_theme = self._pending_save_theme
        do_scene = getattr(self, "_pending_save_scene", False)
        self._pending_persist_prefs = False
        self._pending_save_theme = False
        self._pending_save_scene = False
        if do_prefs:
            self._persist_prefs()
        elif do_theme:
            self._save_theme_cfg_now()
        if do_scene:
            self._save_scene_appdata()

    def on_open_font_popup(self):
        menu = QtWidgets.QMenu(self)
        w = QtWidgets.QWidget(menu)
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(8)
        sld = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        sld.setRange(10, 16)
        sld.setValue(int(self._font_px))
        sld.setFixedWidth(120)
        sld.setToolTip("拖动调节全局面板字号（10px ~ 16px），同步作用于动作库与多层衣摆独立窗。")
        lbl_v = QtWidgets.QLabel("{}px".format(int(self._font_px)))
        lbl_v.setMinimumWidth(44)
        btn_rst = QtWidgets.QPushButton("默认")
        btn_rst.setToolTip("把界面字号一键恢复为默认的 12px。")

        def _on_val(v):
            self._font_px = int(v)
            lbl_v.setText("{}px".format(self._font_px))
            self._apply_window_scale(self._font_px, persist=False, resize_win=False)
            ss_now = self.styleSheet()
            try:
                from . import anim_library as _al_mod
                if getattr(_al_mod, "_ACTIVE_ANIM_LIB", None) is not None:
                    _al_mod._ACTIVE_ANIM_LIB.setStyleSheet(ss_now)
            except Exception:
                pass
            try:
                from . import layer_queue_dialog as _lq_mod
                _lq_dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None) or getattr(self, "_layer_queue_dlg", None)
                if _lq_dlg is not None:
                    _lq_dlg.setStyleSheet(ss_now)
            except Exception:
                pass
            self._schedule_save_theme_cfg()

        sld.valueChanged.connect(_on_val)
        btn_rst.clicked.connect(lambda: sld.setValue(12))
        lay.addWidget(QtWidgets.QLabel("字号:"))
        lay.addWidget(sld)
        lay.addWidget(lbl_v)
        lay.addWidget(btn_rst)

        act = QtWidgets.QWidgetAction(menu)
        act.setDefaultWidget(w)
        menu.addAction(act)
        pos = self.btn_font_popup.mapToGlobal(QtCore.QPoint(0, self.btn_font_popup.height() + 2))
        exec_menu(menu, pos)

    def on_open_settings_dialog(self):
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("界面主题与外观设置")
        dlg.setMinimumWidth(380)
        dlg.setStyleSheet(_build_theme_stylesheet(self._theme_name, self._custom_accent or None, self._font_px))
        lay = QtWidgets.QVBoxLayout(dlg)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        grp_theme = QtWidgets.QGroupBox("界面主题")
        t_lay = QtWidgets.QVBoxLayout(grp_theme)
        t_lay.setContentsMargins(10, 8, 10, 8)
        t_lay.setSpacing(6)

        row_t = QtWidgets.QHBoxLayout()
        row_t.addWidget(QtWidgets.QLabel("印象色主题:"))
        cmb = QtWidgets.QComboBox()
        cmb.addItems(list(THEME_PRESETS.keys()))
        cmb.setCurrentText(self._theme_name)
        cmb.setToolTip("切换插件全局界面配色主题（同步应用到动作库与多层衣摆独立窗口）。")
        row_t.addWidget(cmb, 1)
        t_lay.addLayout(row_t)

        row_a = QtWidgets.QHBoxLayout()
        btn_acc = QtWidgets.QPushButton("自定义强调色")
        btn_acc.setToolTip("打开 RGB 色轮为当前主题自定义高亮强调色。")
        btn_acc_rst = QtWidgets.QPushButton("恢复默认强调色")
        btn_acc_rst.setToolTip("清除自定义强调色，恢复当前主题的默认强调色。")
        row_a.addWidget(btn_acc, 1)
        row_a.addWidget(btn_acc_rst, 1)
        t_lay.addLayout(row_a)

        row_bg1 = QtWidgets.QHBoxLayout()
        row_bg1.setSpacing(6)
        chk_bg_en = QtWidgets.QCheckBox("显示主题立绘背景")
        chk_bg_en.setChecked(bool(self._bg_enabled))
        chk_bg_en.setToolTip("开关面板背后的 AI 娘主题立绘背景（关闭后恢复纯净纯色暗黑/日间面板）。")
        sld_bg_op = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        sld_bg_op.setRange(5, 70)
        sld_bg_op.setValue(int(round(self._bg_opacity * 100.0)))
        sld_bg_op.setToolTip("调节主题立绘背景的可见度（5% ~ 70%，默认 34%，内置 16 位社区官方透明立绘，自动配印象色光晕与护眼暗角）。")
        lbl_bg_op = QtWidgets.QLabel("{}%".format(int(round(self._bg_opacity * 100.0))))
        lbl_bg_op.setMinimumWidth(44)
        row_bg1.addWidget(chk_bg_en)
        row_bg1.addWidget(QtWidgets.QLabel("可见度:"))
        row_bg1.addWidget(sld_bg_op, 1)
        row_bg1.addWidget(lbl_bg_op)
        t_lay.addLayout(row_bg1)

        row_bg2 = QtWidgets.QHBoxLayout()
        row_bg2.setSpacing(6)
        btn_bg_pick = QtWidgets.QPushButton("自定义背景图...")
        btn_bg_pick.setToolTip("任选本地 PNG / JPG 图片作为插件面板自定义背景图（保存在本地配置目录，不污染 .max 场景）。")
        btn_bg_rst = QtWidgets.QPushButton("恢复内置立绘")
        btn_bg_rst.setToolTip("清除自定义背景图，恢复当前主题内置的专属 AI 娘立绘。")
        row_bg2.addWidget(btn_bg_pick, 1)
        row_bg2.addWidget(btn_bg_rst, 1)
        t_lay.addLayout(row_bg2)
        lay.addWidget(grp_theme)

        if ENABLE_COLLISION:
            grp_vis = QtWidgets.QGroupBox("视口外观（碰撞体 / 边距壳 / 风向示意）")
            v_lay = QtWidgets.QVBoxLayout(grp_vis)
            v_lay.setContentsMargins(10, 8, 10, 8)
            v_lay.setSpacing(7)

            r_col = QtWidgets.QHBoxLayout()
            r_col.setSpacing(6)
            sw_col = ColorSwatchButton(self._collider_color, tooltip="改代理碰撞体颜色", parent=dlg)
            btn_col_def = QtWidgets.QPushButton("存默认")
            btn_col_def.setToolTip("将当前代理碰撞体颜色保存为今后新建碰撞体的默认色。")
            chk_col_w = QtWidgets.QCheckBox("方框")
            chk_col_w.setChecked(bool(self._collider_wire_box))
            chk_col_w.setToolTip("以轻量方框线框方式显示代理碰撞体，减少视口遮挡。")
            sld_col_o = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sld_col_o.setRange(5, 100)
            sld_col_o.setValue(int(self._collider_opacity))
            sld_col_o.setToolTip("调节代理碰撞体材质的不透明度（5% ~ 100%）。")
            lbl_col_o = QtWidgets.QLabel("{}%".format(int(self._collider_opacity)))
            lbl_col_o.setMinimumWidth(44)
            r_col.addWidget(QtWidgets.QLabel("碰撞体:"))
            r_col.addWidget(sw_col)
            r_col.addWidget(btn_col_def)
            r_col.addWidget(chk_col_w)
            r_col.addWidget(QtWidgets.QLabel("透:"))
            r_col.addWidget(sld_col_o, 1)
            r_col.addWidget(lbl_col_o)
            v_lay.addLayout(r_col)

            r_mar = QtWidgets.QHBoxLayout()
            r_mar.setSpacing(6)
            sw_mar = ColorSwatchButton(self._margin_color, tooltip="改安全边距外壳颜色", parent=dlg)
            btn_mar_def = QtWidgets.QPushButton("存默认")
            btn_mar_def.setToolTip("将当前安全边距示意壳颜色保存为默认色。")
            chk_mar_w = QtWidgets.QCheckBox("方框")
            chk_mar_w.setChecked(bool(self._margin_wire_box))
            chk_mar_w.setToolTip("以轻量方框线框方式显示安全边距示意壳。")
            sld_mar_o = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sld_mar_o.setRange(5, 100)
            sld_mar_o.setValue(int(self._margin_opacity))
            sld_mar_o.setToolTip("调节安全边距示意壳的不透明度（5% ~ 100%）。")
            lbl_mar_o = QtWidgets.QLabel("{}%".format(int(self._margin_opacity)))
            lbl_mar_o.setMinimumWidth(44)
            r_mar.addWidget(QtWidgets.QLabel("边距壳:"))
            r_mar.addWidget(sw_mar)
            r_mar.addWidget(btn_mar_def)
            r_mar.addWidget(chk_mar_w)
            r_mar.addWidget(QtWidgets.QLabel("透:"))
            r_mar.addWidget(sld_mar_o, 1)
            r_mar.addWidget(lbl_mar_o)
            v_lay.addLayout(r_mar)
            lay.addWidget(grp_vis)

            def _pick_col():
                self.on_pick_collider_color(parent_dlg=dlg)
                sw_col.set_rgb(self._collider_color)

            def _pick_mar():
                self.on_pick_margin_color(parent_dlg=dlg)
                sw_mar.set_rgb(self._margin_color)

            def _on_co(v):
                lbl_col_o.setText("{}%".format(int(v)))
                self._on_collider_opacity_changed(v)

            def _on_mo(v):
                lbl_mar_o.setText("{}%".format(int(v)))
                self._on_margin_opacity_changed(v)

            sw_col.clicked.connect(_pick_col)
            btn_col_def.clicked.connect(self.on_reset_collider_color_default)
            chk_col_w.toggled.connect(self._on_collider_wire_box_toggled)
            sld_col_o.valueChanged.connect(_on_co)
            sw_mar.clicked.connect(_pick_mar)
            btn_mar_def.clicked.connect(self.on_reset_margin_color_default)
            chk_mar_w.toggled.connect(self._on_margin_wire_box_toggled)
            sld_mar_o.valueChanged.connect(_on_mo)

            r_wnd = QtWidgets.QHBoxLayout()
            r_wnd.setSpacing(6)
            sw_wnd = ColorSwatchButton(self._wind_arrow_color, tooltip="自定义视口 3D 风向示意箭头颜色 (RGB)", parent=dlg)
            spn_wnd_w = QtWidgets.QDoubleSpinBox()
            spn_wnd_w.setRange(0.05, 20.0)
            spn_wnd_w.setSingleStep(0.2)
            spn_wnd_w.setDecimals(2)
            spn_wnd_w.setValue(float(self._wind_arrow_width))
            spn_wnd_w.setFixedWidth(68)
            spn_wnd_w.setToolTip("调节视口 3D 风向示意箭头的管状粗细（视口可见，不参与渲染）。")
            chk_wnd_v = QtWidgets.QCheckBox("显示箭头")
            chk_wnd_v.setChecked(bool(self._wind_arrow_visible))
            chk_wnd_v.setToolTip("开关视口中的 3D 风向示意箭头。")
            r_wnd.addWidget(QtWidgets.QLabel("风向示意:"))
            r_wnd.addWidget(sw_wnd)
            r_wnd.addWidget(QtWidgets.QLabel("粗细:"))
            r_wnd.addWidget(spn_wnd_w)
            r_wnd.addWidget(chk_wnd_v)
            r_wnd.addStretch()
            v_lay.addLayout(r_wnd)

            def _pick_wnd():
                self.on_pick_wind_arrow_color(parent_dlg=dlg, on_change_cb=sw_wnd.set_rgb)
                sw_wnd.set_rgb(self._wind_arrow_color)

            def _on_wnd_w(v):
                self._on_wind_arrow_width_changed(v)

            def _on_wnd_v(c):
                self._on_wind_arrow_visible_toggled(c)

            sw_wnd.clicked.connect(_pick_wnd)
            spn_wnd_w.valueChanged.connect(_on_wnd_w)
            chk_wnd_v.toggled.connect(_on_wnd_v)

        cfg_path = _resolve_max_docs_theme_config_path()
        lbl_cfg = QtWidgets.QLabel("配置目录：" + str(cfg_path.parent))
        lbl_cfg.setWordWrap(True)
        lay.addWidget(lbl_cfg)

        row_b = QtWidgets.QHBoxLayout()
        btn_dir = QtWidgets.QPushButton("打开配置目录")
        btn_dir.setToolTip("在资源管理器中打开插件本地配置与预设存储目录。")
        btn_ok = QtWidgets.QPushButton("完成")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.setMinimumWidth(72)
        btn_ok.setToolTip("将当前主题配色、碰撞体外观与风向箭头设置写入本地配置并关闭设置窗口。")
        row_b.addWidget(btn_dir)
        row_b.addStretch()
        row_b.addWidget(btn_ok)
        lay.addLayout(row_b)

        def _apply_now():
            self._apply_window_scale(self._font_px, persist=True, resize_win=False)
            has_bg = self._has_active_bg_img()
            ss_main = _build_theme_stylesheet(self._theme_name, self._custom_accent or None, self._font_px, has_bg_img=has_bg)
            ss_dlg = _build_theme_stylesheet(self._theme_name, self._custom_accent or None, self._font_px, has_bg_img=False)
            dlg.setStyleSheet(ss_dlg)
            try:
                from . import anim_library as _al_mod
                _al_dlg = getattr(_al_mod, "_ACTIVE_ANIM_LIB", None)
                if _al_dlg is not None:
                    _al_dlg.setStyleSheet(ss_main)
                    _al_dlg.update()
            except Exception:
                pass
            try:
                from . import layer_queue_dialog as _lq_mod
                _lq_dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None) or getattr(self, "_layer_queue_dlg", None)
                if _lq_dlg is not None:
                    _lq_dlg.setStyleSheet(ss_main)
                    _lq_dlg.update()
            except Exception:
                pass

        def _on_cmb(name):
            if name in THEME_PRESETS:
                self._theme_name = name
                self._custom_accent = ""
                _apply_now()
                self._set_status("已切换界面主题为「{}」。".format(self._theme_name))

        def _on_pick_acc():
            cur_hex = self._custom_accent or THEME_PRESETS.get(self._theme_name, THEME_PRESETS[DEFAULT_THEME_NAME])["accent"]
            qcol = QtGui.QColor(cur_hex)
            c_dlg = ColorWheelDialog(
                title="自定义强调色 (RGB 色轮)",
                initial_rgb=(qcol.red(), qcol.green(), qcol.blue()),
                lang="zh",
                parent=dlg,
            )
            if exec_dialog(c_dlg) == QtWidgets.QDialog.Accepted:
                r, g, b = c_dlg.rgb()
                self._custom_accent = "#{:02x}{:02x}{:02x}".format(r, g, b)
                _apply_now()
                self._set_status("已应用自定义强调色 {}。".format(self._custom_accent))

        def _on_rst_acc():
            self._custom_accent = ""
            _apply_now()
            self._set_status("已恢复主题默认强调色。")

        def _on_bg_en(checked):
            self._bg_enabled = bool(checked)
            _apply_now()
            self._set_status("已开启主题立绘背景。" if self._bg_enabled else "已关闭主题立绘背景（纯净面板）。")

        def _on_bg_op(val):
            self._bg_opacity = max(0.05, min(0.70, float(val) / 100.0))
            lbl_bg_op.setText("{}%".format(int(val)))
            self.update()
            try:
                from . import anim_library as _al_mod
                if getattr(_al_mod, "_ACTIVE_ANIM_LIB", None) is not None:
                    _al_mod._ACTIVE_ANIM_LIB.update()
            except Exception:
                pass
            try:
                from . import layer_queue_dialog as _lq_mod
                _lq_dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None) or getattr(self, "_layer_queue_dlg", None)
                if _lq_dlg is not None:
                    _lq_dlg.update()
            except Exception:
                pass
            self._schedule_save_theme_cfg()

        def _on_bg_pick():
            start_dir = str(Path(self._custom_bg_path).parent) if self._custom_bg_path else str(_resolve_max_docs_theme_config_path().parent)
            img_path, _ = QtWidgets.QFileDialog.getOpenFileName(
                dlg, "选择自定义背景图片", start_dir, "图片文件 (*.png *.jpg *.jpeg *.bmp)"
            )
            if not img_path:
                return
            self._custom_bg_path = str(img_path)
            self._bg_enabled = True
            chk_bg_en.blockSignals(True)
            chk_bg_en.setChecked(True)
            chk_bg_en.blockSignals(False)
            _apply_now()
            self._set_status("已启用自定义背景图：{}".format(Path(img_path).name))

        def _on_bg_rst():
            self._custom_bg_path = ""
            _apply_now()
            self._set_status("已恢复主题内置 AI 娘立绘。")

        cmb.currentTextChanged.connect(_on_cmb)
        btn_acc.clicked.connect(_on_pick_acc)
        btn_acc_rst.clicked.connect(_on_rst_acc)
        chk_bg_en.toggled.connect(_on_bg_en)
        sld_bg_op.valueChanged.connect(_on_bg_op)
        btn_bg_pick.clicked.connect(_on_bg_pick)
        btn_bg_rst.clicked.connect(_on_bg_rst)
        btn_dir.clicked.connect(self.on_open_follow_preset_dir)
        btn_ok.clicked.connect(dlg.accept)
        exec_dialog(dlg)

    def on_open_ribbon_visual_popup(self):
        menu = QtWidgets.QMenu(self)
        w = QtWidgets.QWidget(menu)
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        r1 = QtWidgets.QHBoxLayout()
        r1.setSpacing(6)
        spn_w = QtWidgets.QDoubleSpinBox()
        spn_w.setRange(0.01, 500.0)
        spn_w.setSingleStep(0.5)
        spn_w.setDecimals(2)
        spn_w.setValue(float(self._live_ribbon_width))
        spn_w.setFixedWidth(78)
        spn_w.setToolTip("调节实时预览 3D 飘带片的物理宽度。")
        sw_c = ColorSwatchButton(self.live.ribbon_color, tooltip="换 3D 飘带片颜色", parent=w)
        r1.addWidget(QtWidgets.QLabel("飘带宽度:"))
        r1.addWidget(spn_w)
        r1.addWidget(QtWidgets.QLabel("颜色:"))
        r1.addWidget(sw_c)
        lay.addLayout(r1)

        r2 = QtWidgets.QHBoxLayout()
        r2.setSpacing(6)
        sld_o = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        sld_o.setRange(5, 100)
        sld_o.setValue(int(round(self.live.ribbon_opacity)))
        sld_o.setFixedWidth(130)
        sld_o.setToolTip("调节实时预览 3D 飘带片的不透明度（5% ~ 100%）。")
        lbl_o = QtWidgets.QLabel("{}%".format(int(round(self.live.ribbon_opacity))))
        lbl_o.setMinimumWidth(44)
        r2.addWidget(QtWidgets.QLabel("不透明度:"))
        r2.addWidget(sld_o)
        r2.addWidget(lbl_o)
        lay.addLayout(r2)

        def _on_w_ch(val):
            self._live_ribbon_width = float(val)
            self.on_live_visual_changed()

        def _on_col_ch():
            self.on_pick_ribbon_color()
            try:
                sw_c.set_rgb(self.live.ribbon_color)
            except RuntimeError:
                pass

        def _on_op_ch(val):
            lbl_o.setText("{}%".format(int(val)))
            self.live.set_visual_options(ribbon_opacity=float(val))
            self._schedule_persist_prefs()

        spn_w.valueChanged.connect(_on_w_ch)
        sw_c.clicked.connect(_on_col_ch)
        sld_o.valueChanged.connect(_on_op_ch)

        act = QtWidgets.QWidgetAction(menu)
        act.setDefaultWidget(w)
        menu.addAction(act)
        pos = self.btn_live_appearance.mapToGlobal(QtCore.QPoint(0, -82))
        exec_menu(menu, pos)

    def _build_ui(self):
        self.setWindowTitle("飘带插件 v{} ({})".format(__version__, __edition__))
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)

        # ---- 顶部纯通用 2 排固定栏（选链 + 紧凑工具入口） ----
        top_box = QtWidgets.QWidget()
        top_lay = QtWidgets.QVBoxLayout(top_box)
        top_lay.setContentsMargins(0, 0, 0, 2)
        top_lay.setSpacing(5)

        top_row1 = QtWidgets.QHBoxLayout()
        top_row1.setSpacing(5)
        self.btn_pick_sel = QtWidgets.QPushButton("拾取所选链")
        self.btn_pick_sel.setObjectName("primaryBtn")
        self.btn_pick_auto = QtWidgets.QPushButton("自动拾取子链")
        self.btn_select_mode = QtWidgets.QPushButton("选中模式")
        self.btn_select_mode.setObjectName("liveToggle")
        self.btn_select_mode.setCheckable(True)
        for b in (self.btn_pick_sel, self.btn_pick_auto, self.btn_select_mode):
            top_row1.addWidget(b, 1)
        top_lay.addLayout(top_row1)

        top_row2 = QtWidgets.QHBoxLayout()
        top_row2.setSpacing(4)
        self.lbl_chain = QtWidgets.QLabel()
        self.lbl_chain.setObjectName("chainBanner")
        self.lbl_chain.setWordWrap(True)
        self.lbl_chain.setToolTip("显示当前已绑定的骨骼链条数量、骨骼类型（Bone/FK 或 Biped CS）、首尾骨名与基准帧。")
        self.btn_al_toggle = QtWidgets.QPushButton("层")
        self.btn_al_toggle.setCheckable(True)
        self.btn_al_toggle.setChecked(False)
        self.btn_al_toggle.setFixedWidth(38)
        self.btn_open_anim_lib = QtWidgets.QPushButton("库")
        self.btn_open_anim_lib.setFixedWidth(38)
        self.btn_font_popup = QtWidgets.QPushButton("字")
        self.btn_font_popup.setFixedWidth(38)
        self.btn_settings = QtWidgets.QPushButton("设")
        self.btn_settings.setFixedWidth(38)
        self.btn_help = QtWidgets.QPushButton("?")
        self.btn_help.setFixedWidth(36)
        top_row2.addWidget(self.lbl_chain, 1)
        for b in (self.btn_al_toggle, self.btn_open_anim_lib, self.btn_font_popup, self.btn_settings, self.btn_help):
            b.setStyleSheet("padding: 3px 2px;")
            top_row2.addWidget(b)
        top_lay.addLayout(top_row2)
        outer.addWidget(top_box, 0)

        # ---- 可折叠公共抽屉：骨骼动画层（由顶栏「层」按钮开关，默认隐藏 0px 占地） ----
        self.grp_anim_layer = QtWidgets.QGroupBox("骨骼动画层（仅 PRS 骨骼，不改原色）")
        al_lay = QtWidgets.QVBoxLayout(self.grp_anim_layer)
        al_lay.setContentsMargins(8, 6, 8, 6)
        al_lay.setSpacing(5)

        al_r1 = QtWidgets.QHBoxLayout()
        al_r1.setSpacing(4)
        al_r1.addWidget(QtWidgets.QLabel("当前层:"))
        self.cmb_anim_layer = QtWidgets.QComboBox()
        self.btn_al_refresh = QtWidgets.QPushButton("刷新")
        self.btn_al_select_bones = QtWidgets.QPushButton("选加层骨")
        al_r1.addWidget(self.cmb_anim_layer, 1)
        al_r1.addWidget(self.btn_al_refresh)
        al_r1.addWidget(self.btn_al_select_bones)
        al_lay.addLayout(al_r1)

        al_r2 = QtWidgets.QHBoxLayout()
        al_r2.setSpacing(4)
        self.btn_al_add = QtWidgets.QPushButton("添加动画层")
        self.btn_al_del = QtWidgets.QPushButton("删除当前层")
        self.btn_al_snap_base = QtWidgets.QPushButton("提取Base层Pose")
        al_r2.addWidget(self.btn_al_add, 1)
        al_r2.addWidget(self.btn_al_del, 1)
        al_r2.addWidget(self.btn_al_snap_base, 1)
        al_lay.addLayout(al_r2)

        al_r3 = QtWidgets.QHBoxLayout()
        al_r3.setSpacing(4)
        self.btn_al_collapse_full = QtWidgets.QPushButton("逐帧塌陷")
        self.btn_al_collapse_sparse = QtWidgets.QPushButton("非满帧塌陷")
        self.btn_al_clear_all = QtWidgets.QPushButton("清理所有层")
        al_r3.addWidget(self.btn_al_collapse_full, 1)
        al_r3.addWidget(self.btn_al_collapse_sparse, 1)
        al_r3.addWidget(self.btn_al_clear_all, 1)
        al_lay.addLayout(al_r3)

        self.grp_anim_layer.setVisible(False)
        outer.addWidget(self.grp_anim_layer, 0)

        # ---- 中间可滚动主工作区 ----
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        content = QtWidgets.QWidget()
        content.setObjectName("scrollContent")
        root = QtWidgets.QVBoxLayout(content)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(6)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        # ---- 主纵向可拖拽分界线：2D 双视图预览（仅造型/波浪页显示） <-> 5 个一级功能页 ----
        self.main_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.main_splitter.setChildrenCollapsible(False)

        self.preview = ChainPreviewWidget()
        self.preview.set_labels("前后视图 (FB)", "左右视图 (Side)")
        self.main_splitter.addWidget(self.preview)

        self.tabs = QtWidgets.QTabWidget()
        self._build_shape_tab()
        self._build_wave_tab()
        self._build_follow_tab()
        if ENABLE_COLLISION:
            self._build_collision_tab()
        self.bk_tab = BKToolsWidget(self, parent=self)
        self.tabs.addTab(self.bk_tab, "曲线精修")
        self.main_splitter.addWidget(self.tabs)

        if isinstance(self._main_splitter_sizes, (list, tuple)) and len(self._main_splitter_sizes) == 2:
            self.main_splitter.setSizes([int(self._main_splitter_sizes[0]), int(self._main_splitter_sizes[1])])
        self.main_splitter.splitterMoved.connect(lambda _p, _i: self._schedule_save_theme_cfg())
        root.addWidget(self.main_splitter, 1)

        # ---- 底部置顶 4 排紧凑控制台（全页签固定可见，窄窗/大字号零截断） ----
        footer_box = QtWidgets.QVBoxLayout()
        footer_box.setContentsMargins(2, 2, 2, 0)
        footer_box.setSpacing(4)

        footer_r1 = QtWidgets.QHBoxLayout()
        footer_r1.setSpacing(4)
        self.lbl_range = QtWidgets.QLabel("区间:")
        self.spn_start = QtWidgets.QSpinBox()
        self.spn_start.setRange(-100000, 100000)
        self.spn_start.setMinimumWidth(66)
        self.spn_start.setMaximumWidth(84)
        self.spn_end = QtWidgets.QSpinBox()
        self.spn_end.setRange(-100000, 100000)
        self.spn_end.setMinimumWidth(66)
        self.spn_end.setMaximumWidth(84)
        self.btn_sync_range = QtWidgets.QPushButton("同步")
        self.btn_sync_range.setMinimumWidth(48)
        self.btn_sync_range.setStyleSheet("padding: 2px 6px;")
        self.cmb_bake_step = QtWidgets.QComboBox()
        self.cmb_bake_step.addItem("1帧", 1.0)
        self.cmb_bake_step.addItem("0.5帧", 0.5)
        self.cmb_bake_step.addItem("0.25帧", 0.25)
        self.cmb_bake_step.addItem("0.2帧", 0.2)
        self.cmb_bake_step.addItem("2帧", 2.0)
        self.cmb_bake_step.setMinimumWidth(76)
        self.cmb_bake_step.currentIndexChanged.connect(self._on_bake_step_changed)
        self.chk_bake_key_only = QtWidgets.QCheckBox("仅K")
        self.chk_bake_key_only.setChecked(False)
        self.cmb_bake_sparsity = QtWidgets.QComboBox()
        self.cmb_bake_sparsity.addItem("标准", "standard")
        self.cmb_bake_sparsity.addItem("精细", "fine")
        self.cmb_bake_sparsity.addItem("极简", "minimal")
        self.cmb_bake_sparsity.addItem("仅极值", "extremum")
        self.cmb_bake_sparsity.setEnabled(False)
        self.cmb_bake_sparsity.setMinimumWidth(78)
        self.chk_bake_key_only.toggled.connect(self.cmb_bake_sparsity.setEnabled)
        self.btn_hist_undo = QtWidgets.QPushButton("↶")
        self.btn_hist_undo.setFixedWidth(34)
        self.btn_hist_undo.setStyleSheet("padding: 2px 2px;")
        self.btn_hist_undo.setEnabled(False)
        self.btn_hist_redo = QtWidgets.QPushButton("↷")
        self.btn_hist_redo.setFixedWidth(34)
        self.btn_hist_redo.setStyleSheet("padding: 2px 2px;")
        self.btn_hist_redo.setEnabled(False)
        footer_r1.addWidget(self.lbl_range)
        footer_r1.addWidget(self.spn_start)
        footer_r1.addWidget(QtWidgets.QLabel("~"))
        footer_r1.addWidget(self.spn_end)
        footer_r1.addWidget(self.btn_sync_range)
        footer_r1.addWidget(self.cmb_bake_step)
        footer_r1.addWidget(self.chk_bake_key_only)
        footer_r1.addWidget(self.cmb_bake_sparsity)
        footer_r1.addStretch()
        footer_r1.addWidget(self.btn_hist_undo)
        footer_r1.addWidget(self.btn_hist_redo)
        footer_box.addLayout(footer_r1)

        footer_r2 = QtWidgets.QHBoxLayout()
        footer_r2.setSpacing(4)
        self.cmb_live_mode = QtWidgets.QComboBox()
        self.cmb_live_mode.addItem("骨骼/蒙皮", "rig")
        self.cmb_live_mode.addItem("3D飘带片", "ribbon")
        self.cmb_live_mode.addItem("双显", "both")
        self.cmb_live_mode.setMinimumWidth(86)
        self.btn_live_hold_orig = QtWidgets.QPushButton("原画")
        self.btn_live_hold_orig.setEnabled(False)
        self.btn_live_recache = QtWidgets.QPushButton("重采")
        self.btn_live_restore_init = QtWidgets.QPushButton("回初")
        self.btn_live_appearance = QtWidgets.QPushButton("外观▾")
        for b in (self.btn_live_hold_orig, self.btn_live_recache, self.btn_live_restore_init):
            b.setMinimumWidth(50)
            b.setStyleSheet("padding: 2px 6px;")
        self.btn_live_appearance.setMinimumWidth(60)
        self.btn_live_appearance.setStyleSheet("padding: 2px 6px;")
        footer_r2.addWidget(QtWidgets.QLabel("预览:"))
        footer_r2.addWidget(self.cmb_live_mode, 1)
        footer_r2.addWidget(self.btn_live_hold_orig)
        footer_r2.addWidget(self.btn_live_recache)
        footer_r2.addWidget(self.btn_live_restore_init)
        footer_r2.addWidget(self.btn_live_appearance)
        footer_box.addLayout(footer_r2)

        footer_r2b = QtWidgets.QHBoxLayout()
        footer_r2b.setSpacing(4)
        self.cmb_follow_mode = QtWidgets.QComboBox()
        self.cmb_follow_mode.addItem("自由跟随", "free")
        self.cmb_follow_mode.addItem("趋近K帧", "guide_keys")
        self.cmb_follow_mode.addItem("仅首尾", "pin_ends")
        self.cmb_follow_mode.setMinimumWidth(84)
        self.cmb_follow_mode.currentIndexChanged.connect(self._on_follow_mode_changed)
        self.btn_scan_keys = QtWidgets.QPushButton("扫K")
        self.btn_scan_keys.setMinimumWidth(48)
        self.btn_scan_keys.setStyleSheet("padding: 2px 6px;")
        self.btn_scan_keys.clicked.connect(self._on_scan_keys_clicked)

        self.cmb_bake_target_mode = QtWidgets.QComboBox()
        self.cmb_bake_target_mode.addItem("绑定链", "bound")
        self.cmb_bake_target_mode.addItem("视口所选", "selection")
        self.cmb_bake_target_mode.addItem("指定节点", "custom")
        self.cmb_bake_target_mode.setMinimumWidth(84)
        self.btn_bake_pick_targets = QtWidgets.QPushButton("取选")
        self.btn_bake_pick_targets.setMinimumWidth(48)
        self.btn_bake_pick_targets.setStyleSheet("padding: 2px 6px;")

        footer_r2b.addWidget(QtWidgets.QLabel("对齐:"))
        footer_r2b.addWidget(self.cmb_follow_mode, 1)
        footer_r2b.addWidget(self.btn_scan_keys)
        footer_r2b.addWidget(QtWidgets.QLabel("目标:"))
        footer_r2b.addWidget(self.cmb_bake_target_mode, 1)
        footer_r2b.addWidget(self.btn_bake_pick_targets)
        footer_box.addLayout(footer_r2b)

        # 条件展开行：对齐锚点微调（切到「趋近K帧/仅首尾」时自动展开，自由跟随时隐藏占 0px）
        self.align_detail_row_w = QtWidgets.QWidget()
        ad_vlay = QtWidgets.QVBoxLayout(self.align_detail_row_w)
        ad_vlay.setContentsMargins(0, 0, 0, 0)
        ad_vlay.setSpacing(3)
        ad_r1 = QtWidgets.QHBoxLayout()
        ad_r1.setSpacing(4)
        self.edt_manual_align_frames = QtWidgets.QLineEdit()
        self.edt_manual_align_frames.setPlaceholderText("例: 15, 30（留空自动扫K）")
        self.edt_manual_align_frames.editingFinished.connect(self._on_manual_align_changed)
        self.btn_clear_manual_align = QtWidgets.QPushButton("清")
        self.btn_clear_manual_align.setFixedWidth(38)
        self.btn_clear_manual_align.setStyleSheet("padding: 2px 2px;")
        self.btn_clear_manual_align.clicked.connect(self._on_clear_manual_align)
        self.spn_f_ramp = QtWidgets.QSpinBox()
        self.spn_f_ramp.setRange(1, 30)
        self.spn_f_ramp.setValue(6)
        self.spn_f_ramp.setSuffix("f")
        self.spn_f_ramp.setFixedWidth(66)
        self.spn_f_ramp.valueChanged.connect(self._schedule_live_recompute)
        self.spn_f_end_ramp = QtWidgets.QSpinBox()
        self.spn_f_end_ramp.setRange(1, 60)
        self.spn_f_end_ramp.setValue(8)
        self.spn_f_end_ramp.setSuffix("f")
        self.spn_f_end_ramp.setFixedWidth(66)
        self.spn_f_end_ramp.valueChanged.connect(self._schedule_live_recompute)
        ad_r1.addWidget(QtWidgets.QLabel("锚点:"))
        ad_r1.addWidget(self.edt_manual_align_frames, 1)
        ad_r1.addWidget(self.btn_clear_manual_align)
        ad_r1.addWidget(QtWidgets.QLabel("过渡:"))
        ad_r1.addWidget(self.spn_f_ramp)
        ad_r1.addWidget(QtWidgets.QLabel("尾:"))
        ad_r1.addWidget(self.spn_f_end_ramp)
        ad_vlay.addLayout(ad_r1)
        self.lbl_mid_keys = QtWidgets.QLabel("自由跟随（不锁帧）")
        self.lbl_mid_keys.setObjectName("keysBanner")
        self.lbl_mid_keys.setWordWrap(True)
        ad_vlay.addWidget(self.lbl_mid_keys)
        self.align_detail_row_w.setVisible(False)
        footer_box.addWidget(self.align_detail_row_w)

        self.bake_custom_row_w = QtWidgets.QWidget()
        bc_lay = QtWidgets.QHBoxLayout(self.bake_custom_row_w)
        bc_lay.setContentsMargins(0, 0, 0, 0)
        bc_lay.setSpacing(4)
        self.edt_bake_target_names = QtWidgets.QLineEdit()
        self.edt_bake_target_names.setPlaceholderText("逗号分隔的指定目标骨骼名称（点右侧「取选」可自动填入）")
        bc_lay.addWidget(QtWidgets.QLabel("指定节点:"))
        bc_lay.addWidget(self.edt_bake_target_names, 1)
        self.bake_custom_row_w.setVisible(False)
        footer_box.addWidget(self.bake_custom_row_w)

        def _on_bake_tgt_mode_changed(_idx):
            is_custom = (self.cmb_bake_target_mode.currentData() == "custom")
            self.bake_custom_row_w.setVisible(is_custom)

        def _on_bake_pick_targets():
            sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
            if not sel:
                self._set_status("请先在视口选中要指定的烘焙目标骨骼。")
                return
            self.edt_bake_target_names.setText(", ".join(str(n.name) for n in sel))
            idx_c = self.cmb_bake_target_mode.findData("custom")
            if idx_c >= 0:
                self.cmb_bake_target_mode.setCurrentIndex(idx_c)
            self.bake_custom_row_w.setVisible(True)
            self._set_status("已填入 {} 个指定烘焙目标骨骼。".format(len(sel)))

        self.cmb_bake_target_mode.currentIndexChanged.connect(_on_bake_tgt_mode_changed)
        self.btn_bake_pick_targets.clicked.connect(_on_bake_pick_targets)

        footer_r3 = QtWidgets.QHBoxLayout()
        footer_r3.setSpacing(6)
        self.btn_live_toggle = QtWidgets.QPushButton("▶ 开启实时预览")
        self.btn_live_toggle.setObjectName("liveToggle")
        self.btn_live_toggle.setCheckable(True)
        self.btn_live_toggle.setMinimumHeight(32)
        self.btn_f_bake = QtWidgets.QPushButton("烘焙惯性跟随到骨骼")
        self.btn_f_bake.setObjectName("primaryBtn")
        self.btn_f_bake.setMinimumHeight(32)
        self.btn_f_bake.clicked.connect(self._on_bottom_primary_action)
        footer_r3.addWidget(self.btn_live_toggle, 2)
        footer_r3.addWidget(self.btn_f_bake, 3)
        footer_box.addLayout(footer_r3)
        outer.addLayout(footer_box)

        self.lbl_status = QtWidgets.QLabel("就绪")
        self.lbl_status.setObjectName("statusBar")
        self.lbl_status.setWordWrap(True)
        outer.addWidget(self.lbl_status)

        self.btn_pick_sel.clicked.connect(self.on_pick_selected)
        self.btn_pick_auto.clicked.connect(lambda _c=False: self.on_pick_auto_chain(select_in_viewport=True))
        self.btn_select_mode.toggled.connect(self.on_toggle_select_pick_mode)
        self.btn_al_toggle.toggled.connect(self._on_toggle_anim_layer_box)
        self.btn_open_anim_lib.clicked.connect(self.on_open_anim_library)
        self.btn_font_popup.clicked.connect(self.on_open_font_popup)
        self.btn_settings.clicked.connect(self.on_open_settings_dialog)
        self.btn_help.clicked.connect(self.on_open_help)

        self.btn_sync_range.clicked.connect(self._sync_timeline_range)
        self.btn_hist_undo.clicked.connect(self.on_plugin_undo)
        self.btn_hist_redo.clicked.connect(self.on_plugin_redo)

        self.btn_live_toggle.toggled.connect(self.on_toggle_live_preview)
        self.btn_live_restore_init.clicked.connect(self.on_restore_initial_start_pose)
        self.btn_live_recache.clicked.connect(self.on_refresh_live_base)
        self.btn_live_hold_orig.pressed.connect(lambda: self.live.set_hold_original_pose(True))
        self.btn_live_hold_orig.released.connect(lambda: self.live.set_hold_original_pose(False))
        self.btn_live_appearance.clicked.connect(self.on_open_ribbon_visual_popup)
        self.cmb_live_mode.currentIndexChanged.connect(self.on_live_mode_changed)

        self.cmb_anim_layer.activated.connect(self.on_anim_layer_selected)
        self.btn_al_refresh.clicked.connect(lambda _c=False: self.refresh_anim_layer_ui(show_status=True))
        self.btn_al_select_bones.clicked.connect(self.on_anim_layer_select_bones)
        self.btn_al_add.clicked.connect(self.on_anim_layer_add)
        self.btn_al_del.clicked.connect(self.on_anim_layer_delete)
        self.btn_al_snap_base.clicked.connect(self.on_anim_layer_snap_base)
        self.btn_al_collapse_full.clicked.connect(lambda _c=False: self.on_anim_layer_collapse(sparse=False))
        self.btn_al_collapse_sparse.clicked.connect(lambda _c=False: self.on_anim_layer_collapse(sparse=True))
        self.btn_al_clear_all.clicked.connect(self.on_anim_layer_clear_all)

        self.tabs.currentChanged.connect(self._on_main_tab_changed)
        self.spn_start.valueChanged.connect(self._on_range_changed)
        self.spn_end.valueChanged.connect(self._on_range_changed)
        self._on_live_mode_visibility()
        self._sync_preview_visibility(self.tabs.currentIndex())

    def _on_live_mode_visibility(self):
        mode_code = self.cmb_live_mode.currentData() if hasattr(self, "cmb_live_mode") else "rig"
        if hasattr(self, "btn_live_appearance"):
            self.btn_live_appearance.setEnabled(mode_code in ("ribbon", "both"))

    def _sync_preview_visibility(self, tab_idx=None):
        """2D 双视图轮廓预览仅在造型(0)/波浪(1)页签自动显示，其余页签自动隐藏释放 ~190px 高度。"""
        idx = self.tabs.currentIndex() if tab_idx is None else int(tab_idx)
        show_2d = idx in (0, 1)
        if hasattr(self, "preview"):
            self.preview.setVisible(show_2d)
        if hasattr(self, "main_splitter") and self.main_splitter.count() >= 2:
            hdl = self.main_splitter.handle(1)
            if hdl is not None:
                hdl.setVisible(show_2d)

    def _build_shape_tab(self):
        tab = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(tab)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        self.shape_splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        self.shape_splitter.setChildrenCollapsible(False)

        pads_w = QtWidgets.QWidget()
        pads_row = QtWidgets.QHBoxLayout(pads_w)
        pads_row.setContentsMargins(0, 0, 0, 0)
        pads_row.setSpacing(5)
        init_acc = self._custom_accent or THEME_PRESETS.get(self._theme_name, THEME_PRESETS[DEFAULT_THEME_NAME])["accent"]
        self.pad_c_ctrl = BendPadControl("C 弯 (整链)", pad_range=180.0, spin_range=360.0, accent=init_acc)
        self.pad_s_ctrl = BendPadControl("S 弯 (反弯)", pad_range=180.0, spin_range=360.0, accent="#f0a35e")
        self.pad_c = self.pad_c_ctrl.pad
        self.pad_s = self.pad_s_ctrl.pad

        self.btn_pad_mode = QtWidgets.QPushButton("自由\n拖拽")
        self.btn_pad_mode.setFixedWidth(64)
        self.btn_pad_mode.setMinimumHeight(86)
        self.btn_pad_mode.setStyleSheet("padding: 2px 4px;")
        self._pad_mode_cycle = ["none", "quad4", "oct8", "fine"]
        self._pad_mode_idx = 0
        self.btn_pad_mode.clicked.connect(self._on_cycle_pad_mode)

        pads_row.addWidget(self.pad_c_ctrl, 1)
        pads_row.addWidget(self.btn_pad_mode)
        pads_row.addWidget(self.pad_s_ctrl, 1)
        self.shape_splitter.addWidget(pads_w)

        bot_scroll = QtWidgets.QScrollArea()
        bot_scroll.setWidgetResizable(True)
        bot_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        bot_w = QtWidgets.QWidget()
        bot_lay = QtWidgets.QVBoxLayout(bot_w)
        bot_lay.setContentsMargins(2, 4, 2, 2)
        bot_lay.setSpacing(6)

        base_row = QtWidgets.QHBoxLayout()
        base_row.setSpacing(5)
        self.btn_capture = QtWidgets.QPushButton("设造型基准")
        self.btn_reset_pose = QtWidgets.QPushButton("回造型基准")
        self.btn_capture.clicked.connect(self.on_capture_base)
        self.btn_reset_pose.clicked.connect(self.on_restore_base)
        base_row.addWidget(self.btn_capture, 1)
        base_row.addWidget(self.btn_reset_pose, 1)
        bot_lay.addLayout(base_row)

        opt_row = QtWidgets.QHBoxLayout()
        self.lbl_ref_axis = QtWidgets.QLabel("参考平面:")
        self.cmb_ref_axis = QtWidgets.QComboBox()
        self.cmb_ref_axis.addItems(["auto", "local_z", "local_y", "world_z", "world_y", "world_x"])
        self.chk_additive = QtWidgets.QCheckBox("叠加原姿态")
        self.chk_additive.setChecked(True)
        self.chk_unparent_pos = QtWidgets.QCheckBox("同步游离位")
        self.chk_unparent_pos.setChecked(True)
        self.cmb_ref_axis.currentIndexChanged.connect(self.on_ref_axis_changed)
        self.chk_additive.toggled.connect(self._on_shape_param_live)
        self.chk_unparent_pos.toggled.connect(self._on_shape_param_live)
        opt_row.addWidget(self.lbl_ref_axis)
        opt_row.addWidget(self.cmb_ref_axis)
        opt_row.addWidget(self.chk_additive)
        opt_row.addWidget(self.chk_unparent_pos)
        opt_row.addStretch()
        bot_lay.addLayout(opt_row)

        self.sl_bias = SpinSlider("弯曲重心", -0.95, 0.95, 0.0, step=0.05, decimals=2)
        self.sl_twist = SpinSlider("扭转 Twist", -720.0, 720.0, 0.0, step=1.0, decimals=1, suffix="°")

        tw_row = QtWidgets.QHBoxLayout()
        tw_row.addWidget(QtWidgets.QLabel("扭转分布:"))
        self.cmb_twist_mode = QtWidgets.QComboBox()
        self.cmb_twist_mode.addItems(["linear", "ease_in", "ease_out", "smooth"])
        self.cmb_twist_mode.currentIndexChanged.connect(self._on_shape_param_live)
        tw_row.addWidget(self.cmb_twist_mode, 1)

        for sl in (self.sl_bias, self.sl_twist):
            bot_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_drag_started)
            sl.dragFinished.connect(self._on_drag_finished)
            sl.valueChanged.connect(self._on_shape_slider_changed)
        bot_lay.addLayout(tw_row)

        self.btn_curl_submenu = QtWidgets.QPushButton("▸ 首尾回卷 (Curl)")
        self.btn_curl_submenu.setCheckable(True)
        self.btn_curl_submenu.setChecked(False)
        self.btn_curl_submenu.setStyleSheet("text-align: left; padding-left: 8px;")
        self.btn_curl_submenu.toggled.connect(self._on_toggle_curl_submenu)
        bot_lay.addWidget(self.btn_curl_submenu)

        self.grp_curl_sub = QtWidgets.QGroupBox("首尾回卷")
        curl_lay = QtWidgets.QVBoxLayout(self.grp_curl_sub)
        curl_lay.setContentsMargins(8, 7, 8, 7)
        curl_lay.setSpacing(5)
        self.sl_ca = SpinSlider("根端回卷角", -270.0, 270.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_ca_plane = SpinSlider("根端方向", -180.0, 180.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_ca_range = SpinSlider("根端范围", 10.0, 100.0, 45.0, step=1.0, decimals=0, suffix="%")
        self.sl_cb = SpinSlider("尾端回卷角", -270.0, 270.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_cb_plane = SpinSlider("尾端方向", -180.0, 180.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_cb_range = SpinSlider("尾端范围", 10.0, 100.0, 45.0, step=1.0, decimals=0, suffix="%")
        for sl in (self.sl_ca, self.sl_ca_plane, self.sl_ca_range, self.sl_cb, self.sl_cb_plane, self.sl_cb_range):
            curl_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_drag_started)
            sl.dragFinished.connect(self._on_drag_finished)
            sl.valueChanged.connect(self._on_shape_slider_changed)
        self.btn_reset_curl = QtWidgets.QPushButton("回卷归零")
        self.btn_reset_curl.clicked.connect(self.on_reset_curl)
        curl_lay.addWidget(self.btn_reset_curl)
        self.grp_curl_sub.setVisible(False)
        bot_lay.addWidget(self.grp_curl_sub)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_reset_shape = QtWidgets.QPushButton("造型参数归零")
        self.btn_key_current = QtWidgets.QPushButton("当前帧打关键帧")
        self.btn_key_current.setObjectName("primaryBtn")
        self.btn_reset_shape.clicked.connect(self.on_reset_shape)
        self.btn_key_current.clicked.connect(self.on_key_current_frame)
        btn_row.addWidget(self.btn_reset_shape, 1)
        btn_row.addWidget(self.btn_key_current, 1)
        bot_lay.addLayout(btn_row)
        bot_lay.addStretch()

        bot_scroll.setWidget(bot_w)
        self.shape_splitter.addWidget(bot_scroll)
        if isinstance(self._shape_splitter_sizes, (list, tuple)) and len(self._shape_splitter_sizes) == 2:
            self.shape_splitter.setSizes([int(self._shape_splitter_sizes[0]), int(self._shape_splitter_sizes[1])])
        self.shape_splitter.splitterMoved.connect(lambda _p, _i: self._schedule_save_theme_cfg())
        lay.addWidget(self.shape_splitter, 1)

        self.pad_c_ctrl.dragStarted.connect(self._on_drag_started)
        self.pad_s_ctrl.dragStarted.connect(self._on_drag_started)
        self.pad_c_ctrl.valueChanged.connect(self._on_pad_c_changed)
        self.pad_s_ctrl.valueChanged.connect(self._on_pad_s_changed)
        self.pad_c_ctrl.dragFinished.connect(self._on_drag_finished)
        self.pad_s_ctrl.dragFinished.connect(self._on_drag_finished)

        self.tabs.addTab(tab, "造型")

    def _on_toggle_curl_submenu(self, checked):
        if hasattr(self, "grp_curl_sub"):
            self.grp_curl_sub.setVisible(bool(checked))
        self.btn_curl_submenu.setText("▾ 首尾回卷 (Curl)" if checked else "▸ 首尾回卷 (Curl)")

    def _build_wave_tab(self):
        tab = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        w_mode_row = QtWidgets.QHBoxLayout()
        w_mode_row.addWidget(QtWidgets.QLabel("过渡模式:"))
        self.cmb_wave_mode = QtWidgets.QComboBox()
        self.cmb_wave_mode.addItem("首帧渐入 + 趋近中间帧", "fade_in_mid")
        self.cmb_wave_mode.addItem("仅首帧渐入", "fade_in_only")
        self.cmb_wave_mode.addItem("全程恒定", "constant")
        self.cmb_wave_mode.currentIndexChanged.connect(self._on_wave_mode_changed)
        w_mode_row.addWidget(self.cmb_wave_mode, 1)
        self.btn_w_scan_keys = QtWidgets.QPushButton("扫描手K帧")
        self.btn_w_scan_keys.clicked.connect(self._on_scan_keys_clicked)
        w_mode_row.addWidget(self.btn_w_scan_keys)
        lay.addLayout(w_mode_row)

        self.lbl_w_mid_keys = QtWidgets.QLabel("波浪锚点：未绑定链条")
        self.lbl_w_mid_keys.setObjectName("keysBanner")
        self.lbl_w_mid_keys.setWordWrap(True)
        lay.addWidget(self.lbl_w_mid_keys)

        self.sl_w_fb = SpinSlider("前后振幅", 0.0, 180.0, 20.0, step=1.0, decimals=1, suffix="°")
        self.sl_w_side = SpinSlider("左右振幅", 0.0, 180.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_w_tw = SpinSlider("扭转振幅", 0.0, 180.0, 0.0, step=1.0, decimals=1, suffix="°")
        self.sl_w_period = SpinSlider("周期 (帧)", 2.0, 240.0, 24.0, step=1.0, decimals=1, suffix="f")
        self.sl_w_len = SpinSlider("波长 (波数)", 0.1, 4.0, 1.0, step=0.05, decimals=2)
        self.sl_w_phase = SpinSlider("起始相位", -360.0, 360.0, 0.0, step=5.0, decimals=0, suffix="°")
        self.sl_w_root = SpinSlider("根部衰减", 0.0, 2.0, 0.25, step=0.05, decimals=2)
        self.sl_w_tip = SpinSlider("尖端倍率", 0.0, 3.0, 1.25, step=0.05, decimals=2)
        self.sl_w_stagger = SpinSlider("多链相位错开", -180.0, 180.0, 0.0, step=5.0, decimals=0, suffix="°")
        self.sl_w_fade_in = SpinSlider("首帧渐入", 0.0, 60.0, 8.0, step=1.0, decimals=0, suffix="f")
        self.sl_w_mid_ramp = SpinSlider("中间K帧过渡", 1.0, 30.0, 4.0, step=1.0, decimals=0, suffix="f")

        for sl in (
            self.sl_w_fb, self.sl_w_side, self.sl_w_tw, self.sl_w_period,
            self.sl_w_len, self.sl_w_phase, self.sl_w_stagger, self.sl_w_root, self.sl_w_tip,
            self.sl_w_fade_in, self.sl_w_mid_ramp,
        ):
            lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)

        w_chk_row = QtWidgets.QHBoxLayout()
        self.chk_w_fade_out = QtWidgets.QCheckBox("尾帧渐出对齐")
        self.chk_w_fade_out.setChecked(False)
        self.chk_w_fade_out.toggled.connect(self._on_wave_mode_changed)
        self.chk_w_rev = QtWidgets.QCheckBox("反向传播")
        self.chk_w_rev.toggled.connect(self._schedule_live_recompute)
        w_chk_row.addWidget(self.chk_w_fade_out)
        w_chk_row.addWidget(self.chk_w_rev)
        w_chk_row.addStretch()
        lay.addLayout(w_chk_row)

        row = QtWidgets.QHBoxLayout()
        self.btn_w_preview = QtWidgets.QPushButton("单帧预览")
        self.btn_w_key_cur = QtWidgets.QPushButton("当前帧K帧")
        self.btn_w_key_cur.setObjectName("primaryBtn")
        self.btn_w_preview.clicked.connect(self.on_preview_wave)
        self.btn_w_key_cur.clicked.connect(self.on_key_current_wave)
        row.addWidget(self.btn_w_preview, 1)
        row.addWidget(self.btn_w_key_cur, 1)
        lay.addLayout(row)
        lay.addStretch()

        self.tabs.addTab(tab, "波浪")

    def _build_follow_tab(self):
        tab = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(tab)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        preset_row = QtWidgets.QHBoxLayout()
        preset_row.setSpacing(4)
        preset_row.addWidget(QtWidgets.QLabel("预设:"))
        self.cmb_f_preset = QtWidgets.QComboBox()
        self.btn_f_preset_apply = QtWidgets.QPushButton("套用")
        self.btn_f_preset_save = QtWidgets.QPushButton("存")
        self.btn_f_preset_del = QtWidgets.QPushButton("删")
        self.btn_f_preset_open_dir = QtWidgets.QPushButton("目录")
        self.btn_f_preset_apply.setMinimumWidth(50)
        self.btn_f_preset_open_dir.setMinimumWidth(50)
        self.btn_f_preset_save.setMinimumWidth(38)
        self.btn_f_preset_del.setMinimumWidth(38)
        for _pb in (self.btn_f_preset_apply, self.btn_f_preset_save, self.btn_f_preset_del, self.btn_f_preset_open_dir):
            _pb.setStyleSheet("padding: 2px 6px;")
        self.btn_f_preset_open_dir.setToolTip("打开预设存档文件夹：{}".format(_resolve_max_docs_preset_path().parent))
        preset_row.addWidget(self.cmb_f_preset, 1)
        preset_row.addWidget(self.btn_f_preset_apply)
        preset_row.addWidget(self.btn_f_preset_save)
        preset_row.addWidget(self.btn_f_preset_del)
        preset_row.addWidget(self.btn_f_preset_open_dir)
        lay.addLayout(preset_row)

        engine_row = QtWidgets.QHBoxLayout()
        engine_row.setSpacing(5)
        engine_row.addWidget(QtWidgets.QLabel("解算核心:"))
        self.cmb_f_engine = QtWidgets.QComboBox()
        self.cmb_f_engine.addItem("SpringMagic 柔和追踪 (推荐)", "spring_magic")
        self.cmb_f_engine.addItem("经典弹簧跟随 (备用)", "classic")
        self.cmb_f_engine.currentIndexChanged.connect(self._on_follow_engine_changed)
        engine_row.addWidget(self.cmb_f_engine, 1)
        lay.addLayout(engine_row)

        self.sm_params_box = QtWidgets.QWidget()
        sm_lay = QtWidgets.QVBoxLayout(self.sm_params_box)
        sm_lay.setContentsMargins(0, 0, 0, 0)
        sm_lay.setSpacing(5)
        self.sl_sm_spring = SpinSlider("跟随硬度", 0.02, 1.0, 0.35, step=0.02, decimals=2)
        self.sl_sm_xspring = SpinSlider("扭转硬度", 0.02, 1.0, 0.32, step=0.02, decimals=2)
        self.sl_sm_scale_motion = SpinSlider("首节摆幅", 0.0, 2.0, 1.00, step=0.05, decimals=2)
        for sl in (self.sl_sm_spring, self.sl_sm_xspring, self.sl_sm_scale_motion):
            sm_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)
        lay.addWidget(self.sm_params_box)

        self.classic_params_box = QtWidgets.QWidget()
        cl_lay = QtWidgets.QVBoxLayout(self.classic_params_box)
        cl_lay.setContentsMargins(0, 0, 0, 0)
        cl_lay.setSpacing(5)
        self.sl_f_delay = SpinSlider("每节延迟", 0.0, 10.0, 1.8, step=0.1, decimals=2, suffix="f")
        self.sl_f_stiff = SpinSlider("回弹刚度", 0.05, 1.0, 0.45, step=0.05, decimals=2)
        self.sl_f_damp = SpinSlider("运动阻尼", 0.05, 1.0, 0.60, step=0.05, decimals=2)
        self.sl_f_weight = SpinSlider("跟随权重", 0.0, 1.0, 0.85, step=0.05, decimals=2)
        self.sl_f_tip = SpinSlider("末梢倍率", 0.5, 2.5, 1.25, step=0.05, decimals=2)
        for sl in (self.sl_f_delay, self.sl_f_stiff, self.sl_f_damp, self.sl_f_weight, self.sl_f_tip):
            cl_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)
        lay.addWidget(self.classic_params_box)

        subs_row = QtWidgets.QHBoxLayout()
        subs_row.setSpacing(6)
        self.lbl_stiff_profile = QtWidgets.QLabel("刚度分布:")
        self.cmb_stiff_profile = QtWidgets.QComboBox()
        self.cmb_stiff_profile.addItem("均匀", "uniform")
        self.cmb_stiff_profile.addItem("根硬尾软", "root_stiff")
        self.cmb_stiff_profile.addItem("根软尾硬", "tip_stiff")
        self.cmb_stiff_profile.setMinimumWidth(92)
        self.cmb_stiff_profile.currentIndexChanged.connect(self._schedule_live_recompute)
        self.lbl_sm_subs = QtWidgets.QLabel("子帧细分:")
        self.spn_sm_subs = QtWidgets.QSpinBox()
        self.spn_sm_subs.setRange(1, 8)
        self.spn_sm_subs.setValue(2)
        self.spn_sm_subs.setSuffix(" 步")
        self.spn_sm_subs.setMinimumWidth(68)
        self.spn_sm_subs.valueChanged.connect(self._on_sm_subs_changed)
        subs_row.addWidget(self.lbl_stiff_profile)
        subs_row.addWidget(self.cmb_stiff_profile, 1)
        subs_row.addWidget(self.lbl_sm_subs)
        subs_row.addWidget(self.spn_sm_subs)
        lay.addLayout(subs_row)

        self.sl_f_grav = SpinSlider("重力下垂", -2.0, 2.0, 0.0, step=0.05, decimals=2)
        self.sl_f_grav.dragStarted.connect(self._on_param_drag_start)
        self.sl_f_grav.dragFinished.connect(self._on_param_drag_finish)
        self.sl_f_grav.valueChanged.connect(self._schedule_live_recompute)
        lay.addWidget(self.sl_f_grav)

        chk_row = QtWidgets.QHBoxLayout()
        chk_row.setSpacing(10)
        self.chk_f_loop = QtWidgets.QCheckBox("无缝循环")
        self.chk_f_root = QtWidgets.QCheckBox("根骨骼也跟随")
        self.chk_f_spring = QtWidgets.QCheckBox("弹性过冲")
        self.chk_f_spring.setChecked(True)
        self.chk_f_loop.toggled.connect(self._on_follow_mode_changed)
        self.chk_f_root.toggled.connect(self._schedule_live_recompute)
        self.chk_f_spring.toggled.connect(self._schedule_live_recompute)
        for chk in (self.chk_f_loop, self.chk_f_root, self.chk_f_spring):
            chk_row.addWidget(chk)
        chk_row.addStretch()
        lay.addLayout(chk_row)

        self.btn_f_adv_toggle = QtWidgets.QPushButton("▸ 进阶微调（微风 / 迎面风 / 剪影引导 / 防炸 / 局部续烘）")
        self.btn_f_adv_toggle.setCheckable(True)
        self.btn_f_adv_toggle.setChecked(False)
        self.btn_f_adv_toggle.setStyleSheet("text-align: left; padding-left: 10px;")
        self.btn_f_adv_toggle.toggled.connect(self._on_toggle_follow_adv_submenu)
        lay.addWidget(self.btn_f_adv_toggle)

        self.grp_f_adv = QtWidgets.QGroupBox("进阶微调")
        adv_lay = QtWidgets.QVBoxLayout(self.grp_f_adv)
        adv_lay.setContentsMargins(8, 7, 8, 7)
        adv_lay.setSpacing(5)

        self.sl_f_wind_str = SpinSlider("微风强度", 0.0, 2.0, 0.0, step=0.05, decimals=2)
        self.sl_f_wind_dir = SpinSlider("风向角度", -180.0, 180.0, 0.0, step=5.0, decimals=0, suffix="°")
        self.sl_f_wind_gust = SpinSlider("阵风起伏", 0.0, 1.0, 0.35, step=0.05, decimals=2)
        for sl in (self.sl_f_wind_str, self.sl_f_wind_dir, self.sl_f_wind_gust):
            adv_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)
            sl.valueChanged.connect(lambda _v: self._sync_wind_arrow_visual())

        wind_vis_row = QtWidgets.QHBoxLayout()
        wind_vis_row.setSpacing(6)
        self.sw_wind_color = ColorSwatchButton(self._wind_arrow_color, tooltip="自定义视口 3D 风向示意箭头颜色 (RGB)", parent=tab)
        self.spn_wind_thick = QtWidgets.QDoubleSpinBox()
        self.spn_wind_thick.setRange(0.05, 20.0)
        self.spn_wind_thick.setSingleStep(0.2)
        self.spn_wind_thick.setDecimals(2)
        self.spn_wind_thick.setValue(float(self._wind_arrow_width))
        self.spn_wind_thick.setFixedWidth(76)
        self.chk_wind_vis = QtWidgets.QCheckBox("显示箭头")
        self.chk_wind_vis.setChecked(bool(self._wind_arrow_visible))
        self.sw_wind_color.clicked.connect(lambda _c=False: self.on_pick_wind_arrow_color())
        self.spn_wind_thick.valueChanged.connect(self._on_wind_arrow_width_changed)
        self.chk_wind_vis.toggled.connect(self._on_wind_arrow_visible_toggled)
        wind_vis_row.addWidget(QtWidgets.QLabel("风向示意:"))
        wind_vis_row.addWidget(self.sw_wind_color)
        wind_vis_row.addWidget(QtWidgets.QLabel("粗细:"))
        wind_vis_row.addWidget(self.spn_wind_thick)
        wind_vis_row.addWidget(self.chk_wind_vis)
        wind_vis_row.addStretch()
        adv_lay.addLayout(wind_vis_row)

        self.sl_f_rel_wind = SpinSlider("迎面相对风", 0.0, 2.0, 0.0, step=0.05, decimals=2)
        self.sl_f_rel_wind.dragStarted.connect(self._on_param_drag_start)
        self.sl_f_rel_wind.dragFinished.connect(self._on_param_drag_finish)
        self.sl_f_rel_wind.valueChanged.connect(self._schedule_live_recompute)
        self.sl_f_rel_wind.valueChanged.connect(lambda _v: self._sync_wind_arrow_visual())
        adv_lay.addWidget(self.sl_f_rel_wind)

        pg_row = QtWidgets.QHBoxLayout()
        pg_row.setSpacing(4)
        self.btn_pg_capture = QtWidgets.QPushButton("记当前帧")
        self.btn_pg_capture.setMinimumWidth(78)
        self.btn_pg_capture.setStyleSheet("padding: 2px 6px;")
        self.btn_pg_capture.clicked.connect(self.on_capture_pose_guide)
        self.btn_pg_clear = QtWidgets.QPushButton("清引导")
        self.btn_pg_clear.setMinimumWidth(64)
        self.btn_pg_clear.setStyleSheet("padding: 2px 6px;")
        self.btn_pg_clear.clicked.connect(self.on_clear_pose_guides)
        self.lbl_pg_list = QtWidgets.QLabel("未记帧")
        self.lbl_pg_list.setStyleSheet("font-size: 11px; color: #8fa5c7;")
        pg_row.addWidget(QtWidgets.QLabel("剪影引导:"))
        pg_row.addWidget(self.btn_pg_capture)
        pg_row.addWidget(self.btn_pg_clear)
        pg_row.addWidget(self.lbl_pg_list, 1)
        adv_lay.addLayout(pg_row)

        self.sl_pg_weight = SpinSlider("引导贴合", 0.0, 1.0, 0.75, step=0.05, decimals=2)
        self.sl_pg_weight.dragStarted.connect(self._on_param_drag_start)
        self.sl_pg_weight.dragFinished.connect(self._on_param_drag_finish)
        self.sl_pg_weight.valueChanged.connect(self._schedule_live_recompute)
        adv_lay.addWidget(self.sl_pg_weight)

        self.sl_f_stagger = SpinSlider("多链错开", 0.0, 2.0, 0.0, step=0.05, decimals=2, suffix="f")
        self.sl_inertia_scale = SpinSlider("惯性缩放", 0.0, 1.0, 1.0, step=0.05, decimals=2)
        self.sl_sm_loc_z = SpinSlider("上下跳动 Z", 0.0, 1.0, 1.0, step=0.05, decimals=2)
        self.sl_max_root_step = SpinSlider("瞬移截断", 0.0, 200.0, 0.0, step=1.0, decimals=1)
        self.sl_max_bend_deg = SpinSlider("单节限角", 0.0, 179.0, 0.0, step=5.0, decimals=0, suffix="°")
        self.sl_self_col_radius = SpinSlider("链间互斥", 0.0, 20.0, 0.0, step=0.2, decimals=2)
        for sl in (
            self.sl_f_stagger, self.sl_inertia_scale, self.sl_sm_loc_z,
            self.sl_max_root_step, self.sl_max_bend_deg, self.sl_self_col_radius,
        ):
            adv_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)

        part_r1 = QtWidgets.QHBoxLayout()
        part_r1.setSpacing(4)
        part_r1.addWidget(QtWidgets.QLabel("续烘区间:"))
        self.spn_part_start = QtWidgets.QSpinBox()
        self.spn_part_start.setRange(-100000, 100000)
        self.spn_part_start.setValue(10)
        self.spn_part_end = QtWidgets.QSpinBox()
        self.spn_part_end.setRange(-100000, 100000)
        self.spn_part_end.setValue(40)
        self.btn_part_from_cur = QtWidgets.QPushButton("从当前帧")
        self.btn_part_from_cur.setMinimumWidth(78)
        self.btn_part_from_cur.clicked.connect(self._on_part_range_from_current)
        part_r1.addWidget(self.spn_part_start)
        part_r1.addWidget(QtWidgets.QLabel("~"))
        part_r1.addWidget(self.spn_part_end)
        part_r1.addWidget(self.btn_part_from_cur)
        adv_lay.addLayout(part_r1)

        part_r2 = QtWidgets.QHBoxLayout()
        part_r2.setSpacing(4)
        self.spn_part_blend_in = QtWidgets.QSpinBox()
        self.spn_part_blend_in.setRange(0, 30)
        self.spn_part_blend_in.setValue(2)
        self.spn_part_blend_in.setSuffix("f")
        self.spn_part_blend_out = QtWidgets.QSpinBox()
        self.spn_part_blend_out.setRange(0, 30)
        self.spn_part_blend_out.setValue(4)
        self.spn_part_blend_out.setSuffix("f")
        self.btn_part_bake = QtWidgets.QPushButton("局部区间无缝续烘")
        self.btn_part_bake.setObjectName("primaryBtn")
        self.btn_part_bake.clicked.connect(self.on_bake_follow_partial)
        part_r2.addWidget(QtWidgets.QLabel("渐入:"))
        part_r2.addWidget(self.spn_part_blend_in)
        part_r2.addWidget(QtWidgets.QLabel("渐出:"))
        part_r2.addWidget(self.spn_part_blend_out)
        part_r2.addWidget(self.btn_part_bake, 1)
        adv_lay.addLayout(part_r2)

        self.btn_f_z_submenu = QtWidgets.QPushButton("▸ 经典 Z 轴横向微调")
        self.btn_f_z_submenu.setCheckable(True)
        self.btn_f_z_submenu.setChecked(False)
        self.btn_f_z_submenu.setStyleSheet("text-align: left; padding-left: 8px;")
        self.btn_f_z_submenu.toggled.connect(self._on_toggle_follow_z_submenu)
        adv_lay.addWidget(self.btn_f_z_submenu)

        self.grp_f_z_sub = QtWidgets.QGroupBox("Z 轴参数")
        z_lay = QtWidgets.QVBoxLayout(self.grp_f_z_sub)
        z_lay.setContentsMargins(8, 6, 8, 6)
        z_lay.setSpacing(5)
        self.sl_f_z_amp = SpinSlider("横向幅度", 0.0, 2.5, 1.0, step=0.05, decimals=2)
        self.sl_f_z_trans = SpinSlider("横向平滑", 0.05, 1.0, 1.0, step=0.05, decimals=2)
        for sl in (self.sl_f_z_amp, self.sl_f_z_trans):
            z_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_live_recompute)
        self.grp_f_z_sub.setVisible(False)
        adv_lay.addWidget(self.grp_f_z_sub)

        self.grp_f_adv.setVisible(False)
        lay.addWidget(self.grp_f_adv)

        util_row = QtWidgets.QHBoxLayout()
        util_row.setSpacing(5)
        self.btn_sm_straighten = QtWidgets.QPushButton("一键打直")
        self.btn_sm_smooth_loop = QtWidgets.QPushButton("首尾帧平滑")
        self.btn_open_layer_queue = QtWidgets.QPushButton("多层衣摆队列 (0) ↗")
        self.btn_sm_straighten.clicked.connect(self.on_straighten_chains)
        self.btn_sm_smooth_loop.clicked.connect(self.on_smooth_loop_tangents)
        self.btn_open_layer_queue.clicked.connect(self.on_open_layer_queue_dialog)
        util_row.addWidget(self.btn_sm_straighten, 1)
        util_row.addWidget(self.btn_sm_smooth_loop, 1)
        util_row.addWidget(self.btn_open_layer_queue, 1)
        lay.addLayout(util_row)
        lay.addStretch()

        self._rebuild_preset_combo()
        self.btn_f_preset_apply.clicked.connect(self.on_apply_follow_preset)
        self.cmb_f_preset.activated.connect(lambda _idx: self.on_apply_follow_preset())
        self.btn_f_preset_save.clicked.connect(self.on_save_follow_preset)
        self.btn_f_preset_del.clicked.connect(self.on_delete_follow_preset)
        self.btn_f_preset_open_dir.clicked.connect(self.on_open_follow_preset_dir)

        self._sync_follow_engine_visibility()
        self.tabs.addTab(tab, "跟随")

    def _build_collision_tab(self):
        tab = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        top_row = QtWidgets.QHBoxLayout()
        self.chk_col_enable = QtWidgets.QCheckBox("启用碰撞")
        self.chk_col_enable.setChecked(False)
        self.chk_col_enable.toggled.connect(self._on_collision_master_toggled)
        top_row.addWidget(self.chk_col_enable)
        top_row.addStretch()
        _eng_lbl = native_bridge.get_engine_label()
        _is_cpp = ("C++" in _eng_lbl)
        self.lbl_engine_led = QtWidgets.QLabel("●")
        self.lbl_engine_led.setStyleSheet("color: {}; font-size: 14px; font-weight: bold;".format("#3ad99c" if _is_cpp else "#f5c26b"))
        self.lbl_engine_led.setToolTip("当前碰撞解算内核：{}（绿灯=C++17极速核已生效，黄灯=Python回退模式）".format(_eng_lbl))
        top_row.addWidget(self.lbl_engine_led)
        lay.addLayout(top_row)

        self.col_settings_box = QtWidgets.QWidget()
        self.col_settings_box.setObjectName("colSettingsBox")
        cs_lay = QtWidgets.QVBoxLayout(self.col_settings_box)
        cs_lay.setContentsMargins(2, 2, 2, 2)
        cs_lay.setSpacing(6)

        grp_cloth = QtWidgets.QGroupBox("飘带布面防穿")
        cloth_lay = QtWidgets.QVBoxLayout(grp_cloth)
        cloth_lay.setContentsMargins(8, 6, 8, 6)
        cloth_lay.setSpacing(4)

        cloth_r1 = QtWidgets.QHBoxLayout()
        cloth_r1.setSpacing(5)
        self.btn_pick_cloth_mesh = QtWidgets.QPushButton("拾取飘带模型 (Skin)")
        self.btn_pick_cloth_mesh.setObjectName("primaryBtn")
        self.btn_clear_cloth_mesh = QtWidgets.QPushButton("清除")
        self.btn_clear_cloth_mesh.setMinimumWidth(54)
        self.btn_clear_cloth_mesh.setStyleSheet("padding: 2px 6px;")
        self.btn_pick_cloth_mesh.clicked.connect(self.on_pick_cloth_mesh)
        self.btn_clear_cloth_mesh.clicked.connect(self.on_clear_cloth_mesh)
        cloth_r1.addWidget(self.btn_pick_cloth_mesh, 1)
        cloth_r1.addWidget(self.btn_clear_cloth_mesh)
        cloth_lay.addLayout(cloth_r1)

        cloth_r2 = QtWidgets.QHBoxLayout()
        cloth_r2.setSpacing(6)
        self.chk_chain_bridge = QtWidgets.QCheckBox("链间防穿")
        self.chk_chain_bridge.setChecked(True)
        self.chk_show_cloth_pts = QtWidgets.QCheckBox("显布面点")
        self.chk_show_cloth_pts.setChecked(False)
        self.btn_jump_hit_frame = QtWidgets.QPushButton("定位碰撞帧")
        self.btn_jump_hit_frame.setMinimumWidth(92)
        self.chk_chain_bridge.toggled.connect(self._on_cloth_pts_or_vbridge_toggled)
        self.chk_show_cloth_pts.toggled.connect(self._on_show_cloth_pts_toggled)
        self.btn_jump_hit_frame.clicked.connect(self.on_jump_next_hit_frame)
        cloth_r2.addWidget(self.chk_chain_bridge)
        cloth_r2.addWidget(self.chk_show_cloth_pts)
        cloth_r2.addStretch()
        cloth_r2.addWidget(self.btn_jump_hit_frame)
        cloth_lay.addLayout(cloth_r2)

        self.lbl_cloth_mesh = QtWidgets.QLabel("未拾取飘带模型（多链时自动启用链间防穿）")
        self.lbl_cloth_mesh.setObjectName("keysBanner")
        self.lbl_cloth_mesh.setWordWrap(True)
        cloth_lay.addWidget(self.lbl_cloth_mesh)
        cs_lay.addWidget(grp_cloth)

        grp_ob = QtWidgets.QGroupBox("碰撞体（身体 / 里层单面片 / 地面）")
        ob_lay = QtWidgets.QVBoxLayout(grp_ob)
        ob_lay.setContentsMargins(8, 6, 8, 6)
        ob_lay.setSpacing(5)

        ob_btns1 = QtWidgets.QHBoxLayout()
        ob_btns1.setSpacing(5)
        self.btn_col_add = QtWidgets.QPushButton("+ 拾取碰撞体")
        self.btn_col_add.setObjectName("primaryBtn")
        self.btn_col_from_bones = QtWidgets.QPushButton("+ 从骨骼抓蒙皮")
        self.btn_col_from_bones.setObjectName("primaryBtn")
        self.btn_col_add.clicked.connect(self.on_add_colliders)
        self.btn_col_from_bones.clicked.connect(self.on_add_colliders_from_bones)
        ob_btns1.addWidget(self.btn_col_add, 1)
        ob_btns1.addWidget(self.btn_col_from_bones, 1)
        ob_lay.addLayout(ob_btns1)

        ob_btns2 = QtWidgets.QHBoxLayout()
        ob_btns2.setSpacing(4)
        self.btn_make_sphere = QtWidgets.QPushButton("碰撞球")
        self.btn_make_sphere.setMinimumWidth(68)
        self.btn_make_capsule = QtWidgets.QPushButton("碰撞胶囊")
        self.btn_make_capsule.setMinimumWidth(78)
        self.btn_make_more_proxy = QtWidgets.QPushButton("更多几何体 ▾")
        self.btn_make_more_proxy.setMinimumWidth(104)
        self.btn_make_sphere.clicked.connect(lambda: self.on_create_proxy_collider("sphere"))
        self.btn_make_capsule.clicked.connect(lambda: self.on_create_proxy_collider("capsule"))
        self.btn_make_more_proxy.clicked.connect(self.on_open_more_proxy_menu)
        self.chk_col_link_pos_only = QtWidgets.QCheckBox("仅链接位移")
        self.chk_col_link_pos_only.setChecked(False)
        ob_btns2.addWidget(self.btn_make_sphere, 1)
        ob_btns2.addWidget(self.btn_make_capsule, 1)
        ob_btns2.addWidget(self.btn_make_more_proxy, 1)
        ob_btns2.addWidget(self.chk_col_link_pos_only)
        ob_lay.addLayout(ob_btns2)

        self.lst_colliders = QtWidgets.QListWidget()
        self.lst_colliders.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.lst_colliders.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.lst_colliders.setToolTip("当前生效的碰撞体列表（支持 Ctrl / Shift 多选、Delete 批量移除、右键批量启停/在视口框选）：勾选控制开关，选单行或多行可在下方批量调内凹、独距与反斥。")
        self.lst_colliders.setMinimumHeight(110)
        self.lst_colliders.setMaximumHeight(185)
        self.lst_colliders.setSpacing(1)
        self.lst_colliders.itemChanged.connect(self._on_collider_item_toggled)
        self.lst_colliders.currentRowChanged.connect(self._on_collider_row_selected)
        self.lst_colliders.itemSelectionChanged.connect(self._on_collider_selection_changed)
        self.lst_colliders.customContextMenuRequested.connect(self._on_collider_context_menu)
        self.lst_colliders.installEventFilter(self)
        ob_lay.addWidget(self.lst_colliders)

        self.col_sel_prop_box = QtWidgets.QWidget()
        sp_lay = QtWidgets.QHBoxLayout(self.col_sel_prop_box)
        sp_lay.setContentsMargins(2, 2, 2, 2)
        sp_lay.setSpacing(4)
        self.lbl_sel_col_hdr = QtWidgets.QLabel("选中项:")
        self.chk_sel_col_inv = QtWidgets.QCheckBox("内凹")
        self.chk_sel_col_movr = QtWidgets.QCheckBox("独距")
        self.spn_sel_col_mval = QtWidgets.QDoubleSpinBox()
        self.spn_sel_col_mval.setRange(-20.0, 50.0)
        self.spn_sel_col_mval.setSingleStep(0.1)
        self.spn_sel_col_mval.setDecimals(2)
        self.spn_sel_col_mval.setValue(0.50)
        self.spn_sel_col_mval.setFixedWidth(78)
        self.spn_sel_col_mval.setEnabled(False)
        self.chk_sel_col_rep = QtWidgets.QCheckBox("反斥")
        self.sld_sel_col_rep = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.sld_sel_col_rep.setRange(0, 200)
        self.sld_sel_col_rep.setValue(30)
        self.sld_sel_col_rep.setEnabled(False)
        self.lbl_sel_col_rep = QtWidgets.QLabel("0.30")
        self.lbl_sel_col_rep.setMinimumWidth(40)
        sp_lay.addWidget(self.lbl_sel_col_hdr)
        sp_lay.addWidget(self.chk_sel_col_inv)
        sp_lay.addWidget(self.chk_sel_col_movr)
        sp_lay.addWidget(self.spn_sel_col_mval)
        sp_lay.addWidget(self.chk_sel_col_rep)
        sp_lay.addWidget(self.sld_sel_col_rep, 1)
        sp_lay.addWidget(self.lbl_sel_col_rep)
        self.col_sel_prop_box.setEnabled(False)
        ob_lay.addWidget(self.col_sel_prop_box)

        self.chk_sel_col_inv.toggled.connect(self._on_sel_col_inv_toggled)
        self.chk_sel_col_movr.toggled.connect(self._on_sel_col_movr_toggled)
        self.spn_sel_col_mval.valueChanged.connect(self._on_sel_col_mval_changed)
        self.chk_sel_col_rep.toggled.connect(self._on_sel_col_rep_toggled)
        self.sld_sel_col_rep.valueChanged.connect(self._on_sel_col_rep_changed)
        self.sld_sel_col_rep.sliderReleased.connect(self._flush_margin_recompute)

        ob_btns3 = QtWidgets.QHBoxLayout()
        ob_btns3.setSpacing(4)
        self.btn_col_remove = QtWidgets.QPushButton("移除所选")
        self.btn_col_clear = QtWidgets.QPushButton("清空并删代理")
        self.btn_col_export = QtWidgets.QPushButton("导出")
        self.btn_col_import = QtWidgets.QPushButton("导入")
        self.btn_col_export.setMinimumWidth(54)
        self.btn_col_import.setMinimumWidth(54)
        self.btn_col_export.setStyleSheet("padding: 2px 6px;")
        self.btn_col_import.setStyleSheet("padding: 2px 6px;")
        self.btn_col_remove.clicked.connect(self.on_remove_selected_collider)
        self.btn_col_clear.clicked.connect(self.on_clear_colliders)
        self.btn_col_export.clicked.connect(self.on_export_collider_config)
        self.btn_col_import.clicked.connect(self.on_import_collider_config)
        ob_btns3.addWidget(self.btn_col_remove, 1)
        ob_btns3.addWidget(self.btn_col_clear, 1)
        ob_btns3.addWidget(self.btn_col_export)
        ob_btns3.addWidget(self.btn_col_import)
        ob_lay.addLayout(ob_btns3)

        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setSpacing(4)
        mode_row.addWidget(QtWidgets.QLabel("网格:"))
        self.cmb_col_mesh_mode = QtWidgets.QComboBox()
        self.cmb_col_mesh_mode.addItem("自动识别", "auto")
        self.cmb_col_mesh_mode.addItem("全胶囊", "capsule")
        self.cmb_col_mesh_mode.addItem("精确面片", "surface")
        self.cmb_col_mesh_mode.currentIndexChanged.connect(self._on_collider_cache_invalidated)
        self.cmb_col_mesh_mode.currentIndexChanged.connect(lambda _i: self._sync_margin_visual(in_place_only=False))
        self.spn_col_start_joint = QtWidgets.QSpinBox()
        self.spn_col_start_joint.setRange(0, 32)
        self.spn_col_start_joint.setValue(1)
        self.spn_col_start_joint.setFixedWidth(66)
        self.spn_col_start_joint.valueChanged.connect(self._schedule_live_recompute)
        self.cmb_margin_vis = QtWidgets.QComboBox()
        self.cmb_margin_vis.addItem("关闭", "off")
        self.cmb_margin_vis.addItem("仅选中", "selected")
        self.cmb_margin_vis.addItem("全部", "all")
        self.cmb_margin_vis.setCurrentIndex(1)
        self.cmb_margin_vis.currentIndexChanged.connect(lambda _i: self._sync_margin_visual(in_place_only=False))
        mode_row.addWidget(self.cmb_col_mesh_mode, 1)
        mode_row.addWidget(QtWidgets.QLabel("起骨:"))
        mode_row.addWidget(self.spn_col_start_joint)
        mode_row.addWidget(QtWidgets.QLabel("边距壳:"))
        mode_row.addWidget(self.cmb_margin_vis, 1)
        ob_lay.addLayout(mode_row)

        fl_row = QtWidgets.QHBoxLayout()
        fl_row.setSpacing(5)
        self.chk_col_floor = QtWidgets.QCheckBox("地面防穿")
        self.chk_col_floor.setChecked(False)
        self.spn_col_floor_z = QtWidgets.QDoubleSpinBox()
        self.spn_col_floor_z.setRange(-100000.0, 100000.0)
        self.spn_col_floor_z.setDecimals(2)
        self.spn_col_floor_z.setValue(0.0)
        self.spn_col_floor_z.setMinimumWidth(68)
        self.btn_pick_floor = QtWidgets.QPushButton("吸取高度")
        self.chk_col_floor.toggled.connect(self._on_col_floor_toggled)
        self.spn_col_floor_z.valueChanged.connect(self._schedule_live_recompute)
        self.btn_pick_floor.clicked.connect(self.on_pick_floor_z)
        fl_row.addWidget(self.chk_col_floor)
        fl_row.addWidget(QtWidgets.QLabel("Z="))
        fl_row.addWidget(self.spn_col_floor_z, 1)
        fl_row.addWidget(self.btn_pick_floor)
        ob_lay.addLayout(fl_row)

        self.floor_extra_box = QtWidgets.QWidget()
        fle_lay = QtWidgets.QVBoxLayout(self.floor_extra_box)
        fle_lay.setContentsMargins(14, 2, 0, 2)
        fle_lay.setSpacing(4)
        fle_r1 = QtWidgets.QHBoxLayout()
        fle_r1.setSpacing(6)
        self.chk_col_floor_spread = QtWidgets.QCheckBox("下蹲自动外铺")
        self.chk_col_floor_spread.setChecked(True)
        self.chk_col_floor_spread.toggled.connect(self._schedule_live_recompute)
        self.spn_col_floor_layer_offset = QtWidgets.QDoubleSpinBox()
        self.spn_col_floor_layer_offset.setRange(-20.0, 50.0)
        self.spn_col_floor_layer_offset.setSingleStep(0.1)
        self.spn_col_floor_layer_offset.setDecimals(2)
        self.spn_col_floor_layer_offset.setValue(0.0)
        self.spn_col_floor_layer_offset.setMinimumWidth(60)
        self.spn_col_floor_layer_offset.valueChanged.connect(self._schedule_live_recompute)
        fle_r1.addWidget(self.chk_col_floor_spread)
        fle_r1.addStretch()
        fle_r1.addWidget(QtWidgets.QLabel("分层抬高:"))
        fle_r1.addWidget(self.spn_col_floor_layer_offset)
        fle_lay.addLayout(fle_r1)

        self.sl_col_floor_drag = SpinSlider("拖地摩擦", 0.0, 1.0, 0.55, step=0.05, decimals=2)
        self.sl_col_floor_drag.dragStarted.connect(self._on_param_drag_start)
        self.sl_col_floor_drag.dragFinished.connect(self._on_param_drag_finish)
        self.sl_col_floor_drag.valueChanged.connect(self._schedule_live_recompute)
        fle_lay.addWidget(self.sl_col_floor_drag)

        self.floor_extra_box.setVisible(False)
        ob_lay.addWidget(self.floor_extra_box)
        cs_lay.addWidget(grp_ob)

        grp_feel = QtWidgets.QGroupBox("碰撞手感")
        feel_lay = QtWidgets.QVBoxLayout(grp_feel)
        feel_lay.setContentsMargins(8, 6, 8, 6)
        feel_lay.setSpacing(5)

        self.sl_col_margin = SpinSlider("全局边距", -5.0, 15.0, 0.50, step=0.05, decimals=2, spin_min=-20.0, spin_max=50.0)
        self.sl_col_softness = SpinSlider("软缓冲", 0.0, 1.0, 0.55, step=0.05, decimals=2)
        self.sl_col_friction = SpinSlider("贴面阻力", 0.0, 1.0, 0.25, step=0.05, decimals=2)
        for sl in (self.sl_col_margin, self.sl_col_softness, self.sl_col_friction):
            feel_lay.addWidget(sl)
            sl.dragStarted.connect(self._on_param_drag_start)
            sl.dragFinished.connect(self._on_param_drag_finish)
            sl.valueChanged.connect(self._schedule_margin_recompute)
            sl.dragFinished.connect(self._flush_margin_recompute)
        self.sl_col_margin.valueChanged.connect(lambda _v: self._sync_margin_visual(in_place_only=True))
        self.sl_col_margin.dragFinished.connect(lambda: self._sync_margin_visual(in_place_only=False))

        fit_row = QtWidgets.QHBoxLayout()
        self.chk_col_fit_rest = QtWidgets.QCheckBox("紧贴初始不炸开")
        self.chk_col_fit_rest.setChecked(True)
        self.chk_col_fit_rest.toggled.connect(self._schedule_live_recompute)
        fit_row.addWidget(self.chk_col_fit_rest)
        fit_row.addStretch()
        feel_lay.addLayout(fit_row)
        cs_lay.addWidget(grp_feel)

        self.col_settings_box.setEnabled(False)
        lay.addWidget(self.col_settings_box)
        lay.addStretch()

        self.tabs.addTab(tab, "碰撞")

    def _on_col_floor_toggled(self, checked):
        if hasattr(self, "floor_extra_box"):
            self.floor_extra_box.setVisible(bool(checked))
        self._schedule_live_recompute()

    def _on_collision_master_toggled(self, checked):
        if ENABLE_COLLISION and hasattr(self, "col_settings_box"):
            self.col_settings_box.setEnabled(bool(checked))
        if not checked:
            self.live._collision_cfg = None
            self.live._collider_nodes = []
            collision_solver.clear_margin_visualization()
            collision_solver.clear_cloth_samples_preview()
        else:
            self._sync_margin_visual(in_place_only=False)
            if hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked():
                self._refresh_cloth_pts_visual()
        if self.live.active and self.session is not None and self.session.is_valid():
            self._live_recompute_timer.stop()
            self._recompute_live_cache()
        self._set_status("已启用碰撞。" if checked else "已关闭碰撞（列表与飘带模型配置已保留）。")
        self._save_scene_appdata()

    def _apply_tooltips(self):
        # 页签标题悬停说明
        _bk_tidx = 4 if ENABLE_COLLISION else 3
        self.tabs.setTabToolTip(0, "造型页：通过 2D 圆盘和滑块快速摆出 C 弯、S 弯、扭转与首尾回卷静态造型。")
        self.tabs.setTabToolTip(1, "波浪页：为飘带生成有节奏的正弦波浪摆动（支持首尾渐入渐出与中间手K锚点对齐）。")
        self.tabs.setTabToolTip(2, "跟随页：基于 SpringMagic 物理追踪自动解算惯性甩尾、重力、微风与多层衣摆。")
        if ENABLE_COLLISION:
            self.tabs.setTabToolTip(3, "碰撞页：设置身体代理体、蒙皮面片、地面防穿与安全边距壳，解决衣摆穿模。")
        self.tabs.setTabToolTip(_bk_tidx, "曲线精修页：对已有动画曲线调总幅度、分轴倍率、3D 平滑去抖、错帧与自动抽稀（兼容 Bone 与 Biped）。")

        # 顶栏与公共工具
        self.btn_pick_sel.setToolTip("把视口里已经选中的这串骨骼绑定成飘带链。")
        self.btn_pick_auto.setToolTip("只要选中飘带的第一节根骨，点这里就会自动把底下整串子骨都抓进来。")
        self.btn_select_mode.setToolTip("打开后，在视口里点哪条飘带的根骨就会自动切过去（点角色身体质心不会误切）。")
        self.btn_al_toggle.setToolTip("展开/收起「骨骼动画层 (AnimLayer)」：新建一层烘焙飘带，不破坏原动画。")
        self.btn_open_anim_lib.setToolTip("打开独立「动作与姿态库 (Studio Library)」弹窗（支持 POSE/ANIM/选择集与分区双击）。")
        self.btn_font_popup.setToolTip("调节面板字号大小（10px ~ 16px，自动适配高分屏与大字号防截字）。")
        self.btn_settings.setToolTip("打开设置弹窗：换界面主题、强调色、碰撞体/边距壳外观与风向箭头外观。")
        self.btn_help.setToolTip("打开插件完整功能上手指南与常见问题速查弹窗。")

        # 骨骼动画层抽屉
        self.cmb_anim_layer.setToolTip("切换当前目标骨骼激活的动画层（Base 为基础层，新建层为非破坏工作层）。")
        self.btn_al_refresh.setToolTip("重新读取当前选中骨骼或绑定链的动画层列表。")
        self.btn_al_select_bones.setToolTip("在视口中选中场景里所有启用了动画层的骨骼。")
        self.btn_al_add.setToolTip("为当前选中的 PRS 骨骼新建并激活一层非破坏动画层（不改骨骼原色）。")
        self.btn_al_del.setToolTip("删除当前激活的工作动画层（保留基础层原动画）。")
        self.btn_al_snap_base.setToolTip("在当前帧把工作层旋转偏移归零，一键贴回 Base 基础层 Pose。")
        self.btn_al_collapse_full.setToolTip("把当前动画层按区间逐帧塌陷合并回基础层。")
        self.btn_al_collapse_sparse.setToolTip("把当前动画层按原有关键帧（含小数帧）非满帧塌陷回基础层。")
        self.btn_al_clear_all.setToolTip("删除场景中全部非基础动画层并关闭层控制器（支持 Ctrl+Z 撤销）。")

        # 造型页签
        self.btn_pad_mode.setToolTip("切换圆盘拖拽模式：自由拖拽 / 十字锁轴 / 八向 45° / 慢速精调。")
        self.btn_capture.setToolTip("记住现在这帧的骨骼姿势，造型页弯度都在此基础上叠加。")
        self.btn_reset_pose.setToolTip("把骨骼退回到刚记住的造型基准姿势。")
        self.cmb_ref_axis.setToolTip("前后/左右弯曲的参考朝向，一般保持 auto 就行；方向反了再换。")
        self.chk_additive.setToolTip("勾着就是在现有动作上继续加弯；不勾会先拉直再弯。")
        self.chk_unparent_pos.setToolTip("给没有父子连接的散装控制器也一起算位置，普通骨骼不用管。")
        self.sl_bias.setToolTip("控制整链弯曲重心：负值偏根部弯，正值偏尾梢弯。")
        self.sl_twist.setToolTip("沿飘带链切线方向螺旋扭转的总角度（正负控制顺逆时针翻面，双击名字归零）。")
        self.cmb_twist_mode.setToolTip("扭转角度从根到尾的衰减分布方式（线性 / 缓入 / 缓出 / 平滑）。")
        self.btn_curl_submenu.setToolTip("展开/收起根端与尾端局部回卷 (Curl) 参数。")
        self.sl_ca.setToolTip("根端局部回卷弯曲角度（做发根拱起或裙腰外翘，双击名字归零）。")
        self.sl_ca_plane.setToolTip("根端回卷弯曲所处的朝向平面角度（-180° ~ 180°，决定往哪个方向拱起）。")
        self.sl_ca_range.setToolTip("根端回卷影响整条链的长度百分比。")
        self.sl_cb.setToolTip("尾端局部回卷弯曲角度（做发梢卷翘或飘带卷尾，双击名字归零）。")
        self.sl_cb_plane.setToolTip("尾端回卷弯曲所处的朝向平面角度（-180° ~ 180°，决定发梢往哪个方向卷翘）。")
        self.sl_cb_range.setToolTip("尾端回卷影响整条链的长度百分比。")
        self.btn_reset_curl.setToolTip("将首尾回卷的角度、方向和范围一键归回默认值。")
        self.btn_reset_shape.setToolTip("将造型页 C 弯、S 弯、重心与扭转全部归零。")
        self.btn_key_current.setToolTip("把当前造型姿态直接写入当前帧的关键帧。")

        # 波浪页签
        self.cmb_wave_mode.setToolTip("波浪过渡方式：首帧渐入+趋近中间手K / 仅首帧渐入 / 全程恒定循环。")
        self.btn_w_scan_keys.setToolTip("扫描区间内原有手 K 关键帧作为波浪趋近锚点。")
        self.sl_w_fb.setToolTip("前后方向波浪摆动的最大角度振幅。")
        self.sl_w_side.setToolTip("左右方向波浪摆动的最大角度振幅。")
        self.sl_w_tw.setToolTip("沿骨链切线自转方向的扭转波浪振幅（营造丝带左右翻飞的层次感）。")
        self.sl_w_period.setToolTip("完成一次完整波浪起伏所需的帧数（越小摆动越快）。")
        self.sl_w_len.setToolTip("整条飘带链上同时容纳的波峰数量（波数越多 S 弯越密）。")
        self.sl_w_phase.setToolTip("波浪在起始帧的初始相位偏移角度。")
        self.sl_w_stagger.setToolTip("绑定多条链时，相邻链条依次错开的波浪相位角度。")
        self.sl_w_root.setToolTip("根部骨节的波浪振幅缩放比例（越小根部越稳）。")
        self.sl_w_tip.setToolTip("末端尾梢的波浪振幅放大倍率（>1 让尾端比根部摆得更飘逸）。")
        self.sl_w_fade_in.setToolTip("从区间首帧平滑过渡到满振幅所需的渐入帧数。")
        self.sl_w_mid_ramp.setToolTip("经过中间手 K 锚点前后平滑过渡的帧数。")
        self.chk_w_fade_out.setToolTip("勾上后临近区间尾帧时自动渐出归零，贴合原有尾帧姿态。")
        self.chk_w_rev.setToolTip("勾上后波浪方向反转，从尾梢向根部倒传（默认由根部传向尾梢）。")
        self.lbl_w_mid_keys.setToolTip("显示当前波浪页检测到的中间手K锚点帧，波浪经过这些帧时会自动平滑趋近原姿态。")
        self.btn_w_preview.setToolTip("在当前帧即时刷新一次单帧波浪姿态。")
        self.btn_w_key_cur.setToolTip("将当前帧计算出的波浪姿态直接写入关键帧。")

        # 跟随页签
        self.cmb_f_preset.setToolTip("选择内置或自定义飘带物理手感预设。")
        self.btn_f_preset_apply.setToolTip("立即套用下拉框里选中的物理参数预设。")
        self.btn_f_preset_save.setToolTip("把当前跟随物理参数保存为自定义预设（存于 Max 文档目录，升级不丢）。")
        self.btn_f_preset_del.setToolTip("删除当前选中的 [自定义] 预设（内置预设不可删除）。")
        self.cmb_f_engine.setToolTip("SpringMagic 柔和追踪（推荐，原版柔顺手感）或经典弹簧跟随（备用）。")
        self.sl_sm_spring.setToolTip("骨骼追赶原姿态的硬度（越小越飘逸大拖尾，越大越硬挺跟手）。")
        self.sl_sm_xspring.setToolTip("沿骨骼切线方向的自转/翻面跟随硬度（越小扭转延迟越明显）。")
        self.sl_sm_scale_motion.setToolTip("放大或收敛首节启动摆幅（1.0 为原版幅度，>1 更夸张，<1 更克制）。")
        self.cmb_stiff_profile.setToolTip(
            "沿飘带根→尾的软硬分配：均匀=全链一致；根硬尾软=腰肩稳重、发梢下摆飘逸；根软尾硬=适合带金属/重饰品尾坠。"
        )
        self.spn_sm_subs.setToolTip("每帧内部子帧细分数（快速挥砍/转身动作建议 2~4 步，弧线更顺且防高速穿模）。")
        self.sl_f_delay.setToolTip("经典引擎：每节骨骼相对上一节的惯性延迟帧数。")
        self.sl_f_stiff.setToolTip("经典引擎：弹簧回弹刚度（越大回位越快）。")
        self.sl_f_damp.setToolTip("经典引擎：运动阻尼（越大余震越少）。")
        self.sl_f_weight.setToolTip("经典引擎：动态跟随与原姿态的混合权重。")
        self.sl_f_tip.setToolTip("经典引擎：尾梢延迟与摆幅放大倍率。")
        self.sl_f_grav.setToolTip("世界空间重力下垂强度（正值自然下垂，负值水下/仙侠失重上浮）。")
        self.chk_f_loop.setToolTip("走跑/待机循环勾上后自动预热闭环，首尾帧姿态与速度 0° 无缝衔接；可与底栏「仅首尾 / 趋近K帧」同时开启（首尾柔顺锁回 F0 原姿）。")
        self.chk_f_root.setToolTip("勾上后第 1 节根骨也会参与惯性甩动；默认不勾以保根部稳固。")
        self.chk_f_spring.setToolTip("经典引擎：开启弹性过冲回弹效果。")
        self.btn_f_adv_toggle.setToolTip("展开/收起世界微风、迎面相对风、两帧定剪影引导、防炸限位与局部区间无缝续烘。")
        self.sl_f_wind_str.setToolTip("世界空间微风吹拂强度（>0 时在视口根骨处显示 3D 风向示意箭头）。")
        self.sl_f_wind_dir.setToolTip("微风吹拂的水平世界方向角度（-180° ~ 180°）。")
        self.sl_f_wind_gust.setToolTip("阵风强弱起伏与侧向轻颤幅度（循环模式下自动按整周期闭环）。")
        self.spn_wind_thick.setToolTip("调节视口 3D 风向示意箭头的管状粗细（视口可见，不参与渲染）。")
        self.chk_wind_vis.setToolTip("控制是否在视口中显示 3D 世界风与迎面相对风示意箭头。")
        self.sl_f_rel_wind.setToolTip(
            "迎面相对风强度：按角色实际奔跑/跳跃/转身方向自动往反方向吹，走越快吹越狠、站住自动归零（视口显示翠绿色 3D 相对风箭头实时转向）。"
        )
        self.btn_pg_capture.setToolTip("在视口手动摆好当前帧的飘带剪影后点此记录（可记 1~多个帧），物理会自动平滑拐弯贴合你的造型再自然飘动。")
        self.btn_pg_clear.setToolTip("清空已记录的所有剪影引导帧，恢复纯物理跟随解算。")
        self.lbl_pg_list.setToolTip("当前已记录的剪影引导帧号列表（解算时在这些帧附近自动平滑贴合你摆好的造型）。")
        self.sl_pg_weight.setToolTip("剪影引导的贴合权重（0.0=关闭引导，1.0=在记录帧精准贴合你摆好的造型，同时仍保持碰撞避让）。")
        self.sl_f_stagger.setToolTip("多条飘带链同时解算时，逐链轻微错开软硬度制造层次感。")
        self.sl_inertia_scale.setToolTip("高速奔跑/闪现时调小（如 0.4~0.7）柔和削弱整体位移甩尾。")
        self.sl_sm_loc_z.setToolTip("角色上下跳动 (Z 方向) 时对飘带拖尾的带动强度（不想跳起来猛甩就调小）。")
        self.sl_max_root_step.setToolTip("单帧根骨位移超阈值时截断多余惯性（0=不限），防切镜瞬移炸飘带。")
        self.sl_max_bend_deg.setToolTip("限制单节骨骼相对父骨的最大折角（0=不限），防穿折拧麻花。")
        self.sl_self_col_radius.setToolTip("多条飘带/双马尾间的轻量互斥半径（0=关闭），首帧自动记住贴近间距不弹开。")
        self.spn_part_start.setToolTip("局部区间无缝续烘的起始帧（自动承接前一帧的速度与姿态，不会回弹跳帧）。")
        self.spn_part_end.setToolTip("局部区间无缝续烘的结束帧（区间之外已调好的关键帧保持完好不动）。")
        self.btn_part_from_cur.setToolTip("把局部续烘区间设为「当前时间轴帧 ~ 主区间结束帧」。")
        self.spn_part_blend_in.setToolTip("续烘起点处与前面原动画平滑融合的过渡帧数。")
        self.spn_part_blend_out.setToolTip("续烘终点处与后面原动画平滑融合的过渡帧数。")
        self.btn_part_bake.setToolTip("只重算并覆写指定子区间，自动承接前一帧姿态与速度，区间外动画完好保留。")
        self.btn_f_z_submenu.setToolTip("展开/收起经典引擎的横向摆幅与平滑微调。")
        self.sl_f_z_amp.setToolTip("经典引擎：侧向横向摆动幅度倍率（>1 放大侧摆，<1 收敛侧摆）。")
        self.sl_f_z_trans.setToolTip("经典引擎：侧向横向摆动的平滑过渡率（越小过渡越柔和）。")
        self.btn_sm_straighten.setToolTip("把当前帧绑定链条的所有子骨一键顺直对齐根骨方向。")
        self.btn_sm_smooth_loop.setToolTip("把区间首尾帧的旋转切线设为平滑 (#smooth)，消除循环接缝顿挫。")
        self.btn_open_layer_queue.setToolTip("打开独立「多层衣摆队列」弹窗：按由里到外顺序一键烘焙多片裙摆/道袍。")

        # 底部置顶控制栏
        self.spn_start.setToolTip("全局解算、实时预览与烘焙写入的起始帧（点右侧「同步」可一键读取时间轴范围）。")
        self.spn_end.setToolTip("全局解算、实时预览与烘焙写入的结束帧（点右侧「同步」可一键读取时间轴范围）。")
        self.btn_sync_range.setToolTip("把起止帧同步成 3ds Max 时间轴当前范围。")
        self.cmb_bake_step.setToolTip("全局采样与烘焙步长：支持 1 / 0.5 / 0.25 / 0.2 / 2 帧。")
        self.chk_bake_key_only.setToolTip("只在拐点和变化大的地方打关键帧，曲线更干净好手修。")
        self.cmb_bake_sparsity.setToolTip("稀疏关键帧档位：标准 / 精细 / 极简 / 仅极值(手修)。")
        self.btn_hist_undo.setToolTip("插件历史撤回：撤回上一步面板调参、烘焙或精修操作（同时还原骨骼曲线，独立于 Max Ctrl+Z）。")
        self.btn_hist_redo.setToolTip("插件历史重做：恢复刚才用「↶」撤回的面板调参、烘焙或精修步骤。")
        self.lbl_mid_keys.setToolTip("显示当前对齐模式生效的手K或手动锚点帧列表（点「扫K」可随时重新扫描）。")
        self.cmb_live_mode.setToolTip("决定预览时直接动真实骨骼、只看 3D 飘带片，还是两者双显。")
        self.btn_live_hold_orig.setToolTip("开启预览后按住立刻回看没加飘带前的原姿态，松开切回预览。")
        self.btn_live_recache.setToolTip("改过角色身体动画或碰撞体后点一下，重新采样底层动作。")
        self.btn_live_restore_init.setToolTip("把骨骼退回开启实时预览之前首帧的原始样子。")
        self.btn_live_appearance.setToolTip("弹出 3D 飘带片外观设置（宽度 / RGB 颜色 / 不透明度）。")
        self.cmb_follow_mode.setToolTip("跟随对齐模式：自由跟随（不锁帧）/ 趋近K帧（柔顺贴合手K或手动锚点）/ 仅首尾对齐；可与「无缝循环」同时生效。")
        self.btn_scan_keys.setToolTip("重新扫描当前绑定链条在区间内的手 K 关键帧锚点。")
        self.edt_manual_align_frames.setToolTip("手动指定要对齐原姿态的中间帧号（逗号分隔，如 15, 30；留空则自动扫描手K帧）。")
        self.btn_clear_manual_align.setToolTip("清空手动填写的对齐帧，恢复自动扫描手K。")
        self.spn_f_ramp.setToolTip("经过中间对齐锚点前后平滑过渡的帧数。")
        self.spn_f_end_ramp.setToolTip("临近尾帧对齐原姿态时的平滑收尾过渡帧数。")
        self.cmb_bake_target_mode.setToolTip("全局烘焙目标：默认当前绑定链；可切为视口所选骨骼或指定节点清单。")
        self.btn_bake_pick_targets.setToolTip("把视口当前选中的骨骼名填入「指定节点」清单。")
        self.edt_bake_target_names.setToolTip("逗号分隔的指定目标骨骼名称（烘焙时写入这些节点）。")
        self.btn_live_toggle.setToolTip("边播动画边看效果，不写死关键帧；关掉自动恢复原样。")
        self.btn_f_bake.setToolTip("按当前所在页签执行主烘焙 / 曲线精修落键操作（支持插件撤回与 Ctrl+Z）。")

        # 碰撞页签
        if ENABLE_COLLISION:
            self.chk_col_enable.setToolTip("总开关：勾上后跟随预览和烘焙都会躲开碰撞体。")
            self.btn_pick_cloth_mesh.setToolTip("拾取飘带蒙皮模型（冻结时直接点也会自动按绑定骨骼反查，锁定最优按段内侧面采样）。")
            self.btn_clear_cloth_mesh.setToolTip("清除当前已绑定的飘带蒙皮模型（仅取消关联，不会删除场景中的模型）。")
            self.lbl_cloth_mesh.setToolTip("显示已绑定的飘带 Skin 蒙皮模型与采样点数，用于防止两条骨骼链之间的布面穿帮。")
            self.chk_chain_bridge.setToolTip("多条飘带链之间自动启用纬线与虚拟布面防穿（免拾取模型也能挡住双链中间穿帮）。")
            self.chk_show_cloth_pts.setToolTip("在视口里用金黄小点画出参与防穿的布面采样点。")
            self.btn_jump_hit_frame.setToolTip("在最近一次解算/烘焙发生碰撞的帧之间循环跳转，方便逐帧检查贴合效果。")
            self.btn_col_add.setToolTip("把视口当前选中的模型、几何体或代理碰撞体加入碰撞列表。")
            self.btn_col_from_bones.setToolTip("选中身体/腿部/里裙骨骼后点这里，自动穿透冻结层只截取这些骨骼驱动的局部蒙皮面片当碰撞体。")
            self.btn_make_sphere.setToolTip("一键生成代理碰撞球（选中骨骼时自动贴合骨骼并链接，未选骨时生成在质心脚下）。")
            self.btn_make_capsule.setToolTip("一键生成代理碰撞胶囊（选中骨骼时自动对齐骨长并链接）。")
            self.btn_make_more_proxy.setToolTip("更多代理碰撞体：锥台胶囊、椭球、盒体 OBB、容纳套筒(内凹)、弧形凹槽(内凹)、单向挡板。")
            self.chk_col_link_pos_only.setToolTip("勾上后，为骨骼生成代理碰撞体时只跟随位移、不随骨骼自转。")
            self.chk_sel_col_inv.setToolTip("切换选中碰撞体的「内凹容纳」模式（紫壳，把飘带限制在套筒/腔体内部）。")
            self.chk_sel_col_movr.setToolTip("为选中碰撞体启用独立安全边距，不受下方全局边距影响。")
            self.spn_sel_col_mval.setToolTip("当前选中碰撞体的独立安全边距数值（支持负值内缩贴身）。")
            self.chk_sel_col_rep.setToolTip("为选中碰撞体启用主动反斥力场，提前把飘带柔推开。")
            self.sld_sel_col_rep.setToolTip("调节选中碰撞体的主动反斥力场强度（0.00 ~ 2.00）。")
            self.btn_col_remove.setToolTip("从列表中移除选中的一个或多个碰撞体（支持 Ctrl / Shift 多选及 Delete 键，插件生成的代理体会一并删除）。")
            self.btn_col_clear.setToolTip("清空全部碰撞体列表，并删除场景里所有插件代理碰撞体与碰撞体图层。")
            self.btn_col_export.setToolTip("把当前碰撞体清单和碰撞参数导出为 JSON 配置文件，方便同角色跨镜头复用。")
            self.btn_col_import.setToolTip("导入之前导出的碰撞体 JSON 配置，自动按节点名重新绑定当前场景物体。")
            self.cmb_col_mesh_mode.setToolTip("普通网格处理方式：自动识别（单面片用精确面片、封闭体用胶囊）/ 全胶囊 / 精确面片。")
            self.spn_col_start_joint.setToolTip("从每条链的第几节骨骼开始算碰撞（0=含根骨，1=跳过根骨从第2节起算）。")
            self.cmb_margin_vis.setToolTip("视口中半透明安全边距壳的显示方式：关闭 / 仅选中 / 全部。")
            self.chk_col_floor.setToolTip("开启水平地面防穿模，防止拖地长摆/道袍扎进地板。")
            self.spn_col_floor_z.setToolTip("地面防穿模的水平高度 Z 值（单位随当前场景，点右侧「吸取高度」可直接拾取地板顶面）。")
            self.btn_pick_floor.setToolTip("吸取视口选中物体的顶面 Z 高度作为地面高度。")
            self.chk_col_floor_spread.setToolTip("角色下蹲时，着地衣摆自动沿外缘顺势向外铺开，避免往两腿中间内折。")
            self.spn_col_floor_layer_offset.setToolTip("多层裙摆着地时的额外抬高量（里层 0，中层 +0.3，外层 +0.6，防落地叠穿）。")
            self.sl_col_floor_drag.setToolTip("拖地摩擦阻力（越大着地衣摆拖拽感越明显）。")
            self.sl_col_margin.setToolTip("全局安全边距（可输负值内缩贴身；边距壳画到哪力场就作用到哪）。")
            self.sl_col_softness.setToolTip("在边距壳内部提前柔和减速滑开的软缓冲比例（0=纯硬碰撞，建议 0.45~0.70）。")
            self.sl_col_friction.setToolTip("飘带贴着身体/碰撞体表面滑过时的阻尼摩擦。")
            self.chk_col_fit_rest.setToolTip("第 0 帧原本紧贴身体的衣袖/裙摆不会被安全边距猛撑炸开，肢体踢过来照样零穿模挡住。")
    def on_open_help(self):
        dlg = HelpManualDialog(has_collision=ENABLE_COLLISION, parent=self)
        exec_dialog(dlg)

    def _sync_timeline_range(self):
        try:
            self.spn_start.setValue(int(rt.animationRange.start.frame))
            self.spn_end.setValue(int(rt.animationRange.end.frame))
        except Exception:
            self.spn_start.setValue(0)
            self.spn_end.setValue(100)
        self._refresh_detected_keys_banner()

    def _refresh_chain_banner(self):
        if self.session is None or not self.session.is_valid():
            self.lbl_chain.setText("未绑定链条（请在视口单选或多选首关节，点击「自动拾取子链」或开启「选中模式」）")
            return
        kind = "Biped CS" if self.session.has_biped() else "Bone / FK"
        if self.session.chain_count == 1:
            self.lbl_chain.setText(
                "已绑定 1 条链 ({} 节) [{}]：{} → {}（基准帧 F{}）".format(
                    self.session.total_joint_count, kind, self.session.names[0], self.session.names[-1], self.session.base_frame_num
                )
            )
        else:
            self.lbl_chain.setText(
                "已绑定 {} 条子链 (共 {} 节) [{}]：{} 等 {} 组（基准帧 F{}）".format(
                    self.session.chain_count, self.session.total_joint_count, kind, self.session.names[0], self.session.chain_count, self.session.base_frame_num
                )
            )

    def _set_status(self, msg):
        self.lbl_status.setText(msg)

    def _parse_manual_align_frames(self, sf, ef):
        if not hasattr(self, "edt_manual_align_frames"):
            return []
        raw = str(self.edt_manual_align_frames.text() or "").strip()
        if not raw:
            return []
        out = []
        for tok in re.split(r"[,，;\s；]+", raw):
            tok = tok.strip().lstrip("Ff")
            if not tok:
                continue
            try:
                val = int(round(float(tok)))
                if sf < val < ef:
                    out.append(val)
            except Exception:
                pass
        return sorted(set(out))

    def _on_manual_align_changed(self):
        self._refresh_detected_keys_banner()
        if self.live.active and self.session is not None and self.session.is_valid():
            self._schedule_live_recompute()

    def _on_clear_manual_align(self):
        if hasattr(self, "edt_manual_align_frames"):
            self.edt_manual_align_frames.clear()
        self._on_manual_align_changed()

    def _on_scan_keys_clicked(self):
        if self.live.active and self.session is not None and self.session.is_valid():
            sf, ef = self.spn_start.value(), self.spn_end.value()
            if ef < sf:
                sf, ef = ef, sf
            self.live.refresh_base_cache(self.session, sf, ef, step=self._current_bake_step())
            self.live.reset_live_physics_state()
        self._refresh_detected_keys_banner()
        if self.live.active and self.session is not None and self.session.is_valid():
            self._recompute_live_cache()

    def _refresh_detected_keys_banner(self):
        if self.session is None or not self.session.is_valid():
            self._cached_mid_keys = []
            self.lbl_mid_keys.setText("锚点帧：未绑定链条")
            if hasattr(self, "lbl_w_mid_keys"):
                self.lbl_w_mid_keys.setText("波浪锚点：未绑定链条")
            return []

        sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf

        manual_mid = self._parse_manual_align_frames(sf, ef)
        dense_skip = False
        mid_only = []
        if manual_mid:
            effective_mid = manual_mid
        else:
            keys = scan_chain_keyframe_numbers(self.session.chains, sf, ef)
            mid_only = [k for k in keys if sf < k < ef]
            span = max(1, ef - sf)
            dense_skip = len(mid_only) > max(4, int(span * 0.55))
            effective_mid = [] if dense_skip else mid_only
        self._cached_mid_keys = effective_mid

        f_mode = self.cmb_follow_mode.currentData()
        loop_on = bool(hasattr(self, "chk_f_loop") and self.chk_f_loop.isChecked())
        src_tag = "手动" if manual_mid else "手K"

        seam_diff_note = ""
        if loop_on and f_mode in ("pin_ends", "guide_keys"):
            try:
                c0 = self.session.chains[0]
                chk_nd = c0.nodes[min(1, len(c0.nodes) - 1)]
                if is_valid_node(chk_nd):
                    with pymxs.attime(sf):
                        q_s = chk_nd.transform.rotationPart
                    with pymxs.attime(ef):
                        q_e = chk_nd.transform.rotationPart
                    dot_se = abs(
                        float(q_s.x) * float(q_e.x)
                        + float(q_s.y) * float(q_e.y)
                        + float(q_s.z) * float(q_e.z)
                        + float(q_s.w) * float(q_e.w)
                    )
                    if dot_se < 0.99996:
                        seam_diff_note = "（首尾原姿不同，已按 F{} 对齐）".format(sf)
            except Exception:
                pass

        if f_mode == "free":
            self.lbl_mid_keys.setText("无缝循环（自由跟随，首尾周期闭环）" if loop_on else "自由跟随（不锁帧）")
        elif loop_on:
            if f_mode == "pin_ends":
                self.lbl_mid_keys.setText("无缝循环 + 仅首尾：首尾柔顺贴合 F{}{}".format(sf, seam_diff_note))
            elif effective_mid:
                k_str = ", ".join("F{}".format(k) for k in effective_mid[:10])
                self.lbl_mid_keys.setText("无缝循环 + 趋近K帧：首尾贴合 F{} · 中间{} [{}]{}".format(sf, src_tag, k_str, seam_diff_note))
            else:
                self.lbl_mid_keys.setText("无缝循环 + 趋近K帧：首尾贴合 F{}（未检出中间手K）{}".format(sf, seam_diff_note))
        elif f_mode == "pin_ends":
            self.lbl_mid_keys.setText("首尾对齐：首 F{} · 尾 F{}".format(sf, ef))
        elif dense_skip:
            self.lbl_mid_keys.setText(
                "检测到密集关键帧（{}f）已跳过；当前对齐首 F{} / 尾 F{}（可在上方手动填中间帧）".format(len(mid_only), sf, ef)
            )
        elif effective_mid:
            k_str = ", ".join("F{}".format(k) for k in effective_mid[:12])
            if len(effective_mid) > 12:
                k_str += " 等{}帧".format(len(effective_mid))
            self.lbl_mid_keys.setText("对齐锚点（{}）：首 F{} · 中间 [{}] · 尾 F{}".format(src_tag, sf, k_str, ef))
        else:
            self.lbl_mid_keys.setText("对齐锚点：首 F{} · 尾 F{}（未检出中间手K帧）".format(sf, ef))

        if hasattr(self, "lbl_w_mid_keys"):
            w_mode = self.cmb_wave_mode.currentData()
            tail_txt = " + 尾 F{} 渐出".format(ef) if self.chk_w_fade_out.isChecked() else ""
            if w_mode == "constant":
                self.lbl_w_mid_keys.setText("全程恒定波浪")
            elif w_mode == "fade_in_only":
                self.lbl_w_mid_keys.setText("首 F{} 渐入（{}f）{}".format(sf, int(self.sl_w_fade_in.value()), tail_txt))
            elif effective_mid:
                k_str = ", ".join("F{}".format(k) for k in effective_mid[:10])
                self.lbl_w_mid_keys.setText("首 F{} 渐入 · 中间对齐 [{}]{}".format(sf, k_str, tail_txt))
            else:
                self.lbl_w_mid_keys.setText("首 F{} 渐入{}".format(sf, tail_txt))

        return effective_mid

    def _on_wave_mode_changed(self, *_args):
        self._refresh_detected_keys_banner()
        self._schedule_live_recompute()

    def _sync_align_detail_visibility(self):
        if hasattr(self, "align_detail_row_w") and hasattr(self, "cmb_follow_mode"):
            mode = self.cmb_follow_mode.currentData() or "free"
            self.align_detail_row_w.setVisible(mode != "free")

    def _on_follow_mode_changed(self):
        self._sync_align_detail_visibility()
        self._refresh_detected_keys_banner()
        self._schedule_live_recompute()




    # ---- 长按 ESC 中断烘焙进度 ----
    def _begin_bake_session(self, title="烘焙中"):
        self._bake_cancel_requested = False
        self._esc_press_ts = None
        self.grabKeyboard()
        self._set_status("{}...（长按 ESC 键约 0.45 秒可随时中断并还原）".format(title))
        QtWidgets.QApplication.processEvents()

    def _end_bake_session(self):
        try:
            self.releaseKeyboard()
        except Exception:
            pass
        self._esc_press_ts = None

    def eventFilter(self, obj, event):
        if ENABLE_COLLISION and obj is getattr(self, "lst_colliders", None):
            if event.type() == QtCore.QEvent.KeyPress and event.key() == QtCore.Qt.Key_Delete:
                self.on_remove_selected_collider()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            import time
            now = time.monotonic()
            if self._esc_press_ts is None:
                self._esc_press_ts = now
            elif (now - self._esc_press_ts) >= 0.45:
                self._bake_cancel_requested = True
                self._set_status("检测到长按 ESC，正在安全中断烘焙并还原...")
            event.accept()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            self._esc_press_ts = None
            event.accept()
            return
        super().keyReleaseEvent(event)

    def _current_bake_step(self):
        if hasattr(self, "cmb_bake_step"):
            val = self.cmb_bake_step.currentData()
            if val is not None:
                return max(0.05, float(val))
        return 1.0

    def _on_bake_step_changed(self, *_args):
        if self.live.active and self.session is not None and self.session.is_valid():
            self._schedule_live_recompute()

    def _on_part_range_from_current(self):
        cur_f = int(round(float(rt.currentTime.frame)))
        ef = self.spn_end.value()
        self.spn_part_start.setValue(cur_f)
        self.spn_part_end.setValue(max(cur_f + 1, ef))
        self._set_status("已将局部续烘区间设为 F{} ~ F{}。".format(self.spn_part_start.value(), self.spn_part_end.value()))

    def _on_toggle_follow_adv_submenu(self, checked):
        if hasattr(self, "grp_f_adv"):
            self.grp_f_adv.setVisible(bool(checked))
        self.btn_f_adv_toggle.setText(
            "▾ 进阶微调（微风 / 迎面风 / 剪影引导 / 防炸 / 局部续烘）"
            if checked
            else "▸ 进阶微调（微风 / 迎面风 / 剪影引导 / 防炸 / 局部续烘）"
        )

    def _on_toggle_follow_z_submenu(self, checked):
        if hasattr(self, "grp_f_z_sub"):
            self.grp_f_z_sub.setVisible(bool(checked))
        self.btn_f_z_submenu.setText(
            "▾ 经典 Z 轴横向微调" if checked else "▸ 经典 Z 轴横向微调"
        )

    def _sync_bottom_bake_btn(self, tab_idx=None):
        if not hasattr(self, "btn_f_bake"):
            return
        idx = self.tabs.currentIndex() if tab_idx is None else int(tab_idx)
        bk_idx = 4 if ENABLE_COLLISION else 3
        if idx == 0:
            self.btn_f_bake.setText("烘焙造型到时间区间")
            self.btn_f_bake.setToolTip("将当前「造型」页的 C弯/S弯/扭转/回卷结果按起止帧批量烘焙到目标骨骼（支持撤回与 Ctrl+Z）。")
        elif idx == 1:
            self.btn_f_bake.setText("烘焙波浪到骨骼")
            self.btn_f_bake.setToolTip("将当前「波浪」页的周期起伏动画按起止帧批量烘焙到目标骨骼（支持稀疏 K 帧与撤回）。")
        elif idx == bk_idx:
            self.btn_f_bake.setText("应用全部曲线精修")
            self.btn_f_bake.setToolTip("一键按顺序将当前修改过的「幅度/XYZ/平滑」与「错帧」落键到目标骨骼（合并为单次 Ctrl+Z，写完自动归零防误叠）。")
        else:
            self.btn_f_bake.setText("烘焙惯性跟随到骨骼")
            self.btn_f_bake.setToolTip("运行物理惯性跟随与碰撞防穿解算，并将结果按起止帧写入目标骨骼（支持稀疏 K 帧、长按 ESC 中断与撤回）。")

    def _on_bottom_primary_action(self):
        idx = self.tabs.currentIndex()
        bk_idx = 4 if ENABLE_COLLISION else 3
        if idx == 0:
            self.on_bake_shape_range()
        elif idx == 1:
            self.on_bake_wave()
        elif idx == bk_idx:
            if hasattr(self, "bk_tab") and self.bk_tab is not None:
                self.bk_tab.on_apply_all()
        else:
            self.on_bake_follow()

    def on_pick_wind_arrow_color(self, parent_dlg=None, on_change_cb=None):
        orig_rgb = tuple(int(c) for c in getattr(self, "_wind_arrow_color", (90, 230, 255)))[:3]
        dlg = ColorWheelDialog(
            title="自定义 3D 风向示意箭头颜色 (RGB)",
            initial_rgb=orig_rgb,
            lang="zh",
            parent=parent_dlg or self,
        )

        def _apply_col(rgb):
            self._wind_arrow_color = tuple(int(c) for c in rgb)
            if hasattr(self, "sw_wind_color"):
                self.sw_wind_color.set_rgb(self._wind_arrow_color)
            if callable(on_change_cb):
                try:
                    on_change_cb(self._wind_arrow_color)
                except Exception:
                    pass
            self._sync_wind_arrow_visual()

        dlg.colorChanged.connect(_apply_col)
        if exec_dialog(dlg):
            self._schedule_persist_prefs()
            if self.session is None or not self.session.is_valid() or (hasattr(self, "sl_f_wind_str") and float(self.sl_f_wind_str.value()) <= 1e-4):
                self._set_status("已保存风向箭头颜色（绑定链条并调大「微风强度」后视口立即显示）。")
        else:
            _apply_col(orig_rgb)

    def _on_wind_arrow_width_changed(self, val):
        self._wind_arrow_width = max(0.05, min(20.0, float(val)))
        if hasattr(self, "spn_wind_thick") and abs(self.spn_wind_thick.value() - self._wind_arrow_width) > 1e-4:
            self.spn_wind_thick.blockSignals(True)
            self.spn_wind_thick.setValue(self._wind_arrow_width)
            self.spn_wind_thick.blockSignals(False)
        self._sync_wind_arrow_visual()
        self._schedule_persist_prefs()
        if self.session is None or not self.session.is_valid() or (hasattr(self, "sl_f_wind_str") and float(self.sl_f_wind_str.value()) <= 1e-4):
            self._set_status("已设置风向箭头粗细 {:.2f}（绑定链条并调大「微风强度」后视口立即显示）。".format(self._wind_arrow_width))

    def _on_wind_arrow_visible_toggled(self, checked):
        self._wind_arrow_visible = bool(checked)
        if hasattr(self, "chk_wind_vis") and self.chk_wind_vis.isChecked() != self._wind_arrow_visible:
            self.chk_wind_vis.blockSignals(True)
            self.chk_wind_vis.setChecked(self._wind_arrow_visible)
            self.chk_wind_vis.blockSignals(False)
        self._sync_wind_arrow_visual()
        self._schedule_persist_prefs()

    def _clear_rel_wind_arrow_visual(self):
        try:
            nd = rt.getNodeByName("__PiaoDai_RelWindArrow__", exact=True)
            if nd is not None and rt.isValidNode(nd):
                with pymxs.undo(False):
                    rt.delete(nd)
        except Exception:
            pass

    def _clear_wind_arrow_visual(self):
        try:
            nd = rt.getNodeByName("__PiaoDai_WindArrow__", exact=True)
            if nd is not None and rt.isValidNode(nd):
                with pymxs.undo(False):
                    rt.delete(nd)
        except Exception:
            pass
        self._clear_rel_wind_arrow_visual()

    def _draw_3d_arrow_spline(self, node_name, mat_name, origin3, dir_vec3, rgb3, thickness):
        import math as _m
        bx, by, bz = float(origin3[0]), float(origin3[1]), float(origin3[2])
        vx, vy, vz = float(dir_vec3[0]), float(dir_vec3[1]), float(dir_vec3[2])
        vlen = _m.sqrt(vx * vx + vy * vy + vz * vz)
        if vlen <= 1e-5:
            return
        ux, uy, uz = vx / vlen, vy / vlen, vz / vlen
        if abs(uz) < 0.85:
            ax, ay, az = -uy, ux, 0.0
        else:
            ax, ay, az = 1.0, 0.0, 0.0
        al = _m.sqrt(ax * ax + ay * ay + az * az) or 1.0
        ax, ay, az = (ax / al) * (vlen * 0.22), (ay / al) * (vlen * 0.22), (az / al) * (vlen * 0.22)
        px, py, pz = bx + vx * 0.72, by + vy * 0.72, bz + vz * 0.72
        tx, ty, tz = bx + vx, by + vy, bz + vz
        with pymxs.animate(False), pymxs.undo(False):
            old = rt.getNodeByName(node_name, exact=True)
            if old is not None and rt.isValidNode(old):
                rt.delete(old)
            sp = rt.SplineShape(name=node_name)
            idx_s = rt.addNewSpline(sp)
            rt.addKnot(sp, idx_s, rt.Name("corner"), rt.Name("line"), rt.Point3(bx, by, bz))
            rt.addKnot(sp, idx_s, rt.Name("corner"), rt.Name("line"), rt.Point3(tx, ty, tz))
            idx_h = rt.addNewSpline(sp)
            rt.addKnot(sp, idx_h, rt.Name("corner"), rt.Name("line"), rt.Point3(px + ax, py + ay, pz + az))
            rt.addKnot(sp, idx_h, rt.Name("corner"), rt.Name("line"), rt.Point3(tx, ty, tz))
            rt.addKnot(sp, idx_h, rt.Name("corner"), rt.Name("line"), rt.Point3(px - ax, py - ay, pz - az))
            sp.render_displayRenderMesh = True
            sp.render_renderable = False
            sp.render_rectangular = False
            sp.render_thickness = thickness
            sp.render_sides = 8
            try:
                sp.render_viewport_thickness = thickness
                sp.render_viewport_sides = 8
            except Exception:
                pass
            sp.render_useViewportSettings = False
            rt.updateShape(sp)
            sp.wirecolor = rt.Color(rgb3[0], rgb3[1], rgb3[2])
            if ENABLE_COLLISION:
                try:
                    sp.material = collision_solver._get_or_create_collider_material(
                        mat_name, rgb3, 100.0, self_illum=92.0
                    )
                except Exception:
                    pass
            try:
                if sp.layer is not None and (bool(sp.layer.isHidden) or bool(sp.layer.isFrozen)):
                    def_lyr = rt.LayerManager.getLayer(0)
                    if def_lyr is not None:
                        def_lyr.addNode(sp)
            except Exception:
                pass
            sp.isHidden = False
            sp.renderable = False
            sp.castShadows = False
            sp.receiveShadows = False
            sp.isFrozen = True
            sp.showFrozenInGray = False

    def _sync_rel_wind_arrow_visual(self, cur_frame=None, redraw=True):
        """在视口根骨处显示翠绿色 3D 迎面相对风箭头（实时指向当前帧角色移动的反方向）。"""
        rw_str = float(self.sl_f_rel_wind.value()) if hasattr(self, "sl_f_rel_wind") else 0.0
        if (not getattr(self, "_wind_arrow_visible", True)) or rw_str <= 1e-4 or self.session is None or not self.session.is_valid():
            self._clear_rel_wind_arrow_visual()
            return
        try:
            import math as _m
            root_nd = self.session.chains[0].nodes[0]
            if not is_valid_node(root_nd):
                self._clear_rel_wind_arrow_visual()
                return
            cf = float(rt.currentTime.frame) if cur_frame is None else float(cur_frame)
            p_now = None
            p_prev = None
            dt_f = 1.0
            if self.live.active and getattr(self.live, "_base_bindings", None):
                bb = self.live._base_bindings
                fk_now = int(round(cf)) if int(round(cf)) in bb else cf
                if fk_now in bb and bb[fk_now]:
                    p_now = bb[fk_now][0]["positions"][0]
                    fk_prev = fk_now - 1
                    if fk_prev in bb and bb[fk_prev]:
                        p_prev = bb[fk_prev][0]["positions"][0]
                        dt_f = 1.0
                    elif (fk_now + 1) in bb and bb[fk_now + 1]:
                        p_next = bb[fk_now + 1][0]["positions"][0]
                        p_prev = (2.0 * p_now[0] - p_next[0], 2.0 * p_now[1] - p_next[1], 2.0 * p_now[2] - p_next[2])
                        dt_f = 1.0
            if p_now is None or p_prev is None:
                with safe_redraw_off():
                    with pymxs.attime(cf):
                        r_now = root_nd.transform.row4
                        p_now = (float(r_now.x), float(r_now.y), float(r_now.z))
                    with pymxs.attime(cf - 1.0):
                        r_pr = root_nd.transform.row4
                        p_prev = (float(r_pr.x), float(r_pr.y), float(r_pr.z))
                    if _m.sqrt((p_now[0] - p_prev[0]) ** 2 + (p_now[1] - p_prev[1]) ** 2 + (p_now[2] - p_prev[2]) ** 2) <= 1e-5:
                        with pymxs.attime(cf + 1.0):
                            r_nx = root_nd.transform.row4
                            p_nx = (float(r_nx.x), float(r_nx.y), float(r_nx.z))
                        p_prev = (2.0 * p_now[0] - p_nx[0], 2.0 * p_now[1] - p_nx[1], 2.0 * p_now[2] - p_nx[2])
            d_root = (p_now[0] - p_prev[0], p_now[1] - p_prev[1], p_now[2] - p_prev[2])
            ch_len = max(1e-3, sum(self.session.base_state.get("lengths") or [10.0]))
            mrs = float(self.sl_max_root_step.value()) if hasattr(self, "sl_max_root_step") else 0.0
            rw_vec = compute_relative_wind_vector(d_root, dt_f, ch_len, rw_str, max_root_step=mrs)
            rw_mag = _m.sqrt(rw_vec[0] ** 2 + rw_vec[1] ** 2 + rw_vec[2] ** 2)
            if rw_mag <= 1e-4:
                self._clear_rel_wind_arrow_visual()
                return
            w_thick = max(0.05, min(20.0, float(getattr(self, "_wind_arrow_width", 2.0))))
            length = max(8.0, min(60.0, 12.0 + rw_mag * 18.0))
            inv_m = length / rw_mag
            z_off = max(2.0, w_thick * 1.5) if (hasattr(self, "sl_f_wind_str") and float(self.sl_f_wind_str.value()) > 1e-4) else 0.0
            rw_rgb = tuple(max(0, min(255, int(c))) for c in getattr(self, "_rel_wind_arrow_color", (64, 240, 175)))[:3]
            self._draw_3d_arrow_spline(
                "__PiaoDai_RelWindArrow__",
                "__PiaoDai_RelWindArrowMat__",
                (p_now[0], p_now[1], p_now[2] + z_off),
                (rw_vec[0] * inv_m, rw_vec[1] * inv_m, rw_vec[2] * inv_m),
                rw_rgb,
                w_thick,
            )
            if redraw:
                rt.redrawViews()
        except Exception:
            pass

    def _sync_wind_arrow_visual(self):
        w_str = float(self.sl_f_wind_str.value()) if hasattr(self, "sl_f_wind_str") else 0.0
        vis_on = bool(getattr(self, "_wind_arrow_visible", True))
        if (not vis_on) or self.session is None or not self.session.is_valid():
            self._clear_wind_arrow_visual()
            return
        drawn_any = False
        if w_str > 1e-4:
            try:
                import math as _m
                w_dir = float(self.sl_f_wind_dir.value()) if hasattr(self, "sl_f_wind_dir") else 0.0
                rad = _m.radians(w_dir)
                r0 = self.session.chains[0].nodes[0].transform.row4
                base_p = (float(r0.x), float(r0.y), float(r0.z))
                length = max(8.0, min(60.0, 14.0 + w_str * 18.0))
                w_col = tuple(max(0, min(255, int(c))) for c in getattr(self, "_wind_arrow_color", (90, 230, 255)))[:3]
                w_thick = max(0.05, min(20.0, float(getattr(self, "_wind_arrow_width", 2.0))))
                self._draw_3d_arrow_spline(
                    "__PiaoDai_WindArrow__",
                    "__PiaoDai_WindArrowMat__",
                    base_p,
                    (_m.cos(rad) * length, _m.sin(rad) * length, 0.0),
                    w_col,
                    w_thick,
                )
                drawn_any = True
            except Exception:
                pass
        else:
            try:
                nd = rt.getNodeByName("__PiaoDai_WindArrow__", exact=True)
                if nd is not None and rt.isValidNode(nd):
                    with pymxs.undo(False):
                        rt.delete(nd)
            except Exception:
                pass
        self._sync_rel_wind_arrow_visual(redraw=False)
        if drawn_any or (hasattr(self, "sl_f_rel_wind") and float(self.sl_f_rel_wind.value()) > 1e-4):
            rt.redrawViews()

    def _refresh_pose_guide_label(self):
        if not hasattr(self, "lbl_pg_list"):
            return
        if not self._pose_guides:
            self.lbl_pg_list.setText("未记帧")
            return
        fs = sorted(self._pose_guides.keys(), key=lambda x: float(x))
        txt = "已记: " + ", ".join("F{}".format(int(f) if abs(float(f) - round(float(f))) < 1e-4 else round(float(f), 2)) for f in fs[:6])
        if len(fs) > 6:
            txt += " 等{}帧".format(len(fs))
        self.lbl_pg_list.setText(txt)

    def on_capture_pose_guide(self):
        """记录当前视口里摆好的飘带剪影作为物理引导锚点帧（可记 1~多个帧）。"""
        if not self._ensure_session():
            return
        _cf_raw = float(rt.currentTime.frame)
        cur_f = int(round(_cf_raw)) if abs(_cf_raw - round(_cf_raw)) < 1e-4 else round(_cf_raw, 4)
        chains_wf = []
        for ch in self.session.chains:
            wf_c = []
            for nd in ch.nodes:
                if not is_valid_node(nd):
                    self._set_status("记录剪影失败：绑定链条中存在失效骨骼。")
                    return
                rot_m, _sc, _pos = get_matrix_components(nd.transform)
                wf_c.append(rot_m)
            chains_wf.append(wf_c)
        self._pose_guides[cur_f] = chains_wf
        self._refresh_pose_guide_label()
        self._schedule_live_recompute()
        self._set_status("已记录 F{} 为剪影引导帧（共 {} 帧；物理将平滑拐弯贴合该造型并继续飘动）。".format(cur_f, len(self._pose_guides)))

    def on_clear_pose_guides(self):
        self._pose_guides.clear()
        self._refresh_pose_guide_label()
        self._schedule_live_recompute()
        self._set_status("已清空所有剪影引导帧，恢复纯物理跟随。")

    def _resolve_scene_config_key(self):
        try:
            fp = str(rt.maxFilePath or "").strip()
            fn = str(rt.maxFileName or "").strip()
            if fn:
                full = os.path.normcase(os.path.normpath(os.path.join(fp, fn))) if fp else fn.lower()
                return full
        except Exception:
            pass
        return "__untitled__"

    def _scene_configs_json_path(self):
        return _resolve_max_docs_preset_path().parent / "scene_configs.json"

    def _save_scene_appdata(self):
        """将当前镜头的绑定链、碰撞体与物理/碰撞参数保存到插件文档配置目录（绝不写入 .max 文件）。"""
        try:
            key = self._resolve_scene_config_key()
            chains_names = [[str(n.name) for n in ch.nodes if is_valid_node(n)] for ch in self.session.chains] if (self.session and self.session.is_valid()) else []
            col_items = []
            cloth_names = []
            col_en = False
            col_params = {}
            if ENABLE_COLLISION:
                col_en = bool(hasattr(self, "chk_col_enable") and self.chk_col_enable.isChecked())
                for e in self._valid_collider_entries():
                    if e.get("submesh_spec") is None and is_valid_node(e.get("node")):
                        col_items.append({"name": str(e["node"].name), "cfg": dict(self._get_collider_cfg(e["cid"]))})
                c_nds = [n for n in (self._cloth_mesh_nodes or []) if is_valid_node(n)]
                if not c_nds and is_valid_node(self._cloth_mesh_node):
                    c_nds = [self._cloth_mesh_node]
                cloth_names = [str(n.name) for n in c_nds]
                col_params = {
                    "margin": float(self.sl_col_margin.value()),
                    "softness": float(self.sl_col_softness.value()),
                    "friction": float(self.sl_col_friction.value()),
                    "fit_rest": bool(self.chk_col_fit_rest.isChecked()),
                    "floor_enabled": bool(self.chk_col_floor.isChecked()),
                    "floor_z": float(self.spn_col_floor_z.value()),
                    "floor_spread": bool(self.chk_col_floor_spread.isChecked()),
                    "floor_drag": float(self.sl_col_floor_drag.value()),
                    "floor_layer_offset": float(self.spn_col_floor_layer_offset.value()),
                    "chain_bridge": bool(self.chk_chain_bridge.isChecked()),
                    "start_joint": int(self.spn_col_start_joint.value()),
                }
            payload = {
                "v": 254,
                "ts": int(time.time()),
                "chains": chains_names,
                "colliders": col_items,
                "col_enable": col_en,
                "col_params": col_params,
                "cloth_meshes": cloth_names,
                "follow_payload": self._current_follow_preset_payload(),
                "follow_mode": self.cmb_follow_mode.currentData() or "free",
                "manual_align": str(self.edt_manual_align_frames.text() or "") if hasattr(self, "edt_manual_align_frames") else "",
                "layer_queue": self._serialize_layer_queue_for_disk(),
            }
            path = self._scene_configs_json_path()
            all_cfgs = {}
            if path.is_file():
                try:
                    raw_all = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw_all, dict):
                        all_cfgs = raw_all
                except Exception:
                    all_cfgs = {}
            all_cfgs[key] = payload
            if len(all_cfgs) > 50:
                sorted_keys = sorted(all_cfgs.keys(), key=lambda k: int((all_cfgs[k] or {}).get("ts", 0)))
                for old_k in sorted_keys[:-50]:
                    all_cfgs.pop(old_k, None)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(all_cfgs, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    def _load_scene_appdata(self):
        """从插件文档配置目录按当前 .max 文件路径自动恢复上次调好的链条与物理/碰撞参数。"""
        try:
            path = self._scene_configs_json_path()
            if not path.is_file():
                return
            all_cfgs = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(all_cfgs, dict):
                return
            data = all_cfgs.get(self._resolve_scene_config_key())
            if not isinstance(data, dict):
                return
            chains_raw = data.get("chains") or []
            if chains_raw and (self.session is None or not self.session.is_valid()):
                rebuilt = []
                for nm_list in chains_raw:
                    nds = [n for n in [rt.getNodeByName(str(nm), exact=True) for nm in nm_list] if is_valid_node(n)]
                    if len(nds) >= 2:
                        rebuilt.append(nds)
                if rebuilt:
                    self.session = ChainSession(rebuilt, ref_axis_mode=self.cmb_ref_axis.currentText())
            fp = data.get("follow_payload")
            if isinstance(fp, dict):
                self._apply_follow_payload_to_widgets(fp)
            if "follow_mode" in data and hasattr(self, "cmb_follow_mode"):
                fm_v = str(data.get("follow_mode") or "free")
                self.cmb_follow_mode.blockSignals(True)
                for _i_fm in range(self.cmb_follow_mode.count()):
                    if self.cmb_follow_mode.itemData(_i_fm) == fm_v:
                        self.cmb_follow_mode.setCurrentIndex(_i_fm)
                        break
                self.cmb_follow_mode.blockSignals(False)
                self._sync_align_detail_visibility()
            if "manual_align" in data and hasattr(self, "edt_manual_align_frames"):
                self.edt_manual_align_frames.blockSignals(True)
                self.edt_manual_align_frames.setText(str(data.get("manual_align") or ""))
                self.edt_manual_align_frames.blockSignals(False)
            if ENABLE_COLLISION:
                if data.get("colliders"):
                    entries = self._valid_collider_entries()
                    ex_h = {int(e["node"].inode.handle) for e in entries if e.get("submesh_spec") is None}
                    for it in data["colliders"]:
                        nd = rt.getNodeByName(str(it.get("name", "")), exact=True)
                        if nd is not None and is_valid_node(nd):
                            h = int(nd.inode.handle)
                            if h not in ex_h:
                                self._collider_entries.append({"cid": h, "node": nd, "submesh_spec": None, "label": str(nd.name)})
                                ex_h.add(h)
                            if isinstance(it.get("cfg"), dict):
                                self._collider_item_cfg[h] = dict(it["cfg"])
                    self._sync_collider_nodes_mirror()
                    self._refresh_collider_list_ui()
                cp = data.get("col_params")
                if isinstance(cp, dict):
                    self.sl_col_margin.set_value(float(cp.get("margin", 0.50)), emit=False)
                    self.sl_col_softness.set_value(float(cp.get("softness", 0.55)), emit=False)
                    self.sl_col_friction.set_value(float(cp.get("friction", 0.25)), emit=False)
                    self.sl_col_floor_drag.set_value(float(cp.get("floor_drag", self.sl_col_floor_drag.value())), emit=False)
                    fl_on = bool(cp.get("floor_enabled", False))
                    for _w in (
                        self.chk_col_fit_rest,
                        self.chk_col_floor,
                        self.spn_col_floor_z,
                        self.chk_col_floor_spread,
                        self.spn_col_floor_layer_offset,
                        self.chk_chain_bridge,
                        self.spn_col_start_joint,
                    ):
                        _w.blockSignals(True)
                    try:
                        self.chk_col_fit_rest.setChecked(bool(cp.get("fit_rest", True)))
                        self.chk_col_floor.setChecked(fl_on)
                        self.spn_col_floor_z.setValue(float(cp.get("floor_z", 0.0)))
                        if "floor_spread" in cp:
                            self.chk_col_floor_spread.setChecked(bool(cp.get("floor_spread")))
                        if "floor_layer_offset" in cp:
                            self.spn_col_floor_layer_offset.setValue(float(cp.get("floor_layer_offset")))
                        if "chain_bridge" in cp:
                            self.chk_chain_bridge.setChecked(bool(cp.get("chain_bridge")))
                        self.spn_col_start_joint.setValue(int(cp.get("start_joint", 1)))
                    finally:
                        for _w in (
                            self.chk_col_fit_rest,
                            self.chk_col_floor,
                            self.spn_col_floor_z,
                            self.chk_col_floor_spread,
                            self.spn_col_floor_layer_offset,
                            self.chk_chain_bridge,
                            self.spn_col_start_joint,
                        ):
                            _w.blockSignals(False)
                    if hasattr(self, "floor_extra_box"):
                        self.floor_extra_box.setVisible(fl_on)
                if data.get("cloth_meshes") and self.session is not None and self.session.is_valid():
                    c_nds = [n for n in [rt.getNodeByName(str(nm), exact=True) for nm in data["cloth_meshes"]] if is_valid_node(n)]
                    picked_infos = []
                    for cn in c_nds:
                        inf, _m = collision_solver.extract_skinned_cloth_samples(cn, self.session, sample_mode="segment_inner")
                        if inf and inf.get("samples"):
                            picked_infos.append(inf)
                    if len(picked_infos) == 1:
                        self._cloth_mesh_node = picked_infos[0]["node"]
                        self._cloth_mesh_nodes = [picked_infos[0]["node"]]
                        self._cloth_mesh_info = picked_infos[0]
                        self._refresh_cloth_mesh_banner()
                    elif len(picked_infos) > 1:
                        all_samples = []
                        for m_i, inf in enumerate(picked_infos):
                            for s_i, smp in enumerate(inf["samples"]):
                                s_copy = dict(smp)
                                s_copy["id"] = ("skin", m_i, s_i)
                                all_samples.append(s_copy)
                        self._cloth_mesh_node = picked_infos[0]["node"]
                        self._cloth_mesh_nodes = [inf["node"] for inf in picked_infos if is_valid_node(inf.get("node"))]
                        self._cloth_mesh_info = {
                            "node": picked_infos[0]["node"],
                            "name": "、".join(inf["name"] for inf in picked_infos[:2]) + (" 等{}件".format(len(picked_infos)) if len(picked_infos) > 2 else ""),
                            "handle": picked_infos[0]["handle"],
                            "total_verts": sum(inf["total_verts"] for inf in picked_infos),
                            "matched_verts": sum(inf["matched_verts"] for inf in picked_infos),
                            "matched_bones": sum(inf["matched_bones"] for inf in picked_infos),
                            "sample_count": len(all_samples),
                            "bridge_count": sum(inf["bridge_count"] for inf in picked_infos),
                            "samples": all_samples,
                        }
                        self._refresh_cloth_mesh_banner()
                if data.get("col_enable") and hasattr(self, "chk_col_enable"):
                    self.chk_col_enable.blockSignals(True)
                    self.chk_col_enable.setChecked(True)
                    self.col_settings_box.setEnabled(True)
                    self.chk_col_enable.blockSignals(False)
            raw_lq = data.get("layer_queue")
            if isinstance(raw_lq, list) and raw_lq:
                self._layer_queue = [dict(it) for it in raw_lq if isinstance(it, dict)]
                self._refresh_layer_queue_ui()
            self._sync_wind_arrow_visual()
        except Exception:
            pass

    def _on_main_tab_changed(self, tab_idx):
        self._sync_bottom_bake_btn(tab_idx)
        self._sync_preview_visibility(tab_idx)
        bk_idx = 4 if ENABLE_COLLISION else 3
        if int(tab_idx) == bk_idx and hasattr(self, "bk_tab") and self.bk_tab is not None:
            self.bk_tab.on_tab_activated()
        if self.live.active:
            if tab_idx in (0, 1, 2) or int(tab_idx) == bk_idx:
                self._live_source_tab = int(tab_idx)
                self._schedule_live_recompute()
            elif tab_idx == 3 and ENABLE_COLLISION:
                self._schedule_live_recompute()

    def _check_long_esc_aborted(self, frame_num, end_f):
        now = time.monotonic()
        if (now - self._last_esc_poll_ts) >= 0.075:
            self._last_esc_poll_ts = now
            QtWidgets.QApplication.processEvents()
            try:
                import ctypes
                vk_esc = ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000
                if vk_esc:
                    if self._esc_press_ts is None:
                        self._esc_press_ts = now
                    elif (now - self._esc_press_ts) >= 0.45:
                        self._bake_cancel_requested = True
                else:
                    self._esc_press_ts = None
            except Exception:
                pass
            if not self._bake_cancel_requested:
                self._set_status("正在烘焙第 {} / {} 帧...（长按 ESC 可中断）".format(frame_num, end_f))
        return bool(self._bake_cancel_requested)

    # ---- 插件独立撤回上一步 / 重做下一步历史记录 ----
    def _capture_scene_chain_snapshot(self, single_frame_only=False, custom_nodes=None, frame_range=None):
        """抓拍当前绑定链条（或指定骨骼列表）的关键帧/姿态快照（支持单帧与区间无损撤回）。"""
        if custom_nodes is not None:
            valid_custom = [nd for nd in custom_nodes if is_valid_node(nd)]
            if not valid_custom:
                return None
            node_groups = [valid_custom]
            bip_groups = [[is_biped_node(nd) for nd in valid_custom]]
        else:
            if self.session is None or not self.session.is_valid():
                return None
            node_groups = [c.nodes for c in self.session.chains]
            bip_groups = [c.biped_flags for c in self.session.chains]

        if frame_range is not None:
            sf, ef = int(frame_range[0]), int(frame_range[1])
        else:
            sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        _cf_raw = float(rt.currentTime.frame)
        cur_f = int(round(_cf_raw)) if abs(_cf_raw - round(_cf_raw)) < 1e-4 else round(_cf_raw, 4)
        if single_frame_only:
            frames = [cur_f]
            scan_sf, scan_ef = cur_f, cur_f
        else:
            step_snap = self._current_bake_step()
            base_fl = build_bake_frame_list(sf, ef, step=step_snap)
            frames = sorted(set(base_fl + ([cur_f] if (sf <= cur_f <= ef) else [])), key=lambda x: float(x))
            scan_sf, scan_ef = sf, ef

        def _norm_kf(t_val):
            fv = float(t_val)
            return int(round(fv)) if abs(fv - round(fv)) < 1e-4 else round(fv, 4)

        orig_keys_by_handle = {}
        biped_orig_keys_by_handle = {}
        prs_nodes_list = []
        biped_nodes_list = []
        extra_exact_frames = set()
        for nds, bflags in zip(node_groups, bip_groups):
            for i, node in enumerate(nds):
                if not is_valid_node(node):
                    continue
                h = int(node.inode.handle)
                if bflags[i]:
                    if h not in biped_orig_keys_by_handle:
                        exact_ts = get_node_rot_key_times(node, scan_sf, scan_ef)
                        kset = {_norm_kf(kt) for kt in exact_ts} if exact_ts else set()
                        biped_orig_keys_by_handle[h] = kset
                        if not single_frame_only:
                            extra_exact_frames |= kset
                        biped_nodes_list.append(node)
                else:
                    if h not in orig_keys_by_handle:
                        exact_ts = get_node_rot_key_times(node, scan_sf, scan_ef)
                        if exact_ts:
                            kset = {_norm_kf(kt) for kt in exact_ts}
                        else:
                            kset = {_norm_kf(kt) for kt in scan_node_keyframe_numbers(node, scan_sf, scan_ef)}
                        orig_keys_by_handle[h] = kset
                        if not single_frame_only:
                            extra_exact_frames |= kset
                        prs_nodes_list.append(node)
        if extra_exact_frames:
            frames = sorted(set(frames) | extra_exact_frames, key=lambda x: float(x))

        snap = {}
        for f in frames:
            with pymxs.attime(f):
                chain_entries = []
                for nds, bflags in zip(node_groups, bip_groups):
                    entries = []
                    for i, node in enumerate(nds):
                        if not is_valid_node(node):
                            entries.append(None)
                        elif bflags[i]:
                            entries.append(("biped", node, rt.biped.getTransform(node, rt.Name("rotation"))))
                        else:
                            entries.append(("tm", node, rt.copy(node.transform)))
                    chain_entries.append(entries)
                snap[f] = chain_entries
        return {
            "mode": "single" if single_frame_only else "range",
            "range": (scan_sf, scan_ef),
            "frames": frames,
            "cur_frame": cur_f,
            "orig_keys": orig_keys_by_handle,
            "biped_orig_keys": biped_orig_keys_by_handle,
            "prs_nodes": prs_nodes_list,
            "biped_nodes": biped_nodes_list,
            "data": snap,
        }

    def _restore_scene_chain_snapshot(self, scene_snap):
        if not scene_snap or not scene_snap.get("data"):
            return
        cur_t = rt.currentTime
        data = scene_snap["data"]
        orig_keys = scene_snap.get("orig_keys")
        biped_orig_keys = scene_snap.get("biped_orig_keys")
        snap_range = scene_snap.get("range")
        prs_nodes = scene_snap.get("prs_nodes") or []
        biped_nodes = scene_snap.get("biped_nodes") or []
        use_sparse_biped = bool(
            biped_orig_keys is not None
            and snap_range is not None
            and biped_nodes
            and scene_snap.get("mode") != "single"
        )

        with safe_redraw_off(), pymxs.undo(False):
            if orig_keys is not None and snap_range is not None and prs_nodes:
                clear_prs_rot_keys_range(prs_nodes, snap_range[0], snap_range[1])
            if use_sparse_biped:
                clear_biped_rot_keys_range(biped_nodes, snap_range[0], snap_range[1])

            for f in sorted(data.keys()):
                rt.sliderTime = f
                for entries in data[f]:
                    for item in entries:
                        if item is None:
                            continue
                        kind, node, val = item
                        if not is_valid_node(node):
                            continue
                        if kind == "biped":
                            if use_sparse_biped:
                                bh = int(node.inode.handle)
                                bkset = biped_orig_keys.get(bh)
                                if bkset is not None:
                                    if f not in bkset:
                                        continue
                            elif scene_snap.get("mode") != "single" and abs(float(f) - round(float(f))) > 1e-4:
                                continue
                            with safe_animate(True):
                                rt.biped.setTransform(node, rt.Name("rotation"), val, True)
                        else:
                            rot_s, sc_s, _pos_s = get_matrix_components(val)
                            if orig_keys is not None:
                                h = int(node.inode.handle)
                                kset = orig_keys.get(h)
                                if kset is not None:
                                    if f in kset:
                                        if not apply_prs_world_rot_only(node, rot_s, scale_3=sc_s, set_key=True):
                                            with safe_animate(True):
                                                node.transform = rt.copy(val)
                                    elif not kset and f == scene_snap.get("cur_frame"):
                                        apply_prs_world_rot_only(node, rot_s, scale_3=sc_s, set_key=False)
                                    continue
                            if not apply_prs_world_rot_only(node, rot_s, scale_3=sc_s, set_key=True):
                                with safe_animate(True):
                                    node.transform = rt.copy(val)
        rt.sliderTime = cur_t
        ensure_scene_redraw_enabled(redraw_views=True)

    def _capture_plugin_state(self, include_scene=False, single_frame_only=False, custom_nodes=None, frame_range=None):
        """采集当前插件全部滑块/开关/选项状态（可选附带场景骨骼快照）。"""
        state = {
            "tab_idx": self.tabs.currentIndex(),
            "ref_axis": self.cmb_ref_axis.currentText(),
            "additive": self.chk_additive.isChecked(),
            "unparent_pos": self.chk_unparent_pos.isChecked(),
            # Shape
            "c_fb": self.pad_c_ctrl.fb_value(),
            "c_side": self.pad_c_ctrl.side_value(),
            "s_fb": self.pad_s_ctrl.fb_value(),
            "s_side": self.pad_s_ctrl.side_value(),
            "bias": self.sl_bias.value(),
            "twist": self.sl_twist.value(),
            "twist_mode": self.cmb_twist_mode.currentText(),
            # Curl
            "ca": self.sl_ca.value(),
            "ca_plane": self.sl_ca_plane.value(),
            "ca_range": self.sl_ca_range.value(),
            "cb": self.sl_cb.value(),
            "cb_plane": self.sl_cb_plane.value(),
            "cb_range": self.sl_cb_range.value(),
            # Wave
            "w_mode": self.cmb_wave_mode.currentIndex(),
            "w_fb": self.sl_w_fb.value(),
            "w_side": self.sl_w_side.value(),
            "w_tw": self.sl_w_tw.value(),
            "w_period": self.sl_w_period.value(),
            "w_len": self.sl_w_len.value(),
            "w_phase": self.sl_w_phase.value(),
            "w_stagger": self.sl_w_stagger.value(),
            "w_root": self.sl_w_root.value(),
            "w_tip": self.sl_w_tip.value(),
            "w_fade_in": self.sl_w_fade_in.value(),
            "w_mid_ramp": self.sl_w_mid_ramp.value(),
            "w_fade_out": self.chk_w_fade_out.isChecked(),
            "w_rev": self.chk_w_rev.isChecked(),
            # Follow
            "f_engine": self.cmb_f_engine.currentIndex(),
            "sm_spring": self.sl_sm_spring.value(),
            "sm_xspring": self.sl_sm_xspring.value(),
            "sm_scale_motion": self.sl_sm_scale_motion.value(),
            "sm_loc_x": 1.0,
            "sm_loc_y": 1.0,
            "sm_loc_z": self.sl_sm_loc_z.value(),
            "sm_subs": self.spn_sm_subs.value(),
            "stiffness_profile": self.cmb_stiff_profile.currentData() if hasattr(self, "cmb_stiff_profile") else "uniform",
            "f_mode": self.cmb_follow_mode.currentIndex(),
            "manual_align": str(self.edt_manual_align_frames.text() or "") if hasattr(self, "edt_manual_align_frames") else "",
            "f_delay": self.sl_f_delay.value(),
            "f_weight": self.sl_f_weight.value(),
            "f_stiff": self.sl_f_stiff.value(),
            "f_damp": self.sl_f_damp.value(),
            "f_tip": self.sl_f_tip.value(),
            "f_grav": self.sl_f_grav.value(),
            "f_wind_str": self.sl_f_wind_str.value(),
            "f_wind_dir": self.sl_f_wind_dir.value(),
            "f_wind_gust": self.sl_f_wind_gust.value(),
            "f_rel_wind": self.sl_f_rel_wind.value() if hasattr(self, "sl_f_rel_wind") else 0.0,
            "pg_weight": self.sl_pg_weight.value() if hasattr(self, "sl_pg_weight") else 0.75,
            "f_stagger": self.sl_f_stagger.value(),
            "f_ramp": float(self.spn_f_ramp.value()),
            "f_end_ramp": float(self.spn_f_end_ramp.value()),
            "f_z_amp": self.sl_f_z_amp.value(),
            "f_z_trans": self.sl_f_z_trans.value(),
            "f_spring": self.chk_f_spring.isChecked(),
            "f_loop": self.chk_f_loop.isChecked(),
            "f_root": self.chk_f_root.isChecked(),
            "inertia_scale": self.sl_inertia_scale.value(),
            "max_root_step": self.sl_max_root_step.value(),
            "max_bend_deg": self.sl_max_bend_deg.value(),
            "self_col_radius": self.sl_self_col_radius.value(),
            "bake_step_idx": self.cmb_bake_step.currentIndex() if hasattr(self, "cmb_bake_step") else 0,
            # Range
            "start_f": self.spn_start.value(),
            "end_f": self.spn_end.value(),
            "scene_snap": self._capture_scene_chain_snapshot(single_frame_only=single_frame_only, custom_nodes=custom_nodes, frame_range=frame_range) if include_scene else None,
        }
        if ENABLE_COLLISION:
            state.update({
                "col_enable": self.chk_col_enable.isChecked(),
                "col_floor": self.chk_col_floor.isChecked(),
                "col_floor_z": self.spn_col_floor_z.value(),
                "col_floor_spread": self.chk_col_floor_spread.isChecked(),
                "col_floor_drag": self.sl_col_floor_drag.value(),
                "col_floor_layer_offset": self.spn_col_floor_layer_offset.value(),
                "col_margin": self.sl_col_margin.value(),
                "col_softness": self.sl_col_softness.value(),
                "col_friction": self.sl_col_friction.value(),
                "col_fit_rest": self.chk_col_fit_rest.isChecked(),
                "col_chain_bridge": self.chk_chain_bridge.isChecked(),
                "col_start_j": self.spn_col_start_joint.value(),
                "col_mesh_mode": self.cmb_col_mesh_mode.currentIndex(),
                "col_link_pos_only": self.chk_col_link_pos_only.isChecked(),
            })
        return state

    @staticmethod
    def _states_equal(s1, s2):
        if not s1 or not s2:
            return False
        for k, v1 in s1.items():
            if k == "scene_snap":
                continue
            v2 = s2.get(k)
            if isinstance(v1, float) and isinstance(v2, float):
                if abs(v1 - v2) > 1e-5:
                    return False
            elif v1 != v2:
                return False
        return (s1.get("scene_snap") is None) and (s2.get("scene_snap") is None)

    def _record_history_step(self, label="参数调整", before_state=None, include_scene=False, custom_nodes=None, frame_range=None):
        if self._in_history_restore:
            return
        prev = before_state if before_state is not None else getattr(self, "_last_recorded_state", None)
        curr = self._capture_plugin_state(include_scene=include_scene, custom_nodes=custom_nodes, frame_range=frame_range)
        if prev is not None and not self._states_equal(prev, curr):
            self._undo_stack.append((label, prev, curr))
            if len(self._undo_stack) > self._max_history:
                self._undo_stack.pop(0)
            self._redo_stack.clear()
        self._last_recorded_state = self._capture_plugin_state(include_scene=False)
        self._update_undo_redo_buttons()

    def _apply_plugin_state(self, state):
        if not state:
            return
        self._in_history_restore = True
        self._block_live = True
        try:
            widgets_to_block = [
                self.tabs, self.cmb_ref_axis, self.chk_additive, self.chk_unparent_pos,
                self.cmb_twist_mode, self.cmb_wave_mode, self.chk_w_fade_out, self.chk_w_rev,
                self.cmb_f_engine, self.cmb_stiff_profile, self.spn_sm_subs, self.spn_f_ramp, self.spn_f_end_ramp,
                self.cmb_follow_mode, self.chk_f_spring, self.chk_f_loop, self.chk_f_root,
                self.spn_start, self.spn_end,
            ]
            if ENABLE_COLLISION:
                widgets_to_block.extend([
                    self.chk_col_enable, self.chk_col_floor, self.spn_col_floor_z,
                    self.chk_col_floor_spread, self.spn_col_floor_layer_offset,
                    self.spn_col_start_joint, self.cmb_col_mesh_mode,
                    self.chk_col_link_pos_only, self.chk_chain_bridge, self.chk_col_fit_rest,
                ])
            for w in widgets_to_block:
                w.blockSignals(True)

            self.tabs.setCurrentIndex(state.get("tab_idx", 0))
            self.cmb_ref_axis.setCurrentText(state.get("ref_axis", "auto"))
            self.chk_additive.setChecked(bool(state.get("additive", True)))
            self.chk_unparent_pos.setChecked(bool(state.get("unparent_pos", True)))

            self.pad_c_ctrl.set_values(state.get("c_side", 0.0), state.get("c_fb", 0.0), emit=False)
            self.pad_s_ctrl.set_values(state.get("s_side", 0.0), state.get("s_fb", 0.0), emit=False)
            self.sl_bias.set_value(state.get("bias", 0.0), emit=False)
            self.sl_twist.set_value(state.get("twist", 0.0), emit=False)
            self.cmb_twist_mode.setCurrentText(state.get("twist_mode", "linear"))

            self.sl_ca.set_value(state.get("ca", 0.0), emit=False)
            self.sl_ca_plane.set_value(state.get("ca_plane", 0.0), emit=False)
            self.sl_ca_range.set_value(state.get("ca_range", 30.0), emit=False)
            self.sl_cb.set_value(state.get("cb", 0.0), emit=False)
            self.sl_cb_plane.set_value(state.get("cb_plane", 0.0), emit=False)
            self.sl_cb_range.set_value(state.get("cb_range", 30.0), emit=False)

            self.cmb_wave_mode.setCurrentIndex(state.get("w_mode", 0))
            self.sl_w_fb.set_value(state.get("w_fb", 20.0), emit=False)
            self.sl_w_side.set_value(state.get("w_side", 0.0), emit=False)
            self.sl_w_tw.set_value(state.get("w_tw", 0.0), emit=False)
            self.sl_w_period.set_value(state.get("w_period", 24.0), emit=False)
            self.sl_w_len.set_value(state.get("w_len", 1.0), emit=False)
            self.sl_w_phase.set_value(state.get("w_phase", 0.0), emit=False)
            self.sl_w_stagger.set_value(state.get("w_stagger", 0.0), emit=False)
            self.sl_w_root.set_value(state.get("w_root", 0.25), emit=False)
            self.sl_w_tip.set_value(state.get("w_tip", 1.25), emit=False)
            self.sl_w_fade_in.set_value(state.get("w_fade_in", 8.0), emit=False)
            self.sl_w_mid_ramp.set_value(state.get("w_mid_ramp", 4.0), emit=False)
            self.chk_w_fade_out.setChecked(bool(state.get("w_fade_out", False)))
            self.chk_w_rev.setChecked(bool(state.get("w_rev", False)))

            eng_idx = min(max(0, int(state.get("f_engine", 0))), self.cmb_f_engine.count() - 1)
            self.cmb_f_engine.setCurrentIndex(eng_idx)
            self.sl_sm_spring.set_value(state.get("sm_spring", 0.35), emit=False)
            self.sl_sm_xspring.set_value(state.get("sm_xspring", 0.30), emit=False)
            self.sl_sm_scale_motion.set_value(state.get("sm_scale_motion", 1.0), emit=False)
            self.sl_sm_loc_z.set_value(float(state.get("sm_loc_z", 1.0)), emit=False)
            self.spn_sm_subs.setValue(int(state.get("sm_subs", 2)))
            sp_prof_val = str(state.get("stiffness_profile", "uniform"))
            for i_sp in range(self.cmb_stiff_profile.count()):
                if self.cmb_stiff_profile.itemData(i_sp) == sp_prof_val:
                    self.cmb_stiff_profile.setCurrentIndex(i_sp)
                    break
            self._sync_follow_engine_visibility()
            self.cmb_follow_mode.setCurrentIndex(state.get("f_mode", 0))
            self._sync_align_detail_visibility()
            if hasattr(self, "edt_manual_align_frames"):
                self.edt_manual_align_frames.blockSignals(True)
                self.edt_manual_align_frames.setText(str(state.get("manual_align", "")))
                self.edt_manual_align_frames.blockSignals(False)
            self.sl_f_delay.set_value(state.get("f_delay", 1.8), emit=False)
            self.sl_f_weight.set_value(state.get("f_weight", 0.80), emit=False)
            self.sl_f_stiff.set_value(state.get("f_stiff", 0.45), emit=False)
            self.sl_f_damp.set_value(state.get("f_damp", 0.60), emit=False)
            self.sl_f_tip.set_value(state.get("f_tip", 1.30), emit=False)
            self.sl_f_grav.set_value(state.get("f_grav", 0.0), emit=False)
            self.sl_f_wind_str.set_value(state.get("f_wind_str", 0.0), emit=False)
            self.sl_f_wind_dir.set_value(state.get("f_wind_dir", 0.0), emit=False)
            self.sl_f_wind_gust.set_value(state.get("f_wind_gust", 0.35), emit=False)
            if hasattr(self, "sl_f_rel_wind"):
                self.sl_f_rel_wind.set_value(float(state.get("f_rel_wind", 0.0)), emit=False)
            if hasattr(self, "sl_pg_weight"):
                self.sl_pg_weight.set_value(float(state.get("pg_weight", 0.75)), emit=False)
            self.sl_f_stagger.set_value(state.get("f_stagger", 0.0), emit=False)
            self.spn_f_ramp.setValue(int(round(float(state.get("f_ramp", 4.0)))))
            self.spn_f_end_ramp.setValue(int(round(float(state.get("f_end_ramp", 6.0)))))
            self.sl_f_z_amp.set_value(state.get("f_z_amp", 1.0), emit=False)
            self.sl_f_z_trans.set_value(state.get("f_z_trans", 1.0), emit=False)
            self.chk_f_spring.setChecked(bool(state.get("f_spring", True)))
            self.chk_f_loop.setChecked(bool(state.get("f_loop", False)))
            self.chk_f_root.setChecked(bool(state.get("f_root", False)))
            self.sl_inertia_scale.set_value(float(state.get("inertia_scale", 1.0)), emit=False)
            self.sl_max_root_step.set_value(float(state.get("max_root_step", 0.0)), emit=False)
            self.sl_max_bend_deg.set_value(float(state.get("max_bend_deg", 0.0)), emit=False)
            self.sl_self_col_radius.set_value(float(state.get("self_col_radius", 0.0)), emit=False)
            if hasattr(self, "cmb_bake_step"):
                self.cmb_bake_step.blockSignals(True)
                self.cmb_bake_step.setCurrentIndex(int(state.get("bake_step_idx", 0)))
                self.cmb_bake_step.blockSignals(False)

            self.spn_start.setValue(int(state.get("start_f", 0)))
            self.spn_end.setValue(int(state.get("end_f", 100)))

            if ENABLE_COLLISION:
                c_en = bool(state.get("col_enable", False))
                c_fl = bool(state.get("col_floor", False))
                self.chk_col_enable.setChecked(c_en)
                self.col_settings_box.setEnabled(c_en)
                self.chk_col_floor.setChecked(c_fl)
                if hasattr(self, "floor_extra_box"):
                    self.floor_extra_box.setVisible(c_fl)
                self.spn_col_floor_z.setValue(float(state.get("col_floor_z", 0.0)))
                self.chk_col_floor_spread.setChecked(bool(state.get("col_floor_spread", True)))
                self.sl_col_floor_drag.set_value(float(state.get("col_floor_drag", 0.55)), emit=False)
                self.spn_col_floor_layer_offset.setValue(float(state.get("col_floor_layer_offset", 0.0)))
                self.sl_col_margin.set_value(float(state.get("col_margin", 0.50)), emit=False)
                self.sl_col_softness.set_value(float(state.get("col_softness", 0.55)), emit=False)
                self.sl_col_friction.set_value(float(state.get("col_friction", 0.25)), emit=False)
                self.chk_col_fit_rest.setChecked(bool(state.get("col_fit_rest", True)))
                cb_val = state.get("col_chain_bridge", state.get("col_vbridge", True))
                self.chk_chain_bridge.setChecked(bool(cb_val))
                self.spn_col_start_joint.setValue(int(state.get("col_start_j", 1)))
                self.cmb_col_mesh_mode.setCurrentIndex(int(state.get("col_mesh_mode", 0)))
                self.chk_col_link_pos_only.setChecked(bool(state.get("col_link_pos_only", False)))

            for w in widgets_to_block:
                w.blockSignals(False)

            self._sync_bottom_bake_btn()
            self._sync_preview_visibility()
            if ENABLE_COLLISION:
                self._invalidate_collider_cache()
                self._sync_margin_visual(in_place_only=False)
            self._refresh_detected_keys_banner()
            if state.get("scene_snap") is not None:
                self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
                self._restore_scene_chain_snapshot(state["scene_snap"])
                self._sync_wind_arrow_visual()
            else:
                self._update_preview_only()
                self._sync_wind_arrow_visual()
                if self.live.active:
                    self._recompute_live_cache()
                elif self.session is not None and self.session.is_valid() and self.tabs.currentIndex() == 0:
                    self._apply_current_shape_to_scene(set_key=False, use_undo=False)
        finally:
            self._block_live = False
            self._in_history_restore = False
            self._last_recorded_state = self._capture_plugin_state(include_scene=False)
            self._update_undo_redo_buttons()

    def _update_undo_redo_buttons(self):
        if hasattr(self, "btn_hist_undo"):
            u_cnt = len(self._undo_stack)
            self.btn_hist_undo.setEnabled(u_cnt > 0)
            self.btn_hist_undo.setText("↶")
            self.btn_hist_undo.setToolTip("撤回上一步（可撤回 {} 步）".format(u_cnt))
        if hasattr(self, "btn_hist_redo"):
            r_cnt = len(self._redo_stack)
            self.btn_hist_redo.setEnabled(r_cnt > 0)
            self.btn_hist_redo.setText("↷")
            self.btn_hist_redo.setToolTip("重做下一步（可重做 {} 步）".format(r_cnt))

    def on_plugin_undo(self):
        if not self._undo_stack:
            self._set_status("插件历史记录已在最早一步。")
            return
        label, prev_state, next_state = self._undo_stack.pop()
        # 如果 prev_state 带场景快照，保存当前场景快照供重做前进
        redo_target = dict(next_state)
        if prev_state.get("scene_snap") is not None and redo_target.get("scene_snap") is None:
            p_snap = prev_state["scene_snap"]
            is_single = (p_snap.get("mode") == "single")
            snap_nodes = [nd for nd in ((p_snap.get("prs_nodes") or []) + (p_snap.get("biped_nodes") or [])) if is_valid_node(nd)]
            redo_target["scene_snap"] = self._capture_scene_chain_snapshot(
                single_frame_only=is_single,
                custom_nodes=(snap_nodes if snap_nodes else None),
                frame_range=p_snap.get("range"),
            )
        self._redo_stack.append((label, prev_state, redo_target))
        self._apply_plugin_state(prev_state)
        self._set_status("已撤回上一步【{}】（剩余可撤回 {} 步）。".format(label, len(self._undo_stack)))

    def on_plugin_redo(self):
        if not self._redo_stack:
            self._set_status("插件历史记录已在最新一步。")
            return
        label, prev_state, next_state = self._redo_stack.pop()
        self._undo_stack.append((label, prev_state, next_state))
        self._apply_plugin_state(next_state)
        self._set_status("已重做下一步【{}】（剩余可重做 {} 步）。".format(label, len(self._redo_stack)))

    # ---- 场景选骨助手与独立动作库入口 ----
    def _collect_scene_node_maps(self):
        by_handle = {}
        by_name = {}
        for obj in list(rt.objects):
            if is_valid_node(obj) and not str(obj.name).startswith("__PiaoDai_"):
                try:
                    by_handle[obj.inode.handle] = obj
                except Exception:
                    pass
                by_name.setdefault(str(obj.name), obj)
        return by_handle, by_name

    def _select_nodes_safely(self, nodes, status_msg):
        if not nodes:
            return
        self._in_auto_select = True
        try:
            with pymxs.animate(False), pymxs.undo(False):
                rt.select(rt.Array(*nodes))
        except Exception:
            pass
        finally:
            self._in_auto_select = False
        rt.redrawViews()
        self._set_status(status_msg)

    def on_open_anim_library(self):
        from .anim_library import show_anim_library
        self._anim_lib_dlg = show_anim_library(self)

    # ---- 跟随参数预设管理 ----
    def _rebuild_preset_combo(self, select_name=None):
        self.cmb_f_preset.blockSignals(True)
        self.cmb_f_preset.clear()
        for name, data in BUILTIN_FOLLOW_PRESETS:
            self.cmb_f_preset.addItem(name, ("builtin", data))
        for name, data in sorted(self._custom_presets.items()):
            self.cmb_f_preset.addItem("[自定义] " + name, ("custom", name, data))
        if select_name:
            for i in range(self.cmb_f_preset.count()):
                if self.cmb_f_preset.itemText(i) == select_name or self.cmb_f_preset.itemText(i) == "[自定义] " + select_name:
                    self.cmb_f_preset.setCurrentIndex(i)
                    break
        self.cmb_f_preset.blockSignals(False)

    def _current_follow_preset_payload(self):
        return {
            "engine": self.cmb_f_engine.currentData() or "spring_magic",
            "sm_spring": self.sl_sm_spring.value(),
            "sm_xspring": self.sl_sm_xspring.value(),
            "sm_scale_motion": self.sl_sm_scale_motion.value(),
            "sm_loc_x": 1.0,
            "sm_loc_y": 1.0,
            "sm_loc_z": self.sl_sm_loc_z.value(),
            "sm_subs": self.spn_sm_subs.value(),
            "stiffness_profile": self.cmb_stiff_profile.currentData() if hasattr(self, "cmb_stiff_profile") else "uniform",
            "delay": self.sl_f_delay.value(),
            "weight": self.sl_f_weight.value(),
            "stiff": self.sl_f_stiff.value(),
            "damp": self.sl_f_damp.value(),
            "tip": self.sl_f_tip.value(),
            "grav": self.sl_f_grav.value(),
            "wind_str": self.sl_f_wind_str.value(),
            "wind_dir": self.sl_f_wind_dir.value(),
            "wind_gust": self.sl_f_wind_gust.value(),
            "rel_wind_str": self.sl_f_rel_wind.value() if hasattr(self, "sl_f_rel_wind") else 0.0,
            "inertia_scale": self.sl_inertia_scale.value(),
            "max_root_step": self.sl_max_root_step.value(),
            "max_bend_deg": self.sl_max_bend_deg.value(),
            "self_col_radius": self.sl_self_col_radius.value(),
            "stagger": self.sl_f_stagger.value(),
            "ramp": float(self.spn_f_ramp.value()),
            "end_ramp": float(self.spn_f_end_ramp.value()),
            "z_amp": self.sl_f_z_amp.value(),
            "z_trans": self.sl_f_z_trans.value(),
            "spring": self.chk_f_spring.isChecked(),
            "loop": self.chk_f_loop.isChecked(),
            "root": self.chk_f_root.isChecked(),
        }

    def _apply_follow_payload_to_widgets(self, data, fallback_engine=None):
        """静默回填全部跟随物理参数（含引擎选择与进阶微调），不触发多余重算信号。"""
        if not isinstance(data, dict):
            return
        eng = str(data.get("engine")) if "engine" in data else fallback_engine
        if eng:
            self.cmb_f_engine.blockSignals(True)
            for idx_e in range(self.cmb_f_engine.count()):
                if self.cmb_f_engine.itemData(idx_e) == eng:
                    self.cmb_f_engine.setCurrentIndex(idx_e)
                    break
            self.cmb_f_engine.blockSignals(False)
            self._sync_follow_engine_visibility()

        delay_v = float(data.get("delay", 1.8))
        stiff_v = float(data.get("stiff", 0.45))
        auto_sm_sp = max(0.08, min(0.85, (1.0 / (1.0 + max(0.1, delay_v))) * (0.55 + 0.65 * stiff_v)))
        self.sl_sm_spring.set_value(float(data.get("sm_spring", round(auto_sm_sp, 2))), emit=False)
        self.sl_sm_xspring.set_value(float(data.get("sm_xspring", round(max(0.10, auto_sm_sp * 0.9), 2))), emit=False)
        self.sl_sm_scale_motion.set_value(float(data.get("sm_scale_motion", 1.0)), emit=False)
        self.sl_sm_loc_z.set_value(float(data.get("sm_loc_z", 1.0)), emit=False)
        self.spn_sm_subs.blockSignals(True)
        self.spn_sm_subs.setValue(int(data.get("sm_subs", 2)))
        self.spn_sm_subs.blockSignals(False)
        if hasattr(self, "cmb_stiff_profile"):
            sp_pf = str(data.get("stiffness_profile", "uniform"))
            self.cmb_stiff_profile.blockSignals(True)
            for idx_sp in range(self.cmb_stiff_profile.count()):
                if self.cmb_stiff_profile.itemData(idx_sp) == sp_pf:
                    self.cmb_stiff_profile.setCurrentIndex(idx_sp)
                    break
            self.cmb_stiff_profile.blockSignals(False)
        self.sl_f_delay.set_value(delay_v, emit=False)
        self.sl_f_weight.set_value(float(data.get("weight", 0.80)), emit=False)
        self.sl_f_stiff.set_value(stiff_v, emit=False)
        self.sl_f_damp.set_value(float(data.get("damp", 0.60)), emit=False)
        self.sl_f_tip.set_value(float(data.get("tip", 1.30)), emit=False)
        self.sl_f_grav.set_value(float(data.get("grav", 0.0)), emit=False)
        self.sl_f_wind_str.set_value(float(data.get("wind_str", 0.0)), emit=False)
        self.sl_f_wind_dir.set_value(float(data.get("wind_dir", 0.0)), emit=False)
        self.sl_f_wind_gust.set_value(float(data.get("wind_gust", 0.35)), emit=False)
        if hasattr(self, "sl_f_rel_wind"):
            self.sl_f_rel_wind.set_value(float(data.get("rel_wind_str", 0.0)), emit=False)
        self.sl_inertia_scale.set_value(float(data.get("inertia_scale", 1.0)), emit=False)
        self.sl_max_root_step.set_value(float(data.get("max_root_step", 0.0)), emit=False)
        self.sl_max_bend_deg.set_value(float(data.get("max_bend_deg", 0.0)), emit=False)
        self.sl_self_col_radius.set_value(float(data.get("self_col_radius", 0.0)), emit=False)
        self.sl_f_stagger.set_value(float(data.get("stagger", 0.0)), emit=False)
        self.spn_f_ramp.blockSignals(True)
        self.spn_f_ramp.setValue(int(round(float(data.get("ramp", 6.0)))))
        self.spn_f_ramp.blockSignals(False)
        self.spn_f_end_ramp.blockSignals(True)
        self.spn_f_end_ramp.setValue(int(round(float(data.get("end_ramp", 8.0)))))
        self.spn_f_end_ramp.blockSignals(False)
        self.sl_f_z_amp.set_value(float(data.get("z_amp", 1.0)), emit=False)
        self.sl_f_z_trans.set_value(float(data.get("z_trans", 1.0)), emit=False)
        self.chk_f_spring.blockSignals(True)
        self.chk_f_loop.blockSignals(True)
        self.chk_f_root.blockSignals(True)
        self.chk_f_spring.setChecked(bool(data.get("spring", True)))
        self.chk_f_loop.setChecked(bool(data.get("loop", False)))
        self.chk_f_root.setChecked(bool(data.get("root", False)))
        self.chk_f_spring.blockSignals(False)
        self.chk_f_loop.blockSignals(False)
        self.chk_f_root.blockSignals(False)

    def on_apply_follow_preset(self):
        payload = self.cmb_f_preset.currentData()
        if not payload:
            return
        data = payload[1] if payload[0] == "builtin" else payload[2]
        # 向后兼容：旧版自定义预设不含 engine 字段，按 classic 回填
        self._apply_follow_payload_to_widgets(data, fallback_engine=("classic" if payload[0] == "custom" else None))
        self._refresh_detected_keys_banner()
        self._sync_wind_arrow_visual()
        self._record_history_step("套用预设: " + self.cmb_f_preset.currentText())
        self._schedule_live_recompute()
        self._set_status("已套用物理预设「{}」。".format(self.cmb_f_preset.currentText()))

    def on_save_follow_preset(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "保存物理预设", "请输入自定义预设名称：", text="我的飘带预设")
        if not ok or not str(name).strip():
            return
        clean = str(name).strip()
        self._custom_presets[clean] = self._current_follow_preset_payload()
        saved_ok = _save_custom_presets_to_docs(self._custom_presets)
        self._persist_prefs()
        self._rebuild_preset_combo(select_name=clean)
        self.btn_f_preset_open_dir.setToolTip("打开预设存档目录：{}".format(_resolve_max_docs_preset_path().parent))
        if saved_ok:
            self._set_status("已保存自定义预设「{}」到 Max 文档目录。".format(clean))
        else:
            self._set_status("已保存自定义预设「{}」（写入文档目录失败，已暂存到本地偏好）。".format(clean))

    def on_delete_follow_preset(self):
        payload = self.cmb_f_preset.currentData()
        if not payload or payload[0] != "custom":
            self._set_status("内置预设不可删除，仅可删除带有 [自定义] 标记的预设。")
            return
        cname = payload[1]
        self._custom_presets.pop(cname, None)
        _save_custom_presets_to_docs(self._custom_presets)
        self._persist_prefs()
        self._rebuild_preset_combo()
        self._set_status("已删除自定义预设「{}」。".format(cname))

    def on_open_follow_preset_dir(self):
        p_path = _resolve_max_docs_preset_path()
        try:
            p_path.parent.mkdir(parents=True, exist_ok=True)
            if not p_path.exists():
                _save_custom_presets_to_docs(self._custom_presets)
            import subprocess
            if p_path.is_file():
                subprocess.Popen(["explorer", "/select,", str(p_path)])
            else:
                os.startfile(str(p_path.parent))
            self._set_status("已打开预设文件夹：{}".format(p_path.parent))
        except Exception as exc:
            self._set_status("打开预设文件夹失败：{}".format(exc))

    # ---- 圆盘模式切换（自由 / 四向 / 八向 / 精修） ----
    def _on_cycle_pad_mode(self):
        self._pad_mode_idx = (self._pad_mode_idx + 1) % len(self._pad_mode_cycle)
        mode = self._pad_mode_cycle[self._pad_mode_idx]
        labels = {
            "none": ("自由\n拖拽", "自由拖拽：上下控前后弯、左右控侧弯（Shift 吸附45°，Ctrl 慢速精调）"),
            "quad4": ("十字\n锁轴", "十字锁轴：拖动时自动锁死单方向，不歪斜"),
            "oct8": ("八向\n45°", "八向吸附：每 45° 一档对齐"),
            "fine": ("慢速\n精调", "慢速精调：灵敏度降到 1/4，适合细修角度"),
        }
        txt, tip = labels.get(mode, labels["none"])
        self.btn_pad_mode.setText(txt)
        self.btn_pad_mode.setToolTip(tip)
        if hasattr(self, "pad_c_ctrl"):
            self.pad_c_ctrl.set_pad_mode(mode)
        if hasattr(self, "pad_s_ctrl"):
            self.pad_s_ctrl.set_pad_mode(mode)
        self._set_status("圆盘模式：{}".format(tip))

    # ---- 主题切换与自定义强调色 ----
    # ---- 碰撞体管理（统一条目模型：支持普通节点 + 骨骼局部蒙皮 + 单条反斥与启用） ----
    def _sync_collider_nodes_mirror(self):
        self._collider_entries = [e for e in self._collider_entries if isinstance(e, dict) and is_valid_node(e.get("node"))]
        self.collider_nodes = [e["node"] for e in self._collider_entries]
        self._last_synced_col_ids = [id(n) for n in self.collider_nodes]

    def _valid_collider_entries(self):
        # 兼容外部脚本直接修改 self.collider_nodes 的旧调用方式
        cur_ids = [id(n) for n in self.collider_nodes]
        if cur_ids != self._last_synced_col_ids:
            by_node_id = {}
            for e in self._collider_entries:
                if isinstance(e, dict) and is_valid_node(e.get("node")):
                    by_node_id.setdefault(id(e["node"]), []).append(e)
            rebuilt = []
            used_pos = {}
            for n in self.collider_nodes:
                if not is_valid_node(n):
                    continue
                nid = id(n)
                pos = used_pos.get(nid, 0)
                bucket = by_node_id.get(nid)
                if bucket and pos < len(bucket):
                    rebuilt.append(bucket[pos])
                    used_pos[nid] = pos + 1
                else:
                    rebuilt.append({
                        "cid": int(n.inode.handle),
                        "node": n,
                        "submesh_spec": None,
                        "label": str(n.name),
                    })
            self._collider_entries = rebuilt
        self._sync_collider_nodes_mirror()
        return list(self._collider_entries)

    def _get_collider_cfg(self, cid):
        cfg = self._collider_item_cfg.get(cid)
        if cfg is None:
            cfg = {
                "enabled": True,
                "repel_enabled": False,
                "repel_strength": 0.30,
                "margin_offset": 0.0,
                "margin_override": False,
                "margin_value": float(self.sl_col_margin.value()) if hasattr(self, "sl_col_margin") else 0.50,
                "inverted": False,
            }
            self._collider_item_cfg[cid] = cfg
        return cfg

    def _build_repel_cfg_dict(self, cfg):
        return {
            "repel_enabled": bool(cfg.get("repel_enabled", False)),
            "repel_strength": float(cfg.get("repel_strength", 0.30)),
            "margin_offset": float(cfg.get("margin_offset", 0.0)),
            "margin_override": bool(cfg.get("margin_override", False)),
            "margin_value": float(cfg.get("margin_value", 0.50)),
            "inverted": bool(cfg.get("inverted", False)),
        }

    def _active_collider_entries(self):
        """返回列表中当前有效且勾选启用的碰撞体条目列表（含局部蒙皮、容纳体与独立边距配置）。"""
        active = []
        for e in self._valid_collider_entries():
            cid = e["cid"]
            cfg = self._get_collider_cfg(cid)
            if cfg.get("enabled", True):
                active.append({
                    "cid": cid,
                    "node": e["node"],
                    "submesh_spec": e.get("submesh_spec"),
                    "label": e.get("label") or str(e["node"].name),
                    "repel_cfg": self._build_repel_cfg_dict(cfg),
                })
        return active

    def _active_collider_nodes(self):
        """返回列表中当前有效且勾选启用的碰撞体节点列表。"""
        return [e["node"] for e in self._active_collider_entries()]

    def _active_collider_repel_map(self):
        """返回当前有效碰撞体的 cid -> 力反斥/独立边距/容纳配置字典。"""
        rep_map = {}
        for e in self._valid_collider_entries():
            cid = e["cid"]
            cfg = self._get_collider_cfg(cid)
            rep_map[cid] = self._build_repel_cfg_dict(cfg)
        return rep_map

    def _collision_cfg_dict(self):
        if not ENABLE_COLLISION or not self.chk_col_enable.isChecked():
            return None
        m_val = float(self.sl_col_margin.value())
        fl_en = bool(self.chk_col_floor.isChecked())
        com_xy = None
        if self.session is not None and self.session.is_valid():
            xs = [float(ch.nodes[0].transform.row4.x) for ch in self.session.chains if ch.nodes and is_valid_node(ch.nodes[0])]
            ys = [float(ch.nodes[0].transform.row4.y) for ch in self.session.chains if ch.nodes and is_valid_node(ch.nodes[0])]
            if len(xs) >= 3:
                dx = max(xs) - min(xs)
                dy = max(ys) - min(ys)
                span = max(dx, dy)
                if span > 1e-3 and min(dx, dy) >= span * 0.25:
                    com_xy = (sum(xs) / float(len(xs)), sum(ys) / float(len(ys)))
            if com_xy is None and fl_en and self.session.chain_count == 1:
                try:
                    com_xy = collision_solver.find_character_com_xy(self.session)
                except Exception:
                    com_xy = None
        return {
            "enabled": True,
            "floor_enabled": fl_en,
            "floor_z": self.spn_col_floor_z.value(),
            "floor_spread": bool(self.chk_col_floor_spread.isChecked()) if hasattr(self, "chk_col_floor_spread") else True,
            "floor_drag": float(self.sl_col_floor_drag.value()) if hasattr(self, "sl_col_floor_drag") else 0.55,
            "weft_bridge_enabled": bool(self.chk_chain_bridge.isChecked()) if hasattr(self, "chk_chain_bridge") else True,
            "floor_layer_offset": float(self.spn_col_floor_layer_offset.value()) if hasattr(self, "spn_col_floor_layer_offset") else 0.0,
            "com_xy": com_xy,
            "margin": m_val,
            "margin_enabled": abs(m_val) > 1e-4,
            "softness": float(self.sl_col_softness.value()) if hasattr(self, "sl_col_softness") else 0.55,
            "friction": self.sl_col_friction.value(),
            "fit_rest_pose": bool(self.chk_col_fit_rest.isChecked()) if hasattr(self, "chk_col_fit_rest") else True,
            "start_joint": self.spn_col_start_joint.value(),
            "mesh_mode": self.cmb_col_mesh_mode.currentData() or "auto",
            "vbridge": bool(hasattr(self, "chk_chain_bridge") and self.chk_chain_bridge.isChecked()),
        }

    def _refresh_cloth_mesh_banner(self):
        if not hasattr(self, "lbl_cloth_mesh"):
            return
        if self._cloth_mesh_info and is_valid_node(self._cloth_mesh_node):
            info = self._cloth_mesh_info
            self.lbl_cloth_mesh.setText(
                "已绑模型：{}（抽取 {} 个布面点，含 {} 个跨链点）".format(
                    info["name"], info["sample_count"], info["bridge_count"]
                )
            )
        else:
            if self.session is not None and self.session.is_valid() and self.session.chain_count >= 2:
                self.lbl_cloth_mesh.setText("未拾取飘带模型（当前多链：自动使用双链虚拟布面防穿）")
            else:
                self.lbl_cloth_mesh.setText("未拾取飘带模型（选上蒙皮裙子/飘带可防布面与双链中间穿帮）")

    def on_pick_cloth_mesh(self):
        if not self._ensure_session():
            if hasattr(self, "lbl_cloth_mesh"):
                self.lbl_cloth_mesh.setText("请先在顶部绑定飘带骨骼链，再拾取飘带模型。")
            return
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]

        # 优先使用视口手选的 Skin 模型；若当前选着的是骨骼或没选模型（例如模型被冻结/锁层），自动反查场景里受当前飘带骨驱动的 Skin 模型！
        candidates = collision_solver.find_skin_mesh_candidates(sel)
        auto_matched = False
        if not candidates:
            candidates = collision_solver.auto_find_skin_meshes_for_session(self.session)
            auto_matched = bool(candidates)
        if not candidates:
            msg = "场景中未找到受当前飘带骨骼驱动的 Skin 蒙皮模型（若模型用 Physique 或未蒙皮到这几根骨则无法提取）。"
            if hasattr(self, "lbl_cloth_mesh"):
                self.lbl_cloth_mesh.setText(msg)
            self._set_status(msg)
            return

        was_live = self.live.active
        if was_live:
            self.live._teardown_rig_guards()
        prev_auto = self._in_auto_select
        self._in_auto_select = True
        picked_infos = []
        last_err = ""
        try:
            total_b = sum(len(ch.nodes) for ch in self.session.chains)
            budget = max(64, min(220, int(total_b) * 4))
            per_cap = None if len(candidates) == 1 else max(32, budget // max(1, len(candidates)))
            for mesh_nd in candidates:
                s_mode = "segment_inner"
                info, msg = collision_solver.extract_skinned_cloth_samples(mesh_nd, self.session, max_samples=per_cap, sample_mode=s_mode)
                if info is not None and info.get("samples"):
                    picked_infos.append(info)
                else:
                    last_err = msg
        finally:
            self._in_auto_select = prev_auto
            if was_live and self.live.active and self.live.mode in ("rig", "both"):
                self.live._setup_rig_guards()
                self.live.evaluate_current_frame(force_step=False)
                rt.redrawViews()

        if not picked_infos:
            err_txt = "拾取失败：{}".format(last_err or "模型 Skin 骨骼与当前绑定飘带链不匹配")
            if hasattr(self, "lbl_cloth_mesh"):
                self.lbl_cloth_mesh.setText(err_txt)
            self._set_status(err_txt)
            return

        if len(picked_infos) == 1:
            merged_info = picked_infos[0]
            self._cloth_mesh_node = merged_info["node"]
            self._cloth_mesh_nodes = [merged_info["node"]]
        else:
            all_samples = []
            for m_i, inf in enumerate(picked_infos):
                for s_i, smp in enumerate(inf["samples"]):
                    s_copy = dict(smp)
                    s_copy["id"] = ("skin", m_i, s_i)
                    all_samples.append(s_copy)
            merged_info = {
                "node": picked_infos[0]["node"],
                "name": "、".join(inf["name"] for inf in picked_infos[:2]) + (" 等{}件".format(len(picked_infos)) if len(picked_infos) > 2 else ""),
                "handle": picked_infos[0]["handle"],
                "total_verts": sum(inf["total_verts"] for inf in picked_infos),
                "matched_verts": sum(inf["matched_verts"] for inf in picked_infos),
                "matched_bones": sum(inf["matched_bones"] for inf in picked_infos),
                "sample_count": len(all_samples),
                "bridge_count": sum(inf["bridge_count"] for inf in picked_infos),
                "samples": all_samples,
            }
            self._cloth_mesh_node = picked_infos[0]["node"]
            self._cloth_mesh_nodes = [inf["node"] for inf in picked_infos if is_valid_node(inf.get("node"))]

        self._cloth_mesh_info = merged_info
        self._refresh_cloth_mesh_banner()
        if not self.chk_col_enable.isChecked():
            self.chk_col_enable.setChecked(True)
        else:
            self._schedule_live_recompute()
        if hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked():
            self._refresh_cloth_pts_visual()
        self._schedule_save_scene_cfg()
        src_tag = "已自动匹配飘带模型" if auto_matched else "已绑飘带模型"
        self._set_status(
            "{}「{}」：从 {} 个蒙皮点中挑出 {} 个布面点（含 {} 个双链过渡点）。".format(
                src_tag, merged_info["name"], merged_info["matched_verts"], merged_info["sample_count"], merged_info["bridge_count"]
            )
        )

    def on_clear_cloth_mesh(self):
        self._cloth_mesh_node = None
        self._cloth_mesh_nodes = []
        self._cloth_mesh_info = None
        self._refresh_cloth_mesh_banner()
        if hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked():
            self._refresh_cloth_pts_visual()
        else:
            collision_solver.clear_cloth_samples_preview()
        self._schedule_live_recompute()
        self._set_status("已清除绑定的飘带模型。")
        self._save_scene_appdata()

    def _on_cloth_pts_or_vbridge_toggled(self, *_args):
        if hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked():
            self._refresh_cloth_pts_visual()
        self._schedule_live_recompute()

    def _on_show_cloth_pts_toggled(self, checked):
        show = bool(checked)
        self.live.set_show_cloth_pts(show)
        if not show:
            collision_solver.clear_cloth_samples_preview()
            self._sync_margin_follow_timer_state()
            rt.redrawViews()
            self._set_status("已隐藏布面采样点预览。")
            return
        cnt = self._refresh_cloth_pts_visual()
        self._sync_margin_follow_timer_state()
        if cnt > 0:
            self._set_status("已在视口显示 {} 个布面防穿采样点（金黄小点）。".format(cnt))
        else:
            self._set_status("当前没有布面采样点可显示（请先拾取飘带模型，或绑定多链并勾选「双链桥接」）。")

    def _refresh_cloth_pts_visual(self, redraw=True):
        if not ENABLE_COLLISION or not hasattr(self, "chk_show_cloth_pts"):
            return 0
        if not self.chk_show_cloth_pts.isChecked() or not self.chk_col_enable.isChecked():
            collision_solver.clear_cloth_samples_preview()
            return 0
        if self.session is None or not self.session.is_valid():
            collision_solver.clear_cloth_samples_preview()
            return 0
        cur_f = int(rt.currentTime.frame)
        if self.live.active and cur_f in self.live.solved_cache:
            entries = self.live.solved_cache[cur_f]
            b0 = self.live.base_bindings.get(cur_f) or [c.base_state for c in self.session.chains]
        else:
            b0 = self.session.sample_frame_bindings(cur_f)
            entries = [
                {"world_frames": b["base_world_frames"], "root_pos": b["positions"][0], "lengths": b["lengths"]}
                for b in b0
            ]
        sj = int(self.spn_col_start_joint.value()) if hasattr(self, "spn_col_start_joint") else 1
        samples = self._get_active_cloth_samples(b0, start_joint=sj)
        self.live._cloth_samples = list(samples)
        cnt = collision_solver.update_cloth_samples_preview(samples, entries, enabled=bool(samples))
        if redraw:
            rt.redrawViews()
        return cnt

    def _get_active_cloth_samples(self, bindings_f0, start_joint=1):
        """优先返回已拾取 Skin 模型的真实布面采样点；未拾取且勾了双链桥接时返回虚拟桥接点。"""
        if self._cloth_mesh_info and is_valid_node(self._cloth_mesh_node):
            samples = self._cloth_mesh_info.get("samples")
            if samples:
                return samples
        if hasattr(self, "chk_chain_bridge") and self.chk_chain_bridge.isChecked() and bindings_f0 and len(bindings_f0) >= 2:
            return collision_solver.build_virtual_bridge_samples(bindings_f0, start_joint=start_joint)
        return []

    def _on_collider_item_toggled(self, _item):
        self._sync_margin_visual()
        self._schedule_live_recompute()

    def _on_collider_row_enable_changed(self, cid, checked):
        cfg = self._get_collider_cfg(cid)
        cfg["enabled"] = bool(checked)
        self._save_scene_appdata()
        self._invalidate_collider_cache()
        self._sync_margin_visual()
        self._schedule_live_recompute()

    def _on_collider_row_repel_toggled(self, cid, checked, slider_widget):
        cfg = self._get_collider_cfg(cid)
        cfg["repel_enabled"] = bool(checked)
        if slider_widget is not None:
            slider_widget.setEnabled(bool(checked))
        self._sync_margin_visual(in_place_only=True)
        self._schedule_live_recompute()

    def _on_collider_row_repel_changed(self, cid, int_val, lbl_widget):
        val = round(float(int_val) / 100.0, 2)
        cfg = self._get_collider_cfg(cid)
        cfg["repel_strength"] = val
        if lbl_widget is not None:
            lbl_widget.setText("{:.2f}".format(val))
        self._sync_margin_visual(in_place_only=True)
        self._schedule_margin_recompute()

    def _on_collider_row_inverted_toggled(self, cid, checked):
        cfg = self._get_collider_cfg(cid)
        cfg["inverted"] = bool(checked)
        self._save_scene_appdata()
        self._sync_margin_visual(in_place_only=False, preferred_cid=cid)
        self._schedule_live_recompute()

    def _on_collider_row_margin_ovr_toggled(self, cid, checked, spn_widget):
        cfg = self._get_collider_cfg(cid)
        cfg["margin_override"] = bool(checked)
        self._save_scene_appdata()
        if spn_widget is not None:
            spn_widget.setEnabled(bool(checked))
            cfg["margin_value"] = float(spn_widget.value())
        self._sync_margin_visual(in_place_only=True, preferred_cid=cid)
        self._schedule_live_recompute()

    def _on_collider_row_margin_val_changed(self, cid, val):
        cfg = self._get_collider_cfg(cid)
        cfg["margin_value"] = float(val)
        self._sync_margin_visual(in_place_only=True, preferred_cid=cid)
        self._schedule_margin_recompute()

    def _selected_collider_rows(self):
        if not hasattr(self, "lst_colliders"):
            return []
        entries = self._valid_collider_entries()
        n_e = len(entries)
        rows = sorted({
            self.lst_colliders.row(it)
            for it in self.lst_colliders.selectedItems()
            if 0 <= self.lst_colliders.row(it) < n_e
        })
        if not rows:
            r = self.lst_colliders.currentRow()
            if 0 <= r < n_e:
                rows = [r]
        return rows

    def _selected_collider_cids(self):
        entries = self._valid_collider_entries()
        return [entries[r]["cid"] for r in self._selected_collider_rows() if 0 <= r < len(entries)]

    def _current_selected_collider_cid(self):
        cids = self._selected_collider_cids()
        if not cids:
            return None
        if hasattr(self, "lst_colliders"):
            r = self.lst_colliders.currentRow()
            entries = self._valid_collider_entries()
            if 0 <= r < len(entries) and entries[r]["cid"] in cids:
                return entries[r]["cid"]
        return cids[0]

    def _on_collider_selection_changed(self):
        self._sync_selected_collider_prop_bar()

    def _on_collider_context_menu(self, pos):
        if not ENABLE_COLLISION or not hasattr(self, "lst_colliders"):
            return
        item = self.lst_colliders.itemAt(pos)
        if item is None:
            return
        row = self.lst_colliders.row(item)
        if row < 0:
            return
        if not item.isSelected():
            self.lst_colliders.clearSelection()
            self.lst_colliders.setCurrentRow(row)
        rows = self._selected_collider_rows()
        entries = self._valid_collider_entries()
        sel_entries = [entries[r] for r in rows if 0 <= r < len(entries)]
        if not sel_entries:
            return
        n_sel = len(sel_entries)
        menu = QtWidgets.QMenu(self)
        act_vp = menu.addAction("在视口选中所选碰撞体 ({})".format(n_sel) if n_sel > 1 else "在视口选中该碰撞体")
        menu.addSeparator()
        act_en = menu.addAction("批量启用所选 ({})".format(n_sel) if n_sel > 1 else "启用该碰撞体")
        act_dis = menu.addAction("批量禁用所选 ({})".format(n_sel) if n_sel > 1 else "禁用该碰撞体")
        menu.addSeparator()
        act_rem = menu.addAction("批量移除这 {} 个碰撞体 (Del)".format(n_sel) if n_sel > 1 else "移除该碰撞体 (Del)")
        chosen = exec_menu(menu, self.lst_colliders.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_vp:
            nds = []
            seen_h = set()
            for e in sel_entries:
                sub = e.get("submesh_spec")
                if isinstance(sub, dict) and sub.get("bone_handles"):
                    for bn in self._resolve_nodes_from_handles_and_names(sub.get("bone_handles") or [], sub.get("bone_names") or []):
                        bh = int(bn.inode.handle)
                        if bh not in seen_h:
                            seen_h.add(bh)
                            nds.append(bn)
                else:
                    nd = e.get("node")
                    if is_valid_node(nd):
                        nh = int(nd.inode.handle)
                        if nh not in seen_h:
                            seen_h.add(nh)
                            nds.append(nd)
            if nds:
                self._select_nodes_safely(nds, "已在视口选中 {} 个碰撞体/驱动骨骼。".format(len(nds)))
            else:
                self._set_status("所选碰撞体节点在场景中无效。")
        elif chosen in (act_en, act_dis):
            new_en = (chosen == act_en)
            for r in rows:
                if 0 <= r < len(entries):
                    cid = entries[r]["cid"]
                    self._get_collider_cfg(cid)["enabled"] = new_en
                    it_r = self.lst_colliders.item(r)
                    w_r = self.lst_colliders.itemWidget(it_r) if it_r is not None else None
                    chk_r = getattr(w_r, "_chk_en", None) if w_r is not None else None
                    if chk_r is not None:
                        chk_r.blockSignals(True)
                        chk_r.setChecked(new_en)
                        chk_r.blockSignals(False)
            self._save_scene_appdata()
            self._invalidate_collider_cache()
            self._sync_margin_visual(in_place_only=False)
            self._schedule_live_recompute()
            self._set_status("已批量{} {} 个碰撞体。".format("启用" if new_en else "禁用", n_sel))
        elif chosen == act_rem:
            self.on_remove_selected_collider()

    def _sync_selected_collider_prop_bar(self):
        if not ENABLE_COLLISION or not hasattr(self, "col_sel_prop_box"):
            return
        cids = self._selected_collider_cids()
        cid = self._current_selected_collider_cid()
        if hasattr(self, "lbl_sel_col_hdr"):
            self.lbl_sel_col_hdr.setText("选中{}项:".format(len(cids)) if len(cids) > 1 else "选中项:")
        if cid is None:
            self.col_sel_prop_box.setEnabled(False)
            return
        cfg = self._get_collider_cfg(cid)
        self._block_sel_col_prop = True
        try:
            self.col_sel_prop_box.setEnabled(True)
            self.chk_sel_col_inv.setChecked(bool(cfg.get("inverted", False)))
            m_ovr = bool(cfg.get("margin_override", False))
            self.chk_sel_col_movr.setChecked(m_ovr)
            self.spn_sel_col_mval.setEnabled(m_ovr)
            self.spn_sel_col_mval.setValue(float(cfg.get("margin_value", self.sl_col_margin.value() if hasattr(self, "sl_col_margin") else 0.5)))
            r_en = bool(cfg.get("repel_enabled", False))
            r_val = float(cfg.get("repel_strength", 0.30))
            self.chk_sel_col_rep.setChecked(r_en)
            self.sld_sel_col_rep.setEnabled(r_en)
            self.sld_sel_col_rep.setValue(int(round(r_val * 100.0)))
            self.lbl_sel_col_rep.setText("{:.2f}".format(r_val))
        finally:
            self._block_sel_col_prop = False

    def _on_sel_col_inv_toggled(self, checked):
        if getattr(self, "_block_sel_col_prop", False):
            return
        cids = self._selected_collider_cids()
        if not cids:
            return
        for cid in cids:
            self._get_collider_cfg(cid)["inverted"] = bool(checked)
            self._update_collider_row_badge(cid)
        self._save_scene_appdata()
        self._sync_margin_visual(in_place_only=False, preferred_cid=cids[-1])
        self._schedule_live_recompute()

    def _on_sel_col_movr_toggled(self, checked):
        if getattr(self, "_block_sel_col_prop", False):
            return
        cids = self._selected_collider_cids()
        if not cids:
            return
        self.spn_sel_col_mval.setEnabled(bool(checked))
        m_val = float(self.spn_sel_col_mval.value())
        for cid in cids:
            cfg = self._get_collider_cfg(cid)
            cfg["margin_override"] = bool(checked)
            cfg["margin_value"] = m_val
            self._update_collider_row_badge(cid)
        self._save_scene_appdata()
        self._sync_margin_visual(in_place_only=True, preferred_cid=cids[-1])
        self._schedule_live_recompute()

    def _on_sel_col_mval_changed(self, val):
        if getattr(self, "_block_sel_col_prop", False):
            return
        cids = self._selected_collider_cids()
        if not cids:
            return
        fv = float(val)
        for cid in cids:
            self._get_collider_cfg(cid)["margin_value"] = fv
            self._update_collider_row_badge(cid)
        self._sync_margin_visual(in_place_only=True, preferred_cid=cids[-1])
        self._schedule_margin_recompute()

    def _on_sel_col_rep_toggled(self, checked):
        if getattr(self, "_block_sel_col_prop", False):
            return
        cids = self._selected_collider_cids()
        if not cids:
            return
        self.sld_sel_col_rep.setEnabled(bool(checked))
        for cid in cids:
            self._get_collider_cfg(cid)["repel_enabled"] = bool(checked)
            self._update_collider_row_badge(cid)
        self._sync_margin_visual(in_place_only=True)
        self._schedule_live_recompute()

    def _on_sel_col_rep_changed(self, int_val):
        if getattr(self, "_block_sel_col_prop", False):
            return
        cids = self._selected_collider_cids()
        if not cids:
            return
        val = round(float(int_val) / 100.0, 2)
        self.lbl_sel_col_rep.setText("{:.2f}".format(val))
        for cid in cids:
            self._get_collider_cfg(cid)["repel_strength"] = val
            self._update_collider_row_badge(cid)
        self._sync_margin_visual(in_place_only=True)
        self._schedule_margin_recompute()

    def _format_collider_badge(self, cfg):
        tags = []
        if cfg.get("inverted", False):
            tags.append("内凹")
        if cfg.get("margin_override", False):
            tags.append("距{:.2f}".format(float(cfg.get("margin_value", 0.5))))
        if cfg.get("repel_enabled", False):
            tags.append("斥{:.2f}".format(float(cfg.get("repel_strength", 0.3))))
        return " · ".join(tags)

    def _update_collider_row_badge(self, cid):
        entries = self._valid_collider_entries()
        for r_i, e in enumerate(entries):
            if e["cid"] == cid:
                it = self.lst_colliders.item(r_i)
                w = self.lst_colliders.itemWidget(it) if it is not None else None
                if w is not None:
                    b_lbl = getattr(w, "_badge_lbl", None)
                    if b_lbl is not None:
                        b_lbl.setText(self._format_collider_badge(self._get_collider_cfg(cid)))
                break

    def _refresh_collider_list_ui(self, select_row=None):
        if not ENABLE_COLLISION:
            return
        entries = self._valid_collider_entries()
        valid_cids = {e["cid"] for e in entries}
        for stale_k in list(self._collider_item_cfg.keys()):
            if stale_k not in valid_cids:
                self._collider_item_cfg.pop(stale_k, None)

        prev_row = self.lst_colliders.currentRow() if select_row is None else int(select_row)
        self.lst_colliders.blockSignals(True)
        self.lst_colliders.clear()
        for e in entries:
            cid = e["cid"]
            n = e["node"]
            sub_spec = e.get("submesh_spec")
            cfg = self._get_collider_cfg(cid)
            if sub_spec is not None:
                full_label = "[局部蒙皮] {}".format(e.get("label") or n.name)
            else:
                cls_s = str(rt.classOf(n))
                nm_s = str(n.name)
                if nm_s.startswith("飘带容纳套筒_"):
                    tag = "容纳套筒"
                elif nm_s.startswith("飘带弧形凹槽_") or cls_s == "Tube":
                    tag = "弧形凹槽"
                elif nm_s.startswith("飘带碰撞锥台_") or cls_s == "Cone":
                    tag = "锥台"
                elif nm_s.startswith("飘带碰撞椭球_"):
                    tag = "椭球"
                elif nm_s.startswith("飘带碰撞挡板_") or cls_s == "Plane":
                    tag = "挡板"
                elif cls_s in ("Sphere", "GeoSphere"):
                    tag = "球体"
                elif cls_s in ("Capsule", "Cylinder"):
                    tag = "胶囊"
                elif cls_s == "Box":
                    tag = "盒体"
                else:
                    tag = "网格"
                disp_nm = e.get("label") or nm_s
                full_label = "[{}] {}".format(tag, disp_nm)

            item = QtWidgets.QListWidgetItem()
            item.setSizeHint(QtCore.QSize(0, 26))
            self.lst_colliders.addItem(item)

            row_w = QtWidgets.QWidget()
            r_lay = QtWidgets.QHBoxLayout(row_w)
            r_lay.setContentsMargins(4, 1, 6, 1)
            r_lay.setSpacing(6)

            chk_en = QtWidgets.QCheckBox()
            chk_en.setChecked(bool(cfg.get("enabled", True)))
            chk_en.setToolTip("勾上表示这个碰撞体生效，取消就临时跳过它。")
            chk_en.toggled.connect(lambda c, ck=cid: self._on_collider_row_enable_changed(ck, c))

            lbl_nm = QtWidgets.QLabel(full_label)
            lbl_nm.setToolTip(full_label)
            lbl_nm.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)

            lbl_badge = QtWidgets.QLabel(self._format_collider_badge(cfg))
            lbl_badge.setStyleSheet("color: #7dd3f5; font-size: 11px;")
            row_w._chk_en = chk_en
            row_w._badge_lbl = lbl_badge

            r_lay.addWidget(chk_en)
            r_lay.addWidget(lbl_nm, 1)
            r_lay.addWidget(lbl_badge)
            self.lst_colliders.setItemWidget(item, row_w)

        if entries:
            target_r = max(0, min(len(entries) - 1, prev_row if prev_row >= 0 else 0))
            self.lst_colliders.setCurrentRow(target_r)
        self.lst_colliders.blockSignals(False)
        self._sync_selected_collider_prop_bar()

    def on_pick_floor_z(self):
        sel = list(rt.selection)
        if not sel:
            self._set_status("请先在视口选中地板物体，再点击「拾取地板高度」。")
            return
        try:
            z_top = float(sel[0].max.z)
            self.spn_col_floor_z.setValue(z_top)
            self.chk_col_floor.setChecked(True)
            if not self.chk_col_enable.isChecked():
                self.chk_col_enable.setChecked(True)
            else:
                self._sync_margin_visual(in_place_only=False)
                self._schedule_live_recompute()
            self._set_status("已拾取地面高度 Z = {:.2f}（来自 {}）。".format(z_top, sel[0].name))
        except Exception as exc:
            self._set_status("无法读取所选物体高度: {}".format(exc))

    def on_add_colliders(self):
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if not sel:
            self._set_status("请先在视口选中要作为碰撞体的物体（球/胶囊/方块/网格）。")
            return
        entries = self._valid_collider_entries()
        existing_full_h = {int(e["node"].inode.handle) for e in entries if e.get("submesh_spec") is None}
        added = 0
        for n in sel:
            h = int(n.inode.handle)
            if h not in existing_full_h:
                self._collider_entries.append({
                    "cid": h,
                    "node": n,
                    "submesh_spec": None,
                    "label": str(n.name),
                })
                if str(n.name).startswith("飘带容纳套筒_") or str(n.name).startswith("飘带弧形凹槽_"):
                    self._get_collider_cfg(h)["inverted"] = True
                existing_full_h.add(h)
                added += 1
        self._sync_collider_nodes_mirror()
        self._refresh_collider_list_ui(select_row=(len(self._collider_entries) - 1 if added > 0 else None))
        self._invalidate_collider_cache()
        if added > 0:
            if not self.chk_col_enable.isChecked():
                self.chk_col_enable.setChecked(True)
            else:
                self._sync_margin_visual(in_place_only=False)
                self._schedule_live_recompute()
            self._set_status("已添加 {} 个碰撞体（当前共 {} 个）。".format(added, len(self._collider_entries)))
        self._save_scene_appdata()

    def on_add_colliders_from_bones(self):
        """从视口选中的身体/里裙骨骼（如 CS 大腿/小腿骨）自动反查蒙皮并截取局部驱动面片作为变形碰撞体。"""
        sel = [
            n for n in list(rt.selection)
            if is_valid_node(n)
            and not str(n.name).startswith("__PiaoDai_")
            and not collision_solver.is_proxy_collider(n)
        ]
        if not sel:
            self._set_status("请先在视口选中一根或多根骨骼（如 CS 大腿骨、小腿骨或里裙骨骼）。")
            return

        own_cloth_handles = set()
        for cn in (self._cloth_mesh_nodes or []):
            if is_valid_node(cn):
                own_cloth_handles.add(int(cn.inode.handle))
        if is_valid_node(self._cloth_mesh_node):
            own_cloth_handles.add(int(self._cloth_mesh_node.inode.handle))

        was_live = self.live.active
        if was_live:
            self.live._teardown_rig_guards()
        prev_auto = self._in_auto_select
        self._in_auto_select = True
        try:
            extracted, msg = collision_solver.extract_bone_driven_submeshes(
                sel, exclude_handles=own_cloth_handles, weight_thresh=0.15
            )
            # 若角色是全身+裙摆合一的单张整模，尝试不排除整模但只收录局部子面（防自碰整片）
            if not extracted and own_cloth_handles:
                extracted_all, msg2 = collision_solver.extract_bone_driven_submeshes(
                    sel, exclude_handles=None, weight_thresh=0.15
                )
                extracted = [it for it in extracted_all if not it.get("is_full", False)]
                if not extracted and msg2:
                    msg = msg2
        finally:
            self._in_auto_select = prev_auto
            if was_live and self.live.active and self.live.mode in ("rig", "both"):
                self.live._setup_rig_guards()
                self.live.evaluate_current_frame(force_step=False)
                rt.redrawViews()

        if not extracted:
            self._set_status("抓取蒙皮碰撞体失败：{}".format(msg))
            return

        self._valid_collider_entries()
        added = 0
        updated = 0
        last_cid = None
        last_row = -1
        for item in extracted:
            mnd = item["node"]
            h = int(mnd.inode.handle)
            sub_spec = item.get("submesh_spec")
            lbl = str(item.get("label") or mnd.name)
            if sub_spec is None:
                # 整片收录（如独立里裙面片）
                found_idx = -1
                for idx_e, ex in enumerate(self._collider_entries):
                    if ex.get("submesh_spec") is None and int(ex["node"].inode.handle) == h:
                        found_idx = idx_e
                        break
                if found_idx >= 0:
                    self._collider_entries[found_idx]["label"] = lbl
                    last_cid = self._collider_entries[found_idx]["cid"]
                    last_row = found_idx
                    updated += 1
                else:
                    self._collider_entries.append({
                        "cid": h,
                        "node": mnd,
                        "submesh_spec": None,
                        "label": lbl,
                    })
                    self._get_collider_cfg(h)["enabled"] = True
                    last_cid = h
                    last_row = len(self._collider_entries) - 1
                    added += 1
            else:
                bset = frozenset(sub_spec.get("bone_handles") or ())
                found_idx = -1
                for idx_e, ex in enumerate(self._collider_entries):
                    ex_sub = ex.get("submesh_spec")
                    if ex_sub is not None and int(ex["node"].inode.handle) == h:
                        if frozenset(ex_sub.get("bone_handles") or ()) == bset:
                            found_idx = idx_e
                            break
                if found_idx >= 0:
                    self._collider_entries[found_idx]["submesh_spec"] = sub_spec
                    self._collider_entries[found_idx]["label"] = lbl
                    last_cid = self._collider_entries[found_idx]["cid"]
                    last_row = found_idx
                    updated += 1
                else:
                    self._submesh_cid_seq += 1
                    cid = "sub_{}_{}".format(self._submesh_cid_seq, h)
                    self._collider_entries.append({
                        "cid": cid,
                        "node": mnd,
                        "submesh_spec": sub_spec,
                        "label": lbl,
                    })
                    self._get_collider_cfg(cid)["enabled"] = True
                    last_cid = cid
                    last_row = len(self._collider_entries) - 1
                    added += 1

        self._sync_collider_nodes_mirror()
        self._refresh_collider_list_ui(select_row=(last_row if last_row >= 0 else None))
        self._invalidate_collider_cache()
        if not self.chk_col_enable.isChecked():
            self.chk_col_enable.setChecked(True)
        else:
            self._sync_margin_visual(in_place_only=False, preferred_cid=last_cid)
            self._schedule_live_recompute()

        total_sub_f = sum(int(it.get("sub_faces", 0)) for it in extracted)
        act_txt = "新增 {} 条".format(added) if added else "更新 {} 条".format(updated)
        self._set_status(
            "已从 {} 根骨骼抓取蒙皮碰撞体（{}，共截取 {} 个局部三角面）。".format(len(sel), act_txt, total_sub_f)
        )

    def on_remove_selected_collider(self):
        entries = self._valid_collider_entries()
        rows = self._selected_collider_rows()
        if not rows:
            return
        first_row = rows[0]
        removed_cnt = 0
        deleted_proxies = 0
        with pymxs.undo(True, "PiaoDai Remove Colliders"):
            for r in sorted(rows, reverse=True):
                if 0 <= r < len(self._collider_entries):
                    entry = self._collider_entries.pop(r)
                    self._collider_item_cfg.pop(entry["cid"], None)
                    removed_cnt += 1
                    if entry.get("submesh_spec") is None:
                        if collision_solver.delete_proxy_collider_node(entry["node"]):
                            deleted_proxies += 1
        if removed_cnt > 0:
            collision_solver.cleanup_collider_layer_and_proxies(delete_all_proxies=False)
            self._sync_collider_nodes_mirror()
            self._refresh_collider_list_ui(select_row=min(first_row, len(self._collider_entries) - 1))
            self._invalidate_collider_cache()
            self._sync_margin_visual(in_place_only=False)
            if self.live.active:
                self._recompute_live_cache()
            else:
                rt.redrawViews()
            if removed_cnt == 1:
                self._set_status("已移除碰撞体{}。".format("并删除代理对象" if deleted_proxies else ""))
            else:
                px_txt = "（同步删除 {} 个代理对象）".format(deleted_proxies) if deleted_proxies else ""
                self._set_status("已批量移除 {} 个碰撞体{}。".format(removed_cnt, px_txt))
        self._save_scene_appdata()

    def on_clear_colliders(self):
        self._collider_entries = []
        self._collider_item_cfg.clear()
        self._last_preferred_margin_cid = None
        self._margin_prefer_locked = False
        self._sync_collider_nodes_mirror()
        collision_solver.clear_margin_visualization()
        deleted = collision_solver.cleanup_collider_layer_and_proxies(delete_all_proxies=True)
        self._refresh_collider_list_ui()
        self._invalidate_collider_cache()
        if not self.chk_col_floor.isChecked() and self.chk_col_enable.isChecked():
            self.chk_col_enable.setChecked(False)
        elif self.live.active:
            self._recompute_live_cache()
        else:
            rt.redrawViews()
        self._set_status("已清空碰撞体列表（同步删除 {} 个代理碰撞体并清理「飘带碰撞体」图层）。".format(deleted))
        self._save_scene_appdata()

    def _is_collider_checked(self, node_or_cid):
        for e in self._valid_collider_entries():
            if e["cid"] == node_or_cid or (e.get("submesh_spec") is None and e["node"] == node_or_cid):
                return bool(self._get_collider_cfg(e["cid"]).get("enabled", True))
        return False

    def _auto_detect_scene_colliders_on_open(self):
        if not ENABLE_COLLISION:
            return
        try:
            detected = collision_solver.scan_scene_colliders()
        except Exception:
            detected = []
        if detected:
            entries = self._valid_collider_entries()
            existing_h = {int(e["node"].inode.handle) for e in entries if e.get("submesh_spec") is None}
            for n in detected:
                h = int(n.inode.handle)
                if h not in existing_h:
                    existing_h.add(h)
                    self._collider_entries.append({
                        "cid": h,
                        "node": n,
                        "submesh_spec": None,
                        "label": str(n.name),
                    })
                    if str(n.name).startswith("飘带容纳套筒_") or str(n.name).startswith("飘带弧形凹槽_"):
                        self._get_collider_cfg(h)["inverted"] = True
            self._sync_collider_nodes_mirror()
            self._refresh_collider_list_ui()
            collision_solver.apply_collider_visual_style(
                self.collider_nodes,
                color_rgb=self._collider_color,
                opacity=self._collider_opacity,
                wireframe_box=self._collider_wire_box,
            )
            self._set_status("已自动带入场景中现有的 {} 个碰撞体（不用可点「清空并删代理」）。".format(len(self._collider_entries)))

    def _apply_all_colliders_visual_style(self):
        if not ENABLE_COLLISION:
            return
        col_wire = bool(self._collider_wire_box)
        collision_solver.apply_collider_visual_style(
            self.collider_nodes,
            color_rgb=self._collider_color,
            opacity=self._collider_opacity,
            wireframe_box=col_wire,
        )
        self._sync_margin_visual()

    def on_pick_collider_color(self, parent_dlg=None):
        orig_rgb = tuple(int(c) for c in self._collider_color)[:3]
        dlg = ColorWheelDialog(
            title="自定义碰撞体颜色 (RGB 色轮)",
            initial_rgb=orig_rgb,
            lang="zh",
            parent=parent_dlg or self,
        )

        def _apply_col(rgb):
            self._collider_color = tuple(int(c) for c in rgb)
            self._apply_all_colliders_visual_style()

        dlg.colorChanged.connect(_apply_col)
        if exec_dialog(dlg):
            self._persist_prefs()
        else:
            _apply_col(orig_rgb)

    def on_reset_collider_color_default(self):
        cur_rgb = tuple(int(c) for c in self._collider_color)[:3]
        self._default_collider_color = cur_rgb
        self._apply_all_colliders_visual_style()
        self._persist_prefs()
        self._set_status("已将当前颜色 RGB({}, {}, {}) 设为碰撞体默认颜色并保存。".format(*cur_rgb))

    def _on_collider_opacity_changed(self, val):
        self._collider_opacity = int(max(5, min(100, round(float(val)))))
        self._apply_all_colliders_visual_style()
        self._schedule_persist_prefs()

    def _on_collider_wire_box_toggled(self, checked):
        self._collider_wire_box = bool(checked)
        self._apply_all_colliders_visual_style()
        self._persist_prefs()

    def on_pick_margin_color(self, parent_dlg=None):
        orig_rgb = tuple(int(c) for c in self._margin_color)[:3]
        dlg = ColorWheelDialog(
            title="自定义安全边距示意颜色 (RGB 色轮)",
            initial_rgb=orig_rgb,
            lang="zh",
            parent=parent_dlg or self,
        )

        def _apply_mar(rgb):
            self._margin_color = tuple(int(c) for c in rgb)
            self._sync_margin_visual(in_place_only=True, appearance_only=True)

        dlg.colorChanged.connect(_apply_mar)
        if exec_dialog(dlg):
            self._persist_prefs()
        else:
            _apply_mar(orig_rgb)

    def on_reset_margin_color_default(self):
        cur_rgb = tuple(int(c) for c in self._margin_color)[:3]
        self._default_margin_color = cur_rgb
        self._sync_margin_visual(in_place_only=True, appearance_only=True)
        self._persist_prefs()
        self._set_status("已将当前颜色 RGB({}, {}, {}) 设为安全边距默认颜色并保存。".format(*cur_rgb))

    def _on_margin_opacity_changed(self, val):
        self._margin_opacity = int(max(5, min(100, round(float(val)))))
        self._sync_margin_visual(in_place_only=True, appearance_only=True)
        self._schedule_persist_prefs()

    def _on_margin_wire_box_toggled(self, checked):
        self._margin_wire_box = bool(checked)
        self._sync_margin_visual(in_place_only=True, appearance_only=True)
        self._persist_prefs()

    def _invalidate_collider_cache(self, cids=None):
        self._cached_cols_by_frame = None
        self._cached_cols_key = None
        if cids is None:
            self._cached_cols_by_handle.clear()
        else:
            cids_set = set(cids)
            for ck in list(self._cached_cols_by_handle.keys()):
                if ck in cids_set:
                    self._cached_cols_by_handle.pop(ck, None)
                    continue
                if isinstance(ck, str):
                    for e in self._collider_entries:
                        if e.get("cid") == ck and is_valid_node(e.get("node")):
                            if int(e["node"].inode.handle) in cids_set:
                                self._cached_cols_by_handle.pop(ck, None)
                            break

    def _on_collider_cache_invalidated(self, *_args):
        self._invalidate_collider_cache()
        self._schedule_live_recompute()

    def _on_live_collider_transformed(self, changed_handles=None):
        # 仅失效实际发生位移/缩放的碰撞体 cid，其余未动的单面片/局部蒙皮保持命中缓存
        if changed_handles:
            self._invalidate_collider_cache(changed_handles)
        else:
            self._invalidate_collider_cache()
        if ENABLE_COLLISION:
            self._sync_margin_visual(in_place_only=True)
        if self.live.active and getattr(self.live, "_base_has_motion", False):
            self._schedule_live_recompute()

    def _single_collider_sig(self, item):
        if isinstance(item, dict):
            n = item.get("node")
            cid = item.get("cid")
            sub_spec = item.get("submesh_spec")
        else:
            n = item
            cid = None
            sub_spec = None
        if not is_valid_node(n):
            return None
        try:
            h = int(n.inode.handle)
            eff_cid = cid if cid is not None else h
            tm = n.transform
            r1, r2, r3, p4 = tm.row1, tm.row2, tm.row3, tm.row4
            dims = []
            for prop in ("radius", "radius1", "radius2", "height", "width", "length"):
                try:
                    if rt.isProperty(n, prop):
                        dims.append(round(float(getattr(n, prop)), 4))
                except Exception:
                    pass
            sub_sig = ()
            if isinstance(sub_spec, dict) and sub_spec.get("bone_handles"):
                b_sigs = []
                for bh in sub_spec.get("bone_handles", ()):
                    try:
                        bn = rt.maxOps.getNodeByHandle(int(bh))
                        if bn is not None and is_valid_node(bn):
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
                sub_sig = ("sub", id(sub_spec), tuple(b_sigs))
            else:
                try:
                    if rt.superClassOf(n) == rt.GeometryClass and str(rt.classOf(n)) not in ("Sphere", "GeoSphere", "Capsule", "Cylinder", "Box"):
                        bmin, bmax = n.min, n.max
                        sub_sig = (
                            "bb",
                            round(float(bmin.x), 3), round(float(bmin.y), 3), round(float(bmin.z), 3),
                            round(float(bmax.x), 3), round(float(bmax.y), 3), round(float(bmax.z), 3),
                        )
                except Exception:
                    pass
            return (
                eff_cid,
                h,
                round(float(p4.x), 3), round(float(p4.y), 3), round(float(p4.z), 3),
                round(float(r1.x), 3), round(float(r1.y), 3), round(float(r1.z), 3),
                round(float(r2.x), 3), round(float(r2.y), 3), round(float(r2.z), 3),
                round(float(r3.x), 3), round(float(r3.y), 3), round(float(r3.z), 3),
                tuple(dims),
                sub_sig,
            )
        except Exception:
            return None

    def _collider_state_sig(self, active_cols):
        sig = []
        for item in active_cols:
            s = self._single_collider_sig(item)
            if s is not None:
                sig.append(s)
        return tuple(sig)

    def _get_or_sample_colliders(
        self,
        active_cols,
        frames,
        mesh_mode,
        repel_map,
        use_rmgi=False,
        live_preview=False,
        mesh_mode_by_handle=None,
    ):
        """按单个碰撞体 cid 独立缓存采样结果：移动某个胶囊体时绝不重算未动的单面片/局部蒙皮。"""
        if not active_cols or not frames:
            return {f: [] for f in frames}
        mode_map = mesh_mode_by_handle or {}
        rep_map = repel_map or {}
        need_frames = list(frames)

        per_node_results = []
        for item in active_cols:
            if isinstance(item, dict):
                n = item.get("node")
                if not is_valid_node(n):
                    continue
                h = int(n.inode.handle)
                cid = item.get("cid", h)
                sub_spec = item.get("submesh_spec")
                rc = item.get("repel_cfg") or rep_map.get(cid) or rep_map.get(h)
                is_cl = bool(item.get("is_cloth_layer", False) or (isinstance(rc, dict) and rc.get("is_cloth_layer", False)))
                cl_filter = item.get("cloth_layer_filter")
                s_iters = int(item.get("smooth_normals_iters", 2 if is_cl else 0))
            else:
                n = item
                if not is_valid_node(n):
                    continue
                h = int(n.inode.handle)
                cid = h
                sub_spec = None
                rc = rep_map.get(h)
                is_cl = bool(isinstance(rc, dict) and rc.get("is_cloth_layer", False))
                cl_filter = None
                s_iters = 2 if is_cl else 0
            eff_mode = mode_map.get(cid, mode_map.get(h, mesh_mode))
            sig_n = self._single_collider_sig(item)
            base_key = (eff_mode, bool(use_rmgi), bool(live_preview), sig_n, bool(is_cl), int(s_iters))
            cached = self._cached_cols_by_handle.get(cid)
            if cached is not None and cached[0] == base_key and isinstance(cached[1], dict) and (cl_filter is None):
                cached_dict = cached[1]
                missing_f = [f for f in need_frames if f not in cached_dict]
                if not missing_f:
                    per_f = cached_dict
                else:
                    existing_plan = None
                    for c_ex in cached_dict.values():
                        if isinstance(c_ex, dict) and c_ex.get("_decimate_plan") is not None:
                            existing_plan = c_ex.get("_decimate_plan")
                            break
                    sampled_missing = collision_solver.sample_single_collider_over_range(
                        n,
                        missing_f,
                        mesh_mode=eff_mode,
                        repel_cfg=rc,
                        use_rmgi=use_rmgi,
                        live_preview=live_preview,
                        submesh_spec=sub_spec,
                        cid=cid,
                        decimate_plan=existing_plan,
                        is_cloth_layer=is_cl,
                        cloth_layer_filter=cl_filter,
                        smooth_normals_iters=s_iters,
                    )
                    cached_dict.update(sampled_missing)
                    per_f = cached_dict
            else:
                per_f = collision_solver.sample_single_collider_over_range(
                    n,
                    need_frames,
                    mesh_mode=eff_mode,
                    repel_cfg=rc,
                    use_rmgi=use_rmgi,
                    live_preview=live_preview,
                    submesh_spec=sub_spec,
                    cid=cid,
                    is_cloth_layer=is_cl,
                    cloth_layer_filter=cl_filter,
                    smooth_normals_iters=s_iters,
                )
                if cl_filter is None:
                    self._cached_cols_by_handle[cid] = (base_key, per_f)
            if rc is not None:
                rep_en = bool(rc.get("repel_enabled", False))
                rep_st = float(rc.get("repel_strength", 0.0))
                m_off = float(rc.get("margin_offset", 0.0))
                m_ovr = bool(rc.get("margin_override", False))
                m_val_r = float(rc.get("margin_value", 0.5))
                inv_r = bool(rc.get("inverted", False))
                seen_ids = set()
                for c_obj in per_f.values():
                    if c_obj is not None and id(c_obj) not in seen_ids:
                        seen_ids.add(id(c_obj))
                        c_obj["repel_enabled"] = rep_en
                        c_obj["repel_strength"] = rep_st
                        c_obj["margin_offset"] = m_off
                        c_obj["margin_override"] = m_ovr
                        c_obj["margin_value"] = m_val_r
                        c_obj["inverted"] = inv_r
                        c_obj["is_cloth_layer"] = is_cl
            per_node_results.append(per_f)

        merged = {f: [] for f in frames}
        for per_f in per_node_results:
            for f in frames:
                c = per_f.get(f)
                if c is not None:
                    merged[f].append(c)
        self._cached_cols_by_frame = merged
        return merged

    def _sync_margin_visual(
        self,
        in_place_only=False,
        preferred_cid=None,
        use_frame_cache=None,
        redraw=True,
        appearance_only=False,
    ):
        if not ENABLE_COLLISION:
            return
        margin_val = float(self.sl_col_margin.value()) if hasattr(self, "sl_col_margin") else 0.50
        col_on = bool(hasattr(self, "chk_col_enable") and self.chk_col_enable.isChecked())
        mode = self.cmb_margin_vis.currentData() if hasattr(self, "cmb_margin_vis") else "off"
        if mode == "off" or not col_on:
            collision_solver.clear_margin_visualization()
            self._sync_margin_follow_timer_state()
            return

        active_entries = self._active_collider_entries()
        if not active_entries:
            collision_solver.clear_margin_visualization()
            self._sync_margin_follow_timer_state()
            return

        if preferred_cid is not None:
            self._last_preferred_margin_cid = preferred_cid
            self._margin_prefer_locked = True

        targets = []
        if mode == "all":
            targets = list(active_entries)
        elif mode == "selected":
            if preferred_cid is not None:
                targets = [e for e in active_entries if e["cid"] == preferred_cid]
            if not targets and getattr(self, "_margin_prefer_locked", False) and self._last_preferred_margin_cid is not None:
                targets = [e for e in active_entries if e["cid"] == self._last_preferred_margin_cid]
            if not targets:
                sel_handles = {int(n.inode.handle) for n in list(rt.selection) if is_valid_node(n)}
                if sel_handles:
                    for e in active_entries:
                        sub = e.get("submesh_spec")
                        if sub is not None:
                            b_hs = set(sub.get("bone_handles") or ())
                            if (b_hs & sel_handles) or (int(e["node"].inode.handle) in sel_handles):
                                targets.append(e)
                        elif int(e["node"].inode.handle) in sel_handles:
                            targets.append(e)
                    if targets:
                        self._last_preferred_margin_cid = targets[0]["cid"]
            if not targets and self._last_preferred_margin_cid is not None:
                targets = [e for e in active_entries if e["cid"] == self._last_preferred_margin_cid]
            if not targets and hasattr(self, "lst_colliders"):
                row = self.lst_colliders.currentRow()
                all_e = self._valid_collider_entries()
                if 0 <= row < len(all_e):
                    row_cid = all_e[row]["cid"]
                    targets = [e for e in active_entries if e["cid"] == row_cid]

        if not targets:
            collision_solver.clear_margin_visualization()
            self._sync_margin_follow_timer_state()
            return

        has_any_zone = (abs(margin_val) > 1e-4) or any(
            (bool((e.get("repel_cfg") or {}).get("repel_enabled")) and float((e.get("repel_cfg") or {}).get("repel_strength", 0.0)) > 1e-4)
            or abs(float((e.get("repel_cfg") or {}).get("margin_offset", 0.0))) > 1e-4
            or bool((e.get("repel_cfg") or {}).get("margin_override", False))
            or bool((e.get("repel_cfg") or {}).get("inverted", False))
            for e in targets
        )
        if not has_any_zone:
            collision_solver.clear_margin_visualization()
            self._sync_margin_follow_timer_state()
            return

        mar_rgb = self._margin_color
        mar_op = int(self._margin_opacity)
        mar_wire = bool(self._margin_wire_box)
        mesh_mode = self.cmb_col_mesh_mode.currentData() if hasattr(self, "cmb_col_mesh_mode") else "auto"

        pre_cols = None
        if use_frame_cache is not None and self._cached_cols_by_handle:
            f_raw = float(use_frame_cache)
            f_q = int(round(f_raw)) if abs(f_raw - round(f_raw)) < 1e-4 else round(f_raw, 4)
            pre_map = {}
            for t_item in targets:
                t_cid = t_item.get("cid")
                c_ent = self._cached_cols_by_handle.get(t_cid)
                if (
                    c_ent is not None
                    and isinstance(c_ent[0], tuple)
                    and len(c_ent[0]) >= 1
                    and c_ent[0][0] == mesh_mode
                    and isinstance(c_ent[1], dict)
                ):
                    c_obj = c_ent[1].get(f_q)
                    if c_obj is None:
                        c_obj = c_ent[1].get(f_raw) or c_ent[1].get(int(round(f_raw)))
                    if c_obj is not None:
                        pre_map[t_cid] = c_obj
            if pre_map:
                pre_cols = pre_map

        collision_solver.update_margin_visualization(
            targets,
            margin=margin_val,
            enabled=True,
            color_rgb=mar_rgb,
            opacity=mar_op,
            wireframe_box=mar_wire,
            mesh_mode=mesh_mode,
            in_place_only=bool(in_place_only),
            precomputed_cols_by_cid=pre_cols,
            redraw=False,
            appearance_only=bool(appearance_only),
        )
        self._sync_margin_follow_timer_state(targets)
        if redraw:
            rt.redrawViews()


    def _is_cloth_pts_vis_active(self):
        return bool(
            ENABLE_COLLISION
            and hasattr(self, "chk_show_cloth_pts")
            and self.chk_show_cloth_pts.isChecked()
            and hasattr(self, "chk_col_enable")
            and self.chk_col_enable.isChecked()
            and self.session is not None
            and self.session.is_valid()
        )

    def _cloth_chain_pose_sig(self):
        if self.session is None or not self.session.is_valid():
            return None
        sig = []
        for ch in self.session.chains:
            for nd in ch.nodes:
                if is_valid_node(nd):
                    tm = nd.transform
                    p = tm.row4
                    r1 = tm.row1
                    sig.append((round(float(p.x), 3), round(float(p.y), 3), round(float(p.z), 3), round(float(r1.x), 3), round(float(r1.y), 3)))
        return tuple(sig)

    def _sync_margin_follow_timer_state(self, targets=None):
        """有变形/蒙皮力场壳或开启显布面点且未开实时预览时，开启轻量 120ms 姿态监听，摆腿/拖骨也能让蓝壳与布面点实时跟着变。"""
        if not ENABLE_COLLISION or not hasattr(self, "_margin_follow_timer"):
            return
        need_poll = (not self.live.active) and (
            collision_solver.has_active_deforming_margin_shells() or self._is_cloth_pts_vis_active()
        )
        if need_poll:
            if targets is not None:
                self._margin_follow_last_sig = self._collider_state_sig(targets)
            self._cloth_pts_last_sig = self._cloth_chain_pose_sig() if self._is_cloth_pts_vis_active() else None
            if not self._margin_follow_timer.isActive():
                self._margin_follow_timer.start()
        else:
            if self._margin_follow_timer.isActive():
                self._margin_follow_timer.stop()
            self._margin_follow_last_sig = None
            self._cloth_pts_last_sig = None

    def _on_live_frame_rendered(self, cur_f, is_playing=False):
        """实时预览时间轴回调钩子：变形/蒙皮力场壳与迎面相对风箭头同帧原地刷新。"""
        if ENABLE_COLLISION and collision_solver.has_active_deforming_margin_shells():
            self._sync_margin_visual(in_place_only=True, use_frame_cache=cur_f, redraw=False)
        if hasattr(self, "sl_f_rel_wind") and float(self.sl_f_rel_wind.value()) > 1e-4:
            self._sync_rel_wind_arrow_visual(cur_frame=cur_f, redraw=False)

    def _register_margin_time_cb(self):
        if getattr(self, "_margin_time_cb_registered", False):
            return
        try:
            rt.registerTimeCallback(self._on_idle_margin_time_changed)
            self._margin_time_cb_registered = True
        except Exception:
            pass

    def _unregister_margin_time_cb(self):
        if not getattr(self, "_margin_time_cb_registered", False):
            return
        try:
            rt.unRegisterTimeCallback(self._on_idle_margin_time_changed)
        except Exception:
            pass
        self._margin_time_cb_registered = False

    def _on_idle_margin_time_changed(self):
        """未开启实时预览时的时间轴回调：同帧原地更新变形力场壳、布面采样点与迎面相对风箭头。"""
        if self.live.active:
            return
        if ENABLE_COLLISION:
            if collision_solver.has_active_deforming_margin_shells():
                self._sync_margin_visual(in_place_only=True, use_frame_cache=None, redraw=False)
            if self._is_cloth_pts_vis_active():
                self._refresh_cloth_pts_visual(redraw=False)
        if hasattr(self, "sl_f_rel_wind") and float(self.sl_f_rel_wind.value()) > 1e-4:
            self._sync_rel_wind_arrow_visual(redraw=False)

    def _tick_idle_margin_follow(self):
        """未开实时预览、停在静帧摆动作时：检测驱动骨骼或飘带链变化并原地刷新蓝壳与布面点。"""
        if not ENABLE_COLLISION or self.live.active:
            if hasattr(self, "_margin_follow_timer") and self._margin_follow_timer.isActive():
                self._margin_follow_timer.stop()
            return
        has_shells = collision_solver.has_active_deforming_margin_shells()
        has_cpts = self._is_cloth_pts_vis_active()
        if not has_shells and not has_cpts:
            if hasattr(self, "_margin_follow_timer") and self._margin_follow_timer.isActive():
                self._margin_follow_timer.stop()
            return
        try:
            if rt.isAnimPlaying():
                return
        except Exception:
            pass
        need_redraw = False
        if has_shells:
            active_entries = self._active_collider_entries()
            if active_entries:
                cur_sig = self._collider_state_sig(active_entries)
                if cur_sig != self._margin_follow_last_sig:
                    self._margin_follow_last_sig = cur_sig
                    self._sync_margin_visual(in_place_only=True, redraw=False)
                    need_redraw = True
        if has_cpts:
            c_sig = self._cloth_chain_pose_sig()
            if c_sig != getattr(self, "_cloth_pts_last_sig", None):
                self._cloth_pts_last_sig = c_sig
                self._refresh_cloth_pts_visual(redraw=False)
                need_redraw = True
        if need_redraw:
            try:
                rt.redrawViews()
            except Exception:
                pass

    def _on_collider_row_selected(self, row):
        if not hasattr(self, "lst_colliders"):
            return
        entries = self._valid_collider_entries()
        if 0 <= row < len(entries):
            e = entries[row]
            cid = e["cid"]
            node = e["node"]
            if is_valid_node(node) and self._is_collider_checked(cid):
                # 仅高亮该碰撞体的力场示意壳，绝不强行篡改视口选区（彻底避免触发 BsBipTools 等第三方选区插件报错）
                self._sync_margin_visual(in_place_only=False, preferred_cid=cid)
        self._sync_selected_collider_prop_bar()

    def on_export_collider_config(self):
        entries = self._valid_collider_entries()
        default_path = str(_resolve_max_docs_preset_path().parent / "colliders_config.json")
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "导出碰撞体配置", default_path, "JSON (*.json)")
        if not out_path:
            return
        try:
            items = []
            for e in entries:
                cid = e["cid"]
                cfg = self._get_collider_cfg(cid)
                items.append({
                    "name": str(e["node"].name),
                    "label": str(e.get("label") or e["node"].name),
                    "cfg": dict(cfg),
                })
            payload = {
                "version": 1,
                "colliders": items,
                "floor_enabled": bool(self.chk_col_floor.isChecked()),
                "floor_z": float(self.spn_col_floor_z.value()),
                "floor_spread": bool(self.chk_col_floor_spread.isChecked()),
                "floor_drag": float(self.sl_col_floor_drag.value()),
                "floor_layer_offset": float(self.spn_col_floor_layer_offset.value()),
                "margin": float(self.sl_col_margin.value()),
                "softness": float(self.sl_col_softness.value()),
                "friction": float(self.sl_col_friction.value()),
                "fit_rest_pose": bool(self.chk_col_fit_rest.isChecked()),
                "start_joint": int(self.spn_col_start_joint.value()),
                "mesh_mode": self.cmb_col_mesh_mode.currentData() or "auto",
            }
            Path(out_path).write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
            self._set_status("已导出 {} 条碰撞体配置至：{}".format(len(items), out_path))
        except Exception as exc:
            self._set_status("导出碰撞体配置失败：{}".format(exc))

    def on_import_collider_config(self):
        default_dir = str(_resolve_max_docs_preset_path().parent)
        in_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "导入碰撞体配置", default_dir, "JSON (*.json)")
        if not in_path:
            return
        try:
            data = json.loads(Path(in_path).read_text(encoding="utf-8"))
            raw_items = data.get("colliders") or []
            matched = 0
            entries = self._valid_collider_entries()
            existing_h = {int(e["node"].inode.handle) for e in entries if e.get("submesh_spec") is None}
            for it in raw_items:
                nm = str(it.get("name", ""))
                nd = rt.getNodeByName(nm, exact=True) if nm else None
                if nd is not None and is_valid_node(nd):
                    h = int(nd.inode.handle)
                    if h not in existing_h:
                        self._collider_entries.append({
                            "cid": h, "node": nd, "submesh_spec": None, "label": str(it.get("label") or nm)
                        })
                        existing_h.add(h)
                    if isinstance(it.get("cfg"), dict):
                        self._collider_item_cfg[h] = dict(it["cfg"])
                    matched += 1
            self._sync_collider_nodes_mirror()
            self._refresh_collider_list_ui()
            if "margin" in data:
                self.sl_col_margin.set_value(float(data["margin"]), emit=False)
            if "softness" in data:
                self.sl_col_softness.set_value(float(data["softness"]), emit=False)
            if "friction" in data:
                self.sl_col_friction.set_value(float(data["friction"]), emit=False)
            if "floor_enabled" in data:
                self.chk_col_floor.setChecked(bool(data["floor_enabled"]))
            if "floor_z" in data:
                self.spn_col_floor_z.setValue(float(data["floor_z"]))
            if "floor_spread" in data and hasattr(self, "chk_col_floor_spread"):
                self.chk_col_floor_spread.setChecked(bool(data["floor_spread"]))
            if "floor_drag" in data and hasattr(self, "sl_col_floor_drag"):
                self.sl_col_floor_drag.set_value(float(data["floor_drag"]), emit=False)
            if "floor_layer_offset" in data and hasattr(self, "spn_col_floor_layer_offset"):
                self.spn_col_floor_layer_offset.setValue(float(data["floor_layer_offset"]))
            if "fit_rest_pose" in data and hasattr(self, "chk_col_fit_rest"):
                self.chk_col_fit_rest.setChecked(bool(data["fit_rest_pose"]))
            if "start_joint" in data:
                self.spn_col_start_joint.setValue(int(data["start_joint"]))
            if "mesh_mode" in data:
                for _i in range(self.cmb_col_mesh_mode.count()):
                    if self.cmb_col_mesh_mode.itemData(_i) == data["mesh_mode"]:
                        self.cmb_col_mesh_mode.setCurrentIndex(_i)
                        break
            self._invalidate_collider_cache()
            if matched > 0 and not self.chk_col_enable.isChecked():
                self.chk_col_enable.setChecked(True)
            else:
                self._sync_margin_visual(in_place_only=False)
                self._schedule_live_recompute()
            self._schedule_save_scene_cfg()
            self._set_status("已导入碰撞体配置：成功匹配当前场景 {}/{} 个物体。".format(matched, len(raw_items)))
        except Exception as exc:
            self._set_status("导入碰撞体配置失败：{}".format(exc))

    def on_open_more_proxy_menu(self):
        menu = QtWidgets.QMenu(self)
        items = [
            ("锥台胶囊 (粗细渐收，适合大小腿/手臂)", "tapered_capsule"),
            ("椭球 (扁平躯干/胸腔/裙撑)", "ellipsoid"),
            ("碰撞盒 OBB (剑鞘/护甲/盾牌)", "obb"),
            ("容纳套筒 (360°内凹广袖/灯笼袖)", "open_sleeve"),
            ("弧形凹槽 (非闭合半圆/U型槽/半开护裙)", "arc_shell"),
            ("单向挡板 (桌台/披风防穿墙)", "plane"),
        ]
        for label, kind in items:
            act = menu.addAction(label)
            act.triggered.connect(lambda _c=False, k=kind: self.on_create_proxy_collider(k))
        pos = self.btn_make_more_proxy.mapToGlobal(QtCore.QPoint(0, self.btn_make_more_proxy.height() + 2))
        exec_menu(menu, pos)

    def on_create_proxy_collider(self, kind):
        entries = self._valid_collider_entries()
        existing_col_handles = {int(e["node"].inode.handle) for e in entries if e.get("submesh_spec") is None}
        sel_list = [
            n for n in list(rt.selection)
            if is_valid_node(n)
            and not str(n.name).startswith("__PiaoDai_")
            and not collision_solver.is_proxy_collider(n)
            and int(n.inode.handle) not in existing_col_handles
        ]
        col_wire = bool(self._collider_wire_box)
        pos_only = bool(hasattr(self, "chk_col_link_pos_only") and self.chk_col_link_pos_only.isChecked())
        link_desc = "并仅链接位移到对应骨骼" if pos_only else "并直接链接到对应骨骼"
        kind_cn_map = {
            "sphere": "碰撞球",
            "capsule": "胶囊体",
            "tapered_capsule": "锥台胶囊",
            "ellipsoid": "椭球碰撞体",
            "obb": "盒体碰撞体",
            "open_sleeve": "容纳套筒(内凹)",
            "arc_shell": "弧形凹槽(内凹)",
            "plane": "单向挡板",
        }
        kind_cn = kind_cn_map.get(kind, "碰撞体")
        m_val = float(self.sl_col_margin.value())
        is_inv_default = kind in ("open_sleeve", "arc_shell")

        if sel_list:
            created_objs = []
            with pymxs.undo(True, "PiaoDai Batch Create Proxy Colliders"):
                for target_bone in sel_list:
                    obj = collision_solver.create_aligned_proxy_for_bone(
                        kind,
                        target_bone,
                        margin=m_val,
                        color_rgb=self._collider_color,
                        opacity=self._collider_opacity,
                        wireframe_box=col_wire,
                        position_only=pos_only,
                    )
                    if obj is not None:
                        h = int(obj.inode.handle)
                        self._collider_entries.append({
                            "cid": h,
                            "node": obj,
                            "submesh_spec": None,
                            "label": str(obj.name),
                        })
                        cfg_h = self._get_collider_cfg(h)
                        cfg_h["enabled"] = True
                        if is_inv_default:
                            cfg_h["inverted"] = True
                        created_objs.append(obj)

            if created_objs:
                self._sync_collider_nodes_mirror()
                self._refresh_collider_list_ui(select_row=len(self._collider_entries) - 1)
                self._invalidate_collider_cache()
                self._in_auto_select = True
                try:
                    with pymxs.animate(False), pymxs.undo(False):
                        rt.select(rt.Array(*created_objs))
                except Exception:
                    pass
                finally:
                    self._in_auto_select = False
                if not self.chk_col_enable.isChecked():
                    self.chk_col_enable.setChecked(True)
                else:
                    self._sync_margin_visual(in_place_only=False)
                    self._schedule_live_recompute()
                self._schedule_save_scene_cfg()
                if len(created_objs) == 1:
                    self._set_status("已按骨骼「{}」生成{}「{}」{}。".format(sel_list[0].name, kind_cn, created_objs[0].name, link_desc))
                else:
                    self._set_status(
                        "已为 {} 根骨骼批量生成 {} 个{}{}（支持一次 Ctrl+Z 撤销）。".format(
                            len(sel_list), len(created_objs), kind_cn, link_desc
                        )
                    )
                return

        centroid_xy = collision_solver.find_character_com_xy(self.session)
        floor_z = float(self.spn_col_floor_z.value()) if hasattr(self, "spn_col_floor_z") else 0.0
        with pymxs.undo(True, "PiaoDai Create Proxy Collider"):
            obj = collision_solver.create_proxy_collider(
                kind=kind,
                near_node=None,
                color_rgb=self._collider_color,
                opacity=self._collider_opacity,
                wireframe_box=col_wire,
                floor_z=floor_z,
                centroid_xy=centroid_xy,
            )
        if obj is not None:
            h = int(obj.inode.handle)
            self._collider_entries.append({
                "cid": h,
                "node": obj,
                "submesh_spec": None,
                "label": str(obj.name),
            })
            cfg_h = self._get_collider_cfg(h)
            cfg_h["enabled"] = True
            if is_inv_default:
                cfg_h["inverted"] = True
            self._sync_collider_nodes_mirror()
            self._refresh_collider_list_ui(select_row=len(self._collider_entries) - 1)
            self._invalidate_collider_cache()
            if not self.chk_col_enable.isChecked():
                self.chk_col_enable.setChecked(True)
            else:
                self._sync_margin_visual(in_place_only=False)
                self._schedule_live_recompute()
            self._schedule_save_scene_cfg()
            self._set_status(
                "未选定骨骼：已在质心正下方地板 (X={:.1f}, Y={:.1f}, Z={:.1f}) 生成无链接代理碰撞体「{}」。".format(
                    centroid_xy[0], centroid_xy[1], floor_z, obj.name
                )
            )

    # ---- 选中模式 & 多子链拾取 ----
    def _select_chain_nodes_in_viewport(self, chains):
        all_nodes = []
        seen = set()
        for ch in chains:
            for n in ch:
                if n is not None and rt.isValidNode(n):
                    h = n.inode.handle
                    if h not in seen:
                        seen.add(h)
                        all_nodes.append(n)
        if not all_nodes:
            return
        self._in_auto_select = True
        try:
            with pymxs.animate(False), pymxs.undo(False):
                rt.select(rt.Array(*all_nodes))
        except Exception:
            pass
        finally:
            self._in_auto_select = False

    def on_pick_selected(self):
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if not sel:
            self._set_status("当前视口未选中任何骨骼或控制器。")
            return
        chains = partition_selected_chains(sel)
        self._bind_chains(chains)

    def on_pick_auto_chain(self, select_in_viewport=True):
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if not sel:
            self._set_status("请先选中一个或多个链条的首关节。")
            return
        chains = auto_pick_multi_chains(sel)
        if not chains:
            return
        self._bind_chains(chains)
        if select_in_viewport:
            self._select_chain_nodes_in_viewport(chains)

    def on_toggle_select_pick_mode(self, checked):
        self._select_pick_mode = bool(checked)
        self._register_selection_cb()
        if checked:
            self._set_status("已开启「选中模式」：点击首骨骼自动拾取子链（选中 CS 质心不会改绑）。")
            if list(rt.selection):
                self.on_pick_auto_chain(select_in_viewport=True)
        else:
            self._set_status("已关闭「选中模式」。")

    def _on_deferred_selection_margin_sync(self):
        if not ENABLE_COLLISION or self._in_auto_select:
            return
        if not (hasattr(self, "chk_col_enable") and self.chk_col_enable.isChecked()):
            return
        if not (hasattr(self, "cmb_margin_vis") and self.cmb_margin_vis.currentData() == "selected"):
            return
        active_entries = self._active_collider_entries()
        if not active_entries:
            return
        sel_handles = {int(n.inode.handle) for n in list(rt.selection) if is_valid_node(n)}
        if not sel_handles:
            return
        # 仅当视口新选中的节点确实命中碰撞体或局部蒙皮驱动骨骼时才切换蓝壳，点选其他无关 Biped 骨骼零干扰
        matched = False
        for e in active_entries:
            sub = e.get("submesh_spec")
            if sub is not None:
                b_hs = set(sub.get("bone_handles") or ())
                if (b_hs & sel_handles) or (int(e["node"].inode.handle) in sel_handles):
                    matched = True
                    break
            elif int(e["node"].inode.handle) in sel_handles:
                matched = True
                break
        if matched:
            self._margin_prefer_locked = False
            self._sync_margin_visual(in_place_only=False)

    def _on_viewport_selection_changed(self):
        if not self._in_auto_select:
            if hasattr(self, "bk_tab") and self.bk_tab is not None and self.bk_tab.isVisible():
                self.bk_tab.refresh_target_banner()
            if hasattr(self, "grp_anim_layer") and self.grp_anim_layer.isVisible():
                self.refresh_anim_layer_ui(show_status=False)
            if (
                ENABLE_COLLISION
                and hasattr(self, "chk_col_enable")
                and self.chk_col_enable.isChecked()
                and hasattr(self, "cmb_margin_vis")
                and self.cmb_margin_vis.currentData() == "selected"
                and self._collider_entries
            ):
                # 异步防抖移出 #selectionSetChanged 回调，绝不在选区回调内同步增删节点（彻底避免与 BsBipTools 冲突及视口黑屏）
                if hasattr(self, "_sel_margin_sync_timer"):
                    self._sel_margin_sync_timer.start()
        # 实时预览运行期间严格锁定当前预览链条与控制器：切选其他骨骼绝不暂停、绝不偷换控制器
        if self.live.active or not self._select_pick_mode or self._in_auto_select:
            return
        sel = list(rt.selection)
        if not sel:
            return
        valid_sel = [n for n in sel if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if not valid_sel:
            return
        # 跳过 Biped 质心、代理碰撞体与带 Skin 的蒙皮模型，避免点击模型时误改当前飘带绑定
        try:
            if len(valid_sel) == 1:
                if str(rt.classOf(valid_sel[0].controller)) == "Vertical_Horizontal_Turn":
                    return
                if ENABLE_COLLISION and collision_solver.is_proxy_collider(valid_sel[0]):
                    return
                if ENABLE_COLLISION and collision_solver.has_skin_modifier(valid_sel[0]):
                    return
        except Exception:
            pass
        chains = auto_pick_multi_chains(valid_sel)
        if chains:
            self._bind_chains(chains)
            self._select_chain_nodes_in_viewport(chains)

    def _register_selection_cb(self):
        if self._sel_cb_registered:
            return
        cb_id = rt.Name("PiaoDaiMaxAutoSelectMode")
        try:
            rt.callbacks.removeScripts(id=cb_id)
            py_cmd = (
                "import piaodai_max.main_window as mw; "
                "w = getattr(mw, '_ACTIVE_WINDOW', None); "
                "w._on_viewport_selection_changed() if w is not None else None"
            )
            rt.callbacks.addScript(rt.Name("selectionSetChanged"), 'python.Execute "' + py_cmd + '"', id=cb_id)
            self._sel_cb_registered = True
        except Exception:
            pass

    def _unregister_selection_cb(self):
        if not self._sel_cb_registered:
            return
        try:
            rt.callbacks.removeScripts(id=rt.Name("PiaoDaiMaxAutoSelectMode"))
        except Exception:
            pass
        self._sel_cb_registered = False

    # ---- RGB 色轮与透明度 ----
    def on_pick_ribbon_color(self):
        orig_rgb = tuple(int(c) for c in self.live.ribbon_color)[:3]
        dlg = ColorWheelDialog(
            title="自定义 3D 飘带片颜色 (RGB 色轮)",
            initial_rgb=orig_rgb,
            lang="zh",
            parent=self,
        )

        def _apply_col(rgb):
            self.live.set_visual_options(ribbon_color=rgb)

        dlg.colorChanged.connect(_apply_col)
        if exec_dialog(dlg):
            self._persist_prefs()
        else:
            _apply_col(orig_rgb)

    # ---- 实时飘带预览开关与解算 ----
    def stop_live_preview_safe(self, clear_base_cache=False, restore_initial_pose=True, keep_wind_arrow=True):
        self._live_recompute_timer.stop()
        if hasattr(self, "_full_recompute_timer"):
            self._full_recompute_timer.stop()
        self._is_dragging_param = False
        self._idle_physics_timer.stop()
        if not keep_wind_arrow:
            self._clear_wind_arrow_visual()
        if self.live.active or clear_base_cache:
            self.live.stop(clear_base_cache=clear_base_cache, restore_initial_pose=restore_initial_pose)
        if keep_wind_arrow:
            self._sync_wind_arrow_visual()
        if hasattr(self, "btn_live_hold_orig"):
            self.btn_live_hold_orig.setEnabled(False)
        if self.btn_live_toggle.isChecked():
            self.btn_live_toggle.blockSignals(True)
            self.btn_live_toggle.setChecked(False)
            self.btn_live_toggle.blockSignals(False)
            self.btn_live_toggle.setText("▶ 开启实时预览")

    def on_restore_initial_start_pose(self):
        if not self._ensure_session():
            return
        if self.live.restore_initial_start_pose(reset_physics=True):
            self._set_status("已将绑定链条恢复到开启预览前保存的首帧原始姿态。")
        else:
            self.session.restore_base(set_key=False)
            rt.redrawViews()
            self._set_status("已还原至最近一次采集的基准姿态。")

    def on_toggle_live_preview(self, checked):
        self.btn_live_toggle.setText("■ 停止实时预览 (运行中)" if checked else "▶ 开启实时预览")
        if not checked:
            self._idle_physics_timer.stop()
            if hasattr(self, "btn_live_hold_orig"):
                self.btn_live_hold_orig.setEnabled(False)
            self.live.stop(clear_base_cache=False, restore_initial_pose=True)
            self._sync_margin_follow_timer_state()
            self._set_status("已停止实时预览，自动贴回首帧原始姿态并清理「预览飘带」图层。")
            return

        bk_idx = 4 if ENABLE_COLLISION else 3
        cur_t_now = self.tabs.currentIndex()
        # 在「曲线精修」页直接选骨（如 CS 三节脊椎）点预览时，自动同步选骨为当前预览链，零门槛开播
        if cur_t_now == bk_idx and hasattr(self, "bk_tab") and self.bk_tab is not None:
            sel_chains, sel_src = self.bk_tab._resolve_target_chains_nodes()
            if sel_chains and sel_src == "视口所选":
                need_rebind = (self.session is None or not self.session.is_valid())
                if not need_rebind:
                    cur_h = [tuple(int(n.inode.handle) for n in ch.nodes if is_valid_node(n)) for ch in self.session.chains]
                    new_h = [tuple(int(n.inode.handle) for n in ch if is_valid_node(n)) for ch in sel_chains]
                    need_rebind = (cur_h != new_h)
                if need_rebind:
                    self.session = ChainSession(sel_chains, ref_axis_mode=self.cmb_ref_axis.currentText())
                    self._refresh_chain_banner()
                    self.bk_tab.invalidate_live_parent_cache()

        if not self._ensure_session():
            self.btn_live_toggle.blockSignals(True)
            self.btn_live_toggle.setChecked(False)
            self.btn_live_toggle.blockSignals(False)
            self.btn_live_toggle.setText("▶ 开启实时预览")
            if hasattr(self, "btn_live_hold_orig"):
                self.btn_live_hold_orig.setEnabled(False)
            return

        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f < start_f:
            start_f, end_f = end_f, start_f
        mode = self.cmb_live_mode.currentData() or "rig"

        self.live.show_cloth_pts = bool(
            ENABLE_COLLISION and hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked()
        )
        self.live.start(
            self.session,
            start_f,
            end_f,
            mode=mode,
            ribbon_width=self._live_ribbon_width,
            ribbon_color=self.live.ribbon_color,
            ribbon_opacity=self.live.ribbon_opacity,
            show_ribbon=(mode in ("ribbon", "both")),
            step=self._current_bake_step(),
            mute_work_layers=(cur_t_now != bk_idx),
        )
        if hasattr(self, "btn_live_hold_orig"):
            self.btn_live_hold_orig.setEnabled(True)
        self._live_ribbon_width = float(self.live.ribbon_width)

        cur_t_idx = self.tabs.currentIndex()
        bk_idx_s = 4 if ENABLE_COLLISION else 3
        self._live_source_tab = cur_t_idx if (cur_t_idx in (0, 1, 2) or cur_t_idx == bk_idx_s) else 2
        self._recompute_live_cache()
        self._sync_wind_arrow_visual()
        self._idle_physics_timer.start()
        self._sync_margin_follow_timer_state()
        self._set_status("实时飘带预览已开启（已归入「预览飘带」层）：播放时间轴或拖动 CS 质心均可实时预览。")

    def on_refresh_live_base(self):
        bk_idx = 4 if ENABLE_COLLISION else 3
        if self.tabs.currentIndex() == bk_idx and hasattr(self, "bk_tab") and self.bk_tab is not None:
            sel_chains, sel_src = self.bk_tab._resolve_target_chains_nodes()
            if sel_chains and sel_src == "视口所选":
                was_live = self.live.active
                if was_live:
                    self.live._teardown_rig_guards()
                self.session = ChainSession(sel_chains, ref_axis_mode=self.cmb_ref_axis.currentText())
                self._refresh_chain_banner()
                self.bk_tab.invalidate_live_parent_cache()
                if was_live and self.live.mode in ("rig", "both"):
                    self.live._setup_rig_guards()
        if not self._ensure_session():
            return
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f < start_f:
            start_f, end_f = end_f, start_f
        if ENABLE_COLLISION:
            self._invalidate_collider_cache()
            self.live._live_col_cache.clear()
        self.live.refresh_base_cache(self.session, start_f, end_f, step=self._current_bake_step(), mute_work_layers=(self.tabs.currentIndex() != bk_idx))
        if hasattr(self, "bk_tab") and self.bk_tab is not None:
            self.bk_tab.invalidate_live_parent_cache()
        self.live.reset_live_physics_state()
        self._refresh_detected_keys_banner()
        if self.live.active:
            self._recompute_live_cache()
        if ENABLE_COLLISION and collision_solver.has_active_margin_shells():
            self._sync_margin_visual(in_place_only=False)
        self._set_status("已重新采样底层动作、碰撞体网格并刷新手 K 关键帧锚点。")

    def on_live_mode_changed(self):
        mode = self.cmb_live_mode.currentData() or "rig"
        self._on_live_mode_visibility()
        self.live.set_mode(mode)
        self.live.set_visual_options(show_ribbon=(mode in ("ribbon", "both")))

    def on_live_visual_changed(self):
        mode = self.cmb_live_mode.currentData() or "rig"
        self.live.set_visual_options(
            ribbon_width=self._live_ribbon_width,
            show_ribbon=(mode in ("ribbon", "both")),
        )

    def _on_range_changed(self):
        if hasattr(self, "bk_tab") and self.bk_tab is not None:
            self.bk_tab.sync_from_main_range_if_auto()
        self._refresh_detected_keys_banner()
        if self.live.active and self.session is not None and self.session.is_valid():
            self._schedule_live_recompute()

    def _adaptive_interval_ms(self):
        return int(max(30.0, min(140.0, self._last_recompute_ms * 1.45)))

    def _schedule_live_recompute(self, *_args):
        if self.live.active and self.session is not None and self.session.is_valid():
            self._live_recompute_timer.setInterval(self._adaptive_interval_ms())
            self._live_recompute_timer.start()

    def _schedule_margin_recompute(self, *_args):
        if self.live.active and self.session is not None and self.session.is_valid():
            self._margin_recompute_timer.setInterval(max(65, self._adaptive_interval_ms()))
            self._margin_recompute_timer.start()

    def _flush_margin_recompute(self, *_args):
        if self._margin_recompute_timer.isActive():
            self._margin_recompute_timer.stop()
        self._is_dragging_param = False
        self._sync_margin_visual(in_place_only=False)
        if self.live.active and self.session is not None and self.session.is_valid():
            if hasattr(self, "_full_recompute_timer"):
                self._full_recompute_timer.start(20)
            else:
                self._live_recompute_timer.start(10)

    def _on_full_recompute_timeout(self):
        if self.live.active and self.session is not None and self.session.is_valid():
            self._recompute_live_cache(force_full=True)

    def _sync_follow_engine_visibility(self):
        eng = self.cmb_f_engine.currentData() if hasattr(self, "cmb_f_engine") else "spring_magic"
        is_sm = (eng == "spring_magic")
        is_cl = (eng == "classic")
        if hasattr(self, "sm_params_box"):
            self.sm_params_box.setVisible(is_sm)
        if hasattr(self, "lbl_sm_subs"):
            self.lbl_sm_subs.setVisible(is_sm)
        if hasattr(self, "spn_sm_subs"):
            self.spn_sm_subs.setVisible(is_sm)
        if hasattr(self, "sl_sm_loc_z"):
            self.sl_sm_loc_z.setVisible(is_sm)
        if hasattr(self, "classic_params_box"):
            self.classic_params_box.setVisible(is_cl)
        if hasattr(self, "chk_f_spring"):
            self.chk_f_spring.setVisible(is_cl)
        if hasattr(self, "btn_f_z_submenu"):
            self.btn_f_z_submenu.setVisible(is_cl)
        if hasattr(self, "grp_f_z_sub") and not is_cl:
            self.grp_f_z_sub.setVisible(False)
        if hasattr(self, "chk_bake_key_only"):
            self.chk_bake_key_only.setEnabled(True)
            if hasattr(self, "cmb_bake_sparsity"):
                self.cmb_bake_sparsity.setEnabled(self.chk_bake_key_only.isChecked())

    def _on_follow_engine_changed(self, *_args):
        self._sync_follow_engine_visibility()
        self.live.reset_live_physics_state()
        self._schedule_live_recompute()

    def _on_sm_subs_changed(self, *_args):
        self._sync_follow_engine_visibility()
        self._schedule_live_recompute()

    def _on_toggle_anim_layer_box(self, checked):
        if hasattr(self, "grp_anim_layer"):
            self.grp_anim_layer.setVisible(bool(checked))
        self.btn_al_toggle.setText("层")
        if checked:
            self.refresh_anim_layer_ui(show_status=False)

    def _anim_layer_target_nodes(self):
        """动画层目标骨骼：优先取当前视口选中 PRS 骨骼；若未选则回退到当前绑定链条。"""
        sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
        if sel:
            return sel
        if self.session is not None and self.session.is_valid():
            return list(self.session.all_nodes)
        return []

    def _invalidate_scene_undo_snapshots(self):
        """动画层结构变更后清理旧矩阵快照，防止跨层误覆写。"""
        self._undo_stack = [(lbl, s1, s2) for (lbl, s1, s2) in self._undo_stack if not (s1 and s1.get("scene_snap"))]
        self._redo_stack = []
        self._update_undo_redo_buttons()

    def refresh_anim_layer_ui(self, show_status=False):
        if not hasattr(self, "cmb_anim_layer"):
            return
        nodes = self._anim_layer_target_nodes()
        self.cmb_anim_layer.blockSignals(True)
        self.cmb_anim_layer.clear()
        self._al_scene_ids = []
        if nodes:
            ids, names, act_id = anim_layer_manager.get_node_layer_info(nodes[0])
            self._al_scene_ids = ids
            sel_idx = 0
            for idx, (lid, nm) in enumerate(zip(ids, names)):
                tag = " [基础]" if lid == 1 else ""
                self.cmb_anim_layer.addItem("{}{}".format(nm, tag), lid)
                if lid == act_id:
                    sel_idx = idx
            if ids:
                self.cmb_anim_layer.setCurrentIndex(sel_idx)
            else:
                self.cmb_anim_layer.addItem("（未启用动画层）", 0)
        else:
            self.cmb_anim_layer.addItem("（请先选骨或绑定链）", 0)
        self.cmb_anim_layer.blockSignals(False)
        if hasattr(self, "btn_al_toggle"):
            has_work = bool(len(self._al_scene_ids) > 1)
            self.btn_al_toggle.setStyleSheet(
                "padding: 3px 2px; border: 1.5px solid #3ad99c; color: #3ad99c; font-weight: bold;"
                if has_work else "padding: 3px 2px;"
            )
        if show_status:
            if self._al_scene_ids:
                self._set_status("动画层已刷新：当前节点共 {} 层。".format(len(self._al_scene_ids)))
            else:
                self._set_status("当前目标骨骼尚未启用动画层。")

    def on_anim_layer_selected(self, idx):
        if idx < 0 or not hasattr(self, "cmb_anim_layer"):
            return
        target_id = self.cmb_anim_layer.itemData(idx)
        if not target_id or int(target_id) <= 0:
            return
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条。")
            return
        # 防冲突互锁：切换动画层前强制停止实时预览并卸载护盾
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        ok, msg = anim_layer_manager.switch_active_layer(nodes, int(target_id))
        self.refresh_anim_layer_ui(show_status=False)
        if ok:
            self._refresh_detected_keys_banner()
            rt.redrawViews()
            self._set_status("已切换激活层至「{}」。".format(self.cmb_anim_layer.currentText()))
        else:
            self._set_status("切换动画层失败：{}".format(msg))

    def on_anim_layer_add(self):
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条再添加动画层。")
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        ok, n_ok, n_skip, work_id, msg = anim_layer_manager.add_work_layer(nodes, sf, ef)
        self._invalidate_scene_undo_snapshots()
        self.refresh_anim_layer_ui(show_status=False)
        if ok:
            self._refresh_detected_keys_banner()
            rt.redrawViews()
            skip_note = "（已跳过 {} 个非 PRS/Biped 节点）".format(n_skip) if n_skip > 0 else ""
            self._set_status("已为 {} 根骨骼添加并激活工作动画层{}。".format(n_ok, skip_note))
        else:
            self._set_status("添加动画层失败：{}".format(msg))

    def on_anim_layer_delete(self):
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条。")
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        ok, cnt, msg = anim_layer_manager.delete_active_layer(nodes)
        self._invalidate_scene_undo_snapshots()
        self.refresh_anim_layer_ui(show_status=False)
        if ok:
            self._refresh_detected_keys_banner()
            rt.redrawViews()
            self._set_status("已从 {} 根骨骼删除当前激活工作层（支持 Ctrl+Z 撤销）。".format(cnt))
        else:
            self._set_status("删除动画层失败：{}".format(msg))

    def on_anim_layer_collapse(self, sparse=False):
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条。")
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        ok, cnt, msg = anim_layer_manager.collapse_active_layer(nodes, sparse=bool(sparse), start_f=sf, end_f=ef)
        self._invalidate_scene_undo_snapshots()
        self.refresh_anim_layer_ui(show_status=False)
        if ok:
            self._refresh_detected_keys_banner()
            rt.redrawViews()
            tag = "非满帧塌陷（已保留原关键帧与小数帧）" if sparse else "逐帧塌陷"
            self._set_status("已完成 {}（共 {} 根骨骼，支持 Ctrl+Z 撤销）。".format(tag, cnt))
        else:
            self._set_status("塌陷动画层失败：{}".format(msg))

    def on_anim_layer_snap_base(self):
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条。")
            return
        self.stop_live_preview_safe(clear_base_cache=False, restore_initial_pose=False)
        ok, cnt, msg = anim_layer_manager.snap_base_pose(nodes)
        if ok:
            rt.redrawViews()
            self._set_status("已在 F{} 提取 Base 层 Pose（{} 根骨骼归零偏移）。".format(int(rt.currentTime.frame), cnt))
        else:
            self._set_status("提取 Base 层 Pose 失败：{}".format(msg))

    def on_anim_layer_select_bones(self):
        bones = anim_layer_manager.get_all_layered_bones()
        if not bones:
            self._set_status("当前场景中没有启用动画层的骨骼。")
            return
        self._in_auto_select = True
        try:
            with pymxs.undo(True, "PiaoDai Select Layered Bones"):
                rt.select(rt.Array(*bones))
        finally:
            self._in_auto_select = False
        self.refresh_anim_layer_ui(show_status=False)
        self._set_status("已选中场景中全部 {} 根带动画层的骨骼（未改绑当前飘带链）。".format(len(bones)))

    def on_anim_layer_clear_all(self):
        ans = QtWidgets.QMessageBox.question(
            self,
            "确认清理所有动画层",
            "将删除当前场景所有非基础动画层并关闭层控制器（建议先保存场景）。\n确定继续吗？",
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
        )
        if ans != QtWidgets.QMessageBox.Yes:
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        ok, cnt, msg = anim_layer_manager.clear_all_scene_layers()
        self._invalidate_scene_undo_snapshots()
        self.refresh_anim_layer_ui(show_status=False)
        if ok:
            self._refresh_detected_keys_banner()
            rt.redrawViews()
            self._set_status("已清理全场景动画层（共恢复 {} 根骨骼，支持 Ctrl+Z 撤销）。".format(cnt))
        else:
            self._set_status("清理动画层失败：{}".format(msg))

    def _confirm_anim_layer_before_write(self, action_label="烘焙", target_nodes=None):
        """若目标骨骼已建有工作动画层但当前停在 Base 层，弹出防误写确认（可一键切回工作层）。"""
        if target_nodes is not None:
            prs_nodes = [n for n in target_nodes if is_valid_node(n) and not is_biped_node(n)]
        else:
            if self.session is None or not self.session.is_valid():
                return True
            prs_nodes = [n for c in self.session.chains for i, n in enumerate(c.nodes) if is_valid_node(n) and not c.biped_flags[i]]
        if not prs_nodes:
            return True
        ids, names, act_id = anim_layer_manager.get_node_layer_info(prs_nodes[0])
        if len(ids) <= 1 or act_id != 1:
            return True
        work_id = ids[-1]
        work_name = names[-1] if names else "工作层"
        ans = QtWidgets.QMessageBox.question(
            self,
            "当前处于基础层 (Base Layer)",
            "检测到骨骼已建有动画层「{}」，但当前激活的是基础层 (Base Layer)。\n\n"
            "• 点「是 (Yes)」：自动切回工作层「{}」再执行{}\n"
            "• 点「否 (No)」：直接覆写基础层 (Base Layer)\n"
            "• 点「取消 (Cancel)」：放弃本次操作".format(work_name, work_name, action_label),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No | QtWidgets.QMessageBox.Cancel,
        )
        if ans == QtWidgets.QMessageBox.Cancel:
            self._set_status("已取消{}。".format(action_label))
            return False
        if ans == QtWidgets.QMessageBox.Yes:
            ok, msg = anim_layer_manager.switch_active_layer(prs_nodes, work_id)
            self.refresh_anim_layer_ui(show_status=False)
            if not ok:
                self._set_status("自动切换工作层失败：{}".format(msg))
                return False
        return True

    def on_straighten_chains(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        if not self._confirm_anim_layer_before_write("一键打直"):
            return
        before_state = self._capture_plugin_state(include_scene=True, single_frame_only=True)
        with pymxs.undo(True, "PiaoDai Straighten"):
            cnt = self.session.straighten_at_current_frame(set_key=bool(rt.animButtonState))
        rt.redrawViews()
        self._record_history_step("一键打直", before_state=before_state)
        self._set_status("已在 F{} 将 {} 节骨骼一键顺直对齐。".format(int(rt.currentTime.frame), cnt))

    def on_smooth_loop_tangents(self):
        nodes = self._anim_layer_target_nodes()
        if not nodes:
            self._set_status("请先选择骨骼或绑定链条。")
            return
        self.stop_live_preview_safe(clear_base_cache=False, restore_initial_pose=False)
        sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        cnt = anim_layer_manager.smooth_loop_tangents(nodes, sf, ef)
        rt.redrawViews()
        self._set_status("已将 {} 根骨骼在 F{} 与 F{} 的旋转切线设为平滑 (#smooth)。".format(cnt, sf, ef))

    def _register_scene_anim_layer_cb(self):
        if getattr(self, "_al_cb_registered", False):
            return
        cb_id = rt.Name("PiaoDaiMaxSceneUndoRedo")
        try:
            rt.callbacks.removeScripts(id=cb_id)
            py_cmd = (
                "import piaodai_max.main_window as mw; "
                "w = getattr(mw, '_ACTIVE_WINDOW', None); "
                "w._on_external_scene_undo_redo() if w is not None else None"
            )
            ms_cmd = 'python.Execute "' + py_cmd + '"'
            rt.callbacks.addScript(rt.Name("sceneUndo"), ms_cmd, id=cb_id)
            rt.callbacks.addScript(rt.Name("sceneRedo"), ms_cmd, id=cb_id)
            self._al_cb_registered = True
        except Exception:
            pass

    def _register_visual_safety_cb(self):
        if getattr(self, "_vis_safety_cb_registered", False):
            return
        cb_id = rt.Name("PiaoDaiMaxVisualSafety")
        try:
            rt.callbacks.removeScripts(id=cb_id)
            py_save = (
                "import piaodai_max.main_window as mw; "
                "w = getattr(mw, '_ACTIVE_WINDOW', None); "
                "w._on_scene_pre_save_or_reset(is_reset=False) if w is not None else None"
            )
            py_reset = (
                "import piaodai_max.main_window as mw; "
                "w = getattr(mw, '_ACTIVE_WINDOW', None); "
                "w._on_scene_pre_save_or_reset(is_reset=True) if w is not None else None"
            )
            ms_save = 'python.Execute "' + py_save + '"'
            ms_reset = 'python.Execute "' + py_reset + '"'
            rt.callbacks.addScript(rt.Name("filePreSave"), ms_save, id=cb_id)
            rt.callbacks.addScript(rt.Name("filePreMerge"), ms_save, id=cb_id)
            rt.callbacks.addScript(rt.Name("filePreOpen"), ms_reset, id=cb_id)
            rt.callbacks.addScript(rt.Name("systemPreReset"), ms_reset, id=cb_id)
            rt.callbacks.addScript(rt.Name("systemPreNew"), ms_reset, id=cb_id)
            self._vis_safety_cb_registered = True
        except Exception:
            pass

    def _unregister_visual_safety_cb(self):
        if not getattr(self, "_vis_safety_cb_registered", False):
            return
        try:
            rt.callbacks.removeScripts(id=rt.Name("PiaoDaiMaxVisualSafety"))
        except Exception:
            pass
        self._vis_safety_cb_registered = False

    def _on_scene_pre_save_or_reset(self, is_reset=False):
        """保存/切场景前常驻兜底：先 flush 待保存配置，再清理辅助视口对象；切文件/重置时同步清空过期 session 与历史栈。"""
        try:
            self._flush_pending_saves()
        except Exception:
            pass
        try:
            self._stop_all_timers()
            if self.live.active:
                self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=(not is_reset), keep_wind_arrow=False)
            else:
                self._clear_wind_arrow_visual()
            if ENABLE_COLLISION:
                collision_solver.clear_margin_visualization()
                collision_solver.clear_cloth_samples_preview()
                self._invalidate_collider_cache()
            if is_reset:
                self.session = None
                self._cloth_mesh_node = None
                self._cloth_mesh_nodes = []
                self._cloth_mesh_info = None
                self._collider_entries = []
                self.collider_nodes = []
                self._undo_stack.clear()
                self._redo_stack.clear()
                self._update_undo_redo_buttons()
                self._refresh_chain_banner()
                if ENABLE_COLLISION:
                    self._refresh_collider_list_ui()
        except Exception:
            pass

    def _unregister_scene_anim_layer_cb(self):
        if not getattr(self, "_al_cb_registered", False):
            return
        try:
            rt.callbacks.removeScripts(id=rt.Name("PiaoDaiMaxSceneUndoRedo"))
        except Exception:
            pass
        self._al_cb_registered = False

    def _on_external_scene_undo_redo(self):
        """监听 Max 原生 Ctrl+Z / Ctrl+Y：若预览护盾受损则安全停预览，并同步动画层列表。"""
        if self.live.active:
            self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        if hasattr(self, "grp_anim_layer") and self.grp_anim_layer.isVisible():
            self.refresh_anim_layer_ui(show_status=False)

    def _follow_params_dict(self, frames=None):
        f_mode = self.cmb_follow_mode.currentData() or "free"
        mid_keys = None
        if f_mode == "guide_keys" and frames and self.session is not None:
            mid_keys = self._refresh_detected_keys_banner()
        return {
            "engine": self.cmb_f_engine.currentData() or "spring_magic",
            "sm_spring": self.sl_sm_spring.value(),
            "sm_xspring": self.sl_sm_xspring.value(),
            "sm_scale_motion": self.sl_sm_scale_motion.value(),
            "sm_root_loc_w": (1.0, 1.0, self.sl_sm_loc_z.value()),
            "sm_subs": int(self.spn_sm_subs.value()),
            "delay_frames": self.sl_f_delay.value(),
            "follow_weight": self.sl_f_weight.value(),
            "stiffness": self.sl_f_stiff.value(),
            "damping": self.sl_f_damp.value(),
            "tip_scale": self.sl_f_tip.value(),
            "gravity": self.sl_f_grav.value(),
            "wind_strength": self.sl_f_wind_str.value() if hasattr(self, "sl_f_wind_str") else 0.0,
            "wind_dir_deg": self.sl_f_wind_dir.value() if hasattr(self, "sl_f_wind_dir") else 0.0,
            "wind_gust": self.sl_f_wind_gust.value() if hasattr(self, "sl_f_wind_gust") else 0.35,
            "stagger": self.sl_f_stagger.value(),
            "loop_mode": self.chk_f_loop.isChecked(),
            "affect_root": self.chk_f_root.isChecked(),
            "spring_mode": self.chk_f_spring.isChecked(),
            "follow_mode": f_mode,
            "mid_key_frames": mid_keys,
            "ramp_frames": float(self.spn_f_ramp.value()),
            "end_ramp_frames": float(self.spn_f_end_ramp.value()),
            "z_amp": self.sl_f_z_amp.value(),
            "z_trans": self.sl_f_z_trans.value(),
            "inertia_scale": self.sl_inertia_scale.value() if hasattr(self, "sl_inertia_scale") else 1.0,
            "max_root_step": self.sl_max_root_step.value() if hasattr(self, "sl_max_root_step") else 0.0,
            "max_bend_deg": self.sl_max_bend_deg.value() if hasattr(self, "sl_max_bend_deg") else 0.0,
            "self_col_radius": self.sl_self_col_radius.value() if hasattr(self, "sl_self_col_radius") else 0.0,
            "stiffness_profile": self.cmb_stiff_profile.currentData() if hasattr(self, "cmb_stiff_profile") else "uniform",
            "rel_wind_strength": self.sl_f_rel_wind.value() if hasattr(self, "sl_f_rel_wind") else 0.0,
            "pose_guides": dict(self._pose_guides) if getattr(self, "_pose_guides", None) else None,
            "pose_guide_weight": self.sl_pg_weight.value() if hasattr(self, "sl_pg_weight") else 0.75,
        }

    def _solve_follow_all_chains(
        self,
        frames,
        bindings_by_frame,
        use_rmgi=False,
        live_preview=False,
        extra_colliders=None,
        extra_mesh_modes=None,
        force_disable_collision=False,
        extra_prebaked_cols_by_frame=None,
    ):
        f_params = self._follow_params_dict(frames=frames)
        col_cfg = None if force_disable_collision else self._collision_cfg_dict()
        extra_valid = []
        if not force_disable_collision:
            for ex_it in (extra_colliders or []):
                if isinstance(ex_it, dict):
                    if is_valid_node(ex_it.get("node")):
                        extra_valid.append(ex_it)
                elif is_valid_node(ex_it):
                    extra_valid.append(ex_it)
        has_prebaked = bool((not force_disable_collision) and extra_prebaked_cols_by_frame and any(extra_prebaked_cols_by_frame.values()))
        if ENABLE_COLLISION and (extra_valid or has_prebaked) and col_cfg is None:
            col_cfg = {
                "enabled": True,
                "floor_enabled": bool(self.chk_col_floor.isChecked()),
                "floor_z": float(self.spn_col_floor_z.value()),
                "floor_spread": bool(self.chk_col_floor_spread.isChecked()) if hasattr(self, "chk_col_floor_spread") else True,
                "floor_drag": float(self.sl_col_floor_drag.value()) if hasattr(self, "sl_col_floor_drag") else 0.55,
                "weft_bridge_enabled": bool(self.chk_chain_bridge.isChecked()) if hasattr(self, "chk_chain_bridge") else True,
                "floor_layer_offset": float(self.spn_col_floor_layer_offset.value()) if hasattr(self, "spn_col_floor_layer_offset") else 0.0,
                "com_xy": None,
                "margin": float(self.sl_col_margin.value()),
                "margin_enabled": abs(float(self.sl_col_margin.value())) > 1e-4,
                "softness": float(self.sl_col_softness.value()) if hasattr(self, "sl_col_softness") else 0.55,
                "friction": float(self.sl_col_friction.value()),
                "fit_rest_pose": bool(self.chk_col_fit_rest.isChecked()) if hasattr(self, "chk_col_fit_rest") else True,
                "start_joint": int(self.spn_col_start_joint.value()),
                "mesh_mode": self.cmb_col_mesh_mode.currentData() or "auto",
                "vbridge": bool(hasattr(self, "chk_chain_bridge") and self.chk_chain_bridge.isChecked()),
            }

        active_cols = list(self._active_collider_entries()) if (ENABLE_COLLISION and col_cfg) else []
        if ENABLE_COLLISION and extra_valid:
            seen_full_h = {int(e["node"].inode.handle) for e in active_cols if e.get("submesh_spec") is None and is_valid_node(e.get("node"))}
            seen_cids = {e.get("cid") for e in active_cols}
            for en in extra_valid:
                if isinstance(en, dict):
                    nd_e = en["node"]
                    c_id = en.get("cid", int(nd_e.inode.handle))
                    if c_id not in seen_cids:
                        seen_cids.add(c_id)
                        active_cols.append(en)
                else:
                    eh = int(en.inode.handle)
                    if eh not in seen_full_h:
                        seen_full_h.add(eh)
                        seen_cids.add(eh)
                        active_cols.append({
                            "cid": eh,
                            "node": en,
                            "submesh_spec": None,
                            "label": str(en.name),
                            "repel_cfg": None,
                        })

        cols_by_frame = None
        if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and (active_cols or has_prebaked):
            if active_cols:
                cols_by_frame = self._get_or_sample_colliders(
                    active_cols,
                    frames,
                    mesh_mode=col_cfg.get("mesh_mode", "auto"),
                    repel_map=self._active_collider_repel_map(),
                    use_rmgi=use_rmgi,
                    live_preview=live_preview,
                    mesh_mode_by_handle=extra_mesh_modes,
                )
            else:
                cols_by_frame = {f: [] for f in frames}
            if has_prebaked:
                for f in frames:
                    pb_list = extra_prebaked_cols_by_frame.get(f)
                    if pb_list:
                        cols_by_frame.setdefault(f, []).extend(pb_list)

        cloth_samples = []
        if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and frames:
            cloth_samples = self._get_active_cloth_samples(
                bindings_by_frame[frames[0]],
                start_joint=int(col_cfg.get("start_joint", 1)),
            )

        stagger = float(self.sl_f_stagger.value())
        num_c = self.session.chain_count
        all_hits = set()
        engine = f_params.get("engine", "spring_magic")

        if engine == "spring_magic":
            lens_list = [bindings_by_frame[frames[0]][c_idx]["lengths"] for c_idx in range(num_c)]
            roots_list = [{f: bindings_by_frame[f][c_idx]["positions"][0] for f in frames} for c_idx in range(num_c)]
            bwfs_list = [{f: bindings_by_frame[f][c_idx]["base_world_frames"] for f in frames} for c_idx in range(num_c)]
            merged = solve_spring_magic_coupled(
                frames=frames,
                lengths_list=lens_list,
                root_positions_list=roots_list,
                base_world_frames_list=bwfs_list,
                spring=f_params["sm_spring"],
                xspring=f_params["sm_xspring"],
                scale_motion=f_params["sm_scale_motion"],
                root_loc_w=f_params["sm_root_loc_w"],
                gravity=f_params["gravity"],
                subs=f_params["sm_subs"],
                stagger=stagger,
                affect_root=f_params["affect_root"],
                loop_mode=f_params["loop_mode"],
                follow_mode=f_params["follow_mode"],
                mid_key_frames=f_params["mid_key_frames"],
                ramp_frames=f_params["ramp_frames"],
                end_ramp_frames=f_params["end_ramp_frames"],
                collision_cfg=col_cfg,
                colliders_by_frame=cols_by_frame,
                cloth_samples=cloth_samples,
                hit_frames_out=all_hits,
                wind_strength=f_params["wind_strength"],
                wind_dir_deg=f_params["wind_dir_deg"],
                wind_gust=f_params["wind_gust"],
                inertia_scale=f_params.get("inertia_scale", 1.0),
                max_root_step=f_params.get("max_root_step", 0.0),
                max_bend_deg=f_params.get("max_bend_deg", 0.0),
                self_col_radius=f_params.get("self_col_radius", 0.0),
                stiffness_profile=f_params.get("stiffness_profile", "uniform"),
                rel_wind_strength=f_params.get("rel_wind_strength", 0.0),
                pose_guides=f_params.get("pose_guides"),
                pose_guide_weight=f_params.get("pose_guide_weight", 0.75),
            )
            self._last_follow_hit_frames = all_hits
            return merged, f_params, col_cfg, cloth_samples

        # 经典弹簧跟随（备用引擎）
        base_delay = float(f_params["delay_frames"])
        classic_keys = {
            "delay_frames", "follow_weight", "stiffness", "damping", "tip_scale",
            "gravity", "loop_mode", "affect_root", "spring_mode", "follow_mode",
            "mid_key_frames", "ramp_frames", "end_ramp_frames", "z_amp", "z_trans",
            "inertia_scale", "max_root_step", "max_bend_deg",
            "stiffness_profile", "rel_wind_strength", "wind_gust",
            "pose_guides", "pose_guide_weight",
        }
        per_chain_solved = []
        for c_idx in range(num_c):
            root_pos = {f: bindings_by_frame[f][c_idx]["positions"][0] for f in frames}
            base_wf = {f: bindings_by_frame[f][c_idx]["base_world_frames"] for f in frames}
            lens = bindings_by_frame[frames[0]][c_idx]["lengths"]
            p_chain = {k: v for k, v in f_params.items() if k in classic_keys}
            p_chain["chain_idx_for_guide"] = c_idx
            if stagger > 1e-5 and num_c > 1:
                p_chain["delay_frames"] = base_delay + c_idx * stagger
            solved_c, _pushes_c, hits_c = solve_dynamic_follow(
                frame_list=frames,
                lengths=lens,
                base_world_positions=root_pos,
                base_world_frames=base_wf,
                collision_cfg=col_cfg,
                colliders_by_frame=cols_by_frame,
                return_meta=True,
                **p_chain,
            )
            per_chain_solved.append(solved_c)
            all_hits |= hits_c

        lens_list = [bindings_by_frame[frames[0]][c_idx]["lengths"] for c_idx in range(num_c)]
        cl_rest_clearances = None
        cl_fit_rest = bool(col_cfg.get("fit_rest_pose", False)) if col_cfg else False
        if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and cloth_samples and cl_fit_rest and cols_by_frame:
            cols_f0_cl = cols_by_frame.get(frames[0]) or []
            if cols_f0_cl:
                cl_rest_clearances = collision_solver.compute_rest_clearances(
                    [bindings_by_frame[frames[0]][c_idx]["positions"][0] for c_idx in range(num_c)],
                    [bindings_by_frame[frames[0]][c_idx]["base_world_frames"] for c_idx in range(num_c)],
                    lens_list,
                    cols_f0_cl,
                    cloth_samples=cloth_samples,
                    margin=float(col_cfg.get("margin", 0.5)),
                    start_joint=int(col_cfg.get("start_joint", 1)),
                    side_memory=None,
                    com_xy=col_cfg.get("com_xy"),
                )
        cl_allow_relax = not bool(f_params.get("loop_mode", False))
        side_mem = {}
        merged = {}
        for f in frames:
            f_frames = [per_chain_solved[c_idx][f] for c_idx in range(num_c)]
            if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and cloth_samples:
                roots_f = [bindings_by_frame[f][c_idx]["positions"][0] for c_idx in range(num_c)]
                f_cols_f = cols_by_frame.get(f, []) if cols_by_frame else []
                f_frames, c_hit, _touched = collision_solver.resolve_cloth_samples_on_chains(
                    f_frames,
                    roots_f,
                    lens_list,
                    cloth_samples,
                    f_cols_f,
                    floor_enabled=bool(col_cfg.get("floor_enabled", False)),
                    floor_z=float(col_cfg.get("floor_z", 0.0)),
                    margin=float(col_cfg.get("margin", 0.5)),
                    softness=float(col_cfg.get("softness", 0.55)),
                    start_joint=int(col_cfg.get("start_joint", 1)),
                    side_memory=side_mem,
                    passes=2,
                    floor_layer_offset=float(col_cfg.get("floor_layer_offset", 0.0)),
                    rest_clearances=cl_rest_clearances,
                    fit_rest_pose=cl_fit_rest,
                    com_xy=col_cfg.get("com_xy"),
                    allow_relax_rest=cl_allow_relax,
                )
                if c_hit:
                    all_hits.add(f)
            merged[f] = f_frames
        self._last_follow_hit_frames = all_hits
        return merged, f_params, col_cfg, cloth_samples

    def _recompute_live_cache(self, force_full=False):
        if not self.live.active or self.session is None or not self.session.is_valid():
            return
        t0 = time.monotonic()

        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f < start_f:
            start_f, end_f = end_f, start_f

        cur_tab = self.tabs.currentIndex()
        bk_idx = 4 if ENABLE_COLLISION else 3
        valid_live_tabs = (0, 1, 2, 3, bk_idx) if ENABLE_COLLISION else (0, 1, 2, bk_idx)
        tab_idx = cur_tab if cur_tab in valid_live_tabs else getattr(self, "_live_source_tab", 2)
        want_mute_layers = (tab_idx != bk_idx)

        bake_step = self._current_bake_step()
        if not self.live.has_base_cache_for(self.session, start_f, end_f, step=bake_step, mute_work_layers=want_mute_layers):
            self.live.refresh_base_cache(self.session, start_f, end_f, step=bake_step, mute_work_layers=want_mute_layers)

        bindings = self.live.base_bindings
        frames = build_bake_frame_list(start_f, end_f, step=bake_step)
        if not frames or not bindings:
            return
        solved_world = {}

        if tab_idx == bk_idx and hasattr(self, "bk_tab") and self.bk_tab is not None:
            solved_world = self.bk_tab.compute_live_preview_world_frames(frames, bindings)
            self.live.update_solved_cache(solved_world, is_follow=False)
            self._last_recompute_ms = (time.monotonic() - t0) * 1000.0
            return

        if tab_idx in (2, 3):
            # 长镜头拖拽滑块时先用当前帧前 25 帧快速预热并立显，松手 150ms 后自动补算全段区间
            use_fast_window = (
                (not force_full)
                and bool(self._is_dragging_param)
                and len(frames) > 30
                and (not bool(self.chk_f_loop.isChecked()))
            )
            if use_fast_window:
                cur_f = max(float(start_f), min(float(end_f), float(rt.currentTime.frame)))
                win_start = max(float(start_f), cur_f - 25.0)
                solve_frames = [f for f in frames if (win_start - 1e-4) <= float(f) <= (cur_f + 1e-4)] or frames
            else:
                solve_frames = frames

            solved_world, f_params, col_cfg, cloth_samples = self._solve_follow_all_chains(
                solve_frames, bindings, use_rmgi=False, live_preview=True
            )
            self.live.configure_follow_live(
                f_params,
                solved_chains_by_frame=solved_world,
                collision_cfg=col_cfg,
                collider_nodes=self._active_collider_entries() if (ENABLE_COLLISION and col_cfg) else None,
                collider_repel_map=self._active_collider_repel_map() if (ENABLE_COLLISION and col_cfg) else None,
                drag_enabled=False,
                drag_weight=0.0,
                cloth_samples=cloth_samples,
                merge_cache=use_fast_window,
            )
            self._last_recompute_ms = (time.monotonic() - t0) * 1000.0
            return
        elif tab_idx == 1:
            mid_keys = self._refresh_detected_keys_banner()
            for f in frames:
                b_list = bindings[f]
                wfs = []
                for c_idx, b in enumerate(b_list):
                    deltas = self._wave_deltas_for_frame(b["lengths"], f, mid_keys=mid_keys, chain_idx=c_idx)
                    res = self._solve_single_binding(b, extra_deltas=deltas)
                    f_ref = b["f_ref"]
                    wfs.append([m_mul(lf, f_ref) for lf in res["frames"]])
                solved_world[f] = wfs
        else:
            for f in frames:
                b_list = bindings[f]
                wfs = []
                for b in b_list:
                    res = self._solve_single_binding(b)
                    f_ref = b["f_ref"]
                    wfs.append([m_mul(lf, f_ref) for lf in res["frames"]])
                solved_world[f] = wfs

        self.live.update_solved_cache(solved_world, is_follow=False)
        self._last_recompute_ms = (time.monotonic() - t0) * 1000.0

        cur_f = max(start_f, min(end_f, int(rt.currentTime.frame)))
        if cur_f in bindings:
            self._update_preview_only(use_wave=(tab_idx == 1), wave_frame=cur_f)

    def _bind_chains(self, chains_list):
        if not chains_list:
            self._set_status("请先在 3ds Max 视口中选择骨骼或控制器。")
            return
        self.stop_live_preview_safe(clear_base_cache=True)
        self.session = ChainSession(chains_list, ref_axis_mode=self.cmb_ref_axis.currentText())
        # 若新绑链条结构与旧剪影引导帧不匹配，自动清空旧剪影引导防错位
        if getattr(self, "_pose_guides", None):
            new_shape = tuple(len(ch.nodes) for ch in self.session.chains)
            first_g = next(iter(self._pose_guides.values()), None)
            old_shape = tuple(len(g) for g in first_g) if first_g else ()
            if new_shape != old_shape:
                self._pose_guides.clear()
                self._refresh_pose_guide_label()
        self._cloth_mesh_node = None
        self._cloth_mesh_nodes = []
        self._cloth_mesh_info = None
        if ENABLE_COLLISION:
            collision_solver.clear_cloth_samples_preview()
        self._refresh_cloth_mesh_banner()
        total_l = sum(self.session.base_state["lengths"])
        if total_l > 1e-3:
            self._live_ribbon_width = max(0.02, round(total_l * 0.08, 2))
        self._zero_shape_controls(apply_scene=False)
        self._refresh_chain_banner()
        self._refresh_detected_keys_banner()
        self._update_preview_only()
        self._sync_wind_arrow_visual()
        self._save_scene_appdata()
        if hasattr(self, 'grp_anim_layer') and self.grp_anim_layer.isVisible():
            self.refresh_anim_layer_ui(show_status=False)
        self._set_status(
            "已绑定 {} 条子链（共 {} 节），点击「▶ 开启实时预览」即可预览效果。".format(
                self.session.chain_count, self.session.total_joint_count
            )
        )

    def on_capture_base(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=True)
        self.session.capture_base(self.cmb_ref_axis.currentText())
        self._zero_shape_controls(apply_scene=False)
        self._refresh_chain_banner()
        self._refresh_detected_keys_banner()
        self._update_preview_only()
        self._set_status("已重新采集所有子链当前帧作为基准姿态。")

    def on_restore_base(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=False)
        with pymxs.undo(True, "PiaoDai Restore Base"):
            self.session.restore_base(set_key=bool(rt.animButtonState))
        self._zero_shape_controls(apply_scene=False)
        rt.redrawViews()
        self._update_preview_only()
        self._set_status("已还原至基准姿态。")

    def on_ref_axis_changed(self):
        if self.session is not None and self.session.is_valid():
            was_live = self.live.active
            if was_live:
                self.live.stop(clear_base_cache=True)
            self.session.capture_base(self.cmb_ref_axis.currentText())
            if was_live:
                self.on_toggle_live_preview(True)
            else:
                self._on_shape_param_live()

    def _ensure_session(self):
        if self.session is None or not self.session.is_valid():
            self._set_status("请先绑定有效的骨骼或控制器链条。")
            return False
        return True

    def _curl_settings(self):
        return {
            "curl_a": self.sl_ca.value(),
            "curl_b": self.sl_cb.value(),
            "curl_a_plane": self.sl_ca_plane.value(),
            "curl_b_plane": self.sl_cb_plane.value(),
            "curl_a_range": self.sl_ca_range.value() / 100.0,
            "curl_b_range": self.sl_cb_range.value() / 100.0,
        }

    def _solve_single_binding(self, binding=None, extra_deltas=None):
        if binding is not None:
            lengths = binding["lengths"]
            base_frames = binding["base_local_frames"]
        else:
            lengths = [1.0] * 6
            base_frames = None

        return solve_chain_shape(
            lengths=lengths,
            base_frames=base_frames,
            bend_fb=self.pad_c_ctrl.fb_value(),
            bend_side=self.pad_c_ctrl.side_value(),
            s_fb=self.pad_s_ctrl.fb_value(),
            s_side=self.pad_s_ctrl.side_value(),
            twist=self.sl_twist.value(),
            twist_mode=self.cmb_twist_mode.currentText(),
            bend_bias=self.sl_bias.value(),
            curl_settings=self._curl_settings(),
            extra_local_deltas=extra_deltas,
            additive=self.chk_additive.isChecked(),
        )

    def _solve_all_current_chains(self, bindings_list=None, use_wave=False, wave_frame=None):
        if bindings_list is None:
            if self.session is not None and self.session.is_valid():
                bindings_list = [c.base_state for c in self.session.chains]
            else:
                res = self._solve_single_binding(None)
                return [res]

        results = []
        for c_idx, b in enumerate(bindings_list):
            deltas = self._wave_deltas_for_frame(b["lengths"], wave_frame, chain_idx=c_idx) if use_wave else None
            results.append(self._solve_single_binding(b, extra_deltas=deltas))
        return results

    def _update_preview_only(self, use_wave=False, wave_frame=None):
        results = self._solve_all_current_chains(use_wave=use_wave, wave_frame=wave_frame)
        self.preview.set_multi_points([r["points"] for r in results])
        return results

    def _apply_current_shape_to_scene(self, set_key=False, use_undo=False, use_wave=False, wave_frame=None):
        results = self._update_preview_only(use_wave=use_wave, wave_frame=wave_frame)
        if self.session is None or not self.session.is_valid():
            return results

        if self.live.active and not set_key:
            self._schedule_live_recompute()
            return results

        def _exec():
            self.session.apply_solved_all(
                results,
                set_key=set_key,
                drive_unparented_pos=self.chk_unparent_pos.isChecked(),
            )

        if use_undo:
            with pymxs.undo(True, "PiaoDai Shape"):
                _exec()
        else:
            with pymxs.undo(False):
                _exec()
        rt.redrawViews()
        if any(not r["curl_valid"] for r in results):
            self._set_status("提示：部分链条回卷角度已接近几何平衡极限，建议适当减小回卷角度或调大影响范围。")
        return results

    def _on_param_drag_start(self):
        self._is_dragging_param = True
        if hasattr(self, "_full_recompute_timer") and self._full_recompute_timer.isActive():
            self._full_recompute_timer.stop()
        self._drag_start_state = self._capture_plugin_state(include_scene=False)

    def _on_param_drag_finish(self):
        self._is_dragging_param = False
        self._record_history_step("参数调整", before_state=self._drag_start_state)
        self._drag_start_state = None
        self._schedule_save_scene_cfg()
        if self.live.active and self.session is not None and self.session.is_valid():
            if hasattr(self, "_full_recompute_timer"):
                self._full_recompute_timer.start(150)

    def _on_drag_started(self):
        self._dragging_undo_active = True
        self._drag_start_state = self._capture_plugin_state(include_scene=False)

    def _on_drag_finished(self):
        if not self._dragging_undo_active:
            return
        if hasattr(self, "_shape_drag_apply_timer") and self._shape_drag_apply_timer.isActive():
            self._shape_drag_apply_timer.stop()
        self._dragging_undo_active = False
        pass
        self._record_history_step("滑块/操控板调参", before_state=self._drag_start_state)
        self._drag_start_state = None
        if self.live.active:
            self._recompute_live_cache()
            return
        if self.session is not None and self.session.is_valid():
            if not anim_layer_manager.has_any_anim_layer(self.session.all_nodes):
                with pymxs.undo(False):
                    self.session.restore_base(set_key=False)
            self._apply_current_shape_to_scene(set_key=bool(rt.animButtonState), use_undo=True)

    def _schedule_shape_drag_apply(self):
        if self._dragging_undo_active and hasattr(self, "_shape_drag_apply_timer"):
            if not self._shape_drag_apply_timer.isActive():
                self._shape_drag_apply_timer.start()
            return
        self._apply_current_shape_to_scene(set_key=False, use_undo=not self._dragging_undo_active)

    def _flush_shape_drag_apply(self):
        if hasattr(self, "_shape_drag_apply_timer") and self._shape_drag_apply_timer.isActive():
            self._shape_drag_apply_timer.stop()
        self._apply_current_shape_to_scene(set_key=False, use_undo=not self._dragging_undo_active)

    def _on_pad_c_changed(self, _x_val, _y_val):
        if self._block_live:
            return
        self._schedule_shape_drag_apply()

    def _on_pad_s_changed(self, _x_val, _y_val):
        if self._block_live:
            return
        self._schedule_shape_drag_apply()

    def _on_shape_slider_changed(self, _val):
        if self._block_live:
            return
        self._schedule_shape_drag_apply()

    def _on_shape_param_live(self, *_args):
        if self._block_live:
            return
        self._apply_current_shape_to_scene(set_key=False, use_undo=not self._dragging_undo_active)

    def _zero_shape_controls(self, apply_scene=True):
        self._block_live = True
        for sl in (self.sl_bias, self.sl_twist):
            sl.set_value(0.0, emit=False)
        self.pad_c_ctrl.set_values(0.0, 0.0, emit=False)
        self.pad_s_ctrl.set_values(0.0, 0.0, emit=False)
        self._block_live = False
        if apply_scene:
            self._apply_current_shape_to_scene(set_key=bool(rt.animButtonState), use_undo=True)

    def on_reset_shape(self):
        self._zero_shape_controls(apply_scene=True)
        self._record_history_step("造型参数归零")

    def on_reset_curl(self):
        before_s = self._capture_plugin_state(include_scene=True, single_frame_only=True) if (self.session is not None and self.session.is_valid()) else None
        self._block_live = True
        self.sl_ca.set_value(0.0, emit=False)
        self.sl_cb.set_value(0.0, emit=False)
        self.sl_ca_plane.set_value(0.0, emit=False)
        self.sl_cb_plane.set_value(0.0, emit=False)
        self.sl_ca_range.set_value(45.0, emit=False)
        self.sl_cb_range.set_value(45.0, emit=False)
        self._block_live = False
        self._apply_current_shape_to_scene(set_key=bool(rt.animButtonState), use_undo=True)
        self._record_history_step("回卷参数归零", before_state=before_s)

    def on_key_current_frame(self):
        if not self._ensure_session():
            return
        cur_f = int(rt.currentTime.frame)
        # 若实时预览开启，先提取此刻视口预览姿态，再停预览卸护盾，最后抓拍真实场景快照（绝不抓假护盾姿态）
        live_wfs = None
        live_bindings = None
        if self.live.active and cur_f in self.live.solved_cache and cur_f in self.live.base_bindings:
            live_wfs = [e["world_frames"] for e in self.live.solved_cache[cur_f]]
            live_bindings = self.live.base_bindings[cur_f]

        self.stop_live_preview_safe(clear_base_cache=False, restore_initial_pose=False)
        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("造型当前帧K帧", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
            live_wfs = None
            live_bindings = None
        try:
            anim_layer_manager.ensure_active_layer_unmuted(self.session.all_nodes)
            before_state = self._capture_plugin_state(include_scene=True, single_frame_only=True)
            with safe_animate(True), pymxs.undo(True, "PiaoDai Key Shape"):
                if live_wfs is not None and live_bindings is not None:
                    self.session.apply_solved_all(
                        live_wfs,
                        bindings=live_bindings,
                        set_key=True,
                        drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                        in_world_frames=True,
                    )
                else:
                    cur_bindings = self.session.sample_frame_bindings(cur_f)
                    results = self._solve_all_current_chains(bindings_list=cur_bindings, use_wave=False)
                    self.session.apply_solved_all(
                        results,
                        bindings=cur_bindings,
                        set_key=True,
                        drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                        in_world_frames=False,
                    )
        finally:
            self.session = orig_session
        rt.redrawViews()
        self._record_history_step("造型当前帧K帧", before_state=before_state)
        self._refresh_detected_keys_banner()
        self._set_status("已在第 F{} 帧写入造型关键帧。".format(cur_f))

    def _resolve_bake_target_nodes(self):
        """若用户在烘焙目标处指定了「视口当前选中」或「指定节点清单」，返回有效节点列表；否则返回 None（使用默认绑定链）。"""
        if not hasattr(self, "cmb_bake_target_mode"):
            return None
        mode = self.cmb_bake_target_mode.currentData() or "bound"
        if mode == "bound":
            return None
        if mode == "selection":
            sel = [n for n in list(rt.selection) if is_valid_node(n) and not str(n.name).startswith("__PiaoDai_")]
            return sel if sel else None
        if mode == "custom":
            raw = str(self.edt_bake_target_names.text() or "").strip()
            if not raw:
                return None
            out = []
            seen = set()
            for tok in re.split(r"[,，;；\n]+", raw):
                nm = tok.strip()
                if not nm:
                    continue
                nd = rt.getNodeByName(nm, exact=True)
                if is_valid_node(nd):
                    h = int(nd.inode.handle)
                    if h not in seen:
                        seen.add(h)
                        out.append(nd)
            return out if out else None
        return None

    def _make_override_bake_session(self):
        """若烘焙目标非「当前绑定链」，构造临时 ChainSession 用于采样/解算/写入，调用方在 finally 中恢复原 self.session。"""
        nodes = self._resolve_bake_target_nodes()
        if not nodes:
            return None
        chains = partition_selected_chains(nodes)
        if not chains:
            return None
        ref_mode = self.session.ref_axis_mode if (self.session and self.session.is_valid()) else self.cmb_ref_axis.currentText()
        return ChainSession(chains, ref_axis_mode=ref_mode)

    def _execute_fast_bake_loop(
        self,
        title,
        undo_label,
        all_frames,
        solved_by_frame,
        bindings,
        drive_unparented_pos=False,
        in_world_frames=True,
        include_root=True,
        anchor_frames=None,
        subs_step=1,
        collision_hit_frames=None,
    ):
        """高速批量烘焙执行器：支持 suspendEditing、原生 MAXScript 纯旋转写入、欧拉展开与稀疏 K 帧。"""
        start_f, end_f = all_frames[0], all_frames[-1]
        key_only = bool(hasattr(self, "chk_bake_key_only") and self.chk_bake_key_only.isChecked())
        sparsity_mode = self.cmb_bake_sparsity.currentData() if hasattr(self, "cmb_bake_sparsity") else "standard"
        is_sparse_write = bool(key_only)

        if key_only:
            frames_to_write = select_keyframe_frames(
                all_frames,
                solved_by_frame,
                anchor_frames=anchor_frames,
                sparsity=sparsity_mode,
                collision_hit_frames=collision_hit_frames,
            )
        else:
            frames_to_write = list(all_frames)

        self._last_biped_subframe_fallback = False
        if self.session.has_biped():
            has_sub = any(abs(float(f) - round(float(f))) > 1e-4 for f in frames_to_write)
            if has_sub:
                self._last_biped_subframe_fallback = True
                int_frames = []
                seen_i = set()
                for f in frames_to_write:
                    fi = int(round(float(f)))
                    if fi not in seen_i:
                        if fi in solved_by_frame:
                            int_frames.append(fi)
                            seen_i.add(fi)
                        elif float(fi) in solved_by_frame:
                            int_frames.append(float(fi))
                            seen_i.add(fi)
                if not int_frames:
                    int_frames = [f for f in all_frames if abs(float(f) - round(float(f))) <= 1e-4] or [all_frames[0], all_frames[-1]]
                frames_to_write = int_frames

        anim_layer_manager.ensure_active_layer_unmuted(self.session.all_nodes)

        cur_t = rt.currentTime
        t0 = time.monotonic()
        self._begin_bake_session(title)
        aborted = False
        suspended = False
        try:
            try:
                rt.suspendEditing()
                suspended = True
            except Exception:
                suspended = False

            with safe_redraw_off(), pymxs.undo(True, undo_label):
                if is_sparse_write:
                    self.session.clear_keys_for_sparse_bake(start_f, end_f, include_root=include_root)

                use_fast_batch = (not self.session.has_biped()) and hasattr(self.session, "batch_write_prs_chunk")
                if use_fast_batch:
                    chunk_sz = 16
                    for i in range(0, len(frames_to_write), chunk_sz):
                        chunk = frames_to_write[i:i + chunk_sz]
                        if self._check_long_esc_aborted(chunk[0], end_f):
                            aborted = True
                            break
                        ok_batch = self.session.batch_write_prs_chunk(
                            chunk,
                            solved_by_frame,
                            bindings,
                            drive_unparented_pos=drive_unparented_pos,
                            in_world_frames=in_world_frames,
                            include_root=include_root,
                        )
                        if not ok_batch:
                            for f in chunk:
                                if self._check_long_esc_aborted(f, end_f):
                                    aborted = True
                                    break
                                with pymxs.attime(f):
                                    self.session.apply_solved_all(
                                        solved_by_frame[f],
                                        bindings=bindings[f],
                                        set_key=True,
                                        drive_unparented_pos=drive_unparented_pos,
                                        in_world_frames=in_world_frames,
                                        include_root=include_root,
                                    )
                            if aborted:
                                break
                else:
                    for f in frames_to_write:
                        if self._check_long_esc_aborted(f, end_f):
                            aborted = True
                            break
                        rt.sliderTime = f
                        self.session.apply_solved_all(
                            solved_by_frame[f],
                            bindings=bindings[f],
                            set_key=True,
                            drive_unparented_pos=drive_unparented_pos,
                            in_world_frames=in_world_frames,
                            include_root=include_root,
                        )
                if not aborted:
                    self.session.unwrap_euler_in_range(start_f, end_f, include_root=include_root)
                    if is_sparse_write:
                        self.session.set_auto_tangents_in_range(start_f, end_f, include_root=include_root)
        finally:
            if suspended:
                try:
                    rt.resumeEditing()
                except Exception:
                    pass
            self._end_bake_session()
            rt.sliderTime = cur_t
            ensure_scene_redraw_enabled(redraw_views=True)

        elapsed = time.monotonic() - t0
        return aborted, key_only, len(frames_to_write), len(all_frames), elapsed

    def on_bake_shape_range(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f < start_f:
            start_f, end_f = end_f, start_f

        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("造型烘焙", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
        try:
            before_state = self._capture_plugin_state(include_scene=True)
            bake_step = self._current_bake_step()
            frames = build_bake_frame_list(start_f, end_f, step=bake_step)
            _muted_al = anim_layer_manager.mute_work_layers_for_base_sampling(self.session.all_nodes)
            try:
                bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
            finally:
                anim_layer_manager.unmute_layers(_muted_al)
            solved_by_frame = {f: self._solve_all_current_chains(bindings_list=bindings[f]) for f in frames}

            aborted, key_only, n_written, n_total, elapsed = self._execute_fast_bake_loop(
                title="高速烘焙造型",
                undo_label="PiaoDai Bake Shape",
                all_frames=frames,
                solved_by_frame=solved_by_frame,
                bindings=bindings,
                drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                in_world_frames=False,
                include_root=True,
            )

            if aborted:
                self._restore_scene_chain_snapshot(before_state.get("scene_snap"))
                rt.redrawViews()
                self._set_status("已长按 ESC 中断造型烘焙，并自动还原烘焙前状态。")
                return
        finally:
            self.session = orig_session

        rt.redrawViews()
        self._record_history_step("烘焙造型区间", before_state=before_state)
        mode_tag = "仅K关键帧 {}/{}f".format(n_written, n_total) if key_only else "全帧 {}f".format(n_total)
        self._set_status("造型已高速烘焙至 F{}~F{}（{} · 耗时 {:.2f}s）。".format(start_f, end_f, mode_tag, elapsed))

    def _wave_deltas_for_frame(self, lengths, frame, mid_keys=None, chain_idx=0):
        sf, ef = self.spn_start.value(), self.spn_end.value()
        if ef < sf:
            sf, ef = ef, sf
        w_mode = self.cmb_wave_mode.currentData() or "fade_in_mid"
        keys_use = self._cached_mid_keys if mid_keys is None else mid_keys
        eff_phase = self.sl_w_phase.value() + float(chain_idx) * self.sl_w_stagger.value()
        return compute_wave_deltas(
            lengths=lengths,
            frame=frame,
            start_frame=sf,
            end_frame=ef,
            amp_fb=self.sl_w_fb.value(),
            amp_side=self.sl_w_side.value(),
            twist_amp=self.sl_w_tw.value(),
            period=self.sl_w_period.value(),
            wavelength=self.sl_w_len.value(),
            phase_deg=eff_phase,
            direction=-1.0 if self.chk_w_rev.isChecked() else 1.0,
            taper_root=self.sl_w_root.value(),
            taper_tip=self.sl_w_tip.value(),
            wave_mode=w_mode,
            fade_in_frames=self.sl_w_fade_in.value(),
            fade_out_end=self.chk_w_fade_out.isChecked(),
            mid_key_frames=keys_use,
            mid_ramp_frames=self.sl_w_mid_ramp.value(),
        )

    def on_preview_wave(self):
        if not self._ensure_session():
            return
        cur_f = int(rt.currentTime.frame)
        if self.live.active:
            self._recompute_live_cache()
            self._set_status("已在 F{} 刷新波浪实时预览。".format(cur_f))
            return
        cur_bindings = self.session.sample_frame_bindings(cur_f)
        mid_keys = self._refresh_detected_keys_banner()
        results = []
        for c_idx, b in enumerate(cur_bindings):
            deltas = self._wave_deltas_for_frame(b["lengths"], cur_f, mid_keys=mid_keys, chain_idx=c_idx)
            results.append(self._solve_single_binding(b, extra_deltas=deltas))
        self.preview.set_multi_points([r["points"] for r in results])
        with pymxs.undo(True, "PiaoDai Preview Wave"):
            self.session.apply_solved_all(
                results,
                bindings=cur_bindings,
                set_key=False,
                drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                in_world_frames=False,
            )
        rt.redrawViews()
        self._set_status("已在 F{} 预览波浪效果。".format(cur_f))

    def on_key_current_wave(self):
        if not self._ensure_session():
            return
        cur_f = int(rt.currentTime.frame)
        live_wfs = None
        live_bindings = None
        if self.live.active:
            if cur_f not in self.live.solved_cache:
                self._recompute_live_cache()
            if cur_f in self.live.solved_cache and cur_f in self.live.base_bindings:
                live_wfs = [e["world_frames"] for e in self.live.solved_cache[cur_f]]
                live_bindings = self.live.base_bindings[cur_f]

        self.stop_live_preview_safe(clear_base_cache=False, restore_initial_pose=False)
        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("波浪当前帧K帧", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
            live_wfs = None
            live_bindings = None
        try:
            anim_layer_manager.ensure_active_layer_unmuted(self.session.all_nodes)
            before_state = self._capture_plugin_state(include_scene=True, single_frame_only=True)
            with safe_animate(True), pymxs.undo(True, "PiaoDai Key Wave"):
                if live_wfs is not None and live_bindings is not None:
                    self.session.apply_solved_all(
                        live_wfs,
                        bindings=live_bindings,
                        set_key=True,
                        drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                        in_world_frames=True,
                    )
                else:
                    cur_bindings = self.session.sample_frame_bindings(cur_f)
                    mid_keys = self._refresh_detected_keys_banner()
                    results = []
                    for c_idx, b in enumerate(cur_bindings):
                        deltas = self._wave_deltas_for_frame(b["lengths"], cur_f, mid_keys=mid_keys, chain_idx=c_idx)
                        results.append(self._solve_single_binding(b, extra_deltas=deltas))
                    self.session.apply_solved_all(
                        results,
                        bindings=cur_bindings,
                        set_key=True,
                        drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                        in_world_frames=False,
                    )
        finally:
            self.session = orig_session
        rt.redrawViews()
        self._record_history_step("波浪当前帧K帧", before_state=before_state)
        self._refresh_detected_keys_banner()
        self._set_status("已在第 F{} 帧写入波浪关键帧。".format(cur_f))

    def on_bake_wave(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f < start_f:
            start_f, end_f = end_f, start_f

        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("波浪烘焙", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
        try:
            before_state = self._capture_plugin_state(include_scene=True)
            mid_keys = self._refresh_detected_keys_banner()
            bake_step = self._current_bake_step()
            frames = build_bake_frame_list(start_f, end_f, step=bake_step)
            _muted_al = anim_layer_manager.mute_work_layers_for_base_sampling(self.session.all_nodes)
            try:
                bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
            finally:
                anim_layer_manager.unmute_layers(_muted_al)
            solved_by_frame = {}
            for f in frames:
                b_list = bindings[f]
                results = []
                for c_idx, b in enumerate(b_list):
                    deltas = self._wave_deltas_for_frame(b["lengths"], f, mid_keys=mid_keys, chain_idx=c_idx)
                    results.append(self._solve_single_binding(b, extra_deltas=deltas))
                solved_by_frame[f] = results

            aborted, key_only, n_written, n_total, elapsed = self._execute_fast_bake_loop(
                title="高速烘焙波浪",
                undo_label="PiaoDai Bake Wave",
                all_frames=frames,
                solved_by_frame=solved_by_frame,
                bindings=bindings,
                drive_unparented_pos=self.chk_unparent_pos.isChecked(),
                in_world_frames=False,
                include_root=True,
                anchor_frames=mid_keys,
            )

            if aborted:
                self._restore_scene_chain_snapshot(before_state.get("scene_snap"))
                rt.redrawViews()
                self._set_status("已长按 ESC 中断波浪烘焙，并自动还原烘焙前状态。")
                return
        finally:
            self.session = orig_session

        rt.redrawViews()
        self._record_history_step("烘焙波浪区间", before_state=before_state)
        mode_tag = "仅K关键帧 {}/{}f".format(n_written, n_total) if key_only else "全帧 {}f".format(n_total)
        self._set_status("波浪动画已高速烘焙至 F{}~F{}（{} · 耗时 {:.2f}s）。".format(start_f, end_f, mode_tag, elapsed))

    def on_bake_follow(self):
        if not self._ensure_session():
            return
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f <= start_f:
            self._set_status("烘焙区间的结束帧必须大于开始帧。")
            return

        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("惯性跟随烘焙", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
        try:
            before_state = self._capture_plugin_state(include_scene=True)
            bake_step = self._current_bake_step()
            frames = build_bake_frame_list(start_f, end_f, step=bake_step)
            _muted_al = anim_layer_manager.mute_work_layers_for_base_sampling(self.session.all_nodes)
            try:
                bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
            finally:
                anim_layer_manager.unmute_layers(_muted_al)
            self._invalidate_collider_cache()
            col_cfg_now = self._collision_cfg_dict()
            use_rmgi_bake = bool(col_cfg_now and col_cfg_now.get("mesh_mode") == "surface")
            solved_by_frame, f_params, _, _ = self._solve_follow_all_chains(
                frames, bindings, use_rmgi=use_rmgi_bake, live_preview=False
            )

            subs_used = int(f_params.get("sm_subs", 2)) if f_params.get("engine") == "spring_magic" else 1
            aborted, key_only, n_written, n_total, elapsed = self._execute_fast_bake_loop(
                title="高速烘焙惯性跟随",
                undo_label="PiaoDai Bake Follow",
                all_frames=frames,
                solved_by_frame=solved_by_frame,
                bindings=bindings,
                drive_unparented_pos=False,
                in_world_frames=True,
                include_root=bool(f_params.get("affect_root", False)),
                anchor_frames=f_params.get("mid_key_frames"),
                subs_step=1,
                collision_hit_frames=self._last_follow_hit_frames,
            )

            if aborted:
                self._restore_scene_chain_snapshot(before_state.get("scene_snap"))
                rt.redrawViews()
                self._set_status("已长按 ESC 中断惯性跟随烘焙，并自动还原烘焙前状态。")
                return

            loop_sm_tag = ""
            if bool(f_params.get("loop_mode", False)):
                try:
                    anim_layer_manager.smooth_loop_tangents(self.session.all_nodes, start_f, end_f)
                    loop_sm_tag = " · 首尾已平滑"
                except Exception:
                    pass
            baked_chain_cnt = self.session.chain_count
        finally:
            self.session = orig_session
        rt.redrawViews()
        self._record_history_step("烘焙惯性跟随", before_state=before_state)
        eng_code = f_params.get("engine", "spring_magic")
        if eng_code == "spring_magic":
            eng_tag = "SpringMagic(Subs={})".format(subs_used)
        else:
            eng_tag = "经典"
        if key_only:
            mode_tag = "{} · 仅K关键帧 {}/{}f".format(eng_tag, n_written, n_total)
        else:
            mode_tag = "{} · 全帧 {}f".format(eng_tag, n_total)
        hit_cnt = len(self._last_follow_hit_frames) if self._last_follow_hit_frames else 0
        hit_tag = " · 碰撞 {}f".format(hit_cnt) if hit_cnt > 0 else ""
        bip_tag = " · Biped已安全回退整数帧" if getattr(self, "_last_biped_subframe_fallback", False) else ""
        self._set_status(
            "惯性跟随已高速烘焙至 F{}~F{}（{} 条子链 · {}{}{}{} · 耗时 {:.2f}s）。".format(
                start_f, end_f, baked_chain_cnt, mode_tag, hit_tag, loop_sm_tag, bip_tag, elapsed
            )
        )

    def on_bake_follow_partial(self):
        """局部区间无缝续烘：仅重解并写入 [sub_s, sub_e]，自动承接前一帧真实姿态与速度并前后五次平滑衔接。"""
        if not self._ensure_session():
            return
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f <= start_f:
            self._set_status("主时间区间结束帧必须大于开始帧。")
            return
        sub_s = self.spn_part_start.value()
        sub_e = self.spn_part_end.value()
        if sub_e < sub_s:
            sub_s, sub_e = sub_e, sub_s
        sub_s = max(start_f, min(end_f, sub_s))
        sub_e = max(start_f, min(end_f, sub_e))
        if sub_e <= sub_s:
            self._set_status("续烘子区间必须至少跨越 2 帧。")
            return

        existing_solved = self.live.get_solved_world_frames_map() if self.live.active else {}
        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        orig_session = self.session
        override_session = self._make_override_bake_session()
        eff_session = override_session or orig_session
        if not self._confirm_anim_layer_before_write("局部无缝续烘", target_nodes=eff_session.all_nodes):
            return
        if override_session is not None:
            self.session = override_session
            existing_solved = {}
        try:
            self._run_bake_follow_partial_inner(start_f, end_f, sub_s, sub_e, existing_solved)
        finally:
            self.session = orig_session

    def _run_bake_follow_partial_inner(self, start_f, end_f, sub_s, sub_e, existing_solved):
        before_state = self._capture_plugin_state(include_scene=True)
        bake_step = self._current_bake_step()
        full_frames = build_bake_frame_list(start_f, end_f, step=bake_step)
        sub_frames = [f for f in full_frames if (sub_s - 1e-5) <= float(f) <= (sub_e + 1e-5)]
        if not sub_frames:
            self._set_status("续烘子区间内没有有效采样帧。")
            return

        if len(existing_solved) < len(full_frames):
            cur_scene_bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
            existing_solved = {
                f: [list(cur_scene_bindings[f][c_i]["base_world_frames"]) for c_i in range(self.session.chain_count)]
                for f in full_frames
            }

        _muted_al = anim_layer_manager.mute_work_layers_for_base_sampling(self.session.all_nodes)
        try:
            bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
        finally:
            anim_layer_manager.unmute_layers(_muted_al)

        f_params = self._follow_params_dict(frames=full_frames)
        col_cfg = self._collision_cfg_dict()
        active_cols = list(self._active_collider_entries()) if (ENABLE_COLLISION and col_cfg) else []
        cols_by_frame = None
        if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and active_cols:
            cols_by_frame = self._get_or_sample_colliders(
                active_cols,
                full_frames,
                mesh_mode=col_cfg.get("mesh_mode", "auto"),
                repel_map=self._active_collider_repel_map(),
                use_rmgi=bool(col_cfg.get("mesh_mode") == "surface"),
                live_preview=False,
            )
        cloth_samples = []
        if ENABLE_COLLISION and col_cfg and col_cfg.get("enabled") and full_frames:
            cloth_samples = self._get_active_cloth_samples(
                bindings[full_frames[0]], start_joint=int(col_cfg.get("start_joint", 1))
            )

        num_c = self.session.chain_count
        lens_list = [bindings[full_frames[0]][c_i]["lengths"] for c_i in range(num_c)]
        roots_list = [{f: bindings[f][c_i]["positions"][0] for f in full_frames} for c_i in range(num_c)]
        bwfs_list = [{f: bindings[f][c_i]["base_world_frames"] for f in full_frames} for c_i in range(num_c)]
        all_hits = set()

        if f_params.get("engine", "spring_magic") == "classic":
            sub_solved_cl, _fp_cl, _cc_cl, _cs_cl = self._solve_follow_all_chains(
                sub_frames, bindings, use_rmgi=bool(col_cfg and col_cfg.get("mesh_mode") == "surface"), live_preview=False
            )
            all_hits.update(self._last_follow_hit_frames or set())
            merged = blend_partial_solved_frames(
                full_frames=full_frames,
                sub_start=sub_s,
                sub_end=sub_e,
                existing_solved_by_frame=existing_solved,
                sub_solved_by_frame=sub_solved_cl,
                blend_in_frames=float(self.spn_part_blend_in.value()),
                blend_out_frames=float(self.spn_part_blend_out.value()),
            )
        else:
            merged = solve_spring_magic_partial_continuation(
                full_frames=full_frames,
                sub_start=sub_s,
                sub_end=sub_e,
                existing_solved_by_frame=existing_solved,
                lengths_list=lens_list,
                root_positions_list=roots_list,
                base_world_frames_list=bwfs_list,
                blend_in_frames=float(self.spn_part_blend_in.value()),
                blend_out_frames=float(self.spn_part_blend_out.value()),
                spring=f_params["sm_spring"],
                xspring=f_params["sm_xspring"],
                scale_motion=f_params["sm_scale_motion"],
                root_loc_w=f_params["sm_root_loc_w"],
                gravity=f_params["gravity"],
                subs=f_params["sm_subs"],
                stagger=float(self.sl_f_stagger.value()),
                affect_root=f_params["affect_root"],
                follow_mode=f_params["follow_mode"],
                mid_key_frames=f_params["mid_key_frames"],
                ramp_frames=f_params["ramp_frames"],
                end_ramp_frames=f_params["end_ramp_frames"],
                collision_cfg=col_cfg,
                colliders_by_frame=cols_by_frame,
                cloth_samples=cloth_samples,
                hit_frames_out=all_hits,
                wind_strength=f_params["wind_strength"],
                wind_dir_deg=f_params["wind_dir_deg"],
                wind_gust=f_params["wind_gust"],
                inertia_scale=f_params.get("inertia_scale", 1.0),
                max_root_step=f_params.get("max_root_step", 0.0),
                max_bend_deg=f_params.get("max_bend_deg", 0.0),
                self_col_radius=f_params.get("self_col_radius", 0.0),
                stiffness_profile=f_params.get("stiffness_profile", "uniform"),
                rel_wind_strength=f_params.get("rel_wind_strength", 0.0),
                pose_guides=f_params.get("pose_guides"),
                pose_guide_weight=f_params.get("pose_guide_weight", 0.75),
            )

        self._last_follow_hit_frames = all_hits
        aborted, key_only, n_written, n_total, elapsed = self._execute_fast_bake_loop(
            title="局部无缝续烘 F{}~F{}".format(sub_s, sub_e),
            undo_label="PiaoDai Partial Continuation Bake",
            all_frames=sub_frames,
            solved_by_frame=merged,
            bindings=bindings,
            drive_unparented_pos=False,
            in_world_frames=True,
            include_root=bool(f_params.get("affect_root", False)),
            anchor_frames=f_params.get("mid_key_frames"),
            subs_step=1,
            collision_hit_frames=all_hits,
        )
        if aborted:
            self._restore_scene_chain_snapshot(before_state.get("scene_snap"))
            rt.redrawViews()
            self._set_status("已长按 ESC 中断局部续烘，并自动还原。")
            return
        rt.redrawViews()
        self._record_history_step("局部无缝续烘 F{}~F{}".format(sub_s, sub_e), before_state=before_state)
        self._set_status(
            "已完成局部无缝续烘 F{}~F{}（写入 {}/{} 帧 · 耗时 {:.2f}s，区间外原动画完好保留）。".format(
                sub_s, sub_e, n_written, n_total, elapsed
            )
        )

    # ---- 多层衣摆队列（道袍 / 汉服由里到外一键算 / 链组书签） ----
    def on_open_layer_queue_dialog(self):
        from . import layer_queue_dialog as _lq_mod
        dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None) or getattr(self, "_layer_queue_dlg", None)
        if dlg is not None:
            try:
                dlg.main_win = self
                dlg.setStyleSheet(self.styleSheet())
                dlg.showNormal()
                dlg.raise_()
                dlg.activateWindow()
                dlg.refresh_ui()
                _lq_mod._ACTIVE_LAYER_QUEUE = dlg
                self._layer_queue_dlg = dlg
                return
            except Exception:
                self._layer_queue_dlg = None
                _lq_mod._ACTIVE_LAYER_QUEUE = None
        dlg = _lq_mod.LayerQueueDialog(self, parent=None)
        self._layer_queue_dlg = dlg
        dlg.refresh_ui()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def _live_lq_dlg(self):
        dlg = getattr(self, "_layer_queue_dlg", None)
        if dlg is None:
            return None
        try:
            _ = dlg.isVisible()
            return dlg
        except RuntimeError:
            self._layer_queue_dlg = None
            return None

    def _lq_list_widget(self):
        dlg = self._live_lq_dlg()
        return getattr(dlg, "lst_layer_queue", None) if dlg is not None else None

    def _lq_plans_combo(self):
        dlg = self._live_lq_dlg()
        return getattr(dlg, "cmb_lq_plans", None) if dlg is not None else None

    def _lq_auto_prev_checked(self):
        dlg = self._live_lq_dlg()
        if dlg is not None and hasattr(dlg, "chk_lq_auto_prev"):
            return bool(dlg.chk_lq_auto_prev.isChecked())
        return True

    def _lq_layer_gap_value(self):
        dlg = self._live_lq_dlg()
        if dlg is not None and hasattr(dlg, "spn_lq_layer_gap"):
            return max(0.0, float(dlg.spn_lq_layer_gap.value()))
        return max(0.0, float(getattr(self, "_lq_layer_gap", 0.15)))

    def _on_lq_layer_gap_changed(self, val):
        self._lq_layer_gap = max(0.0, min(5.0, float(val)))
        self._schedule_persist_prefs()

    def _lq_loop_override_value(self):
        dlg = self._live_lq_dlg()
        if dlg is not None and hasattr(dlg, "cmb_lq_loop_override"):
            v = str(dlg.cmb_lq_loop_override.currentData() or "layer")
            if v in ("layer", "on", "off"):
                return v
        v = str(getattr(self, "_lq_loop_override", "layer") or "layer")
        return v if v in ("layer", "on", "off") else "layer"

    def _lq_align_override_value(self):
        dlg = self._live_lq_dlg()
        if dlg is not None and hasattr(dlg, "cmb_lq_align_override"):
            v = str(dlg.cmb_lq_align_override.currentData() or "layer")
            if v in ("layer", "free", "guide_keys", "pin_ends"):
                return v
        v = str(getattr(self, "_lq_align_override", "layer") or "layer")
        return v if v in ("layer", "free", "guide_keys", "pin_ends") else "layer"

    def _on_lq_loop_override_changed(self, val):
        v = str(val or "layer")
        self._lq_loop_override = v if v in ("layer", "on", "off") else "layer"
        self._schedule_persist_prefs()
        self._refresh_layer_queue_ui()

    def _on_lq_align_override_changed(self, val):
        v = str(val or "layer")
        self._lq_align_override = v if v in ("layer", "free", "guide_keys", "pin_ends") else "layer"
        self._schedule_persist_prefs()
        self._refresh_layer_queue_ui()

    def _selected_layer_queue_rows(self):
        lst = self._lq_list_widget()
        n_l = len(self._layer_queue)
        if lst is None or n_l == 0:
            return []
        rows = sorted({lst.row(it) for it in lst.selectedItems() if 0 <= lst.row(it) < n_l})
        if not rows:
            r = lst.currentRow()
            if 0 <= r < n_l:
                rows = [r]
        return rows

    @staticmethod
    def _format_layer_mode_badge(eff_loop, eff_align):
        a_map = {"free": "自由", "guide_keys": "趋近K帧", "pin_ends": "仅首尾"}
        if eff_loop:
            if eff_align == "pin_ends":
                return "循环+首尾"
            if eff_align == "guide_keys":
                return "循环+K帧"
            return "循环"
        return a_map.get(eff_align, "自由")

    def _resolve_layer_queue_thumbs_dir(self):
        d = _resolve_max_docs_preset_path().parent / "layer_queue_thumbs"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        return d

    def _capture_layer_queue_thumb(self, existing_thumb=None):
        """抓拍当前 3ds Max 视口作为多层衣摆缩略图，保存在外部文档目录（绝不写入 .max 场景）。"""
        try:
            tdir = self._resolve_layer_queue_thumbs_dir()
            fname = str(existing_thumb or "").strip()
            if not fname or ("/" in fname) or ("\\" in fname):
                fname = "lq_{}_{}.png".format(
                    datetime.now().strftime("%Y%m%d_%H%M%S"),
                    int(time.time() * 1000) % 10000,
                )
            dst = tdir / fname
            if pose_paste.capture_viewport_thumbnail(dst, size=(128, 92)):
                return fname
        except Exception:
            pass
        return str(existing_thumb or "")

    def _refresh_layer_queue_ui(self, select_row=None, select_rows=None):
        if hasattr(self, "btn_open_layer_queue"):
            self.btn_open_layer_queue.setText("多层衣摆队列 ({}) ↗".format(len(self._layer_queue)))
        lst = self._lq_list_widget()
        if lst is None:
            return
        cur_r = lst.currentRow() if select_row is None else int(select_row)
        loop_ovr = self._lq_loop_override_value()
        align_ovr = self._lq_align_override_value()
        tdir = self._resolve_layer_queue_thumbs_dir()
        lst.blockSignals(True)
        lst.clear()
        for idx0, lyr in enumerate(self._layer_queue):
            idx = idx0 + 1
            n_ch = len(lyr.get("chain_handles") or [])
            m_names = lyr.get("cloth_mesh_names") or []
            m_tag = "拾取碰撞: " + m_names[0] if m_names else "拾取碰撞: 自动"
            fp = lyr.get("follow_payload") or {}
            lyr_loop = bool(fp.get("loop", False))
            eff_loop = True if loop_ovr == "on" else (False if loop_ovr == "off" else lyr_loop)
            lyr_align = str(lyr.get("follow_mode", "free") or "free")
            eff_align = lyr_align if align_ovr == "layer" else align_ovr
            mode_tag = self._format_layer_mode_badge(eff_loop, eff_align)
            fl_off = float(lyr.get("col_floor_layer_offset", 0.0))
            fl_tag = " · 抬高+{:.1f}".format(fl_off) if abs(fl_off) > 1e-4 else ""
            col_disabled = (str(lyr.get("col_mode", "shared")) == "disabled")
            title_txt = "{}. {}".format(idx, lyr.get("name", "层{}".format(idx)))
            sub_txt = "{}链 · {} · {}{}".format(n_ch, m_tag, mode_tag, fl_tag)

            item = QtWidgets.QListWidgetItem()
            item.setSizeHint(QtCore.QSize(0, 56))
            lst.addItem(item)

            row_w = QtWidgets.QWidget()
            row_lay = QtWidgets.QHBoxLayout(row_w)
            row_lay.setContentsMargins(4, 3, 4, 3)
            row_lay.setSpacing(6)

            lbl_thumb = QtWidgets.QLabel()
            lbl_thumb.setFixedSize(64, 46)
            lbl_thumb.setAlignment(QtCore.Qt.AlignCenter)
            lbl_thumb.setStyleSheet(
                "background: rgba(128,128,128,0.16); border: 1px solid rgba(140,160,190,0.35); border-radius: 4px; font-size: 10px;"
            )
            tf = str(lyr.get("thumb_file") or "").strip()
            pix_ok = False
            if tf:
                tp = tdir / tf
                if tp.is_file():
                    pm = QtGui.QPixmap(str(tp))
                    if not pm.isNull():
                        lbl_thumb.setPixmap(
                            pm.scaled(62, 44, QtCore.Qt.KeepAspectRatioByExpanding, QtCore.Qt.SmoothTransformation)
                        )
                        pix_ok = True
            if not pix_ok:
                lbl_thumb.setText("无图")
            lbl_thumb.setToolTip("该衣摆层的视口预览图（点工具栏「重拍图」或右键可随时更新封面）。")

            info_col = QtWidgets.QVBoxLayout()
            info_col.setContentsMargins(0, 0, 0, 0)
            info_col.setSpacing(1)
            lbl_title = QtWidgets.QLabel(title_txt)
            lbl_title.setStyleSheet("font-weight: bold;")
            lbl_sub = QtWidgets.QLabel(sub_txt)
            lbl_sub.setStyleSheet("font-size: 11px; opacity: 0.85;")
            tip_full = "{}\n{}\n（双击此行载入该层链条与物理参数；默认共享主面板身体碰撞体与「启用碰撞」开关）".format(title_txt, sub_txt)
            lbl_title.setToolTip(tip_full)
            lbl_sub.setToolTip(tip_full)
            info_col.addWidget(lbl_title)
            info_col.addWidget(lbl_sub)

            btn_col = QtWidgets.QPushButton("碰:关" if col_disabled else "碰:开")
            btn_col.setCheckable(True)
            btn_col.setChecked(not col_disabled)
            btn_col.setMinimumWidth(62)
            btn_col.setFixedHeight(26)
            btn_col.setStyleSheet(
                "padding: 1px 5px; min-height: 20px;"
                if not col_disabled
                else "padding: 1px 5px; min-height: 20px; opacity: 0.65;"
            )
            btn_col.setToolTip(
                "本层碰撞开关：默认「碰:开」（共享主面板身体碰撞体与「启用碰撞」总开关）；点一下可仅为这一层单独跳过碰撞，绝不改动主面板设置。"
            )

            btn_sel = QtWidgets.QPushButton("选骨骼")
            btn_sel.setMinimumWidth(72)
            btn_sel.setFixedHeight(26)
            btn_sel.setStyleSheet("padding: 1px 6px; min-height: 20px;")
            btn_sel.setToolTip("在视口里快速选中这一层的全部骨骼（不改动插件当前绑定和参数）。")
            _lq_d = self._live_lq_dlg()
            if _lq_d is not None:
                btn_col.clicked.connect(lambda _chk=False, r=idx0, d=_lq_d: d._call_mw("on_toggle_layer_queue_col_enabled", r))
                btn_sel.clicked.connect(lambda _chk=False, r=idx0, d=_lq_d: d._call_mw("on_select_layer_queue_bones", r))
            else:
                btn_col.clicked.connect(lambda _chk=False, r=idx0: self.on_toggle_layer_queue_col_enabled(r))
                btn_sel.clicked.connect(lambda _chk=False, r=idx0: self.on_select_layer_queue_bones(r))

            row_lay.addWidget(lbl_thumb)
            row_lay.addLayout(info_col, 1)
            row_lay.addWidget(btn_col)
            row_lay.addWidget(btn_sel)
            lst.setItemWidget(item, row_w)
        if self._layer_queue:
            if select_rows:
                valid_sr = [int(r) for r in select_rows if 0 <= int(r) < len(self._layer_queue)]
                if valid_sr:
                    lst.setCurrentRow(valid_sr[0])
                    for r_s in valid_sr:
                        it_s = lst.item(r_s)
                        if it_s is not None:
                            it_s.setSelected(True)
                else:
                    lst.setCurrentRow(0)
            else:
                target_r = max(0, min(len(self._layer_queue) - 1, cur_r if cur_r >= 0 else len(self._layer_queue) - 1))
                lst.setCurrentRow(target_r)
        lst.blockSignals(False)

    def on_toggle_layer_queue_col_enabled(self, row_idx=None, force_disabled=None):
        """为队列中的单层或多层切换是否参与碰撞（绝不修改主面板「启用碰撞」开关）。"""
        if isinstance(row_idx, (list, tuple, set)):
            rows = sorted({int(r) for r in row_idx if 0 <= int(r) < len(self._layer_queue)})
        elif row_idx is not None:
            r = int(row_idx)
            rows = [r] if 0 <= r < len(self._layer_queue) else []
        else:
            rows = self._selected_layer_queue_rows()
        if not rows:
            return
        if len(rows) == 1 and force_disabled is None:
            row = rows[0]
            lyr = self._layer_queue[row]
            was_dis = (str(lyr.get("col_mode", "shared")) == "disabled")
            lyr["col_mode"] = "shared" if was_dis else "disabled"
            self._refresh_layer_queue_ui(select_row=row)
            self._schedule_save_scene_cfg()
            st_txt = "已开启（共享当前身体碰撞体）" if was_dis else "已设为本层跳过碰撞（不影响主面板和其他层）"
            self._set_status("层「{}」碰撞状态：{}。".format(lyr.get("name", ""), st_txt))
            return
        if force_disabled is None:
            all_dis = all(str(self._layer_queue[r].get("col_mode", "shared")) == "disabled" for r in rows)
            new_mode = "shared" if all_dis else "disabled"
        else:
            new_mode = "disabled" if bool(force_disabled) else "shared"
        for r in rows:
            self._layer_queue[r]["col_mode"] = new_mode
        self._refresh_layer_queue_ui(select_rows=rows)
        self._schedule_save_scene_cfg()
        st_cn = "开启碰撞" if new_mode == "shared" else "跳过碰撞"
        self._set_status("已为选中的 {} 个衣摆层批量设为「{}」（不影响主面板开关）。".format(len(rows), st_cn))

    def on_retake_layer_queue_thumb(self, row_idx=None):
        """重新抓拍当前视口作为选中衣摆层的预览缩略图。"""
        lst_lq = self._lq_list_widget()
        row = (lst_lq.currentRow() if lst_lq is not None else -1) if row_idx is None else int(row_idx)
        if row < 0 or row >= len(self._layer_queue):
            self._set_status("请先在多层队列里选中要重拍缩略图的层。")
            return
        lyr = self._layer_queue[row]
        tf = self._capture_layer_queue_thumb(existing_thumb=lyr.get("thumb_file"))
        if tf:
            lyr["thumb_file"] = tf
            self._refresh_layer_queue_ui(select_row=row)
            self._schedule_save_scene_cfg()
            self._set_status("已更新层「{}」的视口预览缩略图。".format(lyr.get("name", "")))
        else:
            self._set_status("抓拍视口缩略图失败（请确认 3ds Max 视口可见）。")

    def on_select_layer_queue_bones(self, row_idx=None):
        """在视口里选中指定单层或多层队列项的全部骨骼（合并去重，不切换当前绑定 session，也不触发选中模式改绑）。"""
        if isinstance(row_idx, (list, tuple, set)):
            rows = sorted({int(r) for r in row_idx if 0 <= int(r) < len(self._layer_queue)})
        elif row_idx is not None:
            r = int(row_idx)
            rows = [r] if 0 <= r < len(self._layer_queue) else []
        else:
            rows = self._selected_layer_queue_rows()
        if not rows:
            self._set_status("请先在多层队列中选择一层或多层。")
            return
        found = []
        seen_h = set()
        for r in rows:
            lyr = self._layer_queue[r]
            ch_handles = lyr.get("chain_handles") or []
            ch_names = lyr.get("chain_names") or []
            for idx, hs in enumerate(ch_handles):
                ns = ch_names[idx] if idx < len(ch_names) else []
                for nd in self._resolve_nodes_from_handles_and_names(hs, ns):
                    h = int(nd.inode.handle)
                    if h not in seen_h:
                        seen_h.add(h)
                        found.append(nd)
        if not found:
            self._set_status("所选衣摆层记录的骨骼在当前场景中未找到。")
            return
        if len(rows) == 1:
            lyr_name = self._layer_queue[rows[0]].get("name", "层{}".format(rows[0] + 1))
            msg = "已在视口选中「{}」的全部 {} 根骨骼（未改动当前绑定）。".format(lyr_name, len(found))
        else:
            msg = "已在视口合并选中这 {} 层的全部 {} 根骨骼（未改动当前绑定）。".format(len(rows), len(found))
        self._select_nodes_safely(found, msg)

    def _snapshot_current_layer_entry(self, name, existing_thumb=None, capture_thumb=True, existing_col_mode="shared"):
        chain_handles = []
        chain_names = []
        for ch in self.session.chains:
            hs = [int(nd.inode.handle) for nd in ch.nodes if is_valid_node(nd)]
            ns = [str(nd.name) for nd in ch.nodes if is_valid_node(nd)]
            if hs:
                chain_handles.append(hs)
                chain_names.append(ns)

        cloth_nodes = [n for n in (self._cloth_mesh_nodes or []) if is_valid_node(n)]
        if not cloth_nodes and is_valid_node(self._cloth_mesh_node):
            cloth_nodes = [self._cloth_mesh_node]

        valid_entries = self._valid_collider_entries()
        col_handles = [int(e["node"].inode.handle) for e in valid_entries]
        col_cids = {e["cid"] for e in valid_entries}
        col_entries_snap = [
            {
                "cid": e["cid"],
                "handle": int(e["node"].inode.handle),
                "name": str(e["node"].name),
                "submesh_spec": dict(e["submesh_spec"]) if isinstance(e.get("submesh_spec"), dict) else None,
                "label": str(e.get("label") or e["node"].name),
            }
            for e in valid_entries
        ]
        col_item_cfg = {k: dict(v) for k, v in self._collider_item_cfg.items() if k in col_cids}
        thumb_fn = self._capture_layer_queue_thumb(existing_thumb=existing_thumb) if capture_thumb else str(existing_thumb or "")

        cloth_handles = [int(n.inode.handle) for n in cloth_nodes]
        cached_cloth_sig = (tuple(tuple(h) for h in chain_handles), tuple(cloth_handles))
        return {
            "name": str(name),
            "chain_handles": chain_handles,
            "chain_names": chain_names,
            "follow_payload": self._current_follow_preset_payload(),
            "follow_mode": self.cmb_follow_mode.currentData() or "free",
            "manual_align": str(self.edt_manual_align_frames.text() or ""),
            "cloth_mesh_handles": cloth_handles,
            "cloth_mesh_names": [str(n.name) for n in cloth_nodes],
            "_cached_cloth_info": dict(self._cloth_mesh_info) if isinstance(self._cloth_mesh_info, dict) else None,
            "_cached_cloth_sig": cached_cloth_sig,
            "thumb_file": thumb_fn,
            "col_mode": str(existing_col_mode or "shared"),
            "collider_handles": col_handles,
            "collider_entries": col_entries_snap,
            "collider_item_cfg": col_item_cfg,
            "col_enable": bool(self.chk_col_enable.isChecked()) if ENABLE_COLLISION else False,
            "col_floor": bool(self.chk_col_floor.isChecked()) if ENABLE_COLLISION else False,
            "col_floor_z": float(self.spn_col_floor_z.value()) if ENABLE_COLLISION else 0.0,
            "col_floor_spread": bool(self.chk_col_floor_spread.isChecked()) if ENABLE_COLLISION else True,
            "col_floor_drag": float(self.sl_col_floor_drag.value()) if ENABLE_COLLISION else 0.55,
            "col_floor_layer_offset": float(self.spn_col_floor_layer_offset.value()) if ENABLE_COLLISION else 0.0,
            "col_margin": float(self.sl_col_margin.value()) if ENABLE_COLLISION else 0.50,
            "col_softness": float(self.sl_col_softness.value()) if ENABLE_COLLISION else 0.55,
            "col_friction": float(self.sl_col_friction.value()) if ENABLE_COLLISION else 0.25,
            "col_fit_rest": bool(self.chk_col_fit_rest.isChecked()) if (ENABLE_COLLISION and hasattr(self, "chk_col_fit_rest")) else True,
            "col_start_j": int(self.spn_col_start_joint.value()) if ENABLE_COLLISION else 1,
            "col_mesh_mode": (self.cmb_col_mesh_mode.currentData() or "auto") if ENABLE_COLLISION else "auto",
            "col_vbridge": bool(self.chk_chain_bridge.isChecked()) if ENABLE_COLLISION else True,
        }

    def _resolve_nodes_from_handles_and_names(self, handles, names=None):
        out = []
        names = names or []
        for idx, h in enumerate(handles or []):
            nd = None
            try:
                cand = rt.maxOps.getNodeByHandle(int(h))
                if is_valid_node(cand):
                    nd = cand
            except Exception:
                nd = None
            if nd is None and idx < len(names) and names[idx]:
                try:
                    cand = rt.getNodeByName(str(names[idx]), exact=True)
                    if is_valid_node(cand):
                        nd = cand
                except Exception:
                    nd = None
            if nd is not None:
                out.append(nd)
        return out

    def _load_layer_entry(self, lyr, re_extract_skin=True, silent=False):
        if not isinstance(lyr, dict):
            return False, "层配置无效"
        chains_resolved = []
        ch_handles = lyr.get("chain_handles") or []
        ch_names = lyr.get("chain_names") or []
        for idx, hs in enumerate(ch_handles):
            ns = ch_names[idx] if idx < len(ch_names) else []
            nds = self._resolve_nodes_from_handles_and_names(hs, ns)
            if nds:
                chains_resolved.append(nds)
        if not chains_resolved:
            return False, "层「{}」绑定的骨骼在当前场景中已失效".format(lyr.get("name", ""))

        self._bind_chains(chains_resolved)

        # 恢复跟随参数
        fp = lyr.get("follow_payload") or {}
        if fp:
            eng = str(fp.get("engine", "spring_magic"))
            self.cmb_f_engine.blockSignals(True)
            for i_e in range(self.cmb_f_engine.count()):
                if self.cmb_f_engine.itemData(i_e) == eng:
                    self.cmb_f_engine.setCurrentIndex(i_e)
                    break
            self.cmb_f_engine.blockSignals(False)
            self._sync_follow_engine_visibility()
            self.sl_sm_spring.set_value(float(fp.get("sm_spring", 0.35)), emit=False)
            self.sl_sm_xspring.set_value(float(fp.get("sm_xspring", 0.32)), emit=False)
            self.sl_sm_scale_motion.set_value(float(fp.get("sm_scale_motion", 1.0)), emit=False)
            self.sl_sm_loc_z.set_value(float(fp.get("sm_loc_z", 1.0)), emit=False)
            self.spn_sm_subs.blockSignals(True)
            self.spn_sm_subs.setValue(int(fp.get("sm_subs", 2)))
            self.spn_sm_subs.blockSignals(False)
            if hasattr(self, "cmb_stiff_profile"):
                sp_pf_l = str(fp.get("stiffness_profile", "uniform"))
                self.cmb_stiff_profile.blockSignals(True)
                for i_sp in range(self.cmb_stiff_profile.count()):
                    if self.cmb_stiff_profile.itemData(i_sp) == sp_pf_l:
                        self.cmb_stiff_profile.setCurrentIndex(i_sp)
                        break
                self.cmb_stiff_profile.blockSignals(False)
            self.sl_f_delay.set_value(float(fp.get("delay", 1.8)), emit=False)
            self.sl_f_weight.set_value(float(fp.get("weight", 0.85)), emit=False)
            self.sl_f_stiff.set_value(float(fp.get("stiff", 0.45)), emit=False)
            self.sl_f_damp.set_value(float(fp.get("damp", 0.60)), emit=False)
            self.sl_f_tip.set_value(float(fp.get("tip", 1.25)), emit=False)
            self.sl_f_grav.set_value(float(fp.get("grav", 0.0)), emit=False)
            self.sl_f_wind_str.set_value(float(fp.get("wind_str", 0.0)), emit=False)
            self.sl_f_wind_dir.set_value(float(fp.get("wind_dir", 0.0)), emit=False)
            self.sl_f_wind_gust.set_value(float(fp.get("wind_gust", 0.35)), emit=False)
            if hasattr(self, "sl_f_rel_wind"):
                self.sl_f_rel_wind.set_value(float(fp.get("rel_wind_str", 0.0)), emit=False)
            if hasattr(self, "sl_inertia_scale"):
                self.sl_inertia_scale.set_value(float(fp.get("inertia_scale", 1.0)), emit=False)
                self.sl_max_root_step.set_value(float(fp.get("max_root_step", 0.0)), emit=False)
                self.sl_max_bend_deg.set_value(float(fp.get("max_bend_deg", 0.0)), emit=False)
                self.sl_self_col_radius.set_value(float(fp.get("self_col_radius", 0.0)), emit=False)
            self.sl_f_stagger.set_value(float(fp.get("stagger", 0.0)), emit=False)
            self.spn_f_ramp.blockSignals(True)
            self.spn_f_ramp.setValue(int(round(float(fp.get("ramp", 6.0)))))
            self.spn_f_ramp.blockSignals(False)
            self.spn_f_end_ramp.blockSignals(True)
            self.spn_f_end_ramp.setValue(int(round(float(fp.get("end_ramp", 8.0)))))
            self.spn_f_end_ramp.blockSignals(False)
            self.sl_f_z_amp.set_value(float(fp.get("z_amp", 1.0)), emit=False)
            self.sl_f_z_trans.set_value(float(fp.get("z_trans", 1.0)), emit=False)
            for chk, val in (
                (self.chk_f_spring, fp.get("spring", True)),
                (self.chk_f_loop, fp.get("loop", False)),
                (self.chk_f_root, fp.get("root", False)),
            ):
                chk.blockSignals(True)
                chk.setChecked(bool(val))
                chk.blockSignals(False)

        f_mode = lyr.get("follow_mode", "free")
        self.cmb_follow_mode.blockSignals(True)
        for i_m in range(self.cmb_follow_mode.count()):
            if self.cmb_follow_mode.itemData(i_m) == f_mode:
                self.cmb_follow_mode.setCurrentIndex(i_m)
                break
        self.cmb_follow_mode.blockSignals(False)
        self._sync_align_detail_visibility()
        self.edt_manual_align_frames.blockSignals(True)
        self.edt_manual_align_frames.setText(str(lyr.get("manual_align", "")))
        self.edt_manual_align_frames.blockSignals(False)

        # v2.6.0 根治多层关碰撞 Bug：
        # 角色身体碰撞体与「启用碰撞」总开关默认随当前场景共享，载入或烘焙衣摆层时绝不清空已有身体碰撞体、绝不把「启用碰撞」关掉！
        if ENABLE_COLLISION:
            cur_valid_cols = self._valid_collider_entries()
            if not cur_valid_cols:
                # 仅当当前主面板里完全没有任何碰撞体时（例如新镜头刚载入跨镜头方案），尝试按名带入方案里记录的碰撞体
                restored_entries = []
                saved_icfg = lyr.get("collider_item_cfg") or {}
                remapped_icfg = {}
                saved_entries = lyr.get("collider_entries")
                if isinstance(saved_entries, list):
                    for se in saved_entries:
                        nds = self._resolve_nodes_from_handles_and_names([se.get("handle")], [se.get("name")])
                        if nds:
                            nd = nds[0]
                            new_h = int(nd.inode.handle)
                            old_cid = se.get("cid", se.get("handle"))
                            sub_sp = dict(se["submesh_spec"]) if isinstance(se.get("submesh_spec"), dict) else None
                            if sub_sp is not None:
                                b_nds = self._resolve_nodes_from_handles_and_names(
                                    sub_sp.get("bone_handles") or [], sub_sp.get("bone_names") or []
                                )
                                if b_nds:
                                    sub_sp["bone_handles"] = [int(bn.inode.handle) for bn in b_nds]
                                cid = str(old_cid) if isinstance(old_cid, str) else "sub_{}_{}".format(len(restored_entries) + 1, new_h)
                            else:
                                cid = new_h
                            restored_entries.append({
                                "cid": cid,
                                "node": nd,
                                "submesh_spec": sub_sp,
                                "label": str(se.get("label") or nd.name),
                            })
                            cfg_src = saved_icfg.get(old_cid)
                            if cfg_src is None and old_cid is not None:
                                cfg_src = saved_icfg.get(str(old_cid))
                            if isinstance(cfg_src, dict):
                                remapped_icfg[cid] = dict(cfg_src)
                else:
                    col_nds = self._resolve_nodes_from_handles_and_names(lyr.get("collider_handles") or [])
                    for nd in col_nds:
                        cid = int(nd.inode.handle)
                        restored_entries.append({
                            "cid": cid,
                            "node": nd,
                            "submesh_spec": None,
                            "label": str(nd.name),
                        })
                        cfg_src = saved_icfg.get(cid) or saved_icfg.get(str(cid))
                        if isinstance(cfg_src, dict):
                            remapped_icfg[cid] = dict(cfg_src)
                if restored_entries:
                    self._collider_entries = restored_entries
                    self._sync_collider_nodes_mirror()
                    self._collider_item_cfg = remapped_icfg
                    self._refresh_collider_list_ui()
                    if bool(lyr.get("col_enable", False)) and not self.chk_col_enable.isChecked():
                        self.chk_col_enable.blockSignals(True)
                        self.chk_col_enable.setChecked(True)
                        self.col_settings_box.setEnabled(True)
                        self.chk_col_enable.blockSignals(False)

            # v2.6.1 忠实还原该层存下的全部碰撞调节参数（边距/柔软/摩擦/紧贴初始/起始骨节/双链桥接/地面参数），同时绝不清空/误关主面板身体碰撞体
            if "col_margin" in lyr:
                self.sl_col_margin.set_value(float(lyr.get("col_margin", 0.50)), emit=False)
            if "col_softness" in lyr and hasattr(self, "sl_col_softness"):
                self.sl_col_softness.set_value(float(lyr.get("col_softness", 0.55)), emit=False)
            if "col_friction" in lyr:
                self.sl_col_friction.set_value(float(lyr.get("col_friction", 0.25)), emit=False)
            if "col_fit_rest" in lyr and hasattr(self, "chk_col_fit_rest"):
                self.chk_col_fit_rest.blockSignals(True)
                self.chk_col_fit_rest.setChecked(bool(lyr.get("col_fit_rest", True)))
                self.chk_col_fit_rest.blockSignals(False)
            if "col_start_j" in lyr:
                self.spn_col_start_joint.blockSignals(True)
                self.spn_col_start_joint.setValue(int(lyr.get("col_start_j", 1)))
                self.spn_col_start_joint.blockSignals(False)
            if "col_vbridge" in lyr and hasattr(self, "chk_chain_bridge"):
                self.chk_chain_bridge.blockSignals(True)
                self.chk_chain_bridge.setChecked(bool(lyr.get("col_vbridge", True)))
                self.chk_chain_bridge.blockSignals(False)
            if "col_mesh_mode" in lyr:
                cm_val = str(lyr.get("col_mesh_mode", "auto"))
                self.cmb_col_mesh_mode.blockSignals(True)
                for _i_cm in range(self.cmb_col_mesh_mode.count()):
                    if self.cmb_col_mesh_mode.itemData(_i_cm) == cm_val:
                        self.cmb_col_mesh_mode.setCurrentIndex(_i_cm)
                        break
                self.cmb_col_mesh_mode.blockSignals(False)
            if "col_floor" in lyr:
                self.chk_col_floor.blockSignals(True)
                self.chk_col_floor.setChecked(bool(lyr.get("col_floor", False)))
                self.chk_col_floor.blockSignals(False)
            if "col_floor_z" in lyr:
                self.spn_col_floor_z.blockSignals(True)
                self.spn_col_floor_z.setValue(float(lyr.get("col_floor_z", 0.0)))
                self.spn_col_floor_z.blockSignals(False)
            if "col_floor_spread" in lyr and hasattr(self, "chk_col_floor_spread"):
                self.chk_col_floor_spread.blockSignals(True)
                self.chk_col_floor_spread.setChecked(bool(lyr.get("col_floor_spread", True)))
                self.chk_col_floor_spread.blockSignals(False)
            if "col_floor_drag" in lyr and hasattr(self, "sl_col_floor_drag"):
                self.sl_col_floor_drag.set_value(float(lyr.get("col_floor_drag", 0.55)), emit=False)
            if "col_floor_layer_offset" in lyr:
                self.spn_col_floor_layer_offset.blockSignals(True)
                self.spn_col_floor_layer_offset.setValue(float(lyr.get("col_floor_layer_offset", 0.0)))
                self.spn_col_floor_layer_offset.blockSignals(False)

            # 恢复该层的蒙皮布面模型并重抽样（确保权重与当前链条对齐）
            cloth_nds = self._resolve_nodes_from_handles_and_names(
                lyr.get("cloth_mesh_handles") or [], lyr.get("cloth_mesh_names") or []
            )
            self._cloth_mesh_nodes = cloth_nds
            self._cloth_mesh_node = cloth_nds[0] if cloth_nds else None
            self._cloth_mesh_info = None
            cur_ch_sig = tuple(tuple(int(nd.inode.handle) for nd in ch.nodes if is_valid_node(nd)) for ch in self.session.chains)
            cur_cl_sig = tuple(int(nd.inode.handle) for nd in cloth_nds)
            cached_inf = lyr.get("_cached_cloth_info")
            if (
                re_extract_skin
                and cloth_nds
                and isinstance(cached_inf, dict)
                and cached_inf.get("samples")
                and lyr.get("_cached_cloth_sig") == (cur_ch_sig, cur_cl_sig)
            ):
                self._cloth_mesh_info = dict(cached_inf)
            elif re_extract_skin and cloth_nds:
                total_b = sum(len(ch.nodes) for ch in self.session.chains)
                budget = max(64, min(220, int(total_b) * 4))
                per_cap = None if len(cloth_nds) == 1 else max(32, budget // max(1, len(cloth_nds)))
                picked_infos = []
                prev_auto = self._in_auto_select
                self._in_auto_select = True
                try:
                    for cnd in cloth_nds:
                        s_mode_l = "segment_inner"
                        inf, _m = collision_solver.extract_skinned_cloth_samples(cnd, self.session, max_samples=per_cap, sample_mode=s_mode_l)
                        if inf is not None and inf.get("samples"):
                            picked_infos.append(inf)
                finally:
                    self._in_auto_select = prev_auto
                if len(picked_infos) == 1:
                    self._cloth_mesh_info = picked_infos[0]
                elif len(picked_infos) > 1:
                    all_s = []
                    for mi, inf in enumerate(picked_infos):
                        for si, smp in enumerate(inf["samples"]):
                            sc = dict(smp)
                            sc["id"] = ("skin", mi, si)
                            all_s.append(sc)
                    self._cloth_mesh_info = {
                        "node": picked_infos[0]["node"],
                        "name": "、".join(inf["name"] for inf in picked_infos[:2]),
                        "handle": picked_infos[0]["handle"],
                        "total_verts": sum(inf["total_verts"] for inf in picked_infos),
                        "matched_verts": sum(inf["matched_verts"] for inf in picked_infos),
                        "matched_bones": sum(inf["matched_bones"] for inf in picked_infos),
                        "sample_count": len(all_s),
                        "bridge_count": sum(inf["bridge_count"] for inf in picked_infos),
                        "samples": all_s,
                    }
            self._refresh_cloth_mesh_banner()

        if ENABLE_COLLISION:
            self._cached_cols_by_frame = None
            self.live._live_col_cache.clear()
            if not silent:
                self._margin_prefer_locked = False
                self._last_preferred_margin_cid = None
                self._sync_margin_visual(in_place_only=False)
                if hasattr(self, "chk_show_cloth_pts") and self.chk_show_cloth_pts.isChecked():
                    self._refresh_cloth_pts_visual()
                else:
                    collision_solver.clear_cloth_samples_preview()
        self._refresh_detected_keys_banner()
        self._sync_wind_arrow_visual()
        if not silent:
            self._set_status("已载入层「{}」（{} 条子链）。".format(lyr.get("name", ""), self.session.chain_count))
        return True, "ok"

    def on_add_layer_queue_item(self):
        if not self._ensure_session():
            return
        idx = len(self._layer_queue) + 1
        default_nm = "层{}: {}".format(idx, self._cloth_mesh_info["name"] if self._cloth_mesh_info else self.session.names[0])
        name, ok = QtWidgets.QInputDialog.getText(self, "存为衣摆层", "请输入这一层的名字（建议按由里到外命名）：", text=default_nm)
        if not ok or not str(name).strip():
            return
        entry = self._snapshot_current_layer_entry(str(name).strip())
        self._layer_queue.append(entry)
        self._refresh_layer_queue_ui(select_row=len(self._layer_queue) - 1)
        self._schedule_save_scene_cfg()
        self._set_status("已将当前 {} 条链存为多层队列第 {} 项「{}」。".format(self.session.chain_count, len(self._layer_queue), entry["name"]))

    def on_update_layer_queue_item(self):
        if not self._ensure_session():
            return
        lst_lq = self._lq_list_widget(); row = lst_lq.currentRow() if lst_lq is not None else -1
        if row < 0 or row >= len(self._layer_queue):
            self._set_status("请先在多层队列里选中要更新的层。")
            return
        old_lyr = self._layer_queue[row]
        old_nm = old_lyr.get("name", "层{}".format(row + 1))
        self._layer_queue[row] = self._snapshot_current_layer_entry(
            old_nm,
            existing_thumb=old_lyr.get("thumb_file"),
            capture_thumb=True,
            existing_col_mode=old_lyr.get("col_mode", "shared"),
        )
        self._refresh_layer_queue_ui(select_row=row)
        self._schedule_save_scene_cfg()
        self._set_status("已更新第 {} 层「{}」的链条、参数与缩略图。".format(row + 1, old_nm))

    def on_load_layer_queue_item(self):
        lst_lq = self._lq_list_widget(); row = lst_lq.currentRow() if lst_lq is not None else -1
        if row < 0 or row >= len(self._layer_queue):
            self._set_status("请先在多层队列里选中要载入的层。")
            return
        ok, msg = self._load_layer_entry(self._layer_queue[row], re_extract_skin=True, silent=False)
        if not ok:
            self._set_status(msg)

    def on_move_layer_queue_item(self, delta):
        lst_lq = self._lq_list_widget(); row = lst_lq.currentRow() if lst_lq is not None else -1
        nxt = row + int(delta)
        if row < 0 or nxt < 0 or nxt >= len(self._layer_queue):
            return
        self._layer_queue[row], self._layer_queue[nxt] = self._layer_queue[nxt], self._layer_queue[row]
        self._refresh_layer_queue_ui(select_row=nxt)
        self._schedule_save_scene_cfg()

    def on_delete_layer_queue_item(self):
        rows = self._selected_layer_queue_rows()
        if not rows:
            return
        first_row = rows[0]
        removed_names = []
        for r in sorted(rows, reverse=True):
            if 0 <= r < len(self._layer_queue):
                removed = self._layer_queue.pop(r)
                removed_names.append(str(removed.get("name", "")))
        if not removed_names:
            return
        self._refresh_layer_queue_ui(select_row=min(first_row, len(self._layer_queue) - 1))
        self._schedule_save_scene_cfg()
        if len(removed_names) == 1:
            self._set_status("已从队列移除「{}」。".format(removed_names[0]))
        else:
            self._set_status("已从队列批量移除 {} 层。".format(len(removed_names)))


    def on_jump_next_hit_frame(self):
        """在最近一次解算/烘焙发生碰撞的帧之间循环跳转（兼容整数帧与亚帧），方便逐帧检查贴合与防穿效果。"""
        raw_hits = self._last_follow_hit_frames or ()
        hits = sorted(
            {int(round(float(f))) if abs(float(f) - round(float(f))) < 1e-4 else round(float(f), 4) for f in raw_hits},
            key=lambda x: float(x),
        )
        if not hits:
            self._set_status("当前没有记录到碰撞帧（请先开启碰撞并预览或烘焙跟随）。")
            return
        cur_f = float(rt.currentTime.frame)
        next_idx = 0
        for i, hf in enumerate(hits):
            if float(hf) > cur_f + 1e-4:
                next_idx = i
                break
        else:
            next_idx = 0
        target_f = hits[next_idx]
        self._last_hit_jump_idx = next_idx
        rt.sliderTime = target_f
        rt.redrawViews()
        self._set_status("已跳至碰撞帧 F{}（共 {} 处碰撞帧，当前第 {}/{} 处）。".format(target_f, len(hits), next_idx + 1, len(hits)))

    def _serialize_layer_queue_for_disk(self):
        out = []
        for lyr in self._layer_queue:
            d = {}
            for k, v in lyr.items():
                if k in ("_cached_cloth_info", "_cached_cloth_sig"):
                    continue
                if k == "collider_item_cfg" and isinstance(v, dict):
                    d[k] = {str(ck): dict(cv) for ck, cv in v.items() if isinstance(cv, dict)}
                else:
                    d[k] = v
            out.append(d)
        return out

    def _rebuild_layer_queue_plans_combo(self, select_name=None):
        cmb = self._lq_plans_combo()
        if cmb is None:
            return
        cmb.blockSignals(True)
        cmb.clear()
        names = sorted(self._layer_queue_plans.keys())
        if not names:
            cmb.addItem("（暂无已存方案）", "")
        else:
            for nm in names:
                cnt = len(self._layer_queue_plans.get(nm) or [])
                cmb.addItem("{} ({}层)".format(nm, cnt), nm)
            if select_name:
                for i in range(cmb.count()):
                    if cmb.itemData(i) == select_name:
                        cmb.setCurrentIndex(i)
                        break
        cmb.blockSignals(False)

    def on_save_layer_queue_plan(self):
        if not self._layer_queue:
            self._set_status("多层队列为空：请先添加至少一层再存为角色方案。")
            return
        cmb = self._lq_plans_combo()
        cur_nm = cmb.currentData() if cmb is not None else ""
        default_nm = cur_nm if cur_nm else "角色衣摆方案"
        name, ok = QtWidgets.QInputDialog.getText(self, "保存多层衣摆方案", "输入方案名（如角色名，跨镜头可复用）：", text=default_nm)
        if not ok or not str(name).strip():
            return
        plan_nm = str(name).strip()
        self._layer_queue_plans[plan_nm] = self._serialize_layer_queue_for_disk()
        _save_layer_queue_plans_to_docs(self._layer_queue_plans)
        self._rebuild_layer_queue_plans_combo(select_name=plan_nm)
        self._set_status("已保存多层方案「{}」（共 {} 层，已写入文档目录跨镜头复用）。".format(plan_nm, len(self._layer_queue)))

    def on_load_layer_queue_plan(self):
        cmb = self._lq_plans_combo()
        plan_nm = cmb.currentData() if cmb is not None else ""
        if not plan_nm or plan_nm not in self._layer_queue_plans:
            self._set_status("请先选择一个已保存的多层衣摆方案。")
            return
        raw_list = self._layer_queue_plans.get(plan_nm) or []
        self._layer_queue = [dict(it) for it in raw_list if isinstance(it, dict)]
        self._refresh_layer_queue_ui(select_row=(0 if self._layer_queue else None))
        self._set_status("已载入多层方案「{}」（共 {} 层，点「由里到外一键烘焙」或双击某层即可使用）。".format(plan_nm, len(self._layer_queue)))

    def on_delete_layer_queue_plan(self):
        cmb = self._lq_plans_combo()
        plan_nm = cmb.currentData() if cmb is not None else ""
        if not plan_nm or plan_nm not in self._layer_queue_plans:
            self._set_status("当前没有可删除的多层方案。")
            return
        self._layer_queue_plans.pop(plan_nm, None)
        _save_layer_queue_plans_to_docs(self._layer_queue_plans)
        self._rebuild_layer_queue_plans_combo()
        self._set_status("已删除多层方案「{}」。".format(plan_nm))

    def on_bake_layer_queue(self):
        """按队列顺序从里到外依次烘焙所有衣摆层；共享当前身体碰撞体与总开关，外层自动把刚烘好的里层蒙皮模型当作精确单面片碰撞体。"""
        if not self._layer_queue:
            self._set_status("多层队列为空：请先按由里到外顺序把各层「存为新层」。")
            return
        start_f, end_f = self.spn_start.value(), self.spn_end.value()
        if end_f <= start_f:
            self._set_status("烘焙区间的结束帧必须大于开始帧。")
            return

        self.stop_live_preview_safe(clear_base_cache=True, restore_initial_pose=False)
        bake_step = self._current_bake_step()
        frames = build_bake_frame_list(start_f, end_f, step=bake_step)
        auto_prev = self._lq_auto_prev_checked()
        _all_lq_nodes = []
        _seen_lq_h = set()
        for _lyr_i in self._layer_queue:
            _hs_l = _lyr_i.get("chain_handles") or []
            _ns_l = _lyr_i.get("chain_names") or []
            for _ci, _hs in enumerate(_hs_l):
                _ns = _ns_l[_ci] if _ci < len(_ns_l) else []
                for _nd in self._resolve_nodes_from_handles_and_names(_hs, _ns):
                    _h = int(_nd.inode.handle)
                    if _h not in _seen_lq_h:
                        _seen_lq_h.add(_h)
                        _all_lq_nodes.append(_nd)
        if not self._confirm_anim_layer_before_write(
            "多层烘焙 ({}层)".format(len(self._layer_queue)), target_nodes=(_all_lq_nodes if _all_lq_nodes else None)
        ):
            return

        # 记住烘焙前的主面板碰撞全部参数、总开关与循环/对齐状态，保证逐层忠实还原各层参数、烘焙结束后主面板状态 100% 完好
        orig_col_en = bool(self.chk_col_enable.isChecked()) if ENABLE_COLLISION else False
        orig_follow_ui = {
            "loop": bool(self.chk_f_loop.isChecked()) if hasattr(self, "chk_f_loop") else False,
            "follow_mode": self.cmb_follow_mode.currentData() if hasattr(self, "cmb_follow_mode") else "free",
            "manual_align": str(self.edt_manual_align_frames.text() or "") if hasattr(self, "edt_manual_align_frames") else "",
            "ramp": int(self.spn_f_ramp.value()) if hasattr(self, "spn_f_ramp") else 6,
            "end_ramp": int(self.spn_f_end_ramp.value()) if hasattr(self, "spn_f_end_ramp") else 8,
        }
        loop_ovr = self._lq_loop_override_value()
        align_ovr = self._lq_align_override_value()
        orig_col_ui = {}
        if ENABLE_COLLISION:
            orig_col_ui = {
                "margin": float(self.sl_col_margin.value()),
                "softness": float(self.sl_col_softness.value()) if hasattr(self, "sl_col_softness") else 0.55,
                "friction": float(self.sl_col_friction.value()),
                "fit_rest": bool(self.chk_col_fit_rest.isChecked()) if hasattr(self, "chk_col_fit_rest") else True,
                "start_j": int(self.spn_col_start_joint.value()),
                "vbridge": bool(self.chk_chain_bridge.isChecked()) if hasattr(self, "chk_chain_bridge") else True,
                "mesh_mode": self.cmb_col_mesh_mode.currentData() or "auto",
                "floor": bool(self.chk_col_floor.isChecked()),
                "floor_z": float(self.spn_col_floor_z.value()),
                "floor_spread": bool(self.chk_col_floor_spread.isChecked()) if hasattr(self, "chk_col_floor_spread") else True,
                "floor_drag": float(self.sl_col_floor_drag.value()) if hasattr(self, "sl_col_floor_drag") else 0.55,
                "floor_off": float(self.spn_col_floor_layer_offset.value()),
            }
        raw_layer_gap = self._lq_layer_gap_value()

        lq_before_state = self._capture_plugin_state(
            include_scene=True, custom_nodes=(_all_lq_nodes if _all_lq_nodes else None), frame_range=(start_f, end_f)
        )
        prev_layers_info = []
        lq_skin_table_cache = {}
        # 烘焙任何一层之前，先在一致的原始 F0 姿态下采集各层骨骼坐标与候选蒙皮网顶点：
        # 防止先烘好的里层在 F0 被腿踢出跨过未烘外层后，欺骗双面内衬净化算法选错内/外皮！
        prebake_layer_pts_f0 = {}
        prebake_mesh_verts_f0 = {}
        if auto_prev and len(self._layer_queue) >= 2 and frames:
            try:
                with pymxs.attime(frames[0]):
                    for _li_p, _lyr_p in enumerate(self._layer_queue):
                        _pts_p = []
                        _hs_p = _lyr_p.get("chain_handles") or []
                        _ns_p = _lyr_p.get("chain_names") or []
                        for _ci_p, _h_list in enumerate(_hs_p):
                            _n_list = _ns_p[_ci_p] if _ci_p < len(_ns_p) else []
                            for _nd_p in self._resolve_nodes_from_handles_and_names(_h_list, _n_list):
                                _p4 = _nd_p.transform.row4
                                _pts_p.append((float(_p4.x), float(_p4.y), float(_p4.z)))
                        prebake_layer_pts_f0[_li_p] = _pts_p
                    _cand_skin_nodes = []
                    _seen_sh = set()
                    for _lyr_p in self._layer_queue[:-1]:
                        for _cm_nd in self._resolve_nodes_from_handles_and_names(
                            _lyr_p.get("cloth_mesh_handles") or [], _lyr_p.get("cloth_mesh_names") or []
                        ):
                            _mh_p = int(_cm_nd.inode.handle)
                            if _mh_p not in _seen_sh:
                                _seen_sh.add(_mh_p)
                                _cand_skin_nodes.append(_cm_nd)
                    if _all_lq_nodes and collision_solver._ensure_mxs_mesh_helpers():
                        _auto_m = rt.g_pd_find_skin_meshes_for_bones(
                            rt.Array(*(int(_n.inode.handle) for _n in _all_lq_nodes))
                        )
                        for _cm_nd in (list(_auto_m) if _auto_m is not None else ()):
                            if is_valid_node(_cm_nd):
                                _mh_p = int(_cm_nd.inode.handle)
                                if _mh_p not in _seen_sh:
                                    _seen_sh.add(_mh_p)
                                    _cand_skin_nodes.append(_cm_nd)
                    for _cm_nd in _cand_skin_nodes:
                        _snap_r = rt.g_pd_snapshot_submesh_verts(_cm_nd, rt.Array(), 0)
                        if _snap_r is not None and len(_snap_r) >= 3:
                            _s_nv = int(_snap_r[0])
                            _s_flat = list(_snap_r[2])
                            if _s_nv >= 3 and len(_s_flat) >= _s_nv * 3:
                                prebake_mesh_verts_f0[int(_cm_nd.inode.handle)] = (
                                    _s_nv,
                                    [
                                        (float(_s_flat[k]), float(_s_flat[k + 1]), float(_s_flat[k + 2]))
                                        for k in range(0, _s_nv * 3, 3)
                                    ],
                                )
            except Exception:
                pass
        t_all = time.monotonic()
        baked_count = 0
        total_stripped_back = 0

        try:
            for idx, lyr in enumerate(self._layer_queue):
                lyr_name = lyr.get("name", "层{}".format(idx + 1))
                lyr_skip_col = (str(lyr.get("col_mode", "shared")) == "disabled")
                ok_load, msg_load = self._load_layer_entry(lyr, re_extract_skin=True, silent=True)
                if not ok_load:
                    self._set_status("队列中断（第 {} 层）：{}".format(idx + 1, msg_load))
                    return

                # 应用多层队列镜头级覆盖（无缝循环 / 对齐模式），绝不污染已保存的层配置与烘焙后主面板设置
                if loop_ovr in ("on", "off") and hasattr(self, "chk_f_loop"):
                    self.chk_f_loop.blockSignals(True)
                    self.chk_f_loop.setChecked(loop_ovr == "on")
                    self.chk_f_loop.blockSignals(False)
                if align_ovr in ("free", "guide_keys", "pin_ends") and hasattr(self, "cmb_follow_mode"):
                    self.cmb_follow_mode.blockSignals(True)
                    for _i_fm in range(self.cmb_follow_mode.count()):
                        if self.cmb_follow_mode.itemData(_i_fm) == align_ovr:
                            self.cmb_follow_mode.setCurrentIndex(_i_fm)
                            break
                    self.cmb_follow_mode.blockSignals(False)
                    self._sync_align_detail_visibility()
                if loop_ovr != "layer" or align_ovr != "layer":
                    self._refresh_detected_keys_banner()

                self._set_status("多层烘焙 ({}/{})：正在解算「{}」...".format(idx + 1, len(self._layer_queue), lyr_name))
                QtWidgets.QApplication.processEvents()

                layer_before_snap = self._capture_scene_chain_snapshot(single_frame_only=False)

                _muted_al = anim_layer_manager.mute_work_layers_for_base_sampling(self.session.all_nodes)
                try:
                    bindings = self.session.sample_range_bindings(start_f, end_f, step=bake_step)
                finally:
                    anim_layer_manager.unmute_layers(_muted_al)

                own_skins = [n for n in (self._cloth_mesh_nodes or []) if is_valid_node(n)]
                if not own_skins and is_valid_node(self._cloth_mesh_node):
                    own_skins = [self._cloth_mesh_node]
                if not own_skins and auto_prev:
                    try:
                        own_skins = collision_solver.auto_find_skin_meshes_for_session(self.session)
                    except Exception:
                        own_skins = []
                own_skin_handles = {int(n.inode.handle) for n in own_skins if is_valid_node(n)}

                extra_cols = []
                extra_modes = {}
                extra_prebaked = None
                inv_handles = []
                if (not lyr_skip_col) and auto_prev and prev_layers_info:
                    # 采集当前外层首帧全部骨骼关节世界坐标与平均骨长（供双面内衬净化定向 + 米制比例自适配）
                    outer_ref_pts = []
                    seg_lens_f0 = []
                    b_f0_list = bindings.get(frames[0]) or []
                    for b_c in b_f0_list:
                        for pt_j in (b_c.get("positions") or ()):
                            outer_ref_pts.append(pt_j)
                        for lj in (b_c.get("lengths") or ()):
                            if float(lj) > 1e-4:
                                seg_lens_f0.append(float(lj))
                    avg_seg_l = (sum(seg_lens_f0) / float(len(seg_lens_f0))) if seg_lens_f0 else 10.0
                    # 米制小比例角色自动防爆护栏：若默认层间间距远超单节骨长比例，自动按骨长限幅
                    eff_layer_gap = min(raw_layer_gap, max(0.002, avg_seg_l * 0.18)) if avg_seg_l < 1.0 else raw_layer_gap
                    outer_bone_handles = [int(nd.inode.handle) for nd in self.session.all_nodes if is_valid_node(nd)]
                    layer_com_xy = None
                    try:
                        layer_com_xy = collision_solver.find_character_com_xy(self.session)
                    except Exception:
                        layer_com_xy = None

                    cloth_repel_cfg = {
                        "repel_enabled": False,
                        "repel_strength": 0.0,
                        "margin_offset": 0.0,
                        "margin_override": True,
                        "margin_value": eff_layer_gap,
                        "inverted": False,
                        "is_cloth_layer": True,
                    }
                    cloth_filter_cfg_base = {
                        "outer_ref_points": prebake_layer_pts_f0.get(idx) or outer_ref_pts,
                        "com_xy": layer_com_xy,
                    }

                    seen_full_ex = set()
                    for p_idx, pinfo in enumerate(prev_layers_info):
                        p_skins = [n for n in pinfo.get("skins", []) if is_valid_node(n)]
                        p_bones = [n for n in pinfo.get("bones", []) if is_valid_node(n)]
                        p_chains = pinfo.get("chains") or []
                        shared_skins = []
                        layer_added_any = False
                        for pnd in p_skins:
                            ph = int(pnd.inode.handle)
                            if ph not in own_skin_handles:
                                if ph not in seen_full_ex:
                                    seen_full_ex.add(ph)
                                    full_cid = "lq_full_{}_{}".format(p_idx, ph)
                                    f_cfg_full = dict(cloth_filter_cfg_base)
                                    _pv_f = prebake_mesh_verts_f0.get(ph)
                                    if _pv_f is not None:
                                        f_cfg_full["ref_verts"] = _pv_f[1]
                                    extra_cols.append({
                                        "cid": full_cid,
                                        "node": pnd,
                                        "submesh_spec": None,
                                        "label": str(pnd.name),
                                        "repel_cfg": dict(cloth_repel_cfg),
                                        "is_cloth_layer": True,
                                        "cloth_layer_filter": f_cfg_full,
                                        "smooth_normals_iters": 2,
                                    })
                                    extra_modes[full_cid] = "surface"
                                    inv_handles.append(full_cid)
                                    layer_added_any = True
                            else:
                                shared_skins.append(pnd)
                        if shared_skins and p_bones:
                            shared_h_set = {int(n.inode.handle) for n in shared_skins}
                            try:
                                prev_auto = self._in_auto_select
                                self._in_auto_select = True
                                try:
                                    sub_list, _m = collision_solver.extract_bone_driven_submeshes(
                                        p_bones,
                                        exclude_handles=None,
                                        weight_thresh=0.35,
                                        exclude_bone_handles=outer_bone_handles,
                                        min_face_verts=2,
                                        only_mesh_nodes=shared_skins,
                                        skin_table_cache=lq_skin_table_cache,
                                    )
                                finally:
                                    self._in_auto_select = prev_auto
                                for s_it in sub_list:
                                    mnd_s = s_it.get("node")
                                    sp_s = s_it.get("submesh_spec")
                                    if is_valid_node(mnd_s) and sp_s is not None and int(mnd_s.inode.handle) in shared_h_set:
                                        sub_cid = "lq_sub_{}_{}".format(p_idx, int(mnd_s.inode.handle))
                                        f_cfg_sub = dict(cloth_filter_cfg_base)
                                        _pv_s = prebake_mesh_verts_f0.get(int(mnd_s.inode.handle))
                                        if _pv_s is not None and _pv_s[0] == int(sp_s.get("orig_nv", 0)):
                                            _v_all = _pv_s[1]
                                            f_cfg_sub["ref_verts"] = [
                                                _v_all[vi - 1] if 1 <= vi <= _pv_s[0] else _v_all[0]
                                                for vi in sp_s["vert_indices"]
                                            ]
                                        extra_cols.append({
                                            "cid": sub_cid,
                                            "node": mnd_s,
                                            "submesh_spec": sp_s,
                                            "label": s_it.get("label") or str(mnd_s.name),
                                            "repel_cfg": dict(cloth_repel_cfg),
                                            "is_cloth_layer": True,
                                            "cloth_layer_filter": f_cfg_sub,
                                            "smooth_normals_iters": 2,
                                        })
                                        extra_modes[sub_cid] = "surface"
                                        inv_handles.append(sub_cid)
                                        layer_added_any = True
                            except Exception:
                                pass
                        # 无 Skin 蒙皮里层兜底：按已烘好的里层骨骼链自动生成临时虚拟胶囊碰撞体防穿插
                        if (not layer_added_any) and p_chains:
                            try:
                                b_caps = collision_solver.build_bone_chain_proxy_colliders_over_range(
                                    p_chains, frames, cid_prefix="lq_bcap_{}".format(p_idx), layer_gap=eff_layer_gap
                                )
                                if b_caps and any(b_caps.values()):
                                    if extra_prebaked is None:
                                        extra_prebaked = {fv: [] for fv in frames}
                                    for fv in frames:
                                        if b_caps.get(fv):
                                            extra_prebaked[fv].extend(b_caps[fv])
                            except Exception:
                                pass
                    if inv_handles:
                        self._invalidate_collider_cache(inv_handles)

                solved_by_frame, f_params, _, _ = self._solve_follow_all_chains(
                    frames,
                    bindings,
                    use_rmgi=False,
                    live_preview=False,
                    extra_colliders=extra_cols,
                    extra_mesh_modes=extra_modes,
                    force_disable_collision=lyr_skip_col,
                    extra_prebaked_cols_by_frame=extra_prebaked,
                )

                # 统计被自动净化的双面内衬面数（供状态栏直观反馈）
                if isinstance(self._cached_cols_by_frame, dict) and frames:
                    for _c_dbg in (self._cached_cols_by_frame.get(frames[0]) or ()):
                        if isinstance(_c_dbg, dict) and _c_dbg.get("is_cloth_layer"):
                            _dp = _c_dbg.get("_decimate_plan")
                            if isinstance(_dp, dict):
                                total_stripped_back += int(_dp.get("stripped_back_cnt", 0))

                aborted, _ko, _nw, _nt, _el = self._execute_fast_bake_loop(
                    title="多层烘焙 ({}/{}) {}".format(idx + 1, len(self._layer_queue), lyr_name),
                    undo_label="PiaoDai Cascade Bake {}".format(lyr_name),
                    all_frames=frames,
                    solved_by_frame=solved_by_frame,
                    bindings=bindings,
                    drive_unparented_pos=False,
                    in_world_frames=True,
                    include_root=bool(f_params.get("affect_root", False)),
                    anchor_frames=f_params.get("mid_key_frames"),
                    subs_step=1,
                    collision_hit_frames=self._last_follow_hit_frames,
                )
                if aborted:
                    self._restore_scene_chain_snapshot(layer_before_snap)
                    rt.redrawViews()
                    self._set_status("已长按 ESC 中断多层烘焙，已还原第 {} 层并保留前 {} 层结果。".format(idx + 1, baked_count))
                    return

                if bool(f_params.get("loop_mode", False)):
                    try:
                        anim_layer_manager.smooth_loop_tangents(self.session.all_nodes, start_f, end_f)
                    except Exception:
                        pass
                baked_count += 1
                prev_layers_info.append({
                    "skins": list(own_skins),
                    "bones": list(self.session.all_nodes),
                    "chains": [[nd for nd in ch.nodes if is_valid_node(nd)] for ch in self.session.chains],
                })
        finally:
            if hasattr(self, "chk_f_loop"):
                self.chk_f_loop.blockSignals(True)
                self.chk_f_loop.setChecked(bool(orig_follow_ui["loop"]))
                self.chk_f_loop.blockSignals(False)
            if hasattr(self, "cmb_follow_mode"):
                self.cmb_follow_mode.blockSignals(True)
                for _i_fm in range(self.cmb_follow_mode.count()):
                    if self.cmb_follow_mode.itemData(_i_fm) == orig_follow_ui["follow_mode"]:
                        self.cmb_follow_mode.setCurrentIndex(_i_fm)
                        break
                self.cmb_follow_mode.blockSignals(False)
                self._sync_align_detail_visibility()
            if hasattr(self, "edt_manual_align_frames"):
                self.edt_manual_align_frames.blockSignals(True)
                self.edt_manual_align_frames.setText(orig_follow_ui["manual_align"])
                self.edt_manual_align_frames.blockSignals(False)
            if hasattr(self, "spn_f_ramp"):
                self.spn_f_ramp.blockSignals(True)
                self.spn_f_ramp.setValue(int(orig_follow_ui["ramp"]))
                self.spn_f_ramp.blockSignals(False)
            if hasattr(self, "spn_f_end_ramp"):
                self.spn_f_end_ramp.blockSignals(True)
                self.spn_f_end_ramp.setValue(int(orig_follow_ui["end_ramp"]))
                self.spn_f_end_ramp.blockSignals(False)
            self._refresh_detected_keys_banner()
            if ENABLE_COLLISION:
                self.chk_col_enable.blockSignals(True)
                self.chk_col_enable.setChecked(orig_col_en)
                self.col_settings_box.setEnabled(orig_col_en)
                self.chk_col_enable.blockSignals(False)
                if orig_col_ui:
                    self.sl_col_margin.set_value(orig_col_ui["margin"], emit=False)
                    if hasattr(self, "sl_col_softness"):
                        self.sl_col_softness.set_value(orig_col_ui["softness"], emit=False)
                    self.sl_col_friction.set_value(orig_col_ui["friction"], emit=False)
                    if hasattr(self, "chk_col_fit_rest"):
                        self.chk_col_fit_rest.blockSignals(True)
                        self.chk_col_fit_rest.setChecked(orig_col_ui["fit_rest"])
                        self.chk_col_fit_rest.blockSignals(False)
                    self.spn_col_start_joint.blockSignals(True)
                    self.spn_col_start_joint.setValue(orig_col_ui["start_j"])
                    self.spn_col_start_joint.blockSignals(False)
                    if hasattr(self, "chk_chain_bridge"):
                        self.chk_chain_bridge.blockSignals(True)
                        self.chk_chain_bridge.setChecked(orig_col_ui["vbridge"])
                        self.chk_chain_bridge.blockSignals(False)
                    self.cmb_col_mesh_mode.blockSignals(True)
                    for _i_cm in range(self.cmb_col_mesh_mode.count()):
                        if self.cmb_col_mesh_mode.itemData(_i_cm) == orig_col_ui["mesh_mode"]:
                            self.cmb_col_mesh_mode.setCurrentIndex(_i_cm)
                            break
                    self.cmb_col_mesh_mode.blockSignals(False)
                    self.chk_col_floor.blockSignals(True)
                    self.chk_col_floor.setChecked(orig_col_ui["floor"])
                    self.chk_col_floor.blockSignals(False)
                    self.spn_col_floor_z.blockSignals(True)
                    self.spn_col_floor_z.setValue(orig_col_ui["floor_z"])
                    self.spn_col_floor_z.blockSignals(False)
                    if hasattr(self, "chk_col_floor_spread"):
                        self.chk_col_floor_spread.blockSignals(True)
                        self.chk_col_floor_spread.setChecked(orig_col_ui["floor_spread"])
                        self.chk_col_floor_spread.blockSignals(False)
                    if hasattr(self, "sl_col_floor_drag"):
                        self.sl_col_floor_drag.set_value(orig_col_ui["floor_drag"], emit=False)
                    self.spn_col_floor_layer_offset.blockSignals(True)
                    self.spn_col_floor_layer_offset.setValue(orig_col_ui["floor_off"])
                    self.spn_col_floor_layer_offset.blockSignals(False)
                self._sync_margin_visual(in_place_only=False)
            self._sync_wind_arrow_visual()

        rt.redrawViews()
        if baked_count > 0:
            self._record_history_step(
                "多层衣摆烘焙 ({}层)".format(baked_count),
                before_state=lq_before_state,
                include_scene=True,
                custom_nodes=(_all_lq_nodes if _all_lq_nodes else None),
                frame_range=(start_f, end_f),
            )
        strip_tag = " · 已自动净化 {} 个双面内衬面".format(total_stripped_back) if total_stripped_back > 0 else ""
        self._set_status(
            "已由里到外一键完成 {} 层烘焙（F{}~F{}，层间间距 {:.2f}{}，总耗时 {:.2f}s）。".format(
                baked_count, start_f, end_f, raw_layer_gap, strip_tag, time.monotonic() - t_all
            )
        )

    def _stop_all_timers(self):
        for t_attr in (
            "_live_recompute_timer",
            "_full_recompute_timer",
            "_margin_follow_timer",
            "_sel_margin_sync_timer",
            "_idle_physics_timer",
            "_shape_drag_apply_timer",
            "_margin_recompute_timer",
            "_prefs_save_timer",
        ):
            t_obj = getattr(self, t_attr, None)
            if t_obj is not None:
                try:
                    t_obj.stop()
                except Exception:
                    pass

    def closeEvent(self, event):
        if self.session is not None or self._collider_entries or self._layer_queue:
            self._pending_save_scene = True
        for _step in (
            self._flush_pending_saves,
            self._save_theme_cfg_now,
            self._stop_all_timers,
            self._unregister_margin_time_cb,
            self._unregister_selection_cb,
            self._unregister_scene_anim_layer_cb,
            self._unregister_visual_safety_cb,
            self._clear_wind_arrow_visual,
        ):
            try:
                _step()
            except Exception:
                pass
        try:
            from . import layer_queue_dialog as _lq_mod
            _lq_dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None) or getattr(self, "_layer_queue_dlg", None)
            if _lq_dlg is not None:
                _lq_dlg.main_win = None
        except Exception:
            pass
        self._layer_queue_dlg = None
        try:
            from . import anim_library as _al_mod
            if getattr(_al_mod, "_ACTIVE_ANIM_LIB", None) is not None:
                _al_mod._ACTIVE_ANIM_LIB.main_win = None
        except Exception:
            pass
        self._anim_lib_dlg = None
        try:
            self.stop_live_preview_safe(clear_base_cache=True, keep_wind_arrow=False)
        except Exception:
            pass
        if ENABLE_COLLISION:
            try:
                collision_solver.clear_margin_visualization()
            except Exception:
                pass
            try:
                collision_solver.clear_cloth_samples_preview()
            except Exception:
                pass
        global _ACTIVE_WINDOW
        if _ACTIVE_WINDOW is self:
            _ACTIVE_WINDOW = None
        super().closeEvent(event)


def show_window():
    global _ACTIVE_WINDOW
    try:
        if _ACTIVE_WINDOW is not None:
            _ACTIVE_WINDOW.close()
    except Exception:
        pass
    _ACTIVE_WINDOW = PiaoDaiMaxWindow()
    try:
        from . import anim_library as _al_mod
        _al_dlg = getattr(_al_mod, "_ACTIVE_ANIM_LIB", None)
        if _al_dlg is not None:
            _al_dlg.main_win = _ACTIVE_WINDOW
            _al_dlg.setStyleSheet(_ACTIVE_WINDOW.styleSheet())
            _ACTIVE_WINDOW._anim_lib_dlg = _al_dlg
    except Exception:
        pass
    try:
        from . import layer_queue_dialog as _lq_mod
        _lq_dlg = getattr(_lq_mod, "_ACTIVE_LAYER_QUEUE", None)
        if _lq_dlg is not None:
            _lq_dlg.main_win = _ACTIVE_WINDOW
            _lq_dlg.setStyleSheet(_ACTIVE_WINDOW.styleSheet())
            _ACTIVE_WINDOW._layer_queue_dlg = _lq_dlg
            _lq_dlg.refresh_ui()
    except Exception:
        pass
    _ACTIVE_WINDOW.show()
    _ACTIVE_WINDOW.raise_()
    _ACTIVE_WINDOW.activateWindow()
    return _ACTIVE_WINDOW
