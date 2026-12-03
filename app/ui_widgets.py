# -*- coding: utf-8 -*-
"""Star刷题工具 · 自绘组件。

这里放的都是 QSS 覆盖不到的图形控件，全部用 ``QPainter`` 画：

* ``FlowLayout``      —— 宽度不够自动折行的流式布局（v1.5 起沿用）
* ``ElidedLabel``     —— 单行文字超出时用省略号截断，绝不压字
* ``RingGauge``       —— 双色圆环仪表（正确率 / 题库进度 / 今日 / 本周）
* ``MiniBarChart``    —— 垂直柱状图，纯展示（首页题型分布 / 考试分数趋势）
* ``WeekBarChart``    —— 7 根柱的近 7 天图，最后一根高亮
* ``MonthHeatmap``    —— 近 30 天活跃热力图（7 列 × N 行，4 档深浅）
* ``AnswerCard``      —— 6 列数字答题卡，四种状态
* ``ArtImage``        —— 圆角图片，完整等比缩放，不裁切

主题切换：每个组件都实现 ``set_tokens(tokens)``，主窗口换主题时统一调用，
所有颜色重新取令牌并 ``update()``，不需要重建控件。
"""
from datetime import date, timedelta

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QPainter, QPainterPath,
    QPen, QPixmap,
)
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QProgressBar, QPushButton,
    QScrollArea, QSizePolicy, QStyle, QVBoxLayout, QWidget,
)

from qt_style import LIGHT, with_alpha
import ui_scale

# 当前主题令牌。窗口换主题时由主窗口调用 set_global_tokens 更新，
# 之后新建的组件直接用最新令牌——避免「动态重建的行拿不到主题色」。
_CURRENT_TOKENS = dict(LIGHT)


def set_global_tokens(tok: dict) -> None:
    """记录当前主题令牌；新建组件用它作为初始值。"""
    global _CURRENT_TOKENS
    _CURRENT_TOKENS = dict(tok or LIGHT)


def repolish(widget: QWidget | None) -> None:
    """动态属性（如 state=ok/err）变化后重新套用 QSS。"""
    if widget is None:
        return
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


# ============================== 流式布局 ==============================


class FlowLayout(QLayout):
    """按行折行的流式布局：宽度足够时横向排列，放不下就换行。"""

    def __init__(self, parent=None, margin=0, h_spacing=-1, v_spacing=-1):
        super().__init__(parent)
        self._items = []
        self._h_space = int(h_spacing)
        self._v_space = int(v_spacing)
        self.setContentsMargins(margin, margin, margin, margin)

    # ----- QLayout 必须实现的接口 -----
    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations()

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize(0, 0)
        for item in self._items:
            if item.isEmpty():
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(),
                      margins.top() + margins.bottom())
        return size

    # ----- 间距 -----
    def horizontalSpacing(self):
        if self._h_space >= 0:
            return self._h_space
        return self._smart_spacing(QStyle.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self):
        if self._v_space >= 0:
            return self._v_space
        return self._smart_spacing(QStyle.PM_LayoutVerticalSpacing)

    def _smart_spacing(self, pixel_metric):
        parent = self.parent()
        if parent is None:
            return 6
        if parent.isWidgetType():
            return parent.style().pixelMetric(pixel_metric, None, parent)
        return parent.spacing()

    # ----- 实际排版 -----
    def _do_layout(self, rect, test_only):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        h_space = self.horizontalSpacing()
        v_space = self.verticalSpacing()
        x = area.x()
        y = area.y()
        line_height = 0

        for item in self._items:
            if item.isEmpty():
                continue  # 隐藏的控件不占位置
            hint = item.sizeHint()
            next_x = x + hint.width() + h_space
            if next_x - h_space > area.right() + 1 and line_height > 0:
                x = area.x()
                y = y + line_height + v_space
                next_x = x + hint.width() + h_space
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + margins.bottom()


# ============================== 单行省略文字 ==============================


class ElidedLabel(QWidget):
    """单行文字，宽度不够时自动加省略号（QLabel 不会自己省略）。"""

    def __init__(self, text: str = "", parent=None, color_key: str = "text",
                 elide: Qt.TextElideMode = Qt.ElideRight):
        super().__init__(parent)
        self._text = str(text)
        self._color_key = color_key
        # v2.0.4.7：路径要"中间省略"，否则只能看到盘符、看不到末级目录
        self._elide = elide
        self._tok = _CURRENT_TOKENS
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(40)

    def setText(self, text: str) -> None:
        text = str(text or "")
        if text != self._text:
            self._text = text
            self.update()

    def text(self) -> str:
        return self._text

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        width = min(max(fm.horizontalAdvance(self._text) + 4, 80), 520)
        return QSize(width, fm.height() + 2)

    def minimumSizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(40, fm.height() + 2)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        fm = self.fontMetrics()
        painter.setPen(QPen(QColor(self._tok.get(self._color_key, "#1a1d23"))))
        text = fm.elidedText(self._text, self._elide, max(0, self.width()))
        painter.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, text)
        painter.end()


# ============================== 环形仪表 ==============================


class RingGauge(QWidget):
    """双色圆环 + 中心百分比 + 下方小字标签。

    Args:
        value: 0~100 的进度值。
        color: 前景弧颜色。
        diameter: 圆环直径（px）。
        thickness: 环宽（px）。
        caption: 环下方的小字说明。
    """

    def __init__(self, value: float = 0, color: str = "", diameter: int = 72,
                 thickness: int = 7, caption: str = "", center: str = "",
                 parent=None):
        super().__init__(parent)
        self._value = max(0.0, min(100.0, float(value)))
        # 存设计稿尺寸，实际像素按当前缩放倍率现算（见 apply_scale）
        self._diameter = int(diameter)
        self._thickness = int(thickness)
        self._caption = str(caption)
        self._center = str(center)
        self._tok = _CURRENT_TOKENS
        self._color = QColor(color or self._tok["accent"])
        self._pad = self._thickness // 2 + 3
        self._side = self._diameter
        # 尺寸自己管，别让 ui_scale.apply 再乘一次倍率
        self.setProperty("ff_self_scale", True)
        self.apply_scale()

    def apply_scale(self) -> None:
        """按当前界面倍率重算环径、环宽与外框尺寸。"""
        self._pad = ui_scale.px(self._thickness) // 2 + ui_scale.px(3)
        self._side = ui_scale.px(self._diameter)
        cap = ui_scale.px(16) + ui_scale.px(2) if self._caption else 0
        box = self._side + 2 * self._pad
        self.setFixedSize(box, box + cap)

    # ----- 外部接口 -----
    def set_value(self, value: float) -> None:
        value = max(0.0, min(100.0, float(value)))
        if abs(value - self._value) > 0.01:
            self._value = value
            self.update()

    def value(self) -> float:
        return self._value

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    # ----- 绘制 -----
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        side = self._side
        ring = QRectF(self._pad, self._pad, side, side)

        # 背景轨道
        pen = QPen(QColor(self._tok["track"]), ui_scale.px(self._thickness))
        pen.setCapStyle(Qt.FlatCap)
        painter.setPen(pen)
        painter.drawArc(ring, 0, 360 * 16)

        # 前景弧：从 12 点方向顺时针
        pen.setColor(self._color)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(ring, 90 * 16, int(-360 * 16 * (self._value / 100.0)))

        # 中心百分比 / 自定义文字
        font = QFont(self.font())
        font.setPixelSize(max(13, int(side * 0.26)))
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QPen(QColor(self._tok["text"])))
        painter.drawText(ring, Qt.AlignCenter,
                         self._center or f"{int(round(self._value))}%")

        # 下方小字
        if self._caption:
            font2 = QFont(self.font())
            font2.setPixelSize(max(11, ui_scale.px(11)))
            font2.setWeight(QFont.Normal)
            painter.setFont(font2)
            painter.setPen(QPen(QColor(self._tok["text3"])))
            cap_rect = QRect(0, int(ring.bottom()) + ui_scale.px(2),
                             self.width(), ui_scale.px(16))
            painter.drawText(cap_rect, Qt.AlignHCenter | Qt.AlignVCenter,
                             self._caption)
        painter.end()


