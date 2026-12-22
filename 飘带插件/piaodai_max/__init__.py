# -*- coding: utf-8 -*-
"""飘带插件 (3ds Max 2022–2027) v2.6.3 (C++17 极速核 + 模块化零读盘引擎 + 原子落盘 + 柔顺锚点循环共存 + AI娘立绘主题)"""

__version__ = "2.6.3"
__edition__ = "C++17 极速核版"
__title__ = "飘带插件"
ENABLE_COLLISION = True


def show():
    from .main_window import show_window
    return show_window()


def show_anim_library():
    from .anim_library import show_anim_library as _show_lib
    return _show_lib(None)
