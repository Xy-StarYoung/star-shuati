# -*- coding: utf-8 -*-
"""Star刷题工具 · 仪表盘风格样式（QSS 模板 + 设计令牌）。

设计约定
--------
1. 浅色 / 深色共用同一份 QSS 模板，差异只体现在令牌取值上，避免两套规则漂移。
2. 令牌统一放在 ``LIGHT`` / ``DARK`` 两个 dict 里：
   - 键名是语义色（page / card / text / accent ...），界面代码里不出现色值；
   - 供 ``paintEvent`` 自绘组件用的值一律是 ``#RRGGBB``，QSS 里需要半透明的
     另给 ``*Bg`` 这类 ``rgba(..., N%)`` 字符串（Qt 的 QSS 只认百分比或整数 alpha）。
3. 圆角：卡片 12 / 控件 8 / 小标签 6。字号：标题 15、卡片标题 12、正文 12、辅助 11。
4. 不使用模糊、毛玻璃、大投影；卡片只用 1px 细描边区分层次。
"""
from string import Template

import re

from PySide6.QtGui import QColor, QGuiApplication, QPalette

# v2.0.3：全站文字最小字号（设计稿 px），QSS 里低于它的都会被抬到这个值
MIN_FONT_PX = 14
_MIN_FONT_PX_RE = re.compile(r"font-size:\s*(\d+(?:\.\d+)?)px")

# ============================== 设计令牌 ==============================

LIGHT = {
    "page": "#eef1f5",
    "navbg": "#ffffff",
    "card": "#ffffff",
    "border": "#e2e8f0",
    "text": "#1a1d23",
    "text2": "#6b7280",
    "text3": "#6f7887",
    "navText": "#4a5361",
    "accent": "#2f6fed",
    "accentSoft": "#e8f0fe",
    "accentText": "#1a4b9c",
    "divider": "#e4e9f1",
    "input": "#ffffff",
    "inputBorder": "#dfe4ea",
    "onAccent": "#f2f2f2",
    "hover": "#f6f8fb",
    "track": "#e9edf3",
    "ok": "#15803d",
    "err": "#dc2626",
    "mark": "#b45309",
    "aiA": "#f6f2ff",
    "aiB": "#eef4ff",
    "aiBorder": "#e6e2fb",
    "scroll": "#c8ced8",
    "scrollHover": "#aab2bf",
    # ---- QSS 专用（半透明一律写百分比 alpha）----
    "accentBg": "rgba(47, 111, 237, 10%)",
    "accentBg2": "rgba(47, 111, 237, 16%)",
    "okHexBg": "rgba(21, 128, 61, 12%)",
    "errHexBg": "rgba(220, 38, 38, 10%)",
    "markBg": "rgba(245, 158, 11, 16%)",
    "selBg": "rgba(47, 111, 237, 12%)",
    "white": "#ffffff",
}

DARK = {
    "page": "#1a1d23",
    "navbg": "#20242b",
    "card": "#20242b",
    "border": "#343b46",
    "text": "#f2f2f2",
    "text2": "#8d97a6",
    "text3": "#8b95a4",
    "navText": "#c6cedb",
    "accent": "#4f8bff",
    "accentSoft": "#1e2838",
    "accentText": "#8fb6ff",
    "divider": "#333a45",
    "input": "#191d23",
    "inputBorder": "#343b46",
    "onAccent": "#f2f2f2",
    "hover": "#262b33",
    "track": "#2e343e",
    "ok": "#4ade80",
    "err": "#f87171",
    "mark": "#fbbf24",
    "aiA": "#232635",
    "aiB": "#1e2838",
    "aiBorder": "#31374a",
    "scroll": "#39404c",
    "scrollHover": "#4a525f",
    # ---- QSS 专用 ----
    "accentBg": "rgba(79, 139, 255, 12%)",
    "accentBg2": "rgba(79, 139, 255, 20%)",
    "okHexBg": "rgba(74, 222, 128, 14%)",
    "errHexBg": "rgba(248, 113, 113, 14%)",
    "markBg": "rgba(251, 191, 36, 16%)",
    "selBg": "rgba(79, 139, 255, 16%)",
    "white": "#ffffff",
}

# 题型配色：两套主题共用（设计稿固定值）
TYPE_COLORS = {
    1: "#3b82f6",   # 单选
    2: "#8b5cf6",   # 多选
    6: "#14b8a6",   # 判断
    3: "#f59e0b",   # 填空
}
# 卡片 / 图例里的固定展示顺序（v2.0.4.2：连线题 5 已移除）
TYPE_ORDER = [1, 2, 6, 3]
# 非题型用途的强调色（收藏 / AI 卡片），原来借用 TYPE_COLORS[5]
ACCENT_PINK = "#ec4899"


def tokens(dark: bool, bg: str | None = None) -> dict:
    """返回当前主题的令牌表（深拷贝语义：调用方不要就地改）。

    ``bg`` 非空时按这个背景色重新推导整套令牌（v1.8 的「背景色自定义」）。
    """
    return derive_tokens(dark, bg)


# ---------------------------------------------------------------- 颜色工具
def _parse(color) -> tuple | None:
    """``#rgb`` / ``#rrggbb`` → (r, g, b)；解析不了返回 None。"""
    text = str(color or "").strip().lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return None