# ============================== 柱状图 ==============================


class MiniBarChart(QWidget):
    """垂直柱状图：柱顶数值、柱底标签。纯展示，不可点击。

    Args:
        data: [(label, value, color)]
        max_value: 归一化上限；None 表示按数据最大值自动归一化。
            考试分数趋势固定用 100，避免 92 分看起来像满分。
    """

    def __init__(self, data=None, max_value=None, parent=None):
        super().__init__(parent)
        self._data = list(data or [])
        self._max_override = max_value
        self._tok = _CURRENT_TOKENS
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumHeight(150)

    # ----- 外部接口 -----
    def set_data(self, data, max_value=None) -> None:
        self._data = list(data or [])
        self._max_override = max_value
        self.update()

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(max(200, 52 * max(1, len(self._data))), 160)

    def minimumSizeHint(self) -> QSize:
        return QSize(180, 140)

    # ----- 几何 -----
    def _bars(self):
        """返回每根柱子的 (x, top, w, h, index)。"""
        if not self._data:
            return []
        left, right = 4, 4
        top_pad, bottom_pad = 22, 24
        avail_w = max(1, self.width() - left - right)
        avail_h = max(1, self.height() - top_pad - bottom_pad)
        values = [float(v) for _, v, _ in self._data]
        max_value = float(self._max_override) if self._max_override else max(values + [1.0])
        max_value = max(max_value, 1.0)
        slot = avail_w / len(self._data)
        bar_w = max(10, min(30, int(slot * 0.5)))
        baseline = top_pad + avail_h
        bars = []
        for index, (_label, value, _color) in enumerate(self._data):
            height = max(2, int(avail_h * (float(value) / max_value)))
            center = left + slot * index + slot / 2
            bars.append((int(center - bar_w / 2), baseline - height, bar_w, height, index))
        return bars

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        if not self._data:
            painter.setPen(QPen(QColor(self._tok["text3"])))
            painter.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            painter.end()
            return

        baseline_y = self.height() - ui_scale.px(24)
        painter.setPen(QPen(QColor(self._tok["divider"]), 1))
        painter.drawLine(4, baseline_y, self.width() - 4, baseline_y)

        font = QFont(self.font())
        font.setPixelSize(max(11, ui_scale.px(11)))
        painter.setFont(font)
        fm = QFontMetrics(font)

        for x, y, w, h, index in self._bars():
            label, value, color = self._data[index]
            path = QPainterPath()
            radius = min(6.0, w / 2.0)
            path.addRoundedRect(QRectF(x, y, w, h), radius, radius)
            painter.fillPath(path, QColor(color))

            painter.setPen(QPen(QColor(self._tok["text2"])))
            painter.drawText(QRect(int(x - 12), y - 18, w + 24, 16),
                             Qt.AlignHCenter | Qt.AlignVCenter, str(value))

            text = str(label)
            text_w = fm.horizontalAdvance(text) + 4
            center = x + w / 2
            painter.drawText(
                QRect(int(center - text_w / 2), baseline_y + 5, int(text_w), 16),
                Qt.AlignHCenter | Qt.AlignVCenter, text)
        painter.end()


class WeekBarChart(QWidget):
    """近 7 天柱状图：最后一根（今天）用强调色，其余用浅色。"""

    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        # data: [(weekday_label, value)]
        self._data = list(data or [])
        self._tok = _CURRENT_TOKENS
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumHeight(140)

    def set_data(self, data) -> None:
        self._data = list(data or [])
        self.update()

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(max(180, 40 * max(1, len(self._data))), 150)

    def minimumSizeHint(self) -> QSize:
        return QSize(160, 130)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        font = QFont(self.font())
        font.setPixelSize(max(11, ui_scale.px(11)))
        painter.setFont(font)

        if not self._data:
            painter.setPen(QPen(QColor(self._tok["text3"])))
            painter.drawText(self.rect(), Qt.AlignCenter, "暂无数据")
            painter.end()
            return

        left, right = 4, 4
        top_pad, bottom_pad = 20, 24
        avail_w = max(1, self.width() - left - right)
        avail_h = max(1, self.height() - top_pad - bottom_pad)
        max_value = max([float(v) for _, v in self._data] + [1.0])
        slot = avail_w / len(self._data)
        bar_w = max(8, min(24, int(slot * 0.48)))
        baseline = top_pad + avail_h
        last = len(self._data) - 1

        painter.setPen(QPen(QColor(self._tok["divider"]), 1))
        painter.drawLine(left, baseline, self.width() - right, baseline)

        for index, (label, value) in enumerate(self._data):
            height = max(2, int(avail_h * (float(value) / max_value)))
            center = left + slot * index + slot / 2
            x = int(center - bar_w / 2)
            y = baseline - height
            color = (QColor(self._tok["accent"]) if index == last
                     else with_alpha(self._tok["accent"], 0.22))
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, bar_w, height),
                                min(5.0, bar_w / 2), min(5.0, bar_w / 2))
            painter.fillPath(path, color)

            painter.setPen(QPen(QColor(self._tok["text2"])))
            painter.drawText(QRect(int(center - 24), y - 17, 48, 15),
                             Qt.AlignHCenter | Qt.AlignVCenter, str(value))
            painter.setPen(QPen(QColor(self._tok["text3"] if index != last
                                       else self._tok["text"])))
            painter.drawText(QRect(int(center - 24), baseline + 4, 48, 16),
                             Qt.AlignHCenter | Qt.AlignVCenter, str(label))
        painter.end()


