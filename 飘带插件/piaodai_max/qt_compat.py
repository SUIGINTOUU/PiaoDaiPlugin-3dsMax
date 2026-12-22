# -*- coding: utf-8 -*-
"""PySide2 (3ds Max 2022-2024) / PySide6 (3ds Max 2025+) 统一兼容层。"""

try:
    from PySide2 import QtCore, QtGui, QtWidgets
    PYSIDE_VERSION = 2
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets
    PYSIDE_VERSION = 6


def get_max_main_window():
    """获取 3ds Max 主窗口作为 QWidget 父窗口。"""
    try:
        import qtmax
        return qtmax.GetQMaxMainWindow()
    except Exception:
        pass
    app = QtWidgets.QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if widget.objectName() == "QmaxApplicationWindow":
                return widget
    return None


def exec_dialog(dialog):
    return dialog.exec_() if hasattr(dialog, "exec_") else dialog.exec()


def exec_menu(menu, pos=None):
    fn = menu.exec_ if hasattr(menu, "exec_") else menu.exec
    return fn() if pos is None else fn(pos)