def to_hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(c)))) for c in rgb)


def mix(color_a, color_b, amount: float) -> str:
    """把 a 朝 b 混合 amount（0~1），用于同色系下推一层明度。"""
    rgb_a, rgb_b = _parse(color_a), _parse(color_b)
    if not rgb_a or not rgb_b:
        return str(color_a or color_b)
    amount = max(0.0, min(1.0, float(amount)))
    return to_hex(tuple(rgb_a[i] * (1 - amount) + rgb_b[i] * amount
                        for i in range(3)))


def luminance(color) -> float:
    """WCAG 相对亮度（0=纯黑，1=纯白），用来判断背景深浅。"""
    rgb = _parse(color)
    if not rgb:
        return 1.0

    def _channel(value: int) -> float:
        c = value / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (_channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# 深色底上要抬高透明强调色的 alpha，否则叠在黑底上几乎看不见
_DARK_ALPHA = {
    "accentBg": "rgba(79, 139, 255, 22%)",
    "accentBg2": "rgba(79, 139, 255, 32%)",
    "okHexBg": "rgba(74, 222, 128, 22%)",
    "errHexBg": "rgba(248, 113, 113, 22%)",
    "markBg": "rgba(251, 191, 36, 24%)",
    "selBg": "rgba(79, 139, 255, 26%)",
}
_LIGHT_ALPHA = {
    "accentBg": "rgba(47, 111, 237, 10%)",
    "accentBg2": "rgba(47, 111, 237, 16%)",
    "okHexBg": "rgba(21, 128, 61, 12%)",
    "errHexBg": "rgba(220, 38, 38, 10%)",
    "markBg": "rgba(245, 158, 11, 16%)",
    "selBg": "rgba(47, 111, 237, 12%)",
}


def derive_tokens(dark: bool, bg: str | None = None) -> dict:
    """按背景色推导整套令牌。

    ``bg`` 为空时直接返回内置的 LIGHT / DARK（保持 v1.7 的原样视觉）。
    给了 ``bg`` 就按它的亮度分深/浅两支重算：页面、侧栏、卡片、输入框
    全部朝同一个底色调和（「全站统一染」），文字与描边按对比度自动取色，
    所以选纯黑也不会出现白底卡片，选纯白也不会有看不清的浅灰字。
    """
    if not bg or not _parse(bg):
        return dict(DARK if dark else LIGHT)

    lum = luminance(bg)
    if lum < 0.42:
        # ---- 深色底：卡片比底色亮一点点，靠 1px 亮描边分层次 ----
        base = dict(DARK)
        base.update({
            "page": bg,
            "navbg": mix(bg, "#ffffff", 0.045),
            "card": mix(bg, "#ffffff", 0.058),
            "input": mix(bg, "#ffffff", 0.022),
            "hover": mix(bg, "#ffffff", 0.075),
            "track": mix(bg, "#ffffff", 0.10),
            "divider": mix(bg, "#ffffff", 0.135),
            "border": mix(bg, "#ffffff", 0.20),
            "inputBorder": mix(bg, "#ffffff", 0.20),
            "text": "#f2f2f2",
            "text2": "#a6b0bf",
            "text3": "#8b95a4",
            "accentSoft": mix(bg, "#4f8bff", 0.20),
            "accentText": "#9cbcff",
            "scroll": mix(bg, "#ffffff", 0.22),
            "scrollHover": mix(bg, "#ffffff", 0.34),
            "aiA": mix(bg, "#8b5cf6", 0.14),
            "aiB": mix(bg, "#4f8bff", 0.12),
            "aiBorder": mix(bg, "#ffffff", 0.16),
            "onAccent": "#f2f2f2",
            "white": "#ffffff",
        })
        base.update(_DARK_ALPHA)
        return base

    # ---- 浅色底：卡片朝白色调和，描边压深一档保证边界可见 ----
    base = dict(LIGHT)
    base.update({
        "page": bg,
        "navbg": mix(bg, "#ffffff", 0.55),
        "card": mix(bg, "#ffffff", 0.62),
        "input": mix(bg, "#ffffff", 0.88),
        "hover": mix(bg, "#000000", 0.035),
        "track": mix(bg, "#000000", 0.055),
        "divider": mix(bg, "#000000", 0.095),
        "border": mix(bg, "#000000", 0.135),
        "inputBorder": mix(bg, "#000000", 0.14),
        "text": "#171a20",
        "text2": "#5f6773",
        "text3": "#6f7887",
        "accentSoft": mix(bg, "#2f6fed", 0.14),
        "accentText": "#1a4b9c",
        "scroll": mix(bg, "#000000", 0.24),
        "scrollHover": mix(bg, "#000000", 0.34),
        "aiA": mix(bg, "#8b5cf6", 0.10),
        "aiB": mix(bg, "#2f6fed", 0.08),
        "aiBorder": mix(bg, "#8b5cf6", 0.18),
        "onAccent": "#f2f2f2",
        "white": "#ffffff",
    })
    base.update(_LIGHT_ALPHA)
    return base



def with_alpha(color, alpha: float) -> QColor:
    """把 ``#RRGGBB`` 转成带透明度的 QColor（0.0~1.0）。"""
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, float(alpha))))
    return c


# ============================== QSS 模板 ==============================