class MonthHeatmap(QWidget):
    """近 30 天活跃热力图：7 列（周一~周日）× N 行，按当天题量分 4 档。"""

    def __init__(self, days: int = 30, cell: int = 16, gap: int = 4, parent=None):
        super().__init__(parent)
        self._days = int(days)
        # 设计稿尺寸（不动），实际像素由 apply_scale 按界面倍率算
        self._cell0 = int(cell)
        self._gap0 = int(gap)
        self._cell = int(cell)
        self._gap = int(gap)
        self._head = 14
        self._data = {}
        self._tok = _CURRENT_TOKENS
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        # 尺寸自己管，别让 ui_scale.apply 再乘一次（否则 120% 下格子缩在左上角）
        self.setProperty("ff_self_scale", True)
        self.apply_scale()

    def apply_scale(self) -> None:
        """按当前界面倍率重算格子尺寸与外框（v2.0.4.1 修：此前不缩放导致错位）。"""
        self._cell = ui_scale.px(self._cell0)
        self._gap = ui_scale.px(self._gap0)
        self._head = ui_scale.px(14)
        self._resize_to_content()

    def set_data(self, data: dict) -> None:
        self._data = dict(data or {})
        self._resize_to_content()
        self.update()

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    @staticmethod
    def _weekday_short() -> list:
        return ["一", "二", "三", "四", "五", "六", "日"]

    def _rows(self) -> int:
        today = date.today()
        start = today - timedelta(days=self._days - 1)
        grid_start = start - timedelta(days=start.weekday())
        return max(1, ((today - grid_start).days // 7) + 1)

    def _resize_to_content(self) -> None:
        width = 7 * self._cell + 6 * self._gap
        height = self._head + self._rows() * (self._cell + self._gap)
        self.setFixedSize(width, height)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        font = QFont(self.font())
        font.setPixelSize(max(11, ui_scale.px(11)))
        painter.setFont(font)
        painter.setPen(QPen(QColor(self._tok["text3"])))
        for index, label in enumerate(self._weekday_short()):
            x = index * (self._cell + self._gap)
            painter.drawText(QRect(x, 0, self._cell, self._head - ui_scale.px(2)),
                             Qt.AlignHCenter | Qt.AlignVCenter, label)

        counts = []
        for value in self._data.values():
            if isinstance(value, dict):
                counts.append(int(value.get("t", 0) or 0))
        max_count = max(counts + [0])

        today = date.today()
        start = today - timedelta(days=self._days - 1)
        grid_start = start - timedelta(days=start.weekday())

        # 空态（一道题都没有）不写文案：卡片右侧已经有「从 v1.6 开始记录每日题量」，
        # 以前这里再画一遍，同一句话出现两次。现在照常铺 30 个空格子即可。
        cursor = grid_start
        row = 0
        while cursor <= today:
            for col in range(7):
                x = col * (self._cell + self._gap)
                y = self._head + row * (self._cell + self._gap)
                in_range = start <= cursor <= today
                count = 0
                if in_range:
                    rec = self._data.get(cursor.isoformat()) or {}
                    count = int(rec.get("t", 0) or 0) if isinstance(rec, dict) else 0
                if not in_range:
                    color = with_alpha(self._tok["track"], 0.4)
                elif count <= 0:
                    color = QColor(self._tok["track"])
                else:
                    ratio = count / max_count
                    if ratio <= 0.25:
                        alpha = 0.25
                    elif ratio <= 0.5:
                        alpha = 0.45
                    elif ratio <= 0.75:
                        alpha = 0.70
                    else:
                        alpha = 1.0
                    color = with_alpha(self._tok["accent"], alpha)
                painter.setPen(Qt.NoPen)
                painter.setBrush(color)
                painter.drawRoundedRect(QRect(x, y, self._cell, self._cell), 3, 3)
                cursor += timedelta(days=1)
            row += 1
        painter.end()


# ============================== 答题卡 ==============================

_STATE_DONE = "done"
_STATE_CURRENT = "current"
_STATE_MARKED = "marked"
_STATE_TODO = "todo"
# v2.0.2：答对 / 答错（答题卡上直接上绿 / 红）
_STATE_RIGHT = "right"
_STATE_WRONG = "wrong"


def state_for(index: int, current: int, answered: set, marked: set,
              results: dict = None) -> str:
    """统一的状态判定。

    v2.0.2 起已作答的格子按对错上色（对绿错红），判断顺序：
    当前 > 对/错 > 标记 > 已答 > 未答。当前题永远用描边标出来，
    否则翻页时会看不出自己在哪一题。
    """
    if index == current:
        return _STATE_CURRENT
    if results:
        verdict = results.get(index)
        if verdict is True:
            return _STATE_RIGHT
        if verdict is False:
            return _STATE_WRONG
    if index in marked:
        return _STATE_MARKED
    if index in answered:
        return _STATE_DONE
    return _STATE_TODO


class AnswerCard(QWidget):
    """6 列数字答题卡。

    ``set_states(["done", "current", "todo", ...])`` 逐格设置状态，
    点任意数字发 ``jumped(0 基下标)``。
    """

    jumped = Signal(int)

    def __init__(self, columns: int = 6, parent=None):
        super().__init__(parent)
        self._columns = int(columns)
        self._states: list = []
        self._buttons: list = []
        self._tok = _CURRENT_TOKENS
        self._limit = 0          # 滚动视口高度上限（0 = 用默认 470）

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        title = QLabel("答题卡")
        title.setObjectName("cardTitle")
        self._count_lbl = QLabel("0/0")
        self._count_lbl.setObjectName("muted")
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self._count_lbl)
        self._header = header
        root.addLayout(header)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("plainScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setMinimumHeight(120)
        self._scroll.setMaximumHeight(470)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)
        self._scroll.setWidget(self._grid_host)
        root.addWidget(self._scroll, 1)

        self._legend = QLabel("")
        self._legend.setObjectName("legend")
        self._legend.setTextFormat(Qt.RichText)
        self._legend.setWordWrap(True)
        root.addWidget(self._legend)
        self._refresh_legend()

    # ----- 外部接口 -----
    def set_states(self, states) -> None:
        states = [str(s or _STATE_TODO) for s in (states or [])]
        self._states = states
        self._ensure_buttons(len(states))
        for index, btn in enumerate(self._buttons):
            state = states[index] if index < len(states) else _STATE_TODO
            btn.setVisible(index < len(states))
            if btn.property("state") != state:
                btn.setProperty("state", state)
                repolish(btn)
        answered = sum(1 for s in states if s in (_STATE_DONE, _STATE_MARKED))
        self._count_lbl.setText(f"{answered}/{len(states)}")
        self._fit_rows(len(states))

    def _fit_rows(self, count: int) -> None:
        """按行数收紧滚动区高度：题目少时不留一大片空灰底。"""
        import ui_scale

        rows = max(1, (count + self._columns - 1) // self._columns)
        cell = ui_scale.px(30)          # 与 QSS 里的 min-height 对齐
        gap = ui_scale.px(self._grid.spacing() or 4)
        step = cell + gap
        # v2.0.4.8：原来自己算 rows*step-gap+4，比真实内容矮 7px，
        # 60 题明明放得下也会冒出滚动条。改为问布局要真实高度。
        self._grid_host.adjustSize()
        needed = max(self._grid_host.sizeHint().height(),
                     self._grid_host.minimumSizeHint().height(),
                     rows * step - gap + 4)
        cap = self._limit if self._limit > 0 else ui_scale.px(470)
        if needed <= cap + ui_scale.px(2):
            height = needed + ui_scale.px(2)
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        else:
            # 高度必须整行对齐，否则最下面一行会被切掉一半
            fit_rows = max(1, int((cap - 4 + gap) // step))
            height = fit_rows * step - gap + 4
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        floor = min(ui_scale.px(120), cap)
        height = max(height, floor)
        self._scroll.setMinimumHeight(height)
        self._scroll.setMaximumHeight(height)

    def add_header_widget(self, widget) -> None:
        """把外部控件插到标题行（v2.0.5：标记 / 收藏搬到这里）。

        插在「0/60」计数左边，顺序是「答题卡 … 标记 ★ 0/60」。
        """
        self._header.insertWidget(self._header.count() - 1, widget)

    def set_legend_visible(self, visible: bool) -> None:
        """图例是否留在卡片内（v2.0.4.8）。

        答题页主卡把图例挪到「交卷」上方，这里传 False；
        抽屉里没有交卷按钮，保持 True。
        """
        self._legend.setVisible(bool(visible))

    def legend_html(self) -> str:
        """图例的富文本，外部要复用时取它，避免两处样式走偏。"""
        return self._legend.text()

    def set_height_limit(self, height: int) -> None:
        """限定滚动视口高度（<=0 表示恢复默认上限）。"""
        height = max(0, int(height))
        if height == self._limit:
            return
        self._limit = height
        self._fit_rows(len(self._states))

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self._refresh_legend()
        for btn in self._buttons:
            repolish(btn)
        self.update()

    def states(self):
        return list(self._states)

    # ----- 内部 -----
    def _refresh_legend(self) -> None:
        self._legend.setText(
            '<span style="color:%s">■</span> 答对　'
            '<span style="color:%s">■</span> 答错　'
            '<span style="color:%s">▢</span> 当前　'
            '<span style="color:%s">■</span> 未答　'
            '<span style="color:%s">■</span> 标记' % (
                self._tok["ok"], self._tok["err"], self._tok["accent"],
                self._tok["track"], self._tok["mark"]))

    def _ensure_buttons(self, count: int) -> None:
        while len(self._buttons) < count:
            index = len(self._buttons)
            btn = QPushButton(str(index + 1))
            btn.setObjectName("cardCell")
            btn.setProperty("state", _STATE_TODO)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumWidth(20)   # 高度交给 QSS 的 min-height，缩放才能跟着变
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda _=False, i=index: self.jumped.emit(i))
            row, col = divmod(index, self._columns)
            self._grid.addWidget(btn, row, col)
            self._buttons.append(btn)
        while len(self._buttons) > count:
            btn = self._buttons.pop()
            self._grid.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        for col in range(self._columns):
            self._grid.setColumnStretch(col, 1)
        # 末尾加一行弹性行：按钮从顶部排列，避免整体垂直居中
        rows = (max(count, 1) + self._columns - 1) // self._columns
        for r in range(self._grid.rowCount()):
            self._grid.setRowStretch(r, 0)
        self._grid.setRowStretch(rows, 1)


# ============================== 图片 ==============================


class ArtImage(QWidget):
    """圆角图片。原图完整显示（KeepAspectRatio），不裁切、不加任何遮罩。"""

    def __init__(self, path=None, size: int = 130, radius: int = 9, parent=None):
        super().__init__(parent)
        self._size = int(size)
        self._radius = int(radius)
        self._tok = _CURRENT_TOKENS
        self._pixmap = QPixmap()
        if path:
            self._pixmap = QPixmap(str(path))
        # 缩放结果按 (源, 目标尺寸) 缓存：paintEvent 里做 SmoothTransformation
        # 是每帧一次的重采样，滚动/重绘时白烧 CPU（v2.0.4.1）
        self._scaled = QPixmap()
        self._scaled_key = None
        self.setFixedSize(self._size, self._size)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def _scaled_pixmap(self) -> QPixmap:
        if self._pixmap.isNull():
            return self._pixmap
        key = (self._pixmap.cacheKey(), self.width(), self.height())
        if self._scaled_key == key and not self._scaled.isNull():
            return self._scaled
        self._scaled = self._pixmap.scaled(
            self.width(), self.height(),
            Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._scaled_key = key
        return self._scaled

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.setClipPath(path)

        if self._pixmap.isNull():
            painter.fillPath(path, QColor(self._tok["track"]))
            painter.setPen(QPen(QColor(self._tok["text3"])))
            font = QFont(self.font())
            font.setPixelSize(max(11, ui_scale.px(11)))
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignCenter, "图片缺失")
        else:
            # 完整等比缩放，居中留白，绝不裁切（结果已缓存）
            scaled = self._scaled_pixmap()
            painter.drawPixmap(
                int((self.width() - scaled.width()) / 2),
                int((self.height() - scaled.height()) / 2),
                scaled)

        painter.setClipping(False)
        painter.setPen(QPen(QColor(self._tok["border"]), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect, self._radius, self._radius)
        painter.end()


# ============================== 彩色图标 ==============================
# 侧栏、设置分类、主题卡等处用的小图标：统一 24 单位网格手绘，
# 颜色由调用方指定（不同条目用不同颜色），不依赖 emoji 或外部图片。

def _glyph_paths(painter: QPainter, kind: str, s: float, color: QColor) -> None:
    pen = QPen(color, max(1.3, s / 14.0))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)

    def L(x1, y1, x2, y2):
        painter.drawLine(int(s * x1), int(s * y1), int(s * x2), int(s * y2))

    if kind == "home":
        painter.drawPolyline([QPoint(int(s * .16), int(s * .46)),
                              QPoint(int(s * .5), int(s * .18)),
                              QPoint(int(s * .84), int(s * .46))])
        painter.drawPolyline([QPoint(int(s * .24), int(s * .44)),
                              QPoint(int(s * .24), int(s * .82)),
                              QPoint(int(s * .76), int(s * .82)),
                              QPoint(int(s * .76), int(s * .44))])
    elif kind == "practice":
        painter.drawPolyline([QPoint(int(s * .22), int(s * .78)),
                              QPoint(int(s * .26), int(s * .62)),
                              QPoint(int(s * .66), int(s * .22)),
                              QPoint(int(s * .78), int(s * .34)),
                              QPoint(int(s * .38), int(s * .74))])
        L(.22, .78, .36, .74)
    elif kind == "exam":
        pen2 = QPen(color, max(1.3, s / 14.0))
        painter.setPen(pen2)
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        L(.5, .34, .5, .52)
        L(.5, .52, .64, .60)
    elif kind == "list":
        for i, w in enumerate((.46, .40, .30)):
            y = .3 + i * .2
            painter.drawEllipse(QRectF(s * .18, s * (y - .035), s * .07, s * .07))
            L(.35, y, .35 + w, y)
    elif kind == "stats":
        L(.18, .82, .82, .82)
        painter.drawRect(QRectF(s * .24, s * .52, s * .13, s * .24))
        painter.drawRect(QRectF(s * .44, s * .36, s * .13, s * .40))
        painter.drawRect(QRectF(s * .64, s * .22, s * .13, s * .54))
    elif kind == "settings":
        painter.drawEllipse(QRectF(s * .36, s * .36, s * .28, s * .28))
        for dx, dy in ((0, -.36), (0, .36), (-.36, 0), (.36, 0),
                       (-.26, -.26), (.26, .26), (-.26, .26), (.26, -.26)):
            L(.5 + dx * .72, .5 + dy * .72, .5 + dx, .5 + dy)
    elif kind == "theme":
        painter.drawEllipse(QRectF(s * .16, s * .16, s * .68, s * .68))
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        for cx, cy in ((.38, .38), (.62, .38), (.5, .62)):
            painter.drawEllipse(QRectF(s * cx - s * .05, s * cy - s * .05,
                                       s * .1, s * .1))
    elif kind == "zoom":
        # 放大镜 + 中间的加号，代表「缩放」
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .46, s * .46))
        L(.62, .62, .84, .84)
        L(.31, .41, .51, .41)
        L(.41, .31, .41, .51)
    elif kind == "window":
        # 一个窗口：外框 + 标题栏 + 右侧两个小点（最小化/关闭的意思）
        painter.drawRoundedRect(QRectF(s * .16, s * .22, s * .68, s * .56),
                                s * .09, s * .09)
        L(.16, .40, .84, .40)
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(s * .62, s * .28, s * .05, s * .05))
        painter.drawEllipse(QRectF(s * .70, s * .28, s * .05, s * .05))
        painter.setPen(QPen(color, max(1.3, s / 14.0)))
        painter.setBrush(Qt.NoBrush)
    elif kind == "bank":
        painter.drawEllipse(QRectF(s * .22, s * .2, s * .56, s * .18))
        L(.22, .29, .22, .71)
        L(.78, .29, .78, .71)
        painter.drawArc(QRectF(s * .22, s * .62, s * .56, s * .18), 180 * 16, 180 * 16)
        painter.drawArc(QRectF(s * .22, s * .46, s * .56, s * .18), 180 * 16, 180 * 16)
    elif kind == "ai":
        L(.5, .16, .5, .84)
        L(.16, .5, .84, .5)
        L(.28, .28, .72, .72)
        L(.72, .28, .28, .72)
    elif kind == "quiz":
        painter.drawRoundedRect(QRectF(s * .18, s * .18, s * .64, s * .64), s * .12, s * .12)
        painter.drawPolyline([QPoint(int(s * .34), int(s * .52)),
                              QPoint(int(s * .46), int(s * .64)),
                              QPoint(int(s * .68), int(s * .40))])
    elif kind == "info":
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QRectF(s * .455, s * .3, s * .09, s * .09))
        painter.setPen(QPen(color, max(1.3, s / 14.0)))
        L(.5, .46, .5, .68)
    elif kind == "sun":
        painter.drawEllipse(QRectF(s * .34, s * .34, s * .32, s * .32))
        for i in range(8):
            import math as _m
            a = _m.radians(i * 45)
            L(.5 + .28 * _m.cos(a), .5 + .28 * _m.sin(a),
              .5 + .40 * _m.cos(a), .5 + .40 * _m.sin(a))
    elif kind == "moon":
        outer = QPainterPath()
        outer.addEllipse(QRectF(s * .2, s * .2, s * .6, s * .6))
        inner = QPainterPath()
        inner.addEllipse(QRectF(s * .34, s * .12, s * .6, s * .6))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(outer.subtracted(inner))
    elif kind == "auto":
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        half = QPainterPath()
        half.addRect(QRectF(s * .18, s * .18, s * .32, s * .64))
        clip = QPainterPath()
        clip.addEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(half.intersected(clip))
    elif kind == "doc":
        # 一张纸：右上折角 + 两条横线
        painter.drawPolyline([
            QPoint(int(s * .62), int(s * .18)),
            QPoint(int(s * .78), int(s * .34)),
            QPoint(int(s * .78), int(s * .82)),
            QPoint(int(s * .22), int(s * .82)),
            QPoint(int(s * .22), int(s * .18)),
            QPoint(int(s * .62), int(s * .18)),
            QPoint(int(s * .62), int(s * .34)),
            QPoint(int(s * .78), int(s * .34)),
        ])
        L(.32, .50, .68, .50)
        L(.32, .64, .68, .64)
    elif kind == "plus":
        L(.5, .22, .5, .78)
        L(.22, .5, .78, .5)
    elif kind == "check":
        painter.drawPolyline([
            QPoint(int(s * .20), int(s * .54)),
            QPoint(int(s * .42), int(s * .74)),
            QPoint(int(s * .80), int(s * .30)),
        ])
    elif kind == "download":
        L(.5, .18, .5, .64)
        painter.drawPolyline([
            QPoint(int(s * .32), int(s * .46)),
            QPoint(int(s * .5), int(s * .64)),
            QPoint(int(s * .68), int(s * .46)),
        ])
        L(.20, .78, .80, .78)
    elif kind == "layers":
        # 三个叠起来的菱形（题型分类）
        for dy in (.0, .14, .28):
            painter.drawPolyline([
                QPoint(int(s * .50), int(s * (.18 + dy))),
                QPoint(int(s * .80), int(s * (.32 + dy))),
                QPoint(int(s * .50), int(s * (.46 + dy))),
                QPoint(int(s * .20), int(s * (.32 + dy))),
                QPoint(int(s * .50), int(s * (.18 + dy))),
            ])
    elif kind == "chevLeft":
        L(.62, .18, .36, .50)
        L(.36, .50, .62, .82)
    # ---- v2.0.2 沉浸式顶栏：窗口按钮 ----
    elif kind == "winMin":
        L(.24, .50, .76, .50)
    elif kind == "winMax":
        painter.drawRoundedRect(QRectF(s * .26, s * .26, s * .48, s * .48), s * .04, s * .04)
    elif kind == "winRestore":
        painter.drawRoundedRect(QRectF(s * .20, s * .32, s * .40, s * .40), s * .04, s * .04)
        painter.drawPolyline([
            QPoint(int(s * .34), int(s * .32)),
            QPoint(int(s * .34), int(s * .22)),
            QPoint(int(s * .80), int(s * .22)),
            QPoint(int(s * .80), int(s * .62)),
            QPoint(int(s * .62), int(s * .62)),
        ])
    elif kind == "winClose":
        L(.28, .28, .72, .72)
        L(.72, .28, .28, .72)
    # ---- v2.0.2 关于页 / 首页 / 设置用的小图标 ----
    elif kind == "mail":
        painter.drawRoundedRect(QRectF(s * .16, s * .26, s * .68, s * .48), s * .06, s * .06)
        painter.drawPolyline([
            QPoint(int(s * .20), int(s * .30)),
            QPoint(int(s * .50), int(s * .54)),
            QPoint(int(s * .80), int(s * .30)),
        ])
    elif kind == "copy":
        painter.drawRoundedRect(QRectF(s * .18, s * .18, s * .44, s * .44), s * .08, s * .08)
        painter.drawPolyline([
            QPoint(int(s * .38), int(s * .66)),
            QPoint(int(s * .38), int(s * .82)),
            QPoint(int(s * .82), int(s * .82)),
            QPoint(int(s * .82), int(s * .38)),
            QPoint(int(s * .66), int(s * .38)),
        ])
    elif kind == "heart":
        path = QPainterPath()
        path.moveTo(s * .50, s * .82)
        path.cubicTo(s * .06, s * .54, s * .18, s * .16, s * .50, s * .34)
        path.cubicTo(s * .82, s * .16, s * .94, s * .54, s * .50, s * .82)
        painter.drawPath(path)
    elif kind == "flame":
        path = QPainterPath()
        path.moveTo(s * .50, s * .16)
        path.cubicTo(s * .66, s * .34, s * .82, s * .44, s * .78, s * .62)
        path.cubicTo(s * .74, s * .80, s * .62, s * .86, s * .50, s * .86)
        path.cubicTo(s * .34, s * .86, s * .22, s * .74, s * .26, s * .58)
        path.cubicTo(s * .28, s * .48, s * .40, s * .44, s * .42, s * .30)
        path.cubicTo(s * .44, s * .24, s * .46, s * .20, s * .50, s * .16)
        painter.drawPath(path)
    elif kind == "target":
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        painter.drawEllipse(QRectF(s * .34, s * .34, s * .32, s * .32))
        painter.setBrush(color)
        painter.drawEllipse(QRectF(s * .455, s * .455, s * .09, s * .09))
    elif kind == "clock":
        painter.drawEllipse(QRectF(s * .18, s * .18, s * .64, s * .64))
        L(.5, .50, .5, .30)
        L(.5, .50, .66, .58)
    elif kind == "shield":
        painter.drawPolyline([
            QPoint(int(s * .50), int(s * .16)),
            QPoint(int(s * .82), int(s * .28)),
            QPoint(int(s * .82), int(s * .52)),
            QPoint(int(s * .50), int(s * .84)),
            QPoint(int(s * .18), int(s * .52)),
            QPoint(int(s * .18), int(s * .28)),
            QPoint(int(s * .50), int(s * .16)),
        ])
    elif kind == "spark":
        painter.drawPolyline([
            QPoint(int(s * .50), int(s * .14)),
            QPoint(int(s * .58), int(s * .42)),
            QPoint(int(s * .86), int(s * .50)),
            QPoint(int(s * .58), int(s * .58)),
            QPoint(int(s * .50), int(s * .86)),
            QPoint(int(s * .42), int(s * .58)),
            QPoint(int(s * .14), int(s * .50)),
            QPoint(int(s * .42), int(s * .42)),
            QPoint(int(s * .50), int(s * .14)),
        ])
    elif kind == "user":
        painter.drawEllipse(QRectF(s * .34, s * .18, s * .32, s * .32))
        painter.drawArc(QRectF(s * .18, s * .52, s * .64, s * .52), 0, 180 * 16)
    elif kind == "folder":
        painter.drawPolyline([
            QPoint(int(s * .16), int(s * .78)),
            QPoint(int(s * .16), int(s * .26)),
            QPoint(int(s * .44), int(s * .26)),
            QPoint(int(s * .50), int(s * .36)),
            QPoint(int(s * .84), int(s * .36)),
            QPoint(int(s * .84), int(s * .78)),
            QPoint(int(s * .16), int(s * .78)),
        ])
    elif kind == "table":
        painter.drawRoundedRect(QRectF(s * .16, s * .22, s * .68, s * .56), s * .06, s * .06)
        L(.16, .40, .84, .40)
        L(.16, .60, .84, .60)
        L(.44, .22, .44, .78)
    elif kind == "chevDown":
        L(.26, .38, .50, .62)
        L(.50, .62, .74, .38)
    elif kind == "grip":
        for dx in (.34, .50, .66):
            for dy in (.34, .50, .66):
                painter.setBrush(color)
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QRectF(s * dx - s * .035, s * dy - s * .035,
                                           s * .07, s * .07))
    elif kind == "chevRight":
        L(.38, .18, .64, .50)
        L(.64, .50, .38, .82)


