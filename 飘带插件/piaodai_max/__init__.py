# -*- coding: utf-8 -*-
"""飘带插件 (3ds Max 2022–2027) v2.6.4 (极简工业风 UI + C++17 极速核 + 零读盘引擎 + 原子落盘)"""

__version__ = "2.6.4"
__edition__ = "C++17 极速核版"
__title__ = "飘带插件"
ENABLE_COLLISION = True


def show():
    from .main_window import show_window
    return show_window()


def show_anim_library():
    from .anim_library import show_anim_library as _show_lib
    return _show_lib(None)
