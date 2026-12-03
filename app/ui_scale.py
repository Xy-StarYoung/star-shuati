# -*- coding: utf-8 -*-
"""Star刷题工具 · 界面缩放基础设施。

两条通道
--------
1. **QSS 像素缩放**：``scale_qss()`` 把样式表里所有 ``Npx`` 按倍率放大，
   字号再叠一层 ``font_scale``。控件高度、内边距、圆角、边框、字号一次到位，
   这是"整体等比放大"的主力。
2. **布局度量缩放**：``capture()`` 在界面搭好后记下每个布局的原始外边距与
   间距，``apply()`` 按当前倍率重算。切换缩放档位不用重建界面，改完即生效。

约定
----
* ``1px`` 及以下视为发丝线（分隔线、描边），不参与缩放，否则 150% 下边框
  会变成 2px 的粗黑线。
* 所有换算都是幂等的：``apply()`` 永远从"原始值"重算，不是在上次结果上再乘。
"""
import re
import weakref

from PySide6.QtWidgets import QBoxLayout, QGridLayout, QLayout, QWidget

__all__ = ["k", "set_k", "px", "scale_qss", "capture", "apply"]

_SCALE = 1.0
# 布局原始度量：margins(l,t,r,b) + spacing(None 表示跟随样式，不改)
_LAYOUTS = weakref.WeakKeyDictionary()
# 控件原始尺寸约束：(最小宽, 最小高, 最大宽, 最大高)
_WIDGETS = weakref.WeakKeyDictionary()
# Qt 里表示"不限"的哨兵值，不能参与缩放
_UNLIMITED = 16777215


def k() -> float:
    """当前界面缩放倍率（1.0 = 100%）。"""
    return _SCALE


def set_k(value) -> float:
    global _SCALE
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = 1.0
    _SCALE = max(0.75, min(3.0, value))
    return _SCALE


def px(n) -> int:
    """把设计稿里的像素值换算成当前倍率下的像素值。"""
    try:
        v = float(n) * _SCALE
    except (TypeError, ValueError):
        return 0
    return int(round(v)) if v >= 1 else int(v)


# ---------------------------------------------------------------- QSS 缩放
# 先摘出 font-size 的值（要叠加 font_scale），再统一放大其余 px，
# 最后把字号值放回去。用哨兵而不是两次替换，避免字号被连乘两遍。
_FONT_PX = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)px")
_ANY_PX = re.compile(r"(-?\d+(?:\.\d+)?)px")
_SENTINEL = re.compile(r"__FFQFS(\d+)__")


def scale_qss(text: str, scale: float = 1.0, font_scale: float = 1.0) -> str:
    """按倍率放大样式表里的像素值。

    Args:
        text: 已 substitute 过设计令牌的 QSS 文本。
        scale: 界面缩放倍率（作用于内边距、高度、圆角、边框、字号）。
        font_scale: 字号附加倍率（只作用于 ``font-size``）。
    """
    try:
        scale = float(scale)
        font_scale = float(font_scale)
    except (TypeError, ValueError):
        return text
    if abs(scale - 1.0) < 1e-6 and abs(font_scale - 1.0) < 1e-6:
        return text

    def _font(match):
        value = float(match.group(2)) * scale * font_scale
        return "%s__FFQFS%d__" % (match.group(1), max(6, int(round(value))))

    def _px(match):
        raw = float(match.group(1))
        value = raw * scale
        # 发丝线保持原样：1px 描边放大到 2px 会显脏
        if abs(raw) <= 1.0:
            return match.group(0)
        if value >= 0:
            return "%dpx" % max(1, int(round(value)))
        return "-%dpx" % max(1, int(round(abs(value))))

    text = _FONT_PX.sub(_font, text)
    text = _ANY_PX.sub(_px, text)
    return _SENTINEL.sub(lambda m: "%dpx" % int(m.group(1)), text)


# ------------------------------------------------------------ 布局度量缩放
def _spacing_of(layout):
    """取布局间距；``-1`` 表示跟随样式默认值，不能改。"""
    if isinstance(layout, QGridLayout):
        h = layout.horizontalSpacing()
        v = layout.verticalSpacing()
        if h < 0 and v < 0:
            return None
        return (max(0, h), max(0, v))
    if isinstance(layout, QBoxLayout):
        s = layout.spacing()
        return None if s < 0 else (s, s)
    return None


def _remember(layout):
    record = _LAYOUTS.get(layout)
    if record is not None:
        return record
    m = layout.contentsMargins()
    record = ((m.left(), m.top(), m.right(), m.bottom()), _spacing_of(layout))
    try:
        _LAYOUTS[layout] = record
    except TypeError:
        pass
    return record


def _iter_layouts(root):
    """遍历 root 下所有布局。

    布局在 Qt 里是挂到所属 widget 下的 QObject，``findChildren`` 本身就是
    递归的，所以 QStackedWidget 的隐藏页、QScrollArea 的滚动内容都会覆盖到。
    """
    yield from root.findChildren(QLayout)


def capture(root) -> None:
    """界面搭好后调用一次：记下所有布局与控件的原始度量。"""
    for layout in _iter_layouts(root):
        _remember(layout)
    for widget in root.findChildren(QWidget):
        _remember_widget(widget)


def _remember_widget(widget):
    record = _WIDGETS.get(widget)
    if record is not None:
        return record
    # 自己管理缩放的控件（如 RingGauge）不参与统一缩放，
    # 否则"创建时已按倍率算过尺寸"会在这里被再乘一次。
    if widget.property("ff_self_scale"):
        record = (0, 0, _UNLIMITED, _UNLIMITED)
    else:
        record = (widget.minimumWidth(), widget.minimumHeight(),
                  widget.maximumWidth(), widget.maximumHeight())
    try:
        _WIDGETS[widget] = record
    except TypeError:
        pass
    return record


def _bound(value: int) -> bool:
    """只处理显式设置过的约束（0 = 没设，16777215 = 不限）。"""
    return 0 < value < _UNLIMITED


def apply(root) -> None:
    """按当前倍率重算所有布局与控件的尺寸（幂等，可反复调用）。"""
    for layout in _iter_layouts(root):
        (left, top, right, bottom), spacing = _remember(layout)
        layout.setContentsMargins(px(left), px(top), px(right), px(bottom))
        if spacing is None:
            continue
        h, v = spacing
        if isinstance(layout, QGridLayout):
            layout.setHorizontalSpacing(px(h))
            layout.setVerticalSpacing(px(v))
        else:
            layout.setSpacing(px(h))

    for widget in root.findChildren(QWidget):
        min_w, min_h, max_w, max_h = _remember_widget(widget)
        if _bound(min_w):
            widget.setMinimumWidth(px(min_w))
        if _bound(min_h):
            widget.setMinimumHeight(px(min_h))
        if _bound(max_w):
            widget.setMaximumWidth(px(max_w))
        if _bound(max_h):
            widget.setMaximumHeight(px(max_h))