def glyph_pixmap(kind: str, size: int = 18, color: str = "#2f6fed",
                 dpr: float = 1.0) -> QPixmap:
    """把 ``kind`` 图标画成高清 QPixmap（可直接给 QPushButton.setIcon）。"""
    side = max(8, int(round(size * max(1.0, dpr))))
    pm = QPixmap(side, side)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing, True)
    _glyph_paths(painter, kind, side, QColor(color))
    painter.end()
    pm.setDevicePixelRatio(max(1.0, dpr))
    return pm


def glyph_icon(kind: str, size: int = 18, color: str = "#2f6fed"):
    from PySide6.QtGui import QIcon

    dpr = 1.0
    try:
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            dpr = screen.devicePixelRatio()
    except Exception:
        dpr = 1.0
    return QIcon(glyph_pixmap(kind, size, color, dpr))


# ============================== v1.7 设计系统控件 ==============================


class WrapLabel(QLabel):
    """自动换行的 QLabel，按实际宽度同步最小高度。

    Qt 的 QLabel 开了 wordWrap 之后，sizeHint 的高度并不总是跟随宽度变化，
    放在纵向布局里会出现「两行文字挤在一行的高度里、互相重叠」。这里在
    resize 时用 heightForWidth 把最小高度钉住，布局就不会压扁它。
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__(str(text), parent)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self._last_w = -1

    def _sync_height(self) -> None:
        width = self.width()
        if width <= 0 or width == self._last_w:
            return
        needed = self.heightForWidth(width)
        if needed > 0:
            self._last_w = width
            self.setMinimumHeight(needed)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height()

    def setText(self, text: str) -> None:  # noqa: N802 （Qt 命名）
        super().setText(text)
        self._last_w = -1
        self._sync_height()


class EmptyState(QFrame):
    """虚线空状态卡：图标 + 标题 + 说明 + 可选按钮 + 可选脚注，整体垂直居中。

    Args:
        kind: 图标种类（见 ``_glyph_paths``），默认 "doc"。
        title / desc / hint: 标题、说明、脚注文字。
        icon_size: 图标像素尺寸（放在 56×56 的 accentSoft 圆角底里）。
        min_height: >0 时设置整体最小高度。
    """

    def __init__(self, kind: str = "doc", title: str = "", desc: str = "",
                 hint: str = "", icon_size: int = 28, min_height: int = 0,
                 parent=None):
        super().__init__(parent)
        self.setObjectName("emptyBox")
        if min_height > 0:
            self.setMinimumHeight(int(min_height))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 28, 24, 24)
        lay.setSpacing(10)
        # 注意：这里不能用 lay.setAlignment(Qt.AlignCenter)——居中对齐会让
        # wordWrap 的 QLabel 只拿到最小高度，长文案会被压扁重叠。
        # 改成上下各加一个 stretch，内容自然居中且高度正确。
        lay.addStretch(1)

        # 图标底座：56×56 accentSoft 圆角方块，图标居中
        wrap = QFrame()
        wrap.setObjectName("emptyIconWrap")
        wrap.setFixedSize(56, 56)
        wrap_lay = QVBoxLayout(wrap)
        wrap_lay.setContentsMargins(0, 0, 0, 0)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(glyph_pixmap(kind, int(icon_size),
                                        _CURRENT_TOKENS.get("accent", "#2f6fed"),
                                        2.0))
        icon_lbl.setAlignment(Qt.AlignCenter)
        wrap_lay.addWidget(icon_lbl)
        lay.addWidget(wrap, 0, Qt.AlignHCenter)

        # 文字列：整列限宽 520 居中，标签铺满这一列才不会被挤成窄条
        col = QWidget()
        col.setObjectName("row")
        col.setMinimumWidth(400)
        col.setMaximumWidth(520)
        col_lay = QVBoxLayout(col)
        col_lay.setContentsMargins(0, 0, 0, 0)
        col_lay.setSpacing(8)

        if title:
            t = WrapLabel(str(title))
            t.setObjectName("emptyTitle")
            t.setAlignment(Qt.AlignCenter)
            col_lay.addWidget(t)

        if desc:
            d = WrapLabel(str(desc))
            d.setObjectName("emptyDesc")
            d.setAlignment(Qt.AlignCenter)
            col_lay.addWidget(d)

        lay.addWidget(col, 0, Qt.AlignHCenter)

        # 按钮行：水平居中，add_button 往这里塞
        self._btn_row = QHBoxLayout()
        self._btn_row.setContentsMargins(0, 0, 0, 0)
        self._btn_row.setSpacing(10)
        self._btn_row.addStretch(1)
        self._btn_row.addStretch(1)
        lay.addLayout(self._btn_row)

        if hint:
            hcol = QWidget()
            hcol.setObjectName("row")
            hcol.setMinimumWidth(320)
            hcol.setMaximumWidth(460)
            h_lay = QVBoxLayout(hcol)
            h_lay.setContentsMargins(0, 0, 0, 0)
            h = WrapLabel(str(hint))
            h.setObjectName("emptyHint")
            h.setAlignment(Qt.AlignCenter)
            h_lay.addWidget(h)
            lay.addWidget(hcol, 0, Qt.AlignHCenter)

        lay.addStretch(1)

    def add_button(self, text: str, primary: bool = True, slot=None) -> QPushButton:
        """加一个按钮；primary 用强调底色，否则用 ghost 描边样式。返回按钮。"""
        btn = QPushButton(str(text))
        btn.setObjectName("primary" if primary else "ghost")
        btn.setCursor(Qt.PointingHandCursor)
        if slot is not None:
            btn.clicked.connect(slot)
        # 插到两个 stretch 之间，保持居中
        self._btn_row.insertWidget(self._btn_row.count() - 1, btn)
        return btn


class StepCard(QFrame):
    """三步引导里的一张小卡：编号方块 + 标题 + 说明。"""

    def __init__(self, index: int, title: str, desc: str, parent=None):
        super().__init__(parent)
        self.setObjectName("stepCard")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        no = QLabel(str(index))
        no.setObjectName("stepNo")
        no.setFixedSize(20, 20)
        no.setAlignment(Qt.AlignCenter)
        head.addWidget(no)
        title_lbl = QLabel(str(title))
        title_lbl.setObjectName("stepTitle")
        head.addWidget(title_lbl, 0, Qt.AlignVCenter)
        lay.addLayout(head)

        d = WrapLabel(str(desc))
        d.setObjectName("stepDesc")
        lay.addWidget(d)


class InfoStrip(QWidget):
    """底部一行灰色小字信息条，各部分用 · 分隔。

    用流式布局而不是 QHBoxLayout：150% 缩放下几段文字放不进一行时自动折行，
    否则整页会被这条小字撑出横向滚动条。
    """

    def __init__(self, parts=None, parent=None):
        super().__init__(parent)
        self.setObjectName("infoStrip")
        self._lay = FlowLayout(self, h_spacing=0, v_spacing=2)
        self.set_parts(parts or [])

    def set_parts(self, parts) -> None:
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        cleaned = [str(p) for p in (parts or []) if p]
        for i, text in enumerate(cleaned):
            if i > 0:
                sep = QLabel("·")
                sep.setObjectName("infoStripText")
                sep.setContentsMargins(6, 0, 6, 0)
                self._lay.addWidget(sep)
            lbl = QLabel(text)
            lbl.setObjectName("infoStripText")
            self._lay.addWidget(lbl)


class KpiTile(QFrame):
    """指标小卡：上方标签、下方大数值 + 单位，可选脚注 + 可选细进度条。

    tone: "" / "ok" / "warn" / "err"，控制数值颜色（QSS 属性选择器）。
    """

    def __init__(self, label: str = "", value: str = "0", unit: str = "",
                 sub: str = "", ratio=None, tone: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("kpiTile")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(4)

        self._label = QLabel(str(label))
        self._label.setObjectName("kpiLabel")
        lay.addWidget(self._label)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self._value = QLabel(str(value))
        self._value.setObjectName("kpiValue")
        self._unit = QLabel("")
        self._unit.setObjectName("kpiUnit")
        self._unit.setAlignment(Qt.AlignBottom | Qt.AlignLeft)
        row.addWidget(self._value)
        row.addWidget(self._unit)
        row.addStretch(1)
        lay.addLayout(row)

        self._sub = QLabel("")
        self._sub.setObjectName("kpiSub")
        self._sub.setVisible(False)
        lay.addWidget(self._sub)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(3)
        self._bar.setVisible(False)
        lay.addWidget(self._bar)

        self.set_value(value, unit, sub, ratio)
        self.set_tone(tone)

    def set_value(self, value=None, unit=None, sub=None, ratio=None) -> None:
        if value is not None:
            self._value.setText(str(value))
        if unit is not None:
            text = str(unit)
            self._unit.setText(text)
            self._unit.setVisible(bool(text))
        if sub is not None:
            text = str(sub)
            self._sub.setText(text)
            self._sub.setVisible(bool(text))
        if ratio is not None:
            self._bar.setValue(int(max(0.0, min(1.0, float(ratio))) * 100))
            self._bar.setVisible(True)

    def set_tone(self, tone: str) -> None:
        tone = str(tone or "")
        if tone not in ("", "ok", "warn", "err"):
            tone = ""
        self._value.setProperty("tone", tone)
        repolish(self._value)


# ============================== 侧栏拖拽手柄 ==============================


class SidebarGrip(QWidget):
    """贴在侧栏右边缘的一条 6px 拖拽带，用来自由调宽度。

    作为侧栏的子控件悬浮在边缘上，不占布局空间，所以不会挤出一条缝；
    悬停变左右箭头光标，拖动时持续发 ``dragged(新宽度)``。
    """

    dragged = Signal(int)
    released = Signal(int)

    WIDTH = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("sidebarGrip")
        self.setCursor(Qt.SplitHCursor)
        self.setToolTip("拖动调整侧边栏宽度，双击恢复默认")
        self.setFixedWidth(self.WIDTH)
        self._press_x = None
        self._start_w = 0

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press_x = event.globalPosition().toPoint().x()
            self._start_w = self.parent().width() if self.parent() else 0
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_x is None:
            return
        delta = event.globalPosition().toPoint().x() - self._press_x
        self.dragged.emit(int(self._start_w + delta))
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._press_x is not None:
            self._press_x = None
            self.released.emit(self.parent().width() if self.parent() else 0)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.released.emit(-1)      # -1 = 恢复默认宽度
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


def current_tokens() -> dict:
    """给弹窗之类临时控件取当前主题色用。"""
    return _CURRENT_TOKENS


# ========================= v2.0.2 侧栏导航按钮 =========================

# v2.0.3：每个导航项一个自己的颜色，配一块淡色圆角底，比纯灰图标更年轻
NAV_TINTS = {
    # 键用「字形名」（NavButton 传进来的 kind 就是字形名），旧别名一并保留
    "home": "#3b82f6",       # 首页 · 蓝
    "bank": "#f59e0b",       # 题库中心 · 琥珀
    "banks": "#f59e0b",
    "practice": "#8b5cf6",   # 练习中心 · 紫
    "exam": "#14b8a6",       # 模拟考试 · 青
    "list": "#ef4444",       # 错题回顾 · 红
    "wrong": "#ef4444",
    "heart": "#ec4899",      # 我的收藏 · 粉
    "fav": "#ec4899",
    "settings": "#64748b",   # 设置 · 石板灰
    # v2.0.4.1：设置页左侧分类用同一套彩色图标（此前 theme/ai/quiz/info
    # 不在表里，全都落到默认石板灰，看起来只有「题库管理」是彩的）
    "theme": "#3b82f6",      # 外观 · 蓝
    "ai": "#8b5cf6",         # AI 出题 · 紫
    "quiz": "#14b8a6",       # 答题 · 青
    "info": "#ec4899",       # 关于 · 粉
}

_NAV_ICON_CACHE = {}


def nav_tinted_pixmap(kind: str, size: int = 22, color: str = "#3b82f6",
                      dpr: float = 1.0, active: bool = False) -> QPixmap:
    """彩色导航图标：淡色圆角底 + 同色描边字形，按物理像素渲染（高分屏不糊）。

    Args:
        size: 逻辑像素边长（设计稿口径）。
        active: 选中态，底色更实一点。
    """
    key = (kind, int(size), color, round(float(dpr), 2), bool(active))
    cached = _NAV_ICON_CACHE.get(key)
    if cached is not None:
        return cached

    dpr = max(1.0, float(dpr))
    side = max(10, int(round(size * dpr)))
    pm = QPixmap(side, side)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)

    tint = QColor(color)
    base = QColor(tint)
    base.setAlpha(64 if active else 34)
    radius = side * 0.30
    p.setPen(Qt.NoPen)
    p.setBrush(base)
    p.drawRoundedRect(QRectF(0.5, 0.5, side - 1, side - 1), radius, radius)

    # 字形比底板小一圈，居中——直接复用 24 栅格的比例
    glyph_side = side * 0.68
    inner = glyph_pixmap(kind, max(8, int(round(size * 0.68))), color, dpr)
    p.drawPixmap(QPointF((side - glyph_side) / 2.0, (side - glyph_side) / 2.0), inner)
    p.end()

    pm.setDevicePixelRatio(dpr)
    _NAV_ICON_CACHE[key] = pm
    return pm


def nav_color_icon(kind: str, size: int = 22) -> QIcon:
    """彩色导航图标（QIcon 版）：未选中淡底、选中浓底。"""
    dpr = 1.0
    try:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            dpr = screen.devicePixelRatio()
    except Exception:
        dpr = 1.0
    color = NAV_TINTS.get(kind, "#64748b")
    icon = QIcon()
    off = nav_tinted_pixmap(kind, size, color, dpr, active=False)
    on = nav_tinted_pixmap(kind, size, color, dpr, active=True)
    icon.addPixmap(off, QIcon.Normal, QIcon.Off)
    icon.addPixmap(on, QIcon.Active, QIcon.Off)     # 悬停预览选中感
    icon.addPixmap(on, QIcon.Normal, QIcon.On)
    icon.addPixmap(on, QIcon.Selected, QIcon.Off)
    icon.addPixmap(on, QIcon.Selected, QIcon.On)
    icon.addPixmap(on, QIcon.Active, QIcon.On)
    return icon


class NavButton(QPushButton):
    """侧栏条目：图标 + 文字 + 右侧计数徽标（折叠时只剩图标）。"""

    def __init__(self, text: str, kind: str, tok: dict = None, parent=None):
        super().__init__(text, parent)
        self.setObjectName("navBtn")
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._kind = kind
        self._text = text
        self._collapsed = False
        self.setIconSize(QSize(24, 24))

        self._badge = QLabel(self)
        self._badge.setObjectName("navBadge")
        self._badge.setAlignment(Qt.AlignCenter)
        self._badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._badge.hide()
        self.apply_tokens(tok or _CURRENT_TOKENS)

    def apply_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.apply_scale()

    def apply_scale(self) -> None:
        """按当前倍率重画彩色图标：尺寸走 ui_scale，像素按 DPR 出，保证不糊。"""
        size = ui_scale.px(24)
        self.setIconSize(QSize(size, size))
        self.setIcon(nav_color_icon(self._kind, size))

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.setText("" if collapsed else self._text)
        self.setToolTip(self._text if collapsed else "")
        flag = "true" if collapsed else "false"
        if self.property("mini") != flag:
            self.setProperty("mini", flag)
            repolish(self)
        self._badge.setVisible(bool(self._badge.text()) and not collapsed)

    def _place_badge(self) -> None:
        if not self._badge.isVisible():
            return
        width = max(ui_scale.px(16), self._badge.fontMetrics().horizontalAdvance(
            self._badge.text()) + ui_scale.px(8))
        self._badge.setFixedWidth(width)
        self._badge.move(self.width() - width - ui_scale.px(9),
                         (self.height() - self._badge.height()) // 2)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._place_badge()


def section_title(text: str, kind: str = "", color: str = "", tok: dict = None):
    """统一的小节标题：可选前置图标 + 13px 粗体，页面里所有「段」都用它。"""
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

    tok = tok or _CURRENT_TOKENS
    wrap = QWidget()
    wrap.setObjectName("row")
    wrap.setAttribute(Qt.WA_TranslucentBackground, True)
    row = QHBoxLayout(wrap)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(7)
    if kind:
        icon = QLabel()
        icon.setObjectName("sectionIcon")
        size = 15
        icon.setPixmap(glyph_pixmap(kind, size, color or tok.get("accent", "#2f6fed")))
        icon.setFixedSize(size, size)
        row.addWidget(icon)
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    row.addWidget(label)
    row.addStretch()
    return wrap


class LayoutThumb(QWidget):
    """答题页布局缩略图：用自绘画出两种布局，比截屏更清楚也跟主题一致。

    ``set_mode("single")`` 一张铺满的题卡；``set_mode("card")`` 左边题卡 +
    右边一列答題卡格子。尺寸按 220×112 的设计稿等比缩放。
    """

    W, H = 220, 112

    def __init__(self, mode: str = "single", tok: dict = None, parent=None):
        super().__init__(parent)
        self._mode = mode if mode in ("single", "card") else "single"
        self._tok = tok or _CURRENT_TOKENS
        self.setProperty("ff_self_scale", True)
        # 高度固定、宽度交给卡片去撑满：窄卡片里保持 220 的最小观感，
        # 宽卡片里横向铺开，避免缩略图右边留一大片空白。
        self.setFixedHeight(self.H)
        self.setMinimumWidth(self.W)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok or _CURRENT_TOKENS
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode in ("single", "card") else "single"
        self.update()

    def apply_scale(self) -> None:
        self.setFixedHeight(ui_scale.px(self.H))

    def paintEvent(self, _event):  # noqa: N802
        tok = self._tok
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        sx, sy = w / float(self.W), h / float(self.H)
        card = tok.get("card", "#ffffff")
        border = tok.get("border", "#e2e8f0")
        track = tok.get("track", "#e9edf3")
        accent = tok.get("accent", "#2f6fed")
        soft = tok.get("accentSoft", "#e8f0ff")

        def rect(x, y, rw, rh, radius=5, fill=None, stroke=None):
            path = QPainterPath()
            path.addRoundedRect(QRectF(x * sx, y * sy, rw * sx, rh * sy),
                                max(1.0, radius * min(sx, sy)),
                                max(1.0, radius * min(sx, sy)))
            if fill:
                painter.fillPath(path, QColor(fill))
            if stroke:
                painter.setPen(QPen(QColor(stroke), 1))
                painter.drawPath(path)
                painter.setPen(Qt.NoPen)
            return path

        def bar(x, y, rw, rh=3.0, color=None):
            rect(x, y, rw, rh, rh / 2.0, color or track)

        # 底板
        rect(0.5, 0.5, self.W - 1, self.H - 1, 8,
             tok.get("page", "#eef1f5"), border)

        # 左侧题卡：单栏铺满，双栏收窄
        card_w = self.W - 16 if self._mode == "single" else 140
        rect(8, 8, card_w, self.H - 16, 7, card, border)
        bar(16, 14, 44, 4, track)                  # 题型标签
        bar(16, 23, card_w - 34, 4, track)         # 题干第 1 行
        bar(16, 31, min(card_w - 34, 88), 4, track)  # 题干第 2 行
        for index in range(3):
            y = 43 + index * 13
            rect(16, y, card_w - 16, 10, 5,
                 soft if index == 0 else None, border)
            painter.setBrush(QColor(accent if index == 0 else track))
            painter.drawEllipse(QRectF(21 * sx, (y + 3) * sy, 4 * sx, 4 * sy))
            painter.setPen(Qt.NoPen)
            bar(29, y + 3.5, card_w - 70, 3, track)
        # 底部按钮
        rect(16, self.H - 24, 34, 11, 5, accent)
        rect(56, self.H - 24, 26, 11, 5, None, border)

        if self._mode == "card":
            # 右侧答题卡：6 列小格子
            rect(152, 10, self.W - 162, self.H - 34, 7, card, border)
            bar(159, 16, 28, 4, track)
            for row in range(5):
                for col in range(6):
                    color = accent if (row == 0 and col == 0) else track
                    rect(159 + col * 8.5, 26 + row * 9, 7, 7, 2, color)
            rect(152, self.H - 20, self.W - 162, 11, 5, soft, border)
        painter.end()


class HomeStyleThumb(QWidget):
    """首页形态缩略图：经典（仪表盘）/ 极简（一句话 + 胶囊）。

    和 LayoutThumb 同一套路子——自绘、跟随主题令牌，缩略图比截图更省事也更清晰。
    内容按高度等比缩放后水平居中，卡片被拉宽时不会把圆环拉成椭圆。
    """

    W, H = 210, 88

    def __init__(self, mode: str = "dashboard", tok: dict = None, parent=None):
        super().__init__(parent)
        self._mode = mode if mode in ("dashboard", "minimal") else "dashboard"
        self._tok = tok or _CURRENT_TOKENS
        self.setProperty("ff_self_scale", True)
        self.setMinimumWidth(self.W - 30)
        # v2.0.4.5：高度不再写死，交给布局拉（Expanding）。
        # 内容仍按 210:88 等比缩放居中绘制，所以拉高只会让图更大，不会变形；
        # 这样设置页底部那块"吃不掉"的留白会被缩略图吸收。
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._syncing = False
        self.setMinimumHeight(ui_scale.px(88))

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok or _CURRENT_TOKENS
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode if mode in ("dashboard", "minimal") else "dashboard"
        self.update()

    def apply_scale(self) -> None:
        self._sync_height()
        self.update()

    def _sync_height(self) -> None:
        """只保证一个下限：窄窗时缩略图不至于压成一条。

        高度上限交给布局（Expanding），宽窗/高窗下缩略图会自己长大。
        """
        if self._syncing:
            return
        floor = max(ui_scale.px(76),
                    min(int(self.width() * self.H / float(self.W)),
                        ui_scale.px(110)))
        if self.minimumHeight() == floor:
            return
        self._syncing = True
        self.setMinimumHeight(floor)
        self._syncing = False

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._sync_height()

    def paintEvent(self, _event):  # noqa: N802
        tok = self._tok
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        card = tok.get("card", "#ffffff")
        border = tok.get("border", "#e2e8f0")
        track = tok.get("track", "#e9edf3")
        accent = tok.get("accent", "#2f6fed")
        soft = tok.get("accentSoft", "#e8f0ff")

        # 底板：整块铺页面色 + 一圈细边
        bg = QPainterPath()
        bg.addRoundedRect(QRectF(0.5, 0.5, max(1.0, w - 1), max(1.0, h - 1)), 8, 8)
        painter.fillPath(bg, QColor(tok.get("page", "#eef1f5")))
        painter.setPen(QPen(QColor(border), 1))
        painter.drawPath(bg)
        painter.setPen(Qt.NoPen)

        # 内容等比缩放 + 水平居中
        k = max(0.2, min(w / float(self.W), h / float(self.H)))
        ox = (w - self.W * k) / 2.0
        oy = (h - self.H * k) / 2.0

        def rect(x, y, rw, rh, radius=5, fill=None, stroke=None):
            path = QPainterPath()
            path.addRoundedRect(QRectF(ox + x * k, oy + y * k, rw * k, rh * k),
                                max(1.0, radius * k), max(1.0, radius * k))
            if fill:
                painter.fillPath(path, QColor(fill))
            if stroke:
                painter.setPen(QPen(QColor(stroke), 1))
                painter.drawPath(path)
                painter.setPen(Qt.NoPen)
            return path

        def bar(x, y, rw, rh=3.0, color=None):
            rect(x, y, rw, rh, rh / 2.0, color or track)

        def ring(x, y, side, ratio, thick=3.0):
            painter.setBrush(Qt.NoBrush)
            pen = QPen(QColor(track), thick * k)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.drawArc(QRectF(ox + x * k, oy + y * k, side * k, side * k),
                            0, 360 * 16)
            pen.setColor(QColor(accent))
            painter.setPen(pen)
            painter.drawArc(QRectF(ox + x * k, oy + y * k, side * k, side * k),
                            90 * 16, -int(360 * 16 * ratio))
            painter.setPen(Qt.NoPen)

        if self._mode == "dashboard":
            # ---- 第 1 行：插画 | 欢迎卡 | 日历 ----
            rect(8, 8, 30, 36, 6, soft, border)
            rect(42, 8, 92, 36, 6, card, border)
            bar(50, 15, 46, 4, track)
            bar(50, 23, 30, 3, track)
            rect(58, 31, 26, 8, 4, accent)
            rect(138, 8, 64, 36, 6, card, border)
            bar(146, 15, 16, 4, track)
            for row in range(3):
                for col in range(5):
                    painter.setBrush(QColor(accent if (row == 0 and col == 2)
                                            else track))
                    painter.drawRoundedRect(
                        QRectF(ox + (146 + col * 9.6) * k,
                               oy + (23 + row * 6) * k,
                               7 * k, 4 * k), 1.8 * k, 1.8 * k)
            painter.setPen(Qt.NoPen)

            # ---- 第 2 行：四个 KPI 卡，各带一个小圆环 ----
            for index in range(4):
                x = 8 + index * 49.5
                rect(x, 50, 46, 30, 6, card, border)
                ring(x + 6, 56, 18, 0.45 + index * 0.13, 3.2)
                bar(x + 28, 58, 13, 3.4, track)
                bar(x + 28, 65, 9, 2.8, track)
        else:
            # ---- 极简：一句标题 + 一句说明 + 三个胶囊入口 ----
            bar(66, 30, 78, 4.5, tok.get("text", "#1f2430"))
            bar(80, 41, 50, 3, track)
            left = 36
            for index, width in enumerate((40, 28, 28, 28)):
                fill = accent if index == 0 else card
                rect(left, 54, width, 17, 8.5, fill,
                     None if index == 0 else border)
                left += width + 6
        painter.end()