_TEMPLATE = Template(
    """
* {
    font-family: $fontFamily;
    font-size: 14px;
    font-weight: 500;
}
QMainWindow, QWidget#shell {
    background-color: $page;
}
QWidget {
    color: $text;
}
QLabel {
    background: transparent;
}
QStackedWidget, QWidget#pageBody, QWidget#row,
QScrollArea#pageScroll, QScrollArea#pageScroll > QWidget,
QScrollArea#pageScroll > QWidget > QWidget {
    background: transparent;
    border: none;
}
QScrollArea#plainScroll {
    background: transparent;
    border: none;
}
/* v2.0.4.8：答题卡滚动条改细（6px）并半透明，不挤压格子 */
QScrollArea#plainScroll QScrollBar:vertical {
    width: 6px;
    background: transparent;
    margin: 0;
}
QScrollArea#plainScroll QScrollBar::handle:vertical {
    background: $border;
    border-radius: 3px;
    min-height: 24px;
}
QScrollArea#plainScroll QScrollBar::add-line:vertical,
QScrollArea#plainScroll QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollArea#plainScroll QScrollBar::add-page:vertical,
QScrollArea#plainScroll QScrollBar::sub-page:vertical {
    background: transparent;
}

/* ===== 侧栏 ===== */
QFrame#sidebar {
    background-color: $navbg;
    border-right: 1px solid $border;
}
QWidget#brandRow {
    background: transparent;
}
QLabel#brandIcon {
    background: transparent;
    border-radius: 8px;
}
QLabel#navLogo {
    font-size: 16px;
    font-weight: 500;
    color: $text;
}
QLabel#navBrand1 {
    font-size: 14px;
    font-weight: 500;
    color: $accentText;
}
QLabel#navBrand2 {
    font-size: 14px;
    color: $accentText;
}
QPushButton#navBtn {
    text-align: left;
    padding: 10px 10px;
    border: none;
    border-radius: 9px;
    font-size: 15px;
    color: $navText;
    background: transparent;
}
QPushButton#navBtn:hover {
    background: $hover;
    color: $text;
}
QPushButton#navBtn:checked {
    /* v2.0.3：图标改成彩色以后，选中底改成中性灰，不再用蓝色压住图标本色 */
    background: $track;
    color: $text;
    font-weight: 600;
}
QLabel#navMeta {
    font-size: 14px;
    color: $text3;
    padding: 0 12px;
}
QPushButton#navSetting {
    text-align: left;
    padding: 9px 12px;
    border: none;
    border-radius: 8px;
    font-size: 14px;
    color: $text2;
    background: transparent;
}
QPushButton#navSetting:hover {
    background: $hover;
    color: $text;
}
QPushButton#navSetting:checked {
    background: $accentSoft;
    color: $accentText;
}

/* ===== v2.0 文档转换向导 ===== */
QTableWidget#docTable {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 10px;
    gridline-color: transparent;
    font-size: 14px;
}
QTableWidget#docTable::item {
    padding: 5px 6px;
    border-bottom: 1px solid $divider;
}
QTableWidget#docTable::item:selected {
    background-color: $accentSoft;
    color: $accentText;
}
QHeaderView::section {
    background-color: $hover;
    color: $text3;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px;
    font-size: 14px;
}

/* ================= v2.0.1：首页日历卡 ================= */
QLabel#calMonth { color: $text3; font-size: 14px; }
QLabel#calDay { color: $text; font-size: 34px; font-weight: 700; }
QLabel#calWeek { color: $text2; font-size: 14px; }
QLabel#calClock { color: $accentText; font-size: 14px; font-weight: 600; }
QLabel#calHead { color: $text3; font-size: 14px; }
QLabel#calCell { color: $text2; font-size: 14px; }

/* ================= 卡片标题（首页日历卡在用） ================= */
QLabel#qCardTitle { color: $text3; font-size: 14px; }

/* ---- v1.8 侧栏折叠态：只剩图标 ---- */
QPushButton#navBtn[mini="true"],
QPushButton#navSetting[mini="true"] {
    text-align: center;
    padding: 9px 0;
}
QPushButton#navCollapse {
    border: 1px solid $inputBorder;
    border-radius: 7px;
    background: $card;
    color: $text3;
    font-size: 14px;
    padding: 0;
}
QPushButton#navCollapse:hover {
    background: $hover;
    color: $text;
}
/* ===== v2.0.2 沉浸式顶栏 ===== */
QWidget#titleBar {
    background-color: $navbg;
    border-bottom: 1px solid $border;
}
QLabel#titleAvatar {
    background: transparent;
    border-radius: 6px;
}
QLabel#titleText {
    color: $text;
    font-size: 14px;
    font-weight: 500;
}
QLabel#titleSub {
    color: $text3;
    font-size: 14px;
}
QPushButton#winBtn {
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 0;
}
QPushButton#winBtn:hover {
    background-color: $hover;
}
QPushButton#winBtn[role="close"]:hover {
    /* 图标本身就是红的，底色用淡红，否则红底红图标会糊成一片 */
    background-color: $errHexBg;
}
QWidget#shellBody {
    background-color: $page;
}

/* ===== v2.0.2 侧栏徽标 / 小节标题 ===== */
QLabel#navBadge {
    background-color: $track;
    color: $text2;
    border-radius: 8px;
    font-size: 14px;
    padding: 0 5px;
}
QLabel#panelTitle {
    font-size: 16px;
    font-weight: 600;
    color: $text;
}
QLabel#modeTitle {
    font-size: 15px;
    font-weight: 600;
    color: $text;
}
QLabel#sectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}

/* ===== v2.0.2 沉浸式对话框 ===== */
QDialog#immersiveDlg {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 14px;
}
QWidget#dlgBody {
    background: transparent;
}
QWidget#dlgHead {
    background: transparent;
    border-bottom: 1px solid $divider;
}
/* v2.0.4.3：二级窗口的自绘顶栏（标题 + 关闭），和主窗口同一套令牌 */
QLabel#dlgTitle {
    font-size: 16px;
    font-weight: 500;
    color: $text;
}
QLabel#dlgTitle {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}
QLabel#dlgSub {
    font-size: 14px;
    color: $text3;
}

/* ===== v2.0.2 极简主页 ===== */
QLabel#minimalHi {
    font-size: 28px;
    font-weight: 600;
    color: $text;
    letter-spacing: -0.4px;
}
QLabel#minimalSub {
    font-size: 14px;
    color: $text2;
}
QPushButton#miniPill {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 18px;
    padding: 10px 20px;
    font-size: 14px;
    color: $text;
}
QPushButton#miniPill:hover {
    border-color: $accent;
    color: $accentText;
    background-color: $accentSoft;
}
QPushButton#miniPillAccent {
    background-color: $accent;
    border: 1px solid $accent;
    color: $onAccent;
    border-radius: 18px;
    padding: 10px 22px;
    font-size: 14px;
    font-weight: 500;
}
QPushButton#miniPillAccent:hover {
    border-color: $accentText;
}

/* v1.9 侧栏右边缘拖拽带：平时透明，指上去才亮一条 */
QWidget#sidebarGrip {
    background: transparent;
}
QWidget#sidebarGrip:hover {
    background: $accentBg;
}

/* ===== v1.8 设置页：缩放滑块 / 档位 / 色块 ===== */
QSlider#uiScale::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background: $inputBorder;
}
QSlider#uiScale::sub-page:horizontal {
    border-radius: 2px;
    background: $accent;
}
QSlider#uiScale::add-page:horizontal {
    border-radius: 2px;
    background: $inputBorder;
}
QSlider#uiScale::handle:horizontal {
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
    background: $card;
    border: 2px solid $accent;
}
QSlider#uiScale::handle:horizontal:hover {
    border-color: $accentText;
}
QPushButton#scaleChip {
    border: 1px solid $inputBorder;
    border-radius: 7px;
    background: $card;
    color: $text2;
    font-size: 14px;
    padding: 5px 11px;
}
QPushButton#scaleChip:hover {
    border-color: $accent;
    color: $accentText;
}
QPushButton#scaleChip:checked {
    background: $accentSoft;
    border-color: $accent;
    color: $accentText;
    font-weight: 500;
}
QPushButton#bgSwatch {
    border: 1px solid $inputBorder;
    border-radius: 8px;
    padding: 0;
}
QPushButton#bgSwatch:checked {
    border: 2px solid $accent;
}
QLabel#scaleValue {
    font-size: 18px;
    font-weight: 600;
    color: $text;
}
QLabel#scaleTick {
    font-size: 14px;
    color: $text3;
}
QFrame#liveBadge {
    background: $okHexBg;
    border-radius: 9px;
}
QLabel#liveBadgeText {
    font-size: 14px;
    font-weight: 500;
    color: $ok;
    padding: 2px 9px;
}

/* ===== 卡片 ===== */
QFrame#card {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#modeCard {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#modeCard:hover {
    border: 1px solid $accent;
    background-color: $hover;
}
QFrame#aiCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 $aiA, stop:1 $aiB);
    border: 1px solid $aiBorder;
    border-radius: 12px;
}
QFrame#kpiCard {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 14px;
}
QFrame#themeCard {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#themeCard:hover {
    border: 1px solid $accent;
}
QFrame#themeCard[active="1"] {
    border: 2px solid $accent;
    background-color: $accentSoft;
}
QFrame#divider {
    background-color: $divider;
    border: none;
}

/* ===== 文字 ===== */
QLabel#h1 {
    font-size: 20px;
    font-weight: 700;
    color: $text;
    letter-spacing: -0.2px;
}
QLabel#cardTitle {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}
QLabel#body {
    font-size: 14px;
    color: $text;
}
QLabel#aux {
    font-size: 14px;
    color: $text2;
}
QLabel#muted {
    font-size: 14px;
    color: $text3;
}
QLabel#accentLbl {
    font-size: 14px;
    color: $accentText;
}
QLabel#bigNum {
    font-size: 24px;
    font-weight: 500;
    color: $text;
}
QLabel#scoreBig {
    font-size: 56px;
    font-weight: 500;
    color: $accent;
}
QLabel#timerLbl {
    font-size: 14px;
    font-weight: 500;
    color: $accentText;
    background: $accentBg;
    border-radius: 8px;
    padding: 5px 10px;
}
QLabel#pageSub {
    font-size: 14px;
    color: $text2;
}
QLabel#qTitle {
    font-size: 14px;
    font-weight: 500;
    color: $text;
}
QLabel#resOk {
    font-size: 14px;
    color: $ok;
}
QLabel#resErr {
    font-size: 14px;
    color: $err;
}
QLabel#scoreOk {
    font-size: 18px;
    font-weight: 500;
    color: $ok;
}
QLabel#scoreWarn {
    font-size: 18px;
    font-weight: 500;
    color: $mark;
}
QLabel#scoreBad {
    font-size: 18px;
    font-weight: 500;
    color: $err;
}
QLabel#histHead {
    font-size: 14px;
    color: $text3;
}

/* ===== 按钮 ===== */
QPushButton {
    background-color: $card;
    border: 1px solid $inputBorder;
    border-radius: 8px;
    padding: 7px 14px;
    color: $text;
    font-size: 14px;
}
QPushButton:hover {
    background-color: $hover;
    border-color: $accent;
}
QPushButton:pressed {
    background-color: $accentSoft;
}
QPushButton:disabled {
    color: $text3;
    border-color: $border;
}
/* v2.0.4.8：首页「继续练习」主按钮，比普通按钮大一档 */
QPushButton#pillBig {
    background-color: $accent;
    color: $onAccent;
    border: 1px solid $accent;
    border-radius: 10px;
    padding: 9px 20px;
    font-size: 16px;
    font-weight: 600;
}
QPushButton#pillBig:hover {
    background-color: $accent;
    border-color: $accentText;
}
QPushButton#primary {
    background-color: $accent;
    color: $onAccent;
    border: 1px solid $accent;
    font-weight: 500;
}
QPushButton#primary:hover {
    background-color: $accent;
    border-color: $accentText;
}
QPushButton#primary:disabled {
    background-color: $accentSoft;
    border-color: transparent;
    color: $text3;
}
QPushButton#pill {
    background-color: $accent;
    color: $onAccent;
    border: 1px solid $accent;
    border-radius: 15px;
    padding: 7px 18px;
    font-weight: 500;
}
QPushButton#pill:hover {
    background-color: $accent;
    border-color: $accentText;
}
QPushButton#ghost {
    background-color: transparent;
    border: 1px solid $border;
    color: $text2;
}
QPushButton#ghost:hover {
    border-color: $accent;
    color: $accentText;
    background-color: $hover;
}
QPushButton#ghost[active="1"] {
    border-color: $mark;
    color: $mark;
    background: $markBg;
}
QPushButton#linkBtn {
    background: transparent;
    border: none;
    color: $accentText;
    padding: 2px 6px;
    font-size: 14px;
}
QPushButton#linkBtn:hover {
    color: $accent;
    background: transparent;
}
QPushButton#iconBtn {
    background: transparent;
    border: none;
    padding: 2px 6px;
    border-radius: 6px;
    font-size: 14px;
    color: $text2;
}
QPushButton#iconBtn:hover {
    background-color: $hover;
    color: $accent;
}
QPushButton#danger {
    background-color: transparent;
    color: $err;
    border: 1px solid $border;
}
QPushButton#danger:hover {
    background-color: $errHexBg;
    border-color: $err;
}
/* v2.0.4.4：确认框里「确认执行」的实心红按钮（#danger 是描边次要样式） */
QPushButton#dangerSolid {
    background-color: #c42b1c;
    color: $onAccent;
    border: 1px solid #c42b1c;
    font-weight: 500;
}
QPushButton#dangerSolid:hover {
    background-color: #ad2619;
    border-color: #ad2619;
}
QPushButton#dangerSolid:pressed {
    background-color: #962014;
}
QPushButton#handin {
    background-color: $errHexBg;
    color: $err;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 500;
}
QPushButton#handin:hover {
    border-color: $err;
}
QPushButton#chip {
    background-color: $input;
    border: 1px solid $inputBorder;
    border-radius: 6px;
    padding: 5px 12px;
    font-size: 14px;
    color: $text2;
}
QPushButton#chip:hover {
    border-color: $accent;
    color: $accentText;
}
QPushButton#chip:checked {
    background-color: $accentSoft;
    border: 1px solid $accent;
    color: $accentText;
    font-weight: 500;
}
QPushButton#segBtn {
    background-color: transparent;
    border: none;
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 14px;
    color: $text2;
}
QPushButton#segBtn:hover {
    color: $text;
}
QPushButton#segBtn:checked {
    background-color: $card;
    color: $text;
    font-weight: 500;
}
QFrame#seg {
    background-color: $track;
    border: 1px solid $border;
    border-radius: 8px;
}

/* ===== 题型 chip / 状态胶囊 ===== */
QLabel#typeChip {
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 14px;
    font-weight: 500;
}
QLabel#typeChip[qt="1"] { color: #3b82f6; background: rgba(59, 130, 246, 14%); }
QLabel#typeChip[qt="2"] { color: #8b5cf6; background: rgba(139, 92, 246, 14%); }
QLabel#typeChip[qt="6"] { color: #14b8a6; background: rgba(20, 184, 166, 14%); }
QLabel#typeChip[qt="3"] { color: #f59e0b; background: rgba(245, 158, 11, 16%); }
QLabel#typeChip[qt="0"] { color: $text2; background: $track; }

/* 可点击的彩色题型 chip（练习页「按题型开始」） */
QPushButton#typeChipBtn {
    border-radius: 6px;
    padding: 6px 12px;
    font-size: 14px;
    font-weight: 500;
    border: 1px solid transparent;
}
QPushButton#typeChipBtn[qt="1"] { color: #3b82f6; background: rgba(59, 130, 246, 14%); border-color: rgba(59, 130, 246, 26%); }
QPushButton#typeChipBtn[qt="2"] { color: #8b5cf6; background: rgba(139, 92, 246, 14%); border-color: rgba(139, 92, 246, 26%); }
QPushButton#typeChipBtn[qt="6"] { color: #14b8a6; background: rgba(20, 184, 166, 14%); border-color: rgba(20, 184, 166, 26%); }
QPushButton#typeChipBtn[qt="3"] { color: #f59e0b; background: rgba(245, 158, 11, 16%); border-color: rgba(245, 158, 11, 28%); }
QPushButton#typeChipBtn[qt="0"] { color: $text2; background: $track; border-color: $border; }
QPushButton#typeChipBtn:hover {
    border-color: $accent;
    color: $accentText;
}

/* 统计页底部灰条 */
QFrame#trackBar {
    background-color: $track;
    border: 1px solid $border;
    border-radius: 8px;
}

/* 可点击的列表行 */
QFrame#hoverRow {
    background: transparent;
    border: none;
    border-radius: 6px;
}
QFrame#hoverRow:hover {
    background: $hover;
}

/* 声明警示条 */
QFrame#warnBar {
    background-color: $card;
    border: 1px solid $border;
    border-left: 3px solid $err;
    border-radius: 8px;
}

QLabel#answerPill {
    border-radius: 12px;
    padding: 3px 12px;
    font-size: 14px;
    font-weight: 500;
}
QLabel#answerPill[kind="wrong"] { color: $err; background: $errHexBg; }
QLabel#answerPill[kind="right"] { color: $ok; background: $okHexBg; }

/* ===== 答题卡 ===== */
QPushButton#cardCell {
    background-color: $track;
    border: 1px solid transparent;
    border-radius: 7px;
    color: $text3;
    font-size: 14px;
    min-height: 30px;
    padding: 0;
}
QPushButton#cardCell:hover {
    border-color: $accent;
    color: $accentText;
}
QPushButton#cardCell[state="done"] {
    background-color: $accent;
    border-color: $accent;
    color: $onAccent;
}
QPushButton#cardCell[state="current"] {
    background-color: $card;
    border: 1px solid $accent;
    color: $accentText;
}
QPushButton#cardCell[state="marked"] {
    background-color: $markBg;
    border-color: transparent;
    color: $mark;
}
/* v2.0.2：答对绿、答错红，扫一眼就知道哪几题错了 */
QPushButton#cardCell[state="right"] {
    background-color: $okHexBg;
    border: 1px solid $ok;
    color: $ok;
    font-weight: 600;
}
QPushButton#cardCell[state="wrong"] {
    background-color: $errHexBg;
    border: 1px solid $err;
    color: $err;
    font-weight: 600;
}
QLabel#legend {
    font-size: 14px;
    color: $text3;
}

/* ===== 判题反馈 / 解析 ===== */
QLabel#feedback {
    font-size: 14px;
    font-weight: 500;
    padding: 8px 12px;
    border-radius: 8px;
    background: $accentBg;
    color: $text;
}
QLabel#feedback[state="ok"] {
    background: $okHexBg;
    color: $ok;
}
QLabel#feedback[state="err"] {
    background: $errHexBg;
    color: $err;
}
QLabel#analysisBox {
    background: $track;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 10px;
    font-size: 14px;
    color: $text;
}

/* ===== 选项 / 输入 ===== */
QRadioButton {
    spacing: 8px;
    padding: 9px 12px;
    border: 1px solid $inputBorder;
    border-radius: 8px;
    background-color: $input;
    color: $text;
    font-size: 14px;
}
QRadioButton:hover {
    border-color: $accent;
}
QRadioButton:checked {
    border-color: $accent;
    background-color: $accentSoft;
    color: $accentText;
}
QRadioButton[state="right"] {
    border-color: $ok;
    background: $okHexBg;
    color: $ok;
}
QRadioButton[state="wrong"] {
    border-color: $err;
    background: $errHexBg;
    color: $err;
}
QCheckBox {
    spacing: 8px;
    font-size: 14px;
    color: $text;
}
QLineEdit, QComboBox, QSpinBox {
    background-color: $input;
    border: 1px solid $inputBorder;
    border-radius: 8px;
    padding: 6px 10px;
    color: $text;
    font-size: 14px;
    selection-background-color: $accent;
    selection-color: $onAccent;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid $accent;
}
QComboBox QAbstractItemView {
    background-color: $card;
    border: 1px solid $border;
    color: $text;
    selection-background-color: $selBg;
    selection-color: $text;
}

/* ===== 滚动条 ===== */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: $scroll;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: $scrollHover;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background: $scroll;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: $scrollHover;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}

/* ===== 进度条 / 列表 ===== */
QProgressBar {
    background-color: $track;
    border: none;
    border-radius: 3px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 3px;
}
QListWidget {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 8px;
    color: $text;
    outline: none;
}
QListWidget::item {
    padding: 8px 12px;
    border: none;
}
QListWidget::item:selected {
    background: $selBg;
    color: $text;
}

/* ===== 弹窗 / 提示 ===== */
QDialog, QMessageBox {
    background-color: $card;
}
QMessageBox QLabel {
    color: $text;
}
QMessageBox QPushButton {
    min-width: 72px;
}
QToolTip {
    background-color: $card;
    color: $text;
    border: 1px solid $border;
    padding: 4px 8px;
}
/* ===== 题库中心（v1.7） ===== */
QFrame#bankRow {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
}
QFrame#bankRow:hover {
    background: $hover;
}
QFrame#bankRow[current="1"] {
    background: $accentBg;
    border: 1px solid $accentBg2;
}
QLabel#bankName {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}
QLabel#bankMeta {
    font-size: 14px;
    color: $text3;
}
QLabel#tagAccent {
    font-size: 14px;
    font-weight: 600;
    color: $accentText;
    background: $accentBg2;
    border-radius: 6px;
    padding: 2px 8px;
}
QFrame#kpiTile {
    background: $card;
    border: 1px solid $border;
    border-radius: 12px;
}
QLabel#kpiValue {
    font-size: 18px;
    font-weight: 700;
    color: $text;
}
QLabel#kpiValueOk {
    font-size: 16px;
    font-weight: 700;
    color: $ok;
}
QLabel#kpiValueWarn {
    font-size: 16px;
    font-weight: 700;
    color: $mark;
}
QLabel#kpiValueErr {
    font-size: 16px;
    font-weight: 700;
    color: $err;
}
QLabel#kpiLabel {
    font-size: 14px;
    color: $text3;
}
QFrame#miniTrack {
    background: $track;
    border: none;
    border-radius: 3px;
}
QLabel#kvValue {
    font-size: 14px;
    color: $text;
}
QLabel#monoDim {
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 14px;
    color: $text3;
}
QPushButton#sm {
    padding: 4px 10px;
    font-size: 14px;
    border: 1px solid $inputBorder;
    border-radius: 7px;
    background: $input;
    color: $text;
}
QPushButton#sm:hover {
    border-color: $accent;
    color: $accentText;
}
QPushButton#smDanger {
    padding: 4px 10px;
    font-size: 14px;
    border: 1px solid $inputBorder;
    border-radius: 7px;
    background: $input;
    color: $err;
}
QPushButton#smDanger:hover {
    border-color: $err;
}
QPushButton#dashedAdd {
    text-align: left;
    padding: 9px 12px;
    font-size: 14px;
    color: $accentText;
    background: transparent;
    border: 1px dashed $inputBorder;
    border-radius: 10px;
}
QPushButton#dashedAdd:hover {
    background: $accentBg;
    border-color: $accent;
}
QFrame#softPanel {
    background: $hover;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#reportBox {
    background: $hover;
    border: 1px solid $border;
    border-radius: 10px;
}
QLabel#reportErr {
    font-size: 14px;
    color: $err;
}
QLabel#reportWarn {
    font-size: 14px;
    color: $mark;
}

/* ===== 空状态 / 引导（v1.7） ===== */
QFrame#emptyBox {
    background: transparent;
    border: 1px dashed $inputBorder;
    border-radius: 14px;
}
QFrame#emptyIconWrap {
    background: $accentSoft;
    border: none;
    border-radius: 16px;
}
QLabel#emptyTitle {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}
QLabel#emptyDesc {
    font-size: 14px;
    color: $text2;
}
QLabel#emptyHint {
    font-size: 14px;
    color: $text3;
}

/* ===== 步骤引导卡 ===== */
QFrame#stepCard {
    background: $card;
    border: 1px solid $border;
    border-radius: 12px;
}
QLabel#stepNo {
    font-size: 14px;
    font-weight: 700;
    color: $accentText;
    background: $accentBg2;
    border-radius: 7px;
}
QLabel#stepTitle {
    font-size: 14px;
    font-weight: 600;
    color: $text;
}
QLabel#stepDesc {
    font-size: 14px;
    color: $text2;
}

/* ===== 底部信息条 ===== */
QWidget#infoStrip {
    background: transparent;
    border: none;
}
QLabel#infoStripText {
    font-size: 14px;
    color: $text3;
}

/* ===== KPI 小卡（v1.7 统一指标卡） ===== */
QFrame#kpiTrack {
    background: $track;
    border: none;
    border-radius: 3px;
}
QLabel#kpiUnit {
    font-size: 14px;
    font-weight: 400;
    color: $text3;
}
QLabel#kpiSub {
    font-size: 14px;
    color: $text3;
}
QLabel#kpiValue[tone="ok"] { color: $ok; }
QLabel#kpiValue[tone="warn"] { color: $mark; }
QLabel#kpiValue[tone="err"] { color: $err; }

/* ===== 格式说明页代码块（v1.7，仿设计稿的深色示例面板） ===== */
QPlainTextEdit#codeBlock {
    background: #232a36;
    color: #c9d6e8;
    border: 1px solid #2c3442;
    border-radius: 12px;
    padding: 12px 14px;
    font-family: Consolas, "Cascadia Mono", monospace;
    font-size: 14px;
}
QPlainTextEdit#codeBlock QScrollBar {
    background: transparent;
}

/* ===== 首页欢迎卡标题（比页面 h1 低一档） ===== */
QLabel#heroTitle {
    font-size: 16px;
    font-weight: 600;
    color: $text;
}
"""
)


