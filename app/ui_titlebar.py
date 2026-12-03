# -*- coding: utf-8 -*-
"""Star刷题工具 · 沉浸式窗口框架。

v2.0.1 之前程序用的是 Windows 原生标题栏（深色一条 + 系统按钮），
和卡片式界面格格不入。这里把它换成自绘标题栏：

* ``FramelessWindowHint`` 去掉系统标题栏，整个窗口都是客户区；
* 标题栏跟侧栏、内容在同一个配色里（``objtitle`` / ``objbody``），
  拖动、双击最大化、最小化/最大化/关闭全走自绘；
* 拖动和缩放交给 ``startSystemMove`` / ``startSystemResize``，
  这样 Windows 的贴边分屏（Aero Snap）、高 DPI 拉伸全由系统负责，
  不用自己算鼠标偏移，也不会在缩放 ≥125% 时错位；
* 圆角用 DWM 的 ``DWMWA_WINDOW_CORNER_PREFERENCE`` 让系统画（Win11），
  Win10 上降级成直角，不做假阴影。
"""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

import ui_scale

# 设计稿尺寸（Windows 11 标题栏按钮是 46×32）
BAR_HEIGHT = 44
BTN_WIDTH = 46
BTN_HEIGHT = 32
ICON_SIZE = 10
AVATAR = 20
EDGE = 5              # 缩放热区宽度（设计稿 px）

# Windows 11 的标题栏图标走系统字体，比自绘路径更接近原生观感
_GLYPH_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
_GLYPHS = {
    "winMin": "\uE921",       # ChromeMinimize
    "winMax": "\uE922",       # ChromeMaximize
    "winRestore": "\uE923",   # ChromeRestore
    "winClose": "\uE8BB",     # ChromeClose
}

# DWM 属性
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_BORDER_COLOR = 34
_DWMWCP_ROUND = 2

_GLYPH_FONT_NAME = ""


def _glyph_font(pixel_size: int) -> QFont:
    """取 Segoe Fluent Icons；都装不上就退回系统默认字体里的几何符号。"""
    global _GLYPH_FONT_NAME
    if not _GLYPH_FONT_NAME:
        try:
            families = set(QFontDatabase.families())
        except Exception:
            families = set()
        _GLYPH_FONT_NAME = next((f for f in _GLYPH_FONTS if f in families), "")
    font = QFont(_GLYPH_FONT_NAME or "Segoe UI")
    font.setPixelSize(max(6, int(pixel_size)))
    font.setHintingPreference(QFont.PreferNoHinting)
    font.setStyleStrategy(QFont.PreferAntialias)
    return font



def _hwnd(window) -> int:
    try:
        return int(window.winId())
    except Exception:
        return 0


def apply_window_chrome(window, dark: bool = False, border: str = "") -> None:
    """让系统给无边框窗口画圆角 + 深色边框（Win11）。失败就静默跳过。"""
    hwnd = _hwnd(window)
    if not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return
    try:
        dwm = ctypes.windll.dwmapi
    except Exception:
        return

    def _set(attr, data):
        try:
            buf = ctypes.byref(ctypes.c_int(data))
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), ctypes.c_uint(attr),
                                      buf, ctypes.sizeof(ctypes.c_int))
        except Exception:
            pass

    _set(_DWMWA_WINDOW_CORNER_PREFERENCE, _DWMWCP_ROUND)
    _set(_DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
    if border:
        try:
            color = QColor(border)
            # DWM 的 COLORREF 是 0x00BBGGRR
            value = (color.red()) | (color.green() << 8) | (color.blue() << 16)
            buf = ctypes.byref(ctypes.c_int(value))
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd),
                                      ctypes.c_uint(_DWMWA_BORDER_COLOR),
                                      buf, ctypes.sizeof(ctypes.c_int))
        except Exception:
            pass


