# -*- coding: utf-8 -*-
"""统一的二级窗口外壳 + QMessageBox 兼容层（v2.0.4.3）。

主窗口是无边框沉浸式顶栏，但二级窗口原来还是「系统标题栏 + 白底」：
深色主题下割裂，浅色下也会闪一片白。这里提供两样东西：

* ``DialogShell``：无边框 + 自绘顶栏（标题 + 关闭），复用 QSS 里
  既有的 ``#immersiveDlg`` / ``#dlgHead`` / ``#dlgBody`` 规则，
  走和主窗口同一套设计令牌；可拖动、Esc 关闭。
* ``QMessageBox``：签名与 Qt 版一致的兼容对象。业务代码里
  ``QMessageBox.warning(...)`` / ``if ret != QMessageBox.Yes`` 都不用改，
  只是弹出来的框换成统一的沉浸式外壳。

注意：本模块不能 import qt_ui / ui_pages（会成环），只依赖 qt_style 与 ui_titlebar。
"""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox as _QtMB, QPushButton,
    QVBoxLayout, QWidget,
)

from ui_titlebar import _WinButton, apply_window_chrome

HEAD_HEIGHT = 44


class DialogShell(QDialog):
    """无边框对话框外壳：顶栏可拖，Esc / 右上角关闭。"""

    def __init__(self, parent=None, title: str = "", dark: bool = False,
                 size=None, minimum=None):
        super().__init__(parent)
        self._dark = bool(dark)
        self._drag_from = None
        self.setObjectName("immersiveDlg")
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setModal(True)
        if title:
            self.setWindowTitle(title)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- 自绘顶栏（与主窗口同款：左侧标题、右侧关闭） ----
        self.head = QWidget()
        self.head.setObjectName("dlgHead")
        self.head.setFixedHeight(HEAD_HEIGHT)
        head_lay = QHBoxLayout(self.head)
        head_lay.setContentsMargins(16, 0, 6, 0)
        head_lay.setSpacing(8)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("dlgTitle")
        head_lay.addWidget(self.title_label)
        head_lay.addStretch()
        # 和主窗口标题栏完全同款：Segoe Fluent 字形 + 悬停红底（v2.0.4.4）
        self.close_btn = _WinButton("winClose", "关闭", role="close")
        self.close_btn.set_active(True)
        self.close_btn.set_dark(bool(dark))
        self.close_btn.clicked.connect(self.reject)
        head_lay.addWidget(self.close_btn, 0, Qt.AlignVCenter)
        outer.addWidget(self.head)
        self.head.installEventFilter(self)

        # ---- 内容区 ----
        self.body_host = QWidget()
        self.body_host.setObjectName("dlgBody")
        self.body = QVBoxLayout(self.body_host)
        self.body.setContentsMargins(18, 4, 18, 16)
        self.body.setSpacing(10)
        outer.addWidget(self.body_host, 1)

        if minimum:
            self.setMinimumSize(*minimum)
        if size:
            self.resize(*size)

    # ---- 顶栏拖动 ----
    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.head:
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.LeftButton:
                self._drag_from = (event.globalPosition().toPoint()
                                   - self.frameGeometry().topLeft())
                return True
            if (etype == QEvent.Type.MouseMove and self._drag_from is not None
                    and event.buttons() & Qt.LeftButton):
                self.move(event.globalPosition().toPoint() - self._drag_from)
                return True
            if etype == QEvent.Type.MouseButtonRelease:
                self._drag_from = None
                return False
        return super().eventFilter(obj, event)

    # ---- 无边框窗口的圆角交给 DWM ----
    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        try:
            apply_window_chrome(self, dark=self._dark)
        except Exception:
            pass


class _MsgBox(DialogShell):
    """提示框本体：一句话 + 一到两个按钮。"""

    def __init__(self, parent, title: str, text: str, buttons, default,
                 dark: bool = False, danger: bool = False):
        super().__init__(parent, title, dark=dark, minimum=(360, 0))
        self._clicked = default
        self._dark = bool(dark)

        label = QLabel(text)
        label.setObjectName("body")
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.body.addWidget(label, 1)
        self.body.addSpacing(6)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addStretch()
        default_name = _label_of(default)
        order = [_QtMB.Ok, _QtMB.Yes, _QtMB.No, _QtMB.Cancel, _QtMB.Close]
        for flag in order:
            if not (buttons & flag):
                continue
            btn = QPushButton(_label_of(flag))
            if _label_of(flag) == default_name:
                # 破坏性确认（删除 / 重置）用红底，普通提示用主色
                btn.setObjectName("dangerSolid" if danger else "primary")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, f=flag: self._finish(f))
            row.addWidget(btn)
        self.body.addLayout(row)

    def _finish(self, flag):
        self._clicked = flag
        self.accept()

    def result_value(self):
        return self._clicked


_BTN_NAMES = {
    _QtMB.Ok: "确定",
    _QtMB.Yes: "是",
    _QtMB.No: "否",
    _QtMB.Cancel: "取消",
    _QtMB.Close: "关闭",
}


def _label_of(flag) -> str:
    for key, text in _BTN_NAMES.items():
        if flag == key:
            return text
    return "确定"


class QMessageBox:
    """QMessageBox 的兼容替身：静态方法签名与返回值都和 Qt 版一致。"""

    # 标准按钮常量直接暴露，业务代码里的按位或与比较都不用改
    NoButton = _QtMB.NoButton
    Ok = _QtMB.Ok
    Yes = _QtMB.Yes
    No = _QtMB.No
    Cancel = _QtMB.Cancel
    Close = _QtMB.Close

    @staticmethod
    def _run(parent, title, text, buttons, default, dark, danger=False):
        box = _MsgBox(parent, title or "提示", text or "", buttons,
                      default, dark=dark, danger=danger)
        box.exec()
        return box.result_value()

    @classmethod
    def information(cls, parent, title, text, buttons=None, defaultButton=None,
                    dark=False):
        return cls._run(parent, title, text, buttons if buttons is not None else _QtMB.Ok,
                        defaultButton if defaultButton is not None else _QtMB.Ok, dark)

    @classmethod
    def warning(cls, parent, title, text, buttons=None, defaultButton=None,
                dark=False):
        return cls._run(parent, title, text, buttons if buttons is not None else _QtMB.Ok,
                        defaultButton if defaultButton is not None else _QtMB.Ok, dark)

    @classmethod
    def question(cls, parent, title, text,
                 buttons=None, defaultButton=None, dark=False):
        # 提问式弹窗默认是「确认某个动作」，用红色主按钮
        return cls._run(parent, title, text,
                        buttons if buttons is not None else (_QtMB.Yes | _QtMB.No),
                        defaultButton if defaultButton is not None else _QtMB.No,
                        dark, danger=True)