# 这两份只是「令牌表长什么样」的快照，运行时占位符（如 $fontFamily）留给
# qss() 填，所以这里用 safe_substitute，缺键也不会炸。
LIGHT_QSS = _TEMPLATE.safe_substitute(LIGHT)
DARK_QSS = _TEMPLATE.safe_substitute(DARK)

# 样式表构建有 1000+ 行，substitute + 正则缩放大约几毫秒。
# 主题 / 背景 / 缩放三样都没变时直接复用上次结果（拖动窗口会高频触发）。
_QSS_CACHE: dict = {"key": None, "text": ""}


def qss(dark: bool, bg: str | None = None,
        scale: float = 1.0, font_scale: float = 1.0) -> str:
    """生成当前主题的完整样式表。

    Args:
        dark: 是否深色。
        bg: 自定义背景色 ``#rrggbb``；None 表示用内置深浅两套底色。
        scale: 界面缩放倍率（v1.8）。
        font_scale: 字号附加倍率（v1.8）。
    """
    from ui_scale import scale_qss

    key = (bool(dark), str(bg or ""), round(float(scale), 3),
           round(float(font_scale), 3))
    if _QSS_CACHE.get("key") == key:
        return _QSS_CACHE["text"]
    values = derive_tokens(dark, bg)
    try:
        # 字体族列表放在 qt_app（和随包字体文件在一起），懒加载避免循环导入
        from qt_app import FONT_FALLBACK_QSS as _FF
    except Exception:
        _FF = ('"Source Han Sans SC", "Microsoft YaHei UI", '
               '"Microsoft YaHei", sans-serif')
    values["fontFamily"] = _FF
    text = _TEMPLATE.substitute(values)
    text = scale_qss(text, scale, font_scale)
    # v2.0.3：任何文字不得小于 MIN_FONT_PX（缩放后也要守住下限）
    # v2.0.4.2：字号一律取偶数——Windows 150% 缩放时 devicePixel = 逻辑字号 × 1.5，
    # 奇数逻辑字号会落在半像素上（17 × 1.5 = 25.5），字形被重采样就成了"发虚"。
    # 取偶数后 ×1.5 必为整数、×2.0 也必为整数，两种常见缩放都落在整像素上。
    def _font_px(match):
        # 就近取偶：16.8 → 16、19.2 → 18、21.6 → 22，既守住层级不虚胖，
        # 又保证 ×1.5 / ×2.0 缩放后落在整像素上
        size = int(round(float(match.group(1)) / 2.0)) * 2
        size = max(MIN_FONT_PX, size)
        if size % 2:
            size += 1
        return "font-size: %dpx" % size

    text = _MIN_FONT_PX_RE.sub(_font_px, text)
    _QSS_CACHE["key"] = key
    _QSS_CACHE["text"] = text
    return text