class _WinButton(QPushButton):
    """Windows 11 风格的标题栏按钮：矢量字形 + 圆角悬停块。

    Win11 的观感是「无边框、悬停出现一块浅色圆角、关闭键悬停变红 + 白叉」，
    这里全部自绘（``paintEvent``），字形直接用 Segoe Fluent Icons 的字符，
    任意 DPI 下都是矢量，不会像位图图标那样发虚。
    """

    def __init__(self, kind: str, tip: str, role: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("winBtn")
        if role:
            self.setProperty("role", role)
        self.setCursor(Qt.ArrowCursor)
        self.setToolTip(tip)
        self.setFlat(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(BTN_WIDTH, BTN_HEIGHT)
        self._kind = kind
        self._hover = False
        self._active = False          # 窗口处于激活状态（非激活时字形变淡）
        self._dark = False
        self.apply_tokens({})

    # ---------------- 主题 ----------------
    def apply_tokens(self, tok: dict) -> None:
        self._tok = tok or {}
        self._dark = bool(self._tok.get("_dark"))
        self.update()

    def set_dark(self, dark: bool) -> None:
        if self._dark != bool(dark):
            self._dark = bool(dark)
            self.update()

    def _colors(self):
        """返回 (字形色, 悬停底色, 按下底色, 悬停字形色)。"""
        if self.property("role") == "close":
            if self._hover or self.isDown():
                return ("#f2f2f2", "#c42b1c", "#b1271a", "#f2f2f2")
            base = "#f0f0f0" if self._dark else "#1a1a1a"
            fill = "rgba(255,255,255,26)" if self._dark else "rgba(0,0,0,12)"
            return (base, fill, fill, base)
        base = ("#cfd3da" if not self._active else
                ("#f0f0f0" if self._dark else "#1a1a1a"))
        if self._dark:
            fill = "rgba(255,255,255,34)" if self._hover else "rgba(255,255,255,18)"
            press = "rgba(255,255,255,52)"
        else:
            fill = "rgba(0,0,0,18)" if self._hover else "rgba(0,0,0,9)"
            press = "rgba(0,0,0,26)"
        return (base, fill, press, base)

    def set_active(self, value: bool) -> None:
        if self._active != bool(value):
            self._active = bool(value)
            self.update()

    # ---------------- 状态 ----------------
    def set_kind(self, kind: str) -> None:
        if getattr(self, "_kind", "") != kind:
            self._kind = kind
            self.update()

    def enterEvent(self, event):  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    # ---------------- 绘制 ----------------
    def paintEvent(self, _event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        rect = self.rect()
        glyph_color, hover_fill, press_fill, hover_glyph = self._colors()

        # 悬停/按下时的圆角块：比按钮略小一圈，四角 4px，和 Win11 一致
        if self._hover or self.isDown():
            inset_x = max(1, ui_scale.px(2))
            inset_y = max(1, ui_scale.px(3))
            block = rect.adjusted(inset_x, inset_y, -inset_x, -inset_y)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(press_fill if self.isDown() else hover_fill))
            radius = ui_scale.px(4)
            p.drawRoundedRect(block, radius, radius)

        glyph = _GLYPHS.get(self._kind, _GLYPHS["winMax"])
        color = hover_glyph if (self._hover or self.isDown()) else glyph_color
        if self.property("role") == "close" and not (self._hover or self.isDown()):
            color = glyph_color
        p.setPen(QPen(QColor(color)))
        p.setFont(_glyph_font(ui_scale.px(ICON_SIZE)))
        p.drawText(rect, Qt.AlignCenter, glyph)
        p.end()


class TitleBar(QWidget):
    """沉浸式标题栏：左边品牌，右边窗口按钮，整条都能拖动窗口。"""

    def __init__(self, window: QWidget, title: str = "", subtitle: str = "",
                 avatar=None, parent=None):
        super().__init__(parent)
        self.setObjectName("titleBar")
        self._window = window
        self._avatar_pm = avatar
        self.setFixedHeight(BAR_HEIGHT)
        self.setAttribute(Qt.WA_StyledBackground, True)
        # 自己管尺寸，别让 ui_scale 再乘一次
        self.setProperty("ff_self_scale", True)

        row = QHBoxLayout(self)
        row.setContentsMargins(*self._margins())
        row.setSpacing(8)

        self.avatar = QLabel()
        self.avatar.setObjectName("titleAvatar")
        self.avatar.setFixedSize(AVATAR, AVATAR)
        self.avatar.setAlignment(Qt.AlignCenter)
        if avatar is not None:
            self.avatar.setPixmap(avatar)
        row.addWidget(self.avatar)

        self.title = QLabel(title)
        self.title.setObjectName("titleText")
        row.addWidget(self.title)

        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("titleSub")
        if subtitle:
            row.addWidget(self.subtitle)
        row.addStretch()

        self.btn_min = self._button("winMin", "最小化")
        # v2.0.5：窗口锁定 3:2，最大化必然破坏比例，所以干脆不给这个入口
        self.btn_max = self._button("winMax", "最大化")
        self.btn_max.setVisible(False)
        self.btn_close = self._button("winClose", "关闭", role="close")
        self.btn_min.clicked.connect(self.minimize)
        self.btn_max.clicked.connect(self.toggle_max)
        self.btn_close.clicked.connect(self.close_window)
        for btn in (self.btn_min, self.btn_max, self.btn_close):
            row.addWidget(btn)

        self.apply_scale()

    # ---------------- 缩放 ----------------
    @staticmethod
    def _margins():
        # 右侧不留白：三个按钮直接贴住窗口右边缘，跟 Win11 原生标题栏一样
        return (ui_scale.px(14), 0, 0, 0)

    def apply_scale(self) -> None:
        self.setFixedHeight(ui_scale.px(BAR_HEIGHT))
        self.layout().setContentsMargins(*self._margins())
        self.layout().setSpacing(ui_scale.px(8))
        self.avatar.setFixedSize(ui_scale.px(AVATAR), ui_scale.px(AVATAR))
        for btn in (self.btn_min, self.btn_max, self.btn_close):
            btn.setFixedSize(ui_scale.px(BTN_WIDTH), ui_scale.px(BTN_HEIGHT))
            btn.update()

    def apply_tokens(self, tok: dict, dark: bool = False) -> None:
        for btn in (self.btn_min, self.btn_max, self.btn_close):
            btn.apply_tokens(tok)
            btn.set_dark(dark)

    def set_active(self, value: bool) -> None:
        for btn in (self.btn_min, self.btn_max, self.btn_close):
            btn.set_active(value)

    def set_avatar(self, pm) -> None:
        self._avatar_pm = pm
        if pm is not None:
            self.avatar.setPixmap(pm)

    def _button(self, kind, tip, role=""):
        btn = _WinButton(kind, tip, role)
        return btn

    # ---------------- 行为 ----------------
    def minimize(self) -> None:
        self._window.showMinimized()

    def toggle_max(self) -> None:
        return  # v2.0.5：锁 3:2 后禁用最大化

    def close_window(self) -> None:
        self._window.close()

    def set_maximized(self, value: bool) -> None:
        self.btn_max.set_kind("winRestore" if value else "winMax")
        self.btn_max.setToolTip("还原" if value else "最大化")

    # 整条标题栏都是拖动区，按钮除外
    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.toggle_max()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class _EdgeGrip(QWidget):
    """贴边的一条透明热区，按下就交给系统去缩放窗口。"""

    def __init__(self, window: QWidget, edges, cursor, parent=None):
        super().__init__(parent)
        self._edges = edges
        self._window = window
        self.setCursor(cursor)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None:
                handle.startSystemResize(self._edges)
                event.accept()
                return
        super().mousePressEvent(event)


def install_resize_grips(window: QWidget):
    """在窗口四周装 8 个缩放热区，返回布局函数（窗口 resize 时调用）。"""
    specs = (
        (Qt.LeftEdge, Qt.SizeHorCursor, "left"),
        (Qt.RightEdge, Qt.SizeHorCursor, "right"),
        (Qt.TopEdge, Qt.SizeVerCursor, "top"),
        (Qt.BottomEdge, Qt.SizeVerCursor, "bottom"),
        (Qt.LeftEdge | Qt.TopEdge, Qt.SizeFDiagCursor, "tl"),
        (Qt.RightEdge | Qt.BottomEdge, Qt.SizeFDiagCursor, "br"),
        (Qt.RightEdge | Qt.TopEdge, Qt.SizeBDiagCursor, "tr"),
        (Qt.LeftEdge | Qt.BottomEdge, Qt.SizeBDiagCursor, "bl"),
    )
    grips = {}
    for edges, cursor, key in specs:
        grip = _EdgeGrip(window, edges, cursor, window)
        grip.hide()
        grips[key] = grip

    def place():
        if window.isMaximized() or window.isFullScreen():
            for grip in grips.values():
                grip.hide()
            return
        w, h = window.width(), window.height()
        pad = max(3, ui_scale.px(EDGE))
        corner = max(10, ui_scale.px(14))
        geo = {
            "left": (0, corner, pad, h - corner * 2),
            "right": (w - pad, corner, pad, h - corner * 2),
            "top": (corner, 0, w - corner * 2, pad),
            "bottom": (corner, h - pad, w - corner * 2, pad),
            "tl": (0, 0, corner, corner),
            "tr": (w - corner, 0, corner, corner),
            "br": (w - corner, h - corner, corner, corner),
            "bl": (0, h - corner, corner, corner),
        }
        for key, grip in grips.items():
            x, y, gw, gh = geo[key]
            grip.setGeometry(x, y, max(1, gw), max(1, gh))
            grip.show()
            grip.raise_()

    return place