# ============================== 调色板 ==============================


def build_palette(dark: bool, bg: str | None = None) -> QPalette:
    """构造与 QSS 一致的调色板。

    QSS 覆盖不到的地方（QMessageBox 的系统绘制部分、文本光标、滚动条箭头等）
    取调色板，不同步就会在深色模式下露出刺眼的白底。
    """
    t = derive_tokens(dark, bg)
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(t["page"]))
    pal.setColor(QPalette.WindowText, QColor(t["text"]))
    pal.setColor(QPalette.Base, QColor(t["input"]))
    pal.setColor(QPalette.AlternateBase, QColor(t["hover"]))
    pal.setColor(QPalette.Text, QColor(t["text"]))
    pal.setColor(QPalette.Button, QColor(t["card"]))
    pal.setColor(QPalette.ButtonText, QColor(t["text"]))
    pal.setColor(QPalette.BrightText, QColor(t["err"]))
    pal.setColor(QPalette.Highlight, QColor(t["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor("#f2f2f2"))
    pal.setColor(QPalette.ToolTipBase, QColor(t["card"]))
    pal.setColor(QPalette.ToolTipText, QColor(t["text"]))
    pal.setColor(QPalette.PlaceholderText, QColor(t["text3"]))
    pal.setColor(QPalette.Link, QColor(t["accent"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(t["text3"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(t["text3"]))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(t["text3"]))
    return pal


# ============================== 跟随系统 ==============================


def registry_dark() -> bool | None:
    """读 Windows 注册表里的应用主题偏好；读不到返回 None。"""
    try:
        import winreg
    except Exception:
        return None
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        try:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        finally:
            key.Close()
        return int(value) == 0
    except Exception:
        return None


def system_dark() -> bool:
    """系统当前是否深色。

    优先用 Qt 6.5+ 的 ``styleHints().colorScheme()``（能收到系统切换事件），
    拿不到（QtUnknown / 老平台）再读 Windows 注册表；仍拿不到按浅色处理。
    """
    app = QGuiApplication.instance()
    if app is not None:
        try:
            scheme = app.styleHints().colorScheme()
            name = str(scheme).lower()
            if "dark" in name:
                return True
            if "light" in name:
                return False
        except Exception:
            pass
    reg = registry_dark()
    return bool(reg)


def resolve_dark(mode: str) -> bool:
    """把 ui.theme 的取值（auto/light/dark）解析成实际是否深色。"""
    mode = (mode or "auto").lower()
    if mode == "dark":
        return True
    if mode == "light":
        return False
    return system_dark()
