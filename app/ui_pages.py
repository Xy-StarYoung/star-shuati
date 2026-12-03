# -*- coding: utf-8 -*-
"""Star刷题工具 · 页面构建（仪表盘布局）。

这个模块只负责「长什么样」：

* 侧栏 + 8 个页面（首页 / 练习 / 模拟考试 / 错题·收藏 / 统计 / 设置 / 答题 / 成绩）
* 各页面的数据刷新（refresh_*），数据本身由 ``qt_ui.MainWindow`` 维护
* 设置页各个小面板的读写回调

业务逻辑（判题、考试计时、进度持久化、导入导出）仍在 ``qt_ui.py``，
页面通过 ``PageMixin`` 混入主窗口，直接访问主窗口上的状态与自绘组件。
"""
import html as html_lib
import math
import re
import sys
import threading
from datetime import date, timedelta

from PySide6.QtCore import (QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QGraphicsOpacityEffect, QMenu,
    QPushButton, QScrollArea,
    QSizePolicy, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

import ui_scale
from qt_app import (ASSETS, CONFIG, EXE_DIR, SCALE_MAX, SCALE_MIN, SCALE_STEP,
                    TYPE_NAMES, api_get, api_post, art_path,
                    effective_scale_pct, save_config)

from qt_style import (ACCENT_PINK, TYPE_COLORS, TYPE_ORDER, tokens,
                      with_alpha)
from ui_calendar import CARD_W as CALENDAR_W, DateCard
from ui_dialog import DialogShell, QMessageBox
from ui_widgets import (
    AnswerCard, ArtImage, ElidedLabel, EmptyState, FlowLayout, HomeStyleThumb,
    InfoStrip, KpiTile, LayoutThumb, MiniBarChart, MonthHeatmap, NavButton,
    RingGauge, SidebarGrip, StepCard, WeekBarChart, WrapLabel,
    current_tokens, glyph_icon, repolish, section_title,
)

# 页面左右内边距
PAGE_MARGIN = 18
# 侧栏宽度（设计稿 168）
SIDEBAR_WIDTH = 168
# 答题页右栏宽度
ANSWER_COL_WIDTH = 196
# 窗口内容不够宽时隐藏首页日历卡（设计稿 px，v2.0.1）
CALENDAR_MIN_WIDTH = 1120
# 首页第 1 行三张卡的高度（设计稿 px）
HOME_ROW_HEIGHT = 168

# 对话框标题（与 qt_ui.APP_TITLE 一致；这里复制一份避免循环导入）
_APP_TITLE = "Star刷题工具"
# 关于页显示的版本号，改版本只改这一处
APP_VERSION = "v1.0.0"

# ---- 关于页「技术栈」：运行时探测，版本号不写死（v2.0.4.1） ----
_TECH_ROWS = None


def tech_rows():
    """技术栈明细（惰性算一次）。探测失败一律降级，不抛异常。"""
    global _TECH_ROWS
    if _TECH_ROWS is not None:
        return _TECH_ROWS

    py = "%d.%d.%d" % (sys.version_info.major, sys.version_info.minor,
                       sys.version_info.micro)
    bits = 64 if sys.maxsize > 2 ** 32 else 32

    try:
        from PySide6 import __version__ as _ps
        from PySide6.QtCore import qVersion
        ui_line = "PySide6 %s（Qt %s）· 自绘 Fluent 风格" % (_ps, qVersion())
    except Exception:
        ui_line = "PySide6（Qt 6）· 自绘 Fluent 风格"

    def _ver(pkg, fallback):
        try:
            from importlib.metadata import version
            return version(pkg)
        except Exception:
            return fallback

    _TECH_ROWS = (
        ("界面框架", ui_line),
        ("运行时", "Python %s · %d 位 · 原生窗口（无内嵌浏览器）" % (py, bits)),
        ("本地服务", "Flask %s · 仅监听 127.0.0.1，不对外开端口" % _ver("flask", "3.x")),
        ("网络层", "标准库 urllib 直连 AI 接口，无第三方 HTTP / 请求库"),
        ("文档解析", "openpyxl（Excel）· python-docx（Word）· pypdf（PDF）"),
        ("数据格式", "star-bank JSON v1 · progress.json · config.json，纯文本可手改"),
        ("字体", "Source Han Sans SC（随包，w500）· 缺文件回退微软雅黑"),
        ("缩放", "DPI 感知 Per-Monitor V2 + 逻辑像素缩放，QSS 与控件同一倍率"),
        ("绘制", "QPainter 矢量自绘：图标 / 环形 / 柱状 / 热力图 / 日历，无图表库"),
        ("动画", "QPropertyAnimation 驱动：启动进场、切页位移、抽屉与折叠"),
        ("打包", "PyInstaller onedir · 免安装、不写注册表、不留服务"),
        ("体积", "约 106 MB（其中思源黑体 32 MB）· 冷启动约 2 秒"),
    )
    return _TECH_ROWS
# 窗口较窄时隐藏答题卡右栏（改用顶部按钮 + 抽屉）
NARROW_WIDTH = 900
# 考试历史保留条数
EXAM_HISTORY_KEEP = 10
# 历史成绩卡片里直接列出来的条数：固定 4 行，不滚动也不裁半行
EXAM_HISTORY_SHOW = 4

_BLOCK_TAG_RE = re.compile(r"<\s*/?\s*(?:p|div|br|li|tr|h[1-6])\b[^>]*>", re.IGNORECASE)
_ANY_TAG_RE = re.compile(r"<[^>]+>")


def plain_text(value) -> str:
    """把题库里的富文本（<p>/<br>/<img> …）转成纯文本。

    QLabel 的富文本自动识别遇到块级标签/图片时容易算错高度，统一转纯文本
    后布局稳定，也不会因为外链图片加载不出来而留白。
    """
    text = str(value or "")
    if "<" not in text:
        return text
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def norm_text(value) -> str:
    """规范化文本用于比较：全角转半角、去空白、小写。"""
    text = str(value or "")
    text = "".join(chr(ord(c) - 0xFEE0) if 0xFF01 <= ord(c) <= 0xFF5E else c
                   for c in text)
    return "".join(c for c in text if not c.isspace()).lower()


class ClickCard(QFrame):
    """整块可点击的卡片（练习模式卡 / 主题选择卡）。"""

    clicked = Signal()

    def __init__(self, parent=None, object_name: str = "modeCard"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class IconBlock(QWidget):
    """24×24 圆角图标块：主题色浅底 + 手绘线条图形（不使用 emoji）。"""

    def __init__(self, kind: str, color: str, size: int = 24, parent=None):
        super().__init__(parent)
        self._kind = kind
        self._color = QColor(color)
        self._size = int(size)
        self._tok = tokens(False)
        self.setFixedSize(self._size, self._size)

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)

        painter.setPen(Qt.NoPen)
        painter.setBrush(with_alpha(self._color.name(), 0.14))
        painter.drawRoundedRect(rect, 7, 7)

        pen = QPen(self._color, 1.6)
        pen.setCapStyle(Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        s = self._size

        if self._kind == "seq":
            for index, width in enumerate((0.52, 0.42, 0.30)):
                y = s * (0.34 + 0.16 * index)
                painter.drawLine(int(s * 0.22), int(y),
                                 int(s * (0.22 + width)), int(y))
        elif self._kind == "rand":
            painter.setBrush(self._color)
            painter.setPen(Qt.NoPen)
            for cx, cy in ((0.32, 0.32), (0.68, 0.32), (0.32, 0.68), (0.68, 0.68)):
                painter.drawEllipse(int(s * cx - 2), int(s * cy - 2), 4, 4)
        elif self._kind == "wrong":
            painter.drawLine(int(s * 0.3), int(s * 0.3), int(s * 0.7), int(s * 0.7))
            painter.drawLine(int(s * 0.7), int(s * 0.3), int(s * 0.3), int(s * 0.7))
        elif self._kind == "fav":
            points = []
            for index in range(10):
                radius = 0.30 if index % 2 == 0 else 0.13
                angle = math.radians(-90 + index * 36)
                points.append((int(s * (0.5 + radius * math.cos(angle))),
                               int(s * (0.5 + radius * math.sin(angle)))))
            for index in range(len(points)):
                x1, y1 = points[index]
                x2, y2 = points[(index + 1) % len(points)]
                painter.drawLine(x1, y1, x2, y2)
        painter.end()


class ProgressBar(QWidget):
    """一条细进度条（自绘，颜色跟随题型）。"""

    def __init__(self, value: int = 0, color: str = "", height: int = 6, parent=None):
        super().__init__(parent)
        self._value = max(0, min(100, int(value)))
        self._color = QColor(color or tokens(False)["accent"])
        self._tok = tokens(False)
        self._height = int(height)
        self.setMinimumWidth(50)
        self.setFixedHeight(self._height)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_value(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))
        self.update()

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        radius = self._height / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self._tok["track"]))
        painter.drawRoundedRect(0, 0, self.width(), self._height, radius, radius)
        if self._value > 0:
            width = max(self._height, int(self.width() * self._value / 100))
            painter.setBrush(self._color)
            painter.drawRoundedRect(0, 0, width, self._height, radius, radius)
        painter.end()


class PageMixin:
    """所有页面的构建与刷新方法，混入 ``qt_ui.MainWindow`` 使用。"""

    # ===================== 数据小工具 =====================
    @staticmethod
    def _as_int(value, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _total_tries(self) -> int:
        # 只统计当前题库里还存在的题（换/改题库后旧进度会留下孤儿键）
        return sum(self._as_int((self.LOG or {}).get(key, {}).get("t", 0))
                   for key in self._live_keys(self.LOG))

    def _total_right(self) -> int:
        return sum(self._as_int((self.LOG or {}).get(key, {}).get("c", 0))
                   for key in self._live_keys(self.LOG))

    def _today_count(self) -> int:
        rec = (self.DAILY or {}).get(date.today().isoformat()) or {}
        return self._as_int(rec.get("t", 0)) if isinstance(rec, dict) else 0

    def _day_count(self, day: date) -> int:
        rec = (self.DAILY or {}).get(day.isoformat()) or {}
        return self._as_int(rec.get("t", 0)) if isinstance(rec, dict) else 0

    def _week_active_days(self) -> int:
        """本周（周一起算）有练习的天数。"""
        today = date.today()
        monday = today - timedelta(days=today.weekday())
        return sum(1 for offset in range(7)
                   if self._day_count(monday + timedelta(days=offset)) > 0)

    def _streak_days(self) -> int:
        """当前连续打卡天数；今天还没练时从昨天往前数（当天不算断）。"""
        today = date.today()
        start = today if self._day_count(today) > 0 else today - timedelta(days=1)
        days, cursor = 0, start
        while days <= 3650 and self._day_count(cursor) > 0:
            days += 1
            cursor -= timedelta(days=1)
        return days

    def _live_keys(self, mapping) -> list:
        """只保留当前题库里还存在的题目键。

        导入的题库可能被用户改过（删题 / 换版本），旧进度里会留下题已不在的键；
        统计和列表都按这个口径算，才不会出现「错题本 55」但只有 54 行。
        """
        return [str(k) for k in (mapping or {}) if str(k) in self.by_id]

    def _mastered_count(self) -> int:
        """错题本里「最近一次答对」的题数，用来表示已掌握。

        口径：仍留在 WRONG 里，但 LOG 显示该题最近一次作答是正确的。
        """
        mastered = 0
        for key in self._live_keys(self.WRONG):
            rec = (self.LOG or {}).get(str(key))
            if isinstance(rec, dict) and rec.get("ok") is True:
                mastered += 1
        return mastered

    @staticmethod
    def _format_answer(value) -> str:
        """把答案（字符串 / 选项数组）格式化成一行中文。"""
        if value is None:
            return ""
        if isinstance(value, dict):
            return "、".join(f"{k}-{v}" for k, v in value.items() if v)
        if isinstance(value, (list, tuple)):
            return "".join(str(item) for item in value)
        text = str(value)
        return "" if text.strip() in ("", "[]", "None") else text

    # ===================== 通用小工具 =====================
    def _settings_scroll(self, card: QWidget) -> QScrollArea:
        """设置页单个分类的滚动容器（v2.0.4.4）。"""
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setWidget(card)
        # 滚动条贴窗口边缘会压住卡片右边，留 8px 呼吸位
        scroll.setViewportMargins(0, 0, 8, 0)
        return scroll

    def _wrap_scroll(self, body: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setObjectName("pageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setWidget(body)
        return scroll

    def _page_body(self, spacing: int = 12):
        body = QWidget()
        body.setObjectName("pageBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
        layout.setSpacing(spacing)
        return body, layout

    def _card(self, margins=(16, 14, 16, 14), spacing: int = 8,
              object_name: str = "card"):
        card = QFrame()
        card.setObjectName(object_name)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(*margins)
        layout.setSpacing(spacing)
        return card, layout

    def _label(self, text: str, obj: str = "body", wrap: bool = False) -> QLabel:
        lbl = QLabel(str(text))
        lbl.setObjectName(obj)
        if wrap:
            lbl.setWordWrap(True)
        return lbl

    def _section(self, text: str) -> QLabel:
        return self._label(text, "cardTitle")

    def _page_head(self, title: str, subtitle: str = "", extra=None,
                   spacing: int = 3) -> QWidget:
        """统一页头：18px 标题 + 一行灰说明，右侧可放操作区。

        v2.0.2 起所有页面都用它，避免每页自己拼 QHBoxLayout 导致
        标题字号、基线、右侧按钮位置各不相同。
        """
        wrap = QWidget()
        wrap.setObjectName("pageHead")
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(spacing)
        col.addWidget(self._label(title, "h1"))
        if subtitle:
            label = self._label(subtitle, "aux")
            col.addWidget(label)
        row.addLayout(col)
        row.addStretch()
        if extra is not None:
            if isinstance(extra, (list, tuple)):
                for item in extra:
                    row.addWidget(item)
            else:
                row.addWidget(extra)
        return wrap

    def _panel_head(self, title: str, kind: str = "", color: str = "",
                    subtitle: str = "", extra=None) -> QWidget:
        """卡片内的小页头：彩色图标 + 标题 + 一行说明，右侧可挂状态字。

        设置页各分类共用它，标题字号/图标大小/说明行距就不会一页一个样。
        """
        wrap = QWidget()
        wrap.setObjectName("row")
        box = QVBoxLayout(wrap)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        if kind:
            icon = QLabel()
            side = ui_scale.px(18)
            icon.setPixmap(glyph_icon(
                kind, side, color or current_tokens().get("accent", "#2f6fed")
            ).pixmap(QSize(side, side)))
            icon.setFixedSize(side, side)
            head.addWidget(icon)
        head.addWidget(self._label(title, "panelTitle"))
        head.addStretch()
        if extra is not None:
            head.addWidget(extra)
        box.addLayout(head)
        if subtitle:
            box.addWidget(self._label(subtitle, "aux", wrap=True))
        return wrap

    def _daily_data(self) -> dict:
        """每日练习记录（{日期: {"t": 题数, "c": 对题数}}），页面构建期也安全。"""
        daily = getattr(self, "DAILY", None)
        return daily if isinstance(daily, dict) else {}

    def _type_chip(self, qtype: int, text: str | None = None) -> QLabel:
        chip = QLabel(text if text is not None else TYPE_NAMES.get(qtype, "题目"))
        chip.setObjectName("typeChip")
        chip.setProperty("qt", str(qtype if qtype in TYPE_COLORS else 0))
        chip.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        return chip

    def _divider(self) -> QFrame:
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        return line

    def _row_widget(self, layout) -> QWidget:
        wrap = QWidget()
        wrap.setObjectName("row")
        wrap.setLayout(layout)
        return wrap

    def _clear_layout(self, layout) -> None:
        """清空布局并销毁其中的控件（每次刷新重建列表）。"""
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            child = item.layout()
            if child is not None:
                self._clear_layout(child)
                continue
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    # ===================== 侧栏 =====================
    def _build_sidebar(self) -> QFrame:
        nav = QFrame()
        nav.setObjectName("sidebar")
        nav.setFixedWidth(SIDEBAR_WIDTH)
        layout = QVBoxLayout(nav)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(2)

        # v2.0.4.5：折叠键原来孤零零挂在顶部，现在跟「设置」并排放在底部
        self.nav_collapse = QPushButton()
        self.nav_collapse.setObjectName("navCollapse")
        self.nav_collapse.setCursor(Qt.PointingHandCursor)
        self.nav_collapse.setToolTip("收起侧边栏")
        self.nav_collapse.setFixedSize(26, 22)
        self.nav_collapse.setIcon(glyph_icon("chevLeft", 13, "#8a93a3"))
        self.nav_collapse.setIconSize(QSize(13, 13))
        self.nav_collapse.clicked.connect(self.toggle_sidebar)

        self._nav_texts = {}
        self.nav_buttons = {}
        for key, text, kind in (
                ("home", "首页", "home"),
                ("banks", "题库中心", "bank"),
                ("practice", "练习中心", "practice"),
                ("exam", "模拟考试", "exam"),
                ("wrong", "错题回顾", "list"),
                ("fav", "我的收藏", "heart"),
        ):
            btn = NavButton(text, kind, current_tokens())
            btn.clicked.connect(lambda _=False, k=key: self._gate_nav(k))
            layout.addWidget(btn)
            self.nav_buttons[key] = btn
            self._nav_texts[key] = text

        layout.addStretch()

        # 底部分隔线，把「导航」和「设置」分开
        foot_line = QFrame()
        foot_line.setObjectName("divider")
        foot_line.setFixedHeight(1)
        layout.addWidget(foot_line)

        self.nav_settings = NavButton("设置", "settings", current_tokens())
        self.nav_settings.clicked.connect(lambda: self._gate_nav("settings"))
        foot_row = QHBoxLayout()
        foot_row.setContentsMargins(0, 0, 0, 0)
        foot_row.setSpacing(4)
        foot_row.addWidget(self.nav_settings, 1)
        foot_row.addWidget(self.nav_collapse, 0, Qt.AlignVCenter)
        layout.addLayout(foot_row)
        self.nav_buttons["settings"] = self.nav_settings
        self._nav_texts["settings"] = "设置"

        # v1.9 拖拽调宽：贴在右边缘的 6px 透明带，不占布局空间
        self.nav_grip = SidebarGrip(nav)
        self.nav_grip.dragged.connect(self.set_sidebar_width)
        self.nav_grip.released.connect(self.commit_sidebar_width)
        self.nav_grip.raise_()
        return nav

    # ===================== 首页 =====================
    def _build_home(self):
        body, layout = self._page_body(spacing=12)

        # ---- 页面标题行（v1.7：标题 + 一句状态，和题库中心保持一致）----
        self.home_aux = self._label("", "aux")
        layout.addWidget(self._page_head("首页", "", extra=self.home_aux))

        # ================= 零题库引导态（v1.7，mock1 版式） =================
        self.home_empty_wrap = QWidget()
        empty_lay = QVBoxLayout(self.home_empty_wrap)
        empty_lay.setContentsMargins(0, 0, 0, 0)
        empty_lay.setSpacing(12)

        self.home_empty = EmptyState(
            kind="doc", title="还没有题库",
            desc="本程序不内置任何题目，只负责呈现题目、判分与记录进度。"
                 "导入一份题库（.json）或从文档转换，随时可以换。",
            hint="支持 JSON / Excel / Word / PDF / TXT · 单文件 ≤ 20 MB",
            min_height=300)
        self.home_empty.add_button("+ 导入题库文件", True, self.open_bank_import)
        self.home_empty.add_button("从文档导入", False, self.open_doc_import)
        self.home_empty.add_button("格式说明", False, self.open_bank_format)
        empty_lay.addWidget(self.home_empty)

        steps_row = QHBoxLayout()
        steps_row.setContentsMargins(0, 0, 0, 0)
        steps_row.setSpacing(12)
        for idx, (st, sd) in enumerate((
                ("选择文件", "选一份 .json 题库，或用「从文档导入」把表格 / 文本转成题库"),
                ("自动校验", "逐题检查字段、答案范围与重复题，给出可读的报告"),
                ("开始刷题", "设为当前题库后，练习、考试、图表全部按这本题库计算")), 1):
            steps_row.addWidget(StepCard(idx, st, sd), 1)
        empty_lay.addLayout(steps_row)

        empty_lay.addWidget(InfoStrip([
            "格式 star-bank v1",
            "支持 单选 / 多选 / 判断 / 填空",
            "导入后原文件删除也不影响使用",
        ]))
        layout.addWidget(self.home_empty_wrap)

        # ================= 有题库态 =================
        self.home_ready_wrap = QWidget()
        layout2 = QVBoxLayout(self.home_ready_wrap)
        layout2.setContentsMargins(0, 0, 0, 0)
        layout2.setSpacing(12)

        # ---- 第 1 行：图片卡 + 欢迎卡 + 日历卡（v2.0.1：拆成三块独立矩形）----
        self.home_row1 = QHBoxLayout()
        self.home_row1.setContentsMargins(0, 0, 0, 0)
        self.home_row1.setSpacing(12)

        art_card = QFrame()
        art_card.setObjectName("card")
        art_card.setFixedWidth(160)
        art_card.setMinimumHeight(HOME_ROW_HEIGHT)
        art_card.setMaximumHeight(HOME_ROW_HEIGHT)
        art_layout = QVBoxLayout(art_card)
        art_layout.setContentsMargins(9, 9, 9, 9)
        art_layout.setSpacing(0)
        art_layout.setAlignment(Qt.AlignCenter)
        self.home_art = ArtImage(art_path(), size=130, radius=9)
        art_layout.addWidget(self.home_art, 0, Qt.AlignCenter)
        self.home_art_card = art_card
        self.home_row1.addWidget(art_card, 0)
        art_card.setVisible(bool(self.ui_cfg.get("show_art", True)))

        hero, hero_layout = self._card(margins=(18, 16, 18, 14), spacing=6)
        hero.setMinimumHeight(HOME_ROW_HEIGHT)
        hero.setMaximumHeight(HOME_ROW_HEIGHT)
        hero_layout.addWidget(self._label("今天也来刷几道题吧", "heroTitle"))
        self.home_sub1 = self._label("题库 0 道 · 已练习 0 道", "aux")
        self.home_sub2 = self._label("答错的题会自动进错题本，随时可以重练", "aux", wrap=True)
        hero_layout.addWidget(self.home_sub1)
        hero_layout.addWidget(self.home_sub2)
        hero_layout.addStretch()

        hero_bottom = QHBoxLayout()
        hero_bottom.setContentsMargins(0, 0, 0, 0)
        hero_bottom.setSpacing(10)
        # v2.0.4.8：继续练习原来和普通按钮一样大，不够显眼
        self.home_resume_btn = QPushButton("▶  继续练习")
        self.home_resume_btn.setObjectName("pillBig")
        self.home_resume_btn.setMinimumWidth(ui_scale.px(160))
        self.home_resume_btn.setMinimumHeight(ui_scale.px(42))
        self.home_resume_btn.setCursor(Qt.PointingHandCursor)
        self.home_resume_btn.clicked.connect(self.continue_practice)
        self.home_resume_lbl = self._label("", "muted")
        hero_bottom.addWidget(self.home_resume_btn)
        hero_bottom.addWidget(self.home_resume_lbl)
        hero_bottom.addStretch()
        hero_layout.addLayout(hero_bottom)
        self.hero_card = hero
        self.home_row1.addWidget(hero, 1)

        # 日历卡：大日期 + 迷你月历 + 时钟；窄窗口下自动隐藏（见 _set_home_stacked）
        self.home_date_card = DateCard(current_tokens(), self._daily_data())
        self.home_date_card.setMinimumWidth(CALENDAR_W)
        self.home_row1.addWidget(self.home_date_card, 0)

        layout2.addLayout(self.home_row1)

        # ---- 第 2 行：题型分布（v1.9：四个独立矩形卡片，每卡一个环形图）----
        chart_head = QHBoxLayout()
        chart_head.setContentsMargins(0, 0, 0, 0)
        chart_head.setSpacing(10)
        chart_head.addWidget(self._section("题型分布"))
        chart_head.addStretch()
        self.home_chart_foot = self._label("", "muted")
        chart_head.addWidget(self.home_chart_foot)
        layout2.addLayout(chart_head)

        self.type_ring_grid = QGridLayout()
        self.type_ring_grid.setContentsMargins(0, 0, 0, 0)
        self.type_ring_grid.setHorizontalSpacing(12)
        self.type_ring_grid.setVerticalSpacing(12)
        for col in range(4):
            self.type_ring_grid.setColumnStretch(col, 1)
        self.type_rings = {}
        layout2.addLayout(self.type_ring_grid)


        # ---- 第 3 行：四张 KPI 小卡（v1.7 统一指标卡） ----
        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)
        self.home_kpis = {}
        for key, label in (("acc", "正确率"), ("prog", "题库进度"),
                           ("today", "今日已练"), ("week", "本周打卡")):
            tile = KpiTile(label=label, value="—")
            kpi_row.addWidget(tile, 1)
            self.home_kpis[key] = tile
        layout2.addLayout(kpi_row)

        # ---- 第 4 行：近 7 天 + 近 30 天活跃（v2.0.2：统计页并进首页）----
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 0, 0, 0)
        act_row.setSpacing(12)

        week_card, week_layout = self._card()
        week_layout.addWidget(self._section("近 7 天"))
        self.home_week_chart = WeekBarChart()
        self.home_week_chart.setMinimumHeight(104)
        self.home_week_chart.setMaximumHeight(132)
        week_layout.addWidget(self.home_week_chart)
        self.home_week_note = self._label("", "muted", wrap=True)
        week_layout.addWidget(self.home_week_note)
        act_row.addWidget(week_card, 1)

        heat_card, heat_layout = self._card()
        heat_layout.addWidget(self._section("近 30 天活跃"))
        heat_row = QHBoxLayout()
        heat_row.setContentsMargins(0, 0, 0, 0)
        heat_row.setSpacing(12)
        self.home_heatmap = MonthHeatmap()
        heat_row.addWidget(self.home_heatmap, 0, Qt.AlignLeft | Qt.AlignVCenter)
        self.home_heat_note = self._label("", "muted", wrap=True)
        heat_row.addWidget(self.home_heat_note, 1)
        heat_layout.addLayout(heat_row)
        act_row.addWidget(heat_card, 1)
        layout2.addLayout(act_row)

        # ---- 第 5 行：最近练习 ----
        recent_card, recent_layout = self._card()
        recent_layout.addWidget(self._section("最近练习"))
        self.recent_box = QVBoxLayout()
        self.recent_box.setContentsMargins(0, 0, 0, 0)
        self.recent_box.setSpacing(6)
        recent_layout.addLayout(self.recent_box)
        layout2.addWidget(recent_card)

        layout2.addStretch()
        layout.addWidget(self.home_ready_wrap)
        return self._wrap_scroll(body), body

    def _refresh_type_rings(self, counts: dict, total: int) -> None:
        """题型分布：四个独立矩形卡片，每卡一个环形图（v1.9）。"""
        grid = getattr(self, "type_ring_grid", None)
        if grid is None:
            return
        while grid.count():
            item = grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.type_rings = {}
        items = [(t, counts.get(t, 0)) for t in TYPE_ORDER if counts.get(t, 0)]
        if not items:
            return
        # 设计稿尺寸传给 RingGauge，它自己按当前倍率换算（不要再 px 一次，否则翻倍）
        diameter = 72
        thickness = 7
        for index, (qtype, count) in enumerate(items[:8]):
            pct = (count / total * 100.0) if total else 0.0
            card = QFrame()
            card.setObjectName("card")
            card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
            # 布局度量写设计值，由 ui_scale 统一换算
            lay = QVBoxLayout(card)
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(2)

            ring = RingGauge(value=pct, color=TYPE_COLORS[qtype],
                             diameter=diameter, thickness=thickness,
                             center=str(count))
            lay.addWidget(ring, 0, Qt.AlignHCenter | Qt.AlignTop)

            name = self._label(TYPE_NAMES[qtype], "cardTitle")
            name.setAlignment(Qt.AlignCenter)
            lay.addWidget(name)

            sub = self._label(f"{pct:.0f}%", "muted")
            sub.setAlignment(Qt.AlignCenter)
            lay.addWidget(sub)
            # 卡片被拉高时，多余空间收在底部，别把环和标题撑开
            lay.addStretch(1)

            self.type_rings[qtype] = ring
            grid.addWidget(card, index // 4, index % 4)
            # 卡片是动态建的：记下设计度量再按当前倍率换算一次
            ui_scale.capture(card)
            ui_scale.apply(card)

    def refresh_home(self) -> None:
        total = len(self.all)
        has_bank = bool(total)
        # v2.0.1：日历卡跟着今天的日期和打卡记录重画
        if hasattr(self, "home_date_card"):
            self.home_date_card.refresh(self._daily_data())
        if hasattr(self, "home_ready_wrap"):
            self.home_ready_wrap.setVisible(has_bank)
            self.home_empty_wrap.setVisible(not has_bank)
        self.refresh_minimal()
        if not has_bank:
            if hasattr(self, "home_aux"):
                self.home_aux.setText("还没有题库，先导入一个就能开始")
            return

        practiced = sum(1 for key in (self.LOG or {}) if str(key) in self.by_id)
        bank = next((b for b in getattr(self, "BANKS", [])
                     if b.get("id") == getattr(self, "BANK_CURRENT", "")), None)
        bank_name = (bank or {}).get("name") or "未导入题库"
        if hasattr(self, "home_aux"):
            self.home_aux.setText(f"{bank_name} · 共 {total} 道 · 已练 {practiced} 道")
        self.home_sub1.setText(f"题库 {total} 道 · 已练习 {practiced} 道")

        resume = self.RESUME if isinstance(self.RESUME, dict) else {}
        rtype = self._as_int(resume.get("type", 0))
        if rtype in TYPE_NAMES and self._as_int(resume.get("pos", 0)) > 0:
            self.home_resume_lbl.setText(
                f"上次停在 {TYPE_NAMES[rtype]} 第 {self._as_int(resume.get('pos', 1))} 题")
            self.home_resume_lbl.show()
        else:
            self.home_resume_lbl.setText("")
            self.home_resume_lbl.hide()

        counts = {}
        for q in self.all:
            counts[q["type"]] = counts.get(q["type"], 0) + 1
        # 环形图：每题型的占比，没有题的题型不画（0% 的空环看起来像破图）
        self._refresh_type_rings(counts, total)

        tries, right = self._total_tries(), self._total_right()
        acc = int(right / tries * 100) if tries else 0
        goal = max(1, self._as_int(self.ui_cfg.get("daily_goal", 50)))
        today_n = self._today_count()
        week_days = self._week_active_days()
        kpis = getattr(self, "home_kpis", {})
        if "acc" in kpis:
            kpis["acc"].set_value(f"{acc}%", ratio=acc / 100.0,
                                  sub=f"答对 {right}/{tries} 题" if tries else "还没有作答")
        if "prog" in kpis:
            kpis["prog"].set_value(str(practiced), ratio=practiced / total,
                                   sub=f"共 {total} 道")
        if "today" in kpis:
            kpis["today"].set_value(str(today_n), ratio=min(1.0, today_n / goal),
                                    sub=f"目标 {goal} 题")
        if "week" in kpis:
            kpis["week"].set_value(str(week_days), ratio=week_days / 7.0,
                                   sub="本周 7 天")

        # 近 7 天柱图 + 近 30 天热力图（v2.0.2 从统计页搬来）
        today = date.today()
        if hasattr(self, "home_week_chart"):
            week = [(["一", "二", "三", "四", "五", "六", "日"][day.weekday()],
                     self._day_count(day))
                    for day in (today - timedelta(days=offset)
                                for offset in range(6, -1, -1))]
            self.home_week_chart.set_data(week)
            self.home_week_note.setText(
                f"今天已练 {today_n} 题，每日目标 {goal} 题")
        if hasattr(self, "home_heatmap"):
            self.home_heatmap.set_data(self.DAILY or {})
            recent30 = sum(self._day_count(today - timedelta(days=offset))
                           for offset in range(30))
            active = sum(1 for offset in range(30)
                         if self._day_count(today - timedelta(days=offset)) > 0)
            self.home_heat_note.setText(
                f"近 30 天共 {recent30} 题，活跃 {active} 天" if recent30
                else "从 v1.6 开始记录每日题量")

        if hasattr(self, "home_chart_foot"):
            kinds = sum(1 for t in TYPE_ORDER if counts.get(t, 0))
            bank = next((b for b in getattr(self, "BANKS", [])
                         if b.get("id") == getattr(self, "BANK_CURRENT", "")), None)
            source = (bank or {}).get("name") or "未导入题库"
            self.home_chart_foot.setText(
                f"共 {total} 道 · {kinds} 种题型 · 来源：{source}")

        # 最近练习
        self._clear_layout(self.recent_box)
        entries = []
        for key, rec in (self.LOG or {}).items():
            q = self.by_id.get(str(key))
            if not q or not isinstance(rec, dict):
                continue
            entries.append((str(rec.get("last") or ""), q, rec))
        entries.sort(key=lambda item: item[0], reverse=True)
        if not entries:
            self.recent_box.addWidget(self._label("还没有练习记录", "muted"))
        else:
            for _last, q, rec in entries[:3]:
                self.recent_box.addWidget(self._recent_row(q, rec))
        self.refresh_minimal()

    def _recent_row(self, q: dict, rec: dict) -> QWidget:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self._type_chip(q["type"]))
        row.addWidget(ElidedLabel(q.get("title", "")), 1)
        ok = rec.get("ok")
        if ok is None:
            ok = self._as_int(rec.get("c", 0)) > 0
        verdict = QLabel("答对" if ok else "答错")
        verdict.setObjectName("resOk" if ok else "resErr")
        row.addWidget(verdict)
        return self._row_widget(row)

    # ===================== 极简主页（v2.0.2） =====================
    def _build_home_minimal(self) -> QWidget:
        """极简主页：一句话 + 几个胶囊入口 + 底部一行今日进度。

        整页没有卡片、没有插画、没有日历，适合「打开就想直接做题」的人。
        设置 → 外观 → 主页样式 里可以随时切回仪表盘。
        """
        page = QWidget()
        page.setObjectName("pageBody")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(ui_scale.px(PAGE_MARGIN), ui_scale.px(PAGE_MARGIN),
                               ui_scale.px(PAGE_MARGIN), ui_scale.px(PAGE_MARGIN))
        lay.setSpacing(0)
        lay.addStretch(5)

        self.minimal_hi = QLabel("今天想练点什么？")
        self.minimal_hi.setObjectName("minimalHi")
        self.minimal_hi.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.minimal_hi)

        self.minimal_sub = QLabel("")
        self.minimal_sub.setObjectName("minimalSub")
        self.minimal_sub.setAlignment(Qt.AlignCenter)
        self.minimal_sub.setWordWrap(True)
        lay.addWidget(self.minimal_sub)
        lay.addSpacing(ui_scale.px(22))

        pills = QHBoxLayout()
        pills.setContentsMargins(0, 0, 0, 0)
        pills.setSpacing(ui_scale.px(10))
        pills.addStretch()
        self.minimal_pills = {}
        for key, text, obj in (("resume", "继续练习", "miniPillAccent"),
                               ("order", "顺序练习", "miniPill"),
                               ("random", "随机练习", "miniPill"),
                               ("wrong", "错题回顾", "miniPill")):
            btn = QPushButton(text)
            btn.setObjectName(obj)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=key: self._minimal_go(k))
            pills.addWidget(btn)
            self.minimal_pills[key] = btn
        pills.addStretch()
        lay.addLayout(pills)

        self.minimal_empty_btn = QPushButton("去题库中心导入题库")
        self.minimal_empty_btn.setObjectName("miniPillAccent")
        self.minimal_empty_btn.setCursor(Qt.PointingHandCursor)
        self.minimal_empty_btn.clicked.connect(lambda: self.nav_go("banks"))
        self.minimal_empty_btn.hide()
        empty_row = QHBoxLayout()
        empty_row.addStretch()
        empty_row.addWidget(self.minimal_empty_btn)
        empty_row.addStretch()
        lay.addLayout(empty_row)

        lay.addStretch(6)

        self.minimal_foot = QLabel("")
        self.minimal_foot.setObjectName("muted")
        self.minimal_foot.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.minimal_foot)
        lay.addSpacing(ui_scale.px(6))
        return page

    def _minimal_go(self, key: str) -> None:
        if not self.all:
            self.nav_go("banks")
            return
        if key == "resume":
            self.continue_practice()
        elif key == "order":
            self.start_mode("seq")
        elif key == "random":
            self.start_mode("random")
        else:
            self.nav_go("wrong")

    def refresh_minimal(self) -> None:
        if not hasattr(self, "minimal_sub"):
            return
        total = len(self.all)
        has_bank = bool(total)
        for btn in (self.minimal_pills or {}).values():
            btn.setVisible(has_bank)
        self.minimal_empty_btn.setVisible(not has_bank)

        if not has_bank:
            self.minimal_hi.setText("先把题库放进来吧")
            self.minimal_sub.setText("支持 JSON / Excel / Word / PDF / TXT，导入后就能开始")
            self.minimal_foot.setText("")
            return

        practiced = sum(1 for key in (self.LOG or {}) if str(key) in self.by_id)
        bank = next((b for b in getattr(self, "BANKS", [])
                     if b.get("id") == getattr(self, "BANK_CURRENT", "")), None)
        bank_name = (bank or {}).get("name") or "未导入题库"
        self.minimal_hi.setText("今天想练点什么？")
        self.minimal_sub.setText(f"{bank_name} · 共 {total} 道 · 已练 {practiced} 道")

        resume = self.RESUME if isinstance(self.RESUME, dict) else {}
        rtype = self._as_int(resume.get("type", 0))
        can_resume = rtype in TYPE_NAMES and self._as_int(resume.get("pos", 0)) > 0
        resume_btn = (self.minimal_pills or {}).get("resume")
        if resume_btn is not None:
            resume_btn.setVisible(can_resume)

        tries, right = self._total_tries(), self._total_right()
        acc = int(right / tries * 100) if tries else 0
        goal = max(1, self._as_int(self.ui_cfg.get("daily_goal", 50)))
        today_n = self._today_count()
        parts = [f"今日 {today_n} / {goal} 题"]
        if tries:
            parts.append(f"正确率 {acc}%")
        parts.append(f"连续 {self._streak_days()} 天")
        parts.append(f"错题 {len(self._live_keys(self.WRONG))} 道")
        self.minimal_foot.setText("　·　".join(parts))

    # ===================== 题库中心 =====================
    def _build_banks(self):
        body, layout = self._page_body(spacing=12)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(self._label("题库中心", "h1"))
        self.banks_sub = self._label("还没有题库", "aux")
        head.addWidget(self.banks_sub)
        head.addStretch()
        self.banks_import_btn = QPushButton("＋ 导入题库")
        self.banks_import_btn.setObjectName("primary")
        self.banks_import_btn.setCursor(Qt.PointingHandCursor)
        self.banks_import_btn.clicked.connect(self.open_bank_import)
        head.addWidget(self.banks_import_btn)
        self.banks_doc_btn = QPushButton("从文档导入")
        self.banks_doc_btn.setObjectName("ghost")
        self.banks_doc_btn.setCursor(Qt.PointingHandCursor)
        self.banks_doc_btn.setToolTip("把 Excel / Word / PDF / TXT 转成题库后导入")
        self.banks_doc_btn.clicked.connect(self.open_doc_import)
        head.addWidget(self.banks_doc_btn)
        layout.addLayout(head)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        # ---- 左：题库列表 ----
        list_card, list_layout = self._card(margins=(14, 12, 14, 12), spacing=8)
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(6)
        head_row.addWidget(self._section("我的题库"))
        head_row.addStretch()
        self.banks_count_lbl = self._label("0 个", "aux")
        head_row.addWidget(self.banks_count_lbl)
        list_layout.addLayout(head_row)

        self.bank_list_host = QWidget()
        self.bank_list_host.setObjectName("row")
        self.bank_list_layout = QVBoxLayout(self.bank_list_host)
        self.bank_list_layout.setContentsMargins(0, 0, 0, 0)
        self.bank_list_layout.setSpacing(4)
        list_layout.addWidget(self.bank_list_host)

        self.bank_add_row = QPushButton("＋ 从文件导入新的题库")
        self.bank_add_row.setObjectName("dashedAdd")
        self.bank_add_row.setCursor(Qt.PointingHandCursor)
        self.bank_add_row.clicked.connect(self.open_bank_import)
        list_layout.addWidget(self.bank_add_row)

        self.bank_doc_row = QPushButton("＋ 从 Excel / Word / PDF / TXT 转换")
        self.bank_doc_row.setObjectName("dashedAdd")
        self.bank_doc_row.setCursor(Qt.PointingHandCursor)
        self.bank_doc_row.clicked.connect(self.open_doc_import)
        list_layout.addWidget(self.bank_doc_row)

        list_layout.addStretch()

        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(8)
        self.bank_kpi = {}
        for key, title in (("count", "题库数量"), ("total", "题目总数"),
                           ("size", "占用空间"), ("done", "本库已答")):
            tile = QFrame()
            tile.setObjectName("kpiTile")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(10, 8, 10, 8)
            tile_layout.setSpacing(1)
            value = self._label("0", "kpiValue")
            tile_layout.addWidget(value)
            tile_layout.addWidget(self._label(title, "kpiLabel"))
            self.bank_kpi[key] = value
            kpi_row.addWidget(tile, 1)
        list_layout.addLayout(kpi_row)

        self.bank_note = self._label(
            "每个题库的错题、收藏、练习进度、考试成绩互相独立，切换题库不会混在一起。",
            "muted", wrap=True)
        list_layout.addWidget(self.bank_note)
        row.addWidget(list_card, 1)

        # ---- 右：当前题库详情 ----
        detail_card, detail_layout = self._card(margins=(14, 12, 14, 12), spacing=8)
        detail_card.setFixedWidth(296)
        self.bank_detail_name = self._label("未选择题库", "cardTitle")
        self.bank_detail_name.setWordWrap(True)
        detail_layout.addWidget(self.bank_detail_name)
        self.bank_detail_sub = self._label("导入题库后这里显示详情", "aux", wrap=True)
        detail_layout.addWidget(self.bank_detail_sub)

        big_row = QHBoxLayout()
        big_row.setContentsMargins(0, 4, 0, 0)
        big_row.setSpacing(6)
        self.bank_detail_count = self._label("0", "kpiValue")
        self.bank_detail_count.setStyleSheet("font-size:26px;font-weight:700;")
        big_row.addWidget(self.bank_detail_count)
        tail = self._label("道题", "aux")
        big_row.addWidget(tail)
        big_row.addStretch()
        detail_layout.addLayout(big_row)

        self.bank_dist_host = QWidget()
        self.bank_dist_host.setObjectName("row")
        self.bank_dist_layout = QVBoxLayout(self.bank_dist_host)
        self.bank_dist_layout.setContentsMargins(0, 0, 0, 0)
        self.bank_dist_layout.setSpacing(7)
        detail_layout.addWidget(self.bank_dist_host)

        self.bank_kv_host = QWidget()
        self.bank_kv_host.setObjectName("row")
        self.bank_kv_layout = QVBoxLayout(self.bank_kv_host)
        self.bank_kv_layout.setContentsMargins(0, 4, 0, 0)
        self.bank_kv_layout.setSpacing(0)
        detail_layout.addWidget(self.bank_kv_host)

        # 来源是完整路径，没空格可断行：用 ElidedLabel 省略，悬停看全路径
        self.bank_origin = ElidedLabel("", color_key="text3")
        detail_layout.addWidget(self.bank_origin)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        btn_rename = QPushButton("重命名")
        btn_rename.setObjectName("sm")
        btn_rename.setCursor(Qt.PointingHandCursor)
        btn_rename.clicked.connect(self.rename_current_bank)
        btn_export = QPushButton("导出副本")
        btn_export.setObjectName("sm")
        btn_export.setCursor(Qt.PointingHandCursor)
        btn_export.clicked.connect(self.export_current_bank)
        btn_del = QPushButton("删除")
        btn_del.setObjectName("smDanger")
        btn_del.setCursor(Qt.PointingHandCursor)
        btn_del.clicked.connect(self.delete_current_bank)
        btn_row.addWidget(btn_rename)
        btn_row.addWidget(btn_export)
        btn_row.addStretch()
        btn_row.addWidget(btn_del)
        detail_layout.addLayout(btn_row)

        detail_layout.addWidget(self._label(
            "删除只移除题库与本库进度，不会动磁盘上的原始文件。", "muted", wrap=True))
        detail_layout.addStretch()
        row.addWidget(detail_card, 0)

        layout.addLayout(row, 1)
        return self._wrap_scroll(body), body

    # ---------- 题库中心：刷新与操作 ----------
    @staticmethod
    def _fmt_size(size) -> str:
        try:
            size = int(size)
        except (TypeError, ValueError):
            return "-"
        if size >= 1048576:
            return f"{size / 1048576:.1f} MB"
        if size >= 1024:
            return f"{size / 1024:.0f} KB"
        return f"{size} B"

    def refresh_banks(self) -> None:
        try:
            payload = api_get("/api/banks") or {}
        except Exception:
            payload = {}
        self.BANKS = payload.get("banks") or []
        self.BANK_CURRENT = payload.get("current") or ""
        cur = next((b for b in self.BANKS if b.get("id") == self.BANK_CURRENT), None)

        if cur:
            self.banks_sub.setText(f"{len(self.BANKS)} 个题库 · 当前：{cur.get('name', '')}")
        else:
            self.banks_sub.setText("还没有题库，导入一个就能开始")
        self.banks_count_lbl.setText(f"{len(self.BANKS)} 个")

        self._clear_layout(self.bank_list_layout)
        if not self.BANKS:
            self.bank_list_layout.addWidget(self._label(
                "还没有任何题库。点上面的「导入题库」选一份 .json，"
                "或者用「从文档导入」把 Excel / Word / PDF / TXT 转成题库。",
                "muted", wrap=True))
        for bank in self.BANKS:
            self.bank_list_layout.addWidget(
                self._bank_row(bank, bank.get("id") == self.BANK_CURRENT))

        total = sum(int(b.get("count") or 0) for b in self.BANKS)
        size = sum(int(b.get("size") or 0) for b in self.BANKS)
        answered = len([k for k in (self.LOG or {}) if str(k) in self.by_id])
        self.bank_kpi["count"].setText(str(len(self.BANKS)))
        self.bank_kpi["total"].setText(str(total))
        self.bank_kpi["size"].setText(self._fmt_size(size))
        self.bank_kpi["done"].setText(str(answered))

        self._refresh_bank_detail(cur, answered)

    def _bank_row(self, bank: dict, is_current: bool) -> QWidget:
        row = QFrame()
        row.setObjectName("bankRow")
        row.setProperty("current", "1" if is_current else "0")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 9, 10, 9)
        layout.setSpacing(8)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)
        name = self._label(bank.get("name") or "未命名题库", "bankName")
        name.setWordWrap(False)
        added = str(bank.get("added_at") or "").replace("T", " ")[:16]
        meta_bits = [f"{int(bank.get('count') or 0)} 题"]
        if added:
            meta_bits.append(f"导入于 {added}")
        if bank.get("size"):
            meta_bits.append(self._fmt_size(bank.get("size")))
        text_col.addWidget(name)
        text_col.addWidget(self._label(" · ".join(meta_bits), "bankMeta"))
        layout.addLayout(text_col, 1)

        if is_current:
            tag = self._label("当前题库", "tagAccent")
            layout.addWidget(tag)
        else:
            btn = QPushButton("设为当前")
            btn.setObjectName("sm")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=bank.get("id"): self.set_current_bank(i))
            layout.addWidget(btn)

        more = QPushButton("⋯")
        more.setObjectName("sm")
        more.setCursor(Qt.PointingHandCursor)
        more.setFixedWidth(34)
        menu = QMenu(more)
        act_rename = menu.addAction("重命名")
        act_export = menu.addAction("导出副本")
        menu.addSeparator()
        act_delete = menu.addAction("删除题库")
        act_rename.triggered.connect(lambda _=False, i=bank.get("id"): self.rename_bank(i))
        act_export.triggered.connect(lambda _=False, i=bank.get("id"): self.export_bank(i))
        act_delete.triggered.connect(lambda _=False, i=bank.get("id"): self.delete_bank(i))
        more.setMenu(menu)
        layout.addWidget(more)
        return row

    def _refresh_bank_detail(self, cur, answered: int) -> None:
        self._clear_layout(self.bank_dist_layout)
        self._clear_layout(self.bank_kv_layout)
        if not cur:
            self.bank_detail_name.setText("未选择题库")
            self.bank_detail_sub.setText("导入题库后这里显示详情")
            self.bank_detail_count.setText("0")
            self.bank_origin.setText("")
            self.bank_dist_layout.addWidget(self._label(
                "题库文件放在程序目录的 banks/ 下，一个 .json 就是一本题库；"
                "也可以直接从 Excel / Word / PDF / TXT 转换。", "muted", wrap=True))
            return

        self.bank_detail_name.setText(cur.get("name") or "未命名题库")
        self.bank_detail_sub.setText(cur.get("desc") or "当前使用的题库")
        self.bank_detail_count.setText(str(int(cur.get("count") or 0)))

        by_type = cur.get("by_type") or {}
        top = max([int(v) for v in by_type.values()] + [1])
        # v2.0.4.1：改用全局 TYPE_COLORS，和首页环形图/答题页一致
        type_color = {"单选": TYPE_COLORS[1], "多选": TYPE_COLORS[2],
                      "填空": TYPE_COLORS[3], "判断": TYPE_COLORS[6]}
        for label, count in by_type.items():
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            name = self._label(label, "aux")
            name.setFixedWidth(34)
            bar = QFrame()
            bar.setObjectName("miniTrack")
            bar.setFixedHeight(6)
            inner = QFrame(bar)
            inner.setObjectName("miniFill")
            inner.setStyleSheet(
                f"background:{type_color.get(label, TYPE_COLORS[1])};border-radius:3px;")
            inner.setFixedHeight(6)
            inner.setFixedWidth(max(4, int(120 * int(count) / top)))
            value = self._label(str(count), "aux")
            value.setFixedWidth(30)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            line.addWidget(name)
            line.addWidget(bar, 1)
            line.addWidget(value)
            self.bank_dist_layout.addLayout(line)

        added = str(cur.get("added_at") or "").replace("T", " ")[:16]
        rows = [("题量", f"{int(cur.get('count') or 0)} 题"),
                ("已答 / 掌握", f"{answered} 题"),
                ("导入时间", added or "-"),
                ("格式版本", "star-bank v1")]
        for key, value in rows:
            item = QHBoxLayout()
            item.setContentsMargins(0, 4, 0, 4)
            item.setSpacing(6)
            item.addWidget(self._label(key, "aux"))
            item.addStretch()
            item.addWidget(self._label(value, "kvValue"))
            self.bank_kv_layout.addLayout(item)

        origin = str(cur.get("origin") or "")
        self.bank_origin.setText(origin)
        self.bank_origin.setToolTip(origin)

    # ---------- 题库中心：动作 ----------
    def _bank_post(self, path: str, body: dict) -> dict:
        try:
            return api_post(path, body) or {}
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, _APP_TITLE, f"操作失败：{exc}")
            return {}

    def open_bank_import(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "选择题库文件", "", "题库文件 (*.json *.ffbank);;所有文件 (*.*)")
        if not path:
            return
        preview = self._bank_post("/api/banks/preview", {"path": path})
        report = preview.get("report") or {}
        if not self._show_bank_report(report, path):
            return
        result = self._bank_post("/api/banks/import", {"path": path})
        if not result.get("ok"):
            QMessageBox.warning(self, _APP_TITLE,
                                result.get("error") or "导入失败，请看校验报告")
            return
        self._after_bank_change()
        bank = result.get("bank") or {}
        skipped = result.get("skipped") or 0
        msg = f"已导入「{bank.get('name', '')}」，共 {bank.get('count', 0)} 道题。"
        if skipped:
            msg += f"\n有 {skipped} 道题没通过校验，已跳过。"
        QMessageBox.information(self, _APP_TITLE, msg)

    def open_doc_import(self) -> None:
        """从 Excel / Word / PDF 转成题库再导入（v2.0）。"""
        from ui_docimport import DocImportDialog

        win = self.window()
        tok = getattr(self, "_tok", None) or current_tokens()
        dark = bool(getattr(win, "_dark", False))

        def _importer(json_path):
            result = self._bank_post("/api/banks/import", {"path": json_path})
            if result.get("ok"):
                self._after_bank_change()
            return result

        dialog = DocImportDialog(self, _importer, tok=tok, dark=dark)
        dialog.exec()

    def _show_bank_report(self, report: dict, path: str) -> bool:
        from pathlib import Path

        dialog = DialogShell(self, "导入题库 · 校验结果", dark=self._dark)
        dialog.setMinimumWidth(560)
        root = dialog.body
        root.setContentsMargins(18, 8, 18, 14)
        root.setSpacing(10)
        root.addWidget(self._label(
            f"{Path(path).name} · 格式 {report.get('source') and 'star-bank v1' or '未知'}",
            "aux", wrap=True))

        tiles = QHBoxLayout()
        tiles.setContentsMargins(0, 0, 0, 0)
        tiles.setSpacing(8)
        for value, title, obj in (
                (report.get("valid", 0), "可导入题目", "kpiValueOk"),
                (len(report.get("warnings") or []), "警告（不影响导入）", "kpiValueWarn"),
                (len(report.get("errors") or []), "错误（该题跳过）", "kpiValueErr"),
                (report.get("total", 0), "文件内总题数", "kpiValue")):
            tile = QFrame()
            tile.setObjectName("kpiTile")
            tile_layout = QVBoxLayout(tile)
            tile_layout.setContentsMargins(10, 8, 10, 8)
            tile_layout.setSpacing(1)
            tile_layout.addWidget(self._label(str(value), obj))
            tile_layout.addWidget(self._label(title, "kpiLabel"))
            tiles.addWidget(tile, 1)
        root.addLayout(tiles)

        def listing(title: str, items: list, obj: str) -> None:
            if not items:
                return
            root.addWidget(self._label(title, "cardTitle"))
            box = QFrame()
            box.setObjectName("reportBox")
            box_layout = QVBoxLayout(box)
            box_layout.setContentsMargins(10, 8, 10, 8)
            box_layout.setSpacing(5)
            for item in items[:6]:
                line = self._label(
                    f"第 {item.get('index', '?')} 题 · {item.get('message', '')}", obj, wrap=True)
                box_layout.addWidget(line)
            if len(items) > 6:
                box_layout.addWidget(self._label(f"…… 还有 {len(items) - 6} 条", "aux"))
            root.addWidget(box)

        listing("错误（这些题会被跳过）", report.get("errors") or [], "reportErr")
        listing("警告（能导入，建议回原文件修一下）", report.get("warnings") or [], "reportWarn")

        if not report.get("valid"):
            root.addWidget(self._label("没有可导入的题目，请检查文件格式。", "reportErr", wrap=True))

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 6, 0, 0)
        buttons.setSpacing(8)
        buttons.addWidget(self._label("取消不会写入任何文件", "aux"))
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        confirm = QPushButton(f"仅导入 {report.get('valid', 0)} 道有效题")
        confirm.setObjectName("primary")
        confirm.setCursor(Qt.PointingHandCursor)
        confirm.setEnabled(bool(report.get("valid")))
        confirm.clicked.connect(dialog.accept)
        buttons.addWidget(confirm)
        root.addLayout(buttons)

        return dialog.exec() == QDialog.Accepted

    def _after_bank_change(self) -> None:
        self._load_data()
        self.nav_go("banks")

    def set_current_bank(self, bank_id: str) -> None:
        if not self._bank_post("/api/banks/current", {"id": bank_id}).get("ok"):
            return
        self._after_bank_change()

    def rename_bank(self, bank_id: str) -> None:
        from PySide6.QtWidgets import QInputDialog

        bank = next((b for b in getattr(self, "BANKS", []) if b.get("id") == bank_id), {})
        name, ok = QInputDialog.getText(self, "重命名题库", "新的名称：",
                                        text=str(bank.get("name") or ""))
        if not ok or not name.strip():
            return
        if self._bank_post("/api/banks/rename", {"id": bank_id, "name": name.strip()}).get("ok"):
            self.refresh_banks()

    def delete_bank(self, bank_id: str) -> None:
        bank = next((b for b in getattr(self, "BANKS", []) if b.get("id") == bank_id), {})
        answer = QMessageBox.question(
            self, "删除题库",
            f"确定删除「{bank.get('name', '')}」？\n\n"
            "连同这本题库的错题、收藏、统计与考试记录一起删除，不可恢复。\n"
            "磁盘上的原始题库文件不会被删除。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        if self._bank_post("/api/banks/delete", {"id": bank_id}).get("ok"):
            self._after_bank_change()

    def export_bank(self, bank_id: str) -> None:
        bank = next((b for b in getattr(self, "BANKS", []) if b.get("id") == bank_id), {})
        default = f"{bank.get('name') or '题库'}.json"
        path, _filter = QFileDialog.getSaveFileName(
            self, "导出题库副本", default, "题库文件 (*.json)")
        if not path:
            return
        result = self._bank_post("/api/banks/export", {"id": bank_id, "path": path})
        if result.get("ok"):
            QMessageBox.information(self, _APP_TITLE,
                                    f"已导出 {result.get('count', 0)} 道题到\n{path}")

    # 兼容旧调用名
    def rename_current_bank(self) -> None:
        if getattr(self, "BANK_CURRENT", ""):
            self.rename_bank(self.BANK_CURRENT)

    def export_current_bank(self) -> None:
        if getattr(self, "BANK_CURRENT", ""):
            self.export_bank(self.BANK_CURRENT)

    def delete_current_bank(self) -> None:
        if getattr(self, "BANK_CURRENT", ""):
            self.delete_bank(self.BANK_CURRENT)

    def _require_bank(self) -> bool:
        """没有题库时统一拦一下，并把用户带到题库中心。"""
        if self.all:
            return True
        QMessageBox.information(
            self, _APP_TITLE,
            "还没有可用的题库。\n请先在「题库中心」导入题库文件（JSON / Excel / Word / PDF / TXT 都行）。")
        self.nav_go("banks")
        return False

    # ===================== 题库格式说明页（v1.7，mock4 版式） =====================

    # 顶层字段表：(字段名, 必填, 说明)
    _FORMAT_TOP_FIELDS = (
        ("schema", True, "固定 \"star-bank\"，认这个字段就知道是题库文件"),
        ("schema_version", True, "当前 1。更高版本会提示「请升级软件」而不是乱读"),
        ("name", False, "题库名。缺省用文件名，重名自动加 (2)"),
        ("description", False, "一句话说明，显示在题库详情"),
        ("questions", True, "题目数组，至少 1 题"),
    )
    # 题目字段表：第三个元素为 "opt" 时表示「选择题必填」
    _FORMAT_Q_FIELDS = (
        ("type", True, "single / multiple / judge / blank"),
        ("title", True, "题干，非空，可含换行"),
        ("options", "opt", "选择题必填：[{\"label\":\"A\",\"text\":\"…\"}]，至少 2 项；判断题可省略（自动补 对/错）"),
        ("answer", True, "选择题为 label 数组；判断题接受 \"对\"/\"错\"；填空按空位顺序给数组"),
        ("id", False, "缺省用「题干+选项」哈希生成，同一份内容重复导入不影响进度"),
        ("analysis", False, "解析，答题后展示"),
        ("tags", False, "字符串数组，本期只存不改"),
    )
    # 四种题型卡：(内部类型, 英文名, 说明, 示例答案)
    _FORMAT_TYPES = (
        (1, "single", "选项 ≥2，答案恰好 1 项", "\"answer\": [\"B\"]"),
        (2, "multiple", "答案 ≥1 项，顺序无关", "\"answer\": [\"A\", \"B\"]"),
        (6, "judge", "省略 options，答案 对/错", "\"answer\": \"对\""),
        (3, "blank", "忽略答案大小写与全半角", "\"answer\": [\"算力\"]"),
    )
    _FORMAT_SAMPLE = """// my_bank.json — 记事本就能改
{
  "schema": "star-bank",
  "schema_version": 1,
  "name": "我的题库",
  "questions": [
    { "type": "single", "title": "ModelArts 里训练平台负责？",
      "options": [{"label":"A","text":"模型部署"},
                  {"label":"B","text":"模型训练"}],
      "answer": ["B"],
      "analysis": "训练平台负责训练作业的耗用。" },

    { "type": "multiple", "title": "量子计算可用于？",
      "options": [{"label":"A","text":"金融科技"},
                  {"label":"B","text":"生物计算"}],
      "answer": ["A","B"] },

    { "type": "judge", "title": "OBS 可结合 RPA 根据订单...",
      "answer": "对" },

    { "type": "blank", "title": "AI 四要素：数据、算法、____、场景。",
      "answer": ["算力"] }
  ]
}"""

    def _build_bank_format(self):
        body, layout = self._page_body(spacing=12)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head_col = QVBoxLayout()
        head_col.setContentsMargins(0, 0, 0, 0)
        head_col.setSpacing(2)
        head_col.addWidget(self._label("题库格式说明", "h1"))
        head_col.addWidget(self._label("star-bank v1 · 一份 JSON 就是一本题库", "aux"))
        head.addLayout(head_col, 1)

        dl_btn = QPushButton("下载空白模板")
        dl_btn.setObjectName("ghost")
        dl_btn.setCursor(Qt.PointingHandCursor)
        dl_btn.clicked.connect(self.download_bank_template)
        head.addWidget(dl_btn)

        back_btn = QPushButton("← 返回题库中心")
        back_btn.setObjectName("primary")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(lambda: self.nav_go("banks"))
        head.addWidget(back_btn)
        layout.addLayout(head)

        cols = QHBoxLayout()
        cols.setContentsMargins(0, 0, 0, 0)
        cols.setSpacing(12)
        layout.addLayout(cols, 1)

        # ---- 左列：两张字段表 ----
        left_card, left_layout = self._card(margins=(16, 14, 16, 14), spacing=8)
        left_layout.addWidget(self._section("顶层字段"))
        left_layout.addWidget(self._format_table(self._FORMAT_TOP_FIELDS))
        left_layout.addSpacing(6)
        left_layout.addWidget(self._section("题目字段（questions[] 每一项）"))
        left_layout.addWidget(self._format_table(self._FORMAT_Q_FIELDS))
        left_layout.addStretch()
        cols.addWidget(left_card, 110)

        # ---- 右列：完整示例 + 题型卡 ----
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)
        cols.addLayout(right_col, 100)

        from PySide6.QtWidgets import QPlainTextEdit  # 局部导入：仅本页使用
        code = QPlainTextEdit()
        code.setObjectName("codeBlock")
        code.setReadOnly(True)
        code.setFrameShape(QFrame.NoFrame)
        code.setFont(QFont("Consolas", 9))
        code.setPlainText(self._FORMAT_SAMPLE.replace("// ", "# "))
        code.setMinimumHeight(240)
        right_col.addWidget(code, 1)

        types_grid = QGridLayout()
        types_grid.setContentsMargins(0, 0, 0, 0)
        types_grid.setSpacing(12)
        for i, (qtype, en, desc, sample) in enumerate(self._FORMAT_TYPES):
            box = QFrame()
            box.setObjectName("softPanel")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(12, 10, 12, 10)
            bl.setSpacing(4)
            hrow = QHBoxLayout()
            hrow.setContentsMargins(0, 0, 0, 0)
            hrow.setSpacing(7)
            hrow.addWidget(self._type_chip(qtype))
            en_lbl = self._label(en, "monoDim")
            hrow.addWidget(en_lbl)
            hrow.addStretch()
            bl.addLayout(hrow)
            bl.addWidget(self._label(desc, "aux", wrap=True))
            sm = WrapLabel(sample)
            sm.setObjectName("monoDim")
            bl.addWidget(sm)
            types_grid.addWidget(box, i // 2, i % 2)
        right_col.addLayout(types_grid)

        right_col.addWidget(InfoStrip([
            "改完保存为 .json",
            "在题库中心点「+ 导入题库」即可",
            "校验通过才会入库，不会写坏现有进度",
        ]))
        return self._wrap_scroll(body), body

    def _format_table(self, fields) -> QWidget:
        """字段说明表：字段名（等宽）/ 必填 / 说明 三列。"""
        table = QGridLayout()
        table.setContentsMargins(0, 0, 0, 0)
        table.setHorizontalSpacing(12)
        table.setVerticalSpacing(7)
        for col, title in enumerate(("字段", "必填", "说明")):
            lbl = self._label(title, "muted")
            table.addWidget(lbl, 0, col)
        for r, (name, required, desc) in enumerate(fields, start=1):
            name_lbl = self._label(name, "monoDim")
            table.addWidget(name_lbl, r, 0)
            if required is True:
                mark = self._label("是", "reportErr")
                mark.setStyleSheet("font-weight:600;")
            elif required == "opt":
                mark = self._label("选题必填", "reportWarn")
            else:
                mark = self._label("否", "muted")
            mark.setMinimumWidth(52)
            table.addWidget(mark, r, 1)
            d = self._label(desc, "aux", wrap=True)
            table.addWidget(d, r, 2, 1, 1)
        table.setColumnStretch(2, 1)
        wrap = QWidget()
        wrap.setObjectName("row")
        wrap.setLayout(table)
        return wrap

    def open_bank_format(self) -> None:
        self.show_view("format")

    def download_bank_template(self) -> None:
        """把空白模板另存为 .json，用户填完就能直接导入。"""
        import json as json_lib

        default = str(EXE_DIR / "blank_bank.json")
        path, _ = QFileDialog.getSaveFileName(
            self, "下载空白模板", default, "题库文件 (*.json)")
        if not path:
            return
        template = {
            "schema": "star-bank",
            "schema_version": 1,
            "name": "我的题库",
            "description": "一句话说明，可删",
            "questions": [
                {"type": "single", "title": "单选题干", "analysis": "",
                 "options": [{"label": "A", "text": "选项一"},
                             {"label": "B", "text": "选项二"}],
                 "answer": ["A"]},
                {"type": "multiple", "title": "多选题干",
                 "options": [{"label": "A", "text": "选项一"},
                             {"label": "B", "text": "选项二"}],
                 "answer": ["A", "B"]},
                {"type": "judge", "title": "判断题题干", "answer": "对"},
                {"type": "blank", "title": "AI 四要素：数据、算法、____、场景。",
                 "answer": ["算力"]},
            ],
        }
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json_lib.dump(template, fh, ensure_ascii=False, indent=2)
        except OSError as exc:
            QMessageBox.warning(self, _APP_TITLE, f"保存失败：{exc}")
            return
        QMessageBox.information(
            self, _APP_TITLE, f"模板已保存到：\n{path}\n\n填好题目后，在题库中心导入即可。")

    # ===================== 练习页 =====================
    def _build_practice(self):
        body, layout = self._page_body(spacing=14)

        self.practice_resume_btn = QPushButton("继续上次")
        self.practice_resume_btn.setObjectName("ghost")
        self.practice_resume_btn.setCursor(Qt.PointingHandCursor)
        self.practice_resume_btn.clicked.connect(self.continue_practice)
        self.practice_resume_btn.hide()
        layout.addWidget(self._page_head(
            "练习中心", "挑一种方式开始，做错的题会自动进错题本",
            extra=self.practice_resume_btn))

        # ---- 四种练习方式：统一卡片尺寸与内部节奏 ----
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        modes = [
            ("seq", TYPE_COLORS[1], "顺序练习", "按题库顺序从头做到尾", "seq"),
            ("rand", TYPE_COLORS[2], "随机练习", "打乱顺序，随机抽题", "random"),
            ("wrong", TYPE_COLORS[3], "只练错题", "把错题本里的题重做一遍", "wrong"),
            ("fav", ACCENT_PINK, "只练收藏", "只做收藏夹里的题", "fav"),
        ]
        self.mode_count_labels = {}
        for index, (key, color, title, desc, kind) in enumerate(modes):
            card = ClickCard()
            card.clicked.connect(lambda k=kind: self.start_mode(k))
            card.setMinimumHeight(104)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(16, 14, 16, 12)
            card_layout.setSpacing(6)

            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(9)
            top.addWidget(IconBlock(key, color, 22), 0, Qt.AlignVCenter)
            title_lbl = self._label(title, "modeTitle")
            top.addWidget(title_lbl, 0, Qt.AlignVCenter)
            top.addStretch()
            count_lbl = QLabel("0 道")
            count_lbl.setObjectName("qCardTitle")
            top.addWidget(count_lbl)
            card_layout.addLayout(top)

            card_layout.addWidget(self._label(desc, "aux", wrap=True))
            card_layout.addSpacing(4)
            go = QLabel("开始 →")
            go.setObjectName("accentLbl")
            card_layout.addWidget(go)
            card_layout.addStretch()
            self.mode_count_labels[key] = count_lbl
            grid.addWidget(card, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        # ---- AI 智能考试 ----
        ai_card = QFrame()
        ai_card.setObjectName("aiCard")
        ai_layout = QHBoxLayout(ai_card)
        ai_layout.setContentsMargins(16, 14, 16, 14)
        ai_layout.setSpacing(12)
        ai_icon = QLabel()
        ai_icon.setPixmap(glyph_icon("ai", 20, TYPE_COLORS[6]).pixmap(QSize(20, 20)))
        ai_layout.addWidget(ai_icon, 0, Qt.AlignVCenter)
        ai_text = QVBoxLayout()
        ai_text.setContentsMargins(0, 0, 0, 0)
        ai_text.setSpacing(3)
        ai_text.addWidget(self._label("AI 智能考试", "modeTitle"))
        ai_text.addWidget(self._label(
            "按题库风格现场出几道新题，练完不入库，随时可以再来一组", "aux", wrap=True))
        ai_layout.addLayout(ai_text, 1)
        ai_btn = QPushButton("去出题")
        ai_btn.setObjectName("primary")
        ai_btn.setCursor(Qt.PointingHandCursor)
        ai_btn.clicked.connect(self.open_ai_dialog)
        ai_layout.addWidget(ai_btn)
        layout.addWidget(ai_card)

        # ---- 按题型开始 ----
        type_card, type_layout = self._card()
        type_layout.addWidget(self._section("按题型开始"))
        self.practice_type_flow = FlowLayout(h_spacing=8, v_spacing=8)
        self.practice_type_buttons = {}
        for qtype in TYPE_ORDER:
            btn = QPushButton()
            btn.setObjectName("typeChipBtn")
            btn.setProperty("qt", str(qtype))
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, t=qtype: self.start_type(t))
            self.practice_type_flow.addWidget(btn)
            self.practice_type_buttons[qtype] = btn
        wrap = QWidget()
        wrap.setObjectName("row")
        wrap.setLayout(self.practice_type_flow)
        type_layout.addWidget(wrap)
        layout.addWidget(type_card)

        # ---- 掌握情况（v2.0.2：统计页的分题型正确率 / 错题掌握度 / 复习建议）----
        layout.addWidget(section_title("掌握情况", "stats",
                                       current_tokens().get("accent")))
        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(12)

        type_stat, type_stat_layout = self._card()
        type_stat_layout.addWidget(self._section("分题型正确率"))
        self.prac_type_host = QWidget()
        self.prac_type_host.setObjectName("row")
        self.prac_type_box = QVBoxLayout(self.prac_type_host)
        self.prac_type_box.setContentsMargins(0, 0, 0, 0)
        self.prac_type_box.setSpacing(9)
        type_stat_layout.addWidget(self.prac_type_host)
        self.prac_type_empty = EmptyState(
            kind="stats", title="还没有练习记录",
            desc="做几道题之后，这里会按题型显示正确率。", min_height=110)
        type_stat_layout.addWidget(self.prac_type_empty)
        type_stat_layout.addStretch()
        weak_bar = QFrame()
        weak_bar.setObjectName("trackBar")
        weak_layout = QHBoxLayout(weak_bar)
        weak_layout.setContentsMargins(10, 7, 10, 7)
        self.prac_weak_lbl = self._label("最需要加强：暂无数据", "aux")
        weak_layout.addWidget(self.prac_weak_lbl)
        type_stat_layout.addWidget(weak_bar)
        bottom.addWidget(type_stat, 1)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(12)

        master_card, master_layout = self._card()
        master_layout.addWidget(self._section("错题掌握度"))
        self.prac_master_note = self._label("", "aux", wrap=True)
        master_layout.addWidget(self.prac_master_note)
        self.prac_master_bar = ProgressBar(0, "#22c55e", 8)
        master_layout.addWidget(self.prac_master_bar)
        self.prac_master_foot = self._label("", "muted", wrap=True)
        master_layout.addWidget(self.prac_master_foot)
        right_col.addWidget(master_card)

        advice_card, advice_layout = self._card()
        advice_layout.addWidget(self._section("复习建议"))
        self.prac_advice_lbl = self._label("", "aux", wrap=True)
        advice_layout.addWidget(self.prac_advice_lbl)
        right_col.addWidget(advice_card)
        bottom.addLayout(right_col, 1)
        layout.addLayout(bottom)

        layout.addStretch()
        return self._wrap_scroll(body), body

    def refresh_practice(self) -> None:
        total = len(self.all)
        wrong_ids = [k for k in (self.WRONG or {}) if str(k) in self.by_id]
        fav_ids = [k for k in (self.FAV or {}) if str(k) in self.by_id]
        self.mode_count_labels["seq"].setText(f"{total} 道")
        self.mode_count_labels["rand"].setText(f"{total} 道")
        self.mode_count_labels["wrong"].setText(f"{len(wrong_ids)} 道")
        self.mode_count_labels["fav"].setText(f"{len(fav_ids)} 道")

        counts = {}
        for q in self.all:
            counts[q["type"]] = counts.get(q["type"], 0) + 1
        for qtype, btn in self.practice_type_buttons.items():
            btn.setText(f"{TYPE_NAMES[qtype]} {counts.get(qtype, 0)}")
            repolish(btn)

        resume = self.RESUME if isinstance(self.RESUME, dict) else {}
        rtype = self._as_int(resume.get("type", 0))
        if rtype in TYPE_NAMES and self._as_int(resume.get("pos", 0)) > 0:
            self.practice_resume_btn.setText(
                f"继续上次 · {TYPE_NAMES[rtype]}中第 "
                f"{self._as_int(resume.get('pos', 1))} 题")
            self.practice_resume_btn.show()
        else:
            self.practice_resume_btn.hide()

        self._refresh_practice_stats()

    def _refresh_practice_stats(self) -> None:
        """练习页的掌握情况：分题型正确率 / 错题掌握度 / 复习建议。"""
        if not hasattr(self, "prac_type_box"):
            return
        by_type = {}
        for key, rec in (self.LOG or {}).items():
            q = self.by_id.get(str(key))
            if not q or not isinstance(rec, dict):
                continue
            bucket = by_type.setdefault(q["type"], {"t": 0, "c": 0})
            bucket["t"] += self._as_int(rec.get("t", 0))
            bucket["c"] += self._as_int(rec.get("c", 0))

        self._clear_layout(self.prac_type_box)
        self.prac_type_empty.setVisible(not by_type)
        self.prac_type_host.setVisible(bool(by_type))
        worst, worst_pct = None, 101
        for qtype in TYPE_ORDER:
            bucket = by_type.get(qtype)
            if not bucket:
                continue
            pct = int(bucket["c"] / bucket["t"] * 100) if bucket["t"] else 0
            if pct < worst_pct:
                worst, worst_pct = qtype, pct
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(9)
            name = QLabel(TYPE_NAMES[qtype])
            name.setObjectName("aux")
            name.setFixedWidth(30)
            bar = ProgressBar(pct, TYPE_COLORS[qtype])
            value = QLabel(f"{pct}% · {bucket['t']} 题")
            value.setObjectName("aux")
            value.setMinimumWidth(68)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            row.addWidget(name)
            row.addWidget(bar, 1)
            row.addWidget(value)
            self.prac_type_box.addWidget(self._row_widget(row))
        self.prac_weak_lbl.setText(
            f"最需要加强：{TYPE_NAMES[worst]}题（正确率 {worst_pct}%）"
            if worst is not None else "最需要加强：暂无数据")

        wrong_total = len(self._live_keys(self.WRONG))
        mastered = self._mastered_count()
        if wrong_total:
            pct = int(mastered / wrong_total * 100)
            self.prac_master_note.setText(
                f"错题本共 {wrong_total} 道，其中 {mastered} 道最近一次答对了")
            self.prac_master_bar.set_value(pct)
            self.prac_master_foot.setText(
                f"掌握度 {pct}% · 还有 {max(0, wrong_total - mastered)} 道需要复习")
        else:
            self.prac_master_note.setText("错题本是空的，保持这个状态就好")
            self.prac_master_bar.set_value(0)
            self.prac_master_foot.setText("掌握度 —")

        tips = []
        if by_type:
            weak = sorted(((qt, int(b["c"] / b["t"] * 100) if b["t"] else 0)
                           for qt, b in by_type.items()), key=lambda x: x[1])
            if weak:
                qt, pct = weak[0]
                tips.append(f"{TYPE_NAMES[qt]}题正确率最低（{pct}%），"
                            f"建议先做一组该题型的专项练习。")
        if wrong_total:
            tips.append(f"错题本还有 {max(0, wrong_total - mastered)} 道没掌握，"
                        f"重练一遍比刷新题更划算。")
        exams = [e for e in (self.EXAMS or []) if isinstance(e, dict)]
        scores = [self._as_int(e.get("score", 0)) for e in exams]
        if scores:
            avg = int(round(sum(scores) / len(scores)))
            if avg < 85:
                tips.append(f"模拟考试平均 {avg} 分，"
                            f"建议按 60 题 / 60 分钟再考一次找手感。")
        if not tips:
            tips.append("还没有足够的数据生成建议，先做几道题试试。")
        self.prac_advice_lbl.setText("\n".join(f"· {t}" for t in tips[:3]))

    # ===================== 模拟考试页 =====================
    def _build_exam(self):
        body, layout = self._page_body(spacing=14)

        layout.addWidget(self._page_head(
            "模拟考试", "从题库随机组卷、限时作答，交卷后统一判分"))

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        # ---------------- 左：组卷配置 ----------------
        config_card, config_layout = self._card(margins=(18, 16, 18, 16), spacing=10)
        config_layout.addWidget(self._section("题目数量"))
        count_row = QHBoxLayout()
        count_row.setContentsMargins(0, 0, 0, 0)
        count_row.setSpacing(8)
        self.exam_count_group = QButtonGroup(self)
        self.exam_count_group.setExclusive(True)
        self.exam_count_chips = {}
        for count in (30, 60, 100):
            btn = QPushButton(f"{count} 题")
            btn.setObjectName("chip")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, c=count: self.set_exam_count(c))
            self.exam_count_group.addButton(btn)
            count_row.addWidget(btn)
            self.exam_count_chips[count] = btn
        count_row.addStretch()
        config_layout.addLayout(count_row)

        config_layout.addWidget(self._section("考试时长"))
        min_row = QHBoxLayout()
        min_row.setContentsMargins(0, 0, 0, 0)
        min_row.setSpacing(8)
        self.exam_min_group = QButtonGroup(self)
        self.exam_min_group.setExclusive(True)
        self.exam_min_chips = {}
        for minutes in (30, 60, 90):
            btn = QPushButton(f"{minutes} 分钟")
            btn.setObjectName("chip")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, m=minutes: self.set_exam_minutes(m))
            self.exam_min_group.addButton(btn)
            min_row.addWidget(btn)
            self.exam_min_chips[minutes] = btn
        min_row.addStretch()
        config_layout.addLayout(min_row)

        self.exam_note = QLabel("")
        self.exam_note.setObjectName("analysisBox")
        self.exam_note.setWordWrap(True)
        config_layout.addWidget(self.exam_note)
        config_layout.addSpacing(2)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(10)
        self.exam_eta = self._label("", "aux")
        bottom.addWidget(self.exam_eta)
        bottom.addStretch()
        start_btn = QPushButton("开始考试")
        start_btn.setObjectName("primary")
        start_btn.setCursor(Qt.PointingHandCursor)
        start_btn.clicked.connect(
            lambda: self.start_exam(self.exam_count, self.exam_minutes))
        bottom.addWidget(start_btn)
        config_layout.addLayout(bottom)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(12)
        left_col.addWidget(config_card)

        # 考试说明搬到左侧组卷卡下面（原来在右下角，读起来像脚注）
        rule_card, rule_layout = self._card()
        rule_layout.addWidget(self._section("考试说明"))
        for text in ("交卷后统一判分，未作答按错误计",
                     "答错与未答的题都会进入错题本",
                     "中途可以改答案，答题卡可点击跳题"):
            rule_layout.addWidget(self._label("· " + text, "aux", wrap=True))
        # 说明卡吃掉左列余量：和右列历史卡同一底边，两列视觉上齐平
        left_col.addWidget(rule_card, 1)
        row.addLayout(left_col, 1)

        # ---------------- 右：均分 / 次数 / 最高 + 历史 ----------------
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(12)

        kpi_row = QHBoxLayout()
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(10)
        self.exam_kpis = {}
        for key, title in (("avg", "考试均分"), ("times", "考试次数"),
                           ("best", "最高分")):
            tile = KpiTile(label=title, value="—")
            kpi_row.addWidget(tile, 1)
            self.exam_kpis[key] = tile
        side.addLayout(kpi_row)

        history_card, history_layout = self._card()
        history_head = QHBoxLayout()
        history_head.setContentsMargins(0, 0, 0, 0)
        history_head.addWidget(self._section("历史成绩"))
        history_head.addStretch()
        history_head.addWidget(self._label(f"最近 {EXAM_HISTORY_SHOW} 次", "muted"))
        history_layout.addLayout(history_head)

        self.exam_history_scroll = QScrollArea()
        self.exam_history_scroll.setObjectName("plainScroll")
        self.exam_history_scroll.setWidgetResizable(True)
        self.exam_history_scroll.setFrameShape(QFrame.NoFrame)
        # v2.0.3：高度按「整行 × 4」算，底部不会露出半行；多出来的记录在内部滚动
        self.exam_history_scroll.setMinimumHeight(150)
        self.exam_history_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.exam_history_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        host = QWidget()
        host.setObjectName("row")
        self.exam_history_box = QVBoxLayout(host)
        self.exam_history_box.setContentsMargins(0, 0, 4, 0)
        self.exam_history_box.setSpacing(2)
        self.exam_history_scroll.setWidget(host)
        history_layout.addWidget(self.exam_history_scroll, 1)

        self.exam_history_summary = self._label("还没有考试记录", "muted")
        history_layout.addWidget(self.exam_history_summary)
        # 让历史卡吃掉右栏剩余高度，左右两列底边齐平，列表也不裁行
        side.addWidget(history_card, 1)
        row.addLayout(side, 1)

        layout.addLayout(row)

        # ---------------- 整宽：模拟考试趋势 ----------------
        trend_card, trend_layout = self._card()
        trend_layout.addWidget(self._section("模拟考试趋势"))
        self.exam_trend_chart = MiniBarChart(max_value=100)
        self.exam_trend_chart.setMinimumHeight(112)
        self.exam_trend_chart.setMaximumHeight(140)
        trend_layout.addWidget(self.exam_trend_chart)
        self.exam_trend_note = self._label("", "muted", wrap=True)
        trend_layout.addWidget(self.exam_trend_note)
        layout.addWidget(trend_card)

        layout.addStretch()
        return self._wrap_scroll(body), body

    def set_exam_count(self, count: int) -> None:
        self.exam_count = int(count)
        self.refresh_exam()

    def set_exam_minutes(self, minutes: int) -> None:
        self.exam_minutes = int(minutes)
        self.refresh_exam()

    def refresh_exam(self) -> None:
        for count, btn in self.exam_count_chips.items():
            btn.setChecked(count == self.exam_count)
            repolish(btn)
        for minutes, btn in self.exam_min_chips.items():
            btn.setChecked(minutes == self.exam_minutes)
            repolish(btn)
        self.exam_note.setText(
            f"本次将从 {len(self.all)} 道题里随机抽 {self.exam_count} 道，"
            f"限时 {self.exam_minutes} 分钟。")
        self.exam_eta.setText(f"预计 {self.exam_minutes} 分钟")

        exams = [e for e in (self.EXAMS or []) if isinstance(e, dict)]
        scores = [self._as_int(e.get("score", 0)) for e in exams]
        average = int(round(sum(scores) / len(scores))) if scores else 0

        # KPI 三件套
        kpis = getattr(self, "exam_kpis", {})
        if "avg" in kpis:
            kpis["avg"].set_value(str(average) if scores else "—",
                                  ratio=(average / 100.0) if scores else 0.0,
                                  sub=f"共 {len(exams)} 次考试" if scores else "还没考过")
        if "times" in kpis:
            kpis["times"].set_value(str(len(exams)),
                                    ratio=min(1.0, len(exams) / 10.0),
                                    sub="近 10 次参与统计")
        if "best" in kpis:
            kpis["best"].set_value(str(max(scores)) if scores else "—",
                                   ratio=(max(scores) / 100.0) if scores else 0.0,
                                   sub="历史最好成绩" if scores else "—")

        self._clear_layout(self.exam_history_box)
        if not exams:
            self.exam_history_box.addWidget(self._label("还没有考试记录", "muted"))
            self.exam_history_summary.setText("考完一场，成绩会自动记在这里")
        else:
            recent = list(reversed(exams))[:EXAM_HISTORY_SHOW]
            for index, rec in enumerate(recent):
                if index:
                    self.exam_history_box.addWidget(self._divider())
                self.exam_history_box.addWidget(self._history_row(rec))
            self.exam_history_summary.setText(
                f"平均 {average} 分 · 最高 {max(scores)} 分 · 共 {len(exams)} 次")

        # 趋势图：最近 6 次
        if hasattr(self, "exam_trend_chart"):
            recent = exams[-6:]
            data = []
            for rec in recent:
                score = self._as_int(rec.get("score", 0))
                color = ("#15803d" if score >= 85 else
                         ("#f59e0b" if score >= 60 else "#dc2626"))
                day = str(rec.get("at") or "")[5:10] or "—"
                data.append((day, score, color))
            self.exam_trend_chart.set_data(data, max_value=100)
            self.exam_trend_note.setText(
                f"平均 {average} 分 · 最高 {max(scores)} 分" if data
                else "还没有考试记录，考一场就会画在这里")
        QTimer.singleShot(0, self._fit_exam_history)
        QTimer.singleShot(80, self._fit_exam_history)

    def _fit_exam_history(self) -> None:
        """v2.0.3：历史列表高度对齐到整行，滚动区底部不会露出半行。"""
        area = getattr(self, "exam_history_scroll", None)
        box = getattr(self, "exam_history_box", None)
        if area is None or box is None:
            return
        first = box.itemAt(0).widget() if box.count() else None
        if first is None:
            area.setFixedHeight(ui_scale.px(96))
            return
        first.ensurePolished()
        row_h = first.height() or first.sizeHint().height() or ui_scale.px(44)
        if first.height() <= 0:
            # 控件还没完成布局：先按行数估算，等下一次回调再精确贴合
            area.setFixedHeight(int(row_h * max(1, box.count())))
            return
        # 内容本来就只有 EXAM_HISTORY_SHOW 条，高度贴合内容，滚动条彻底不出现
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setFixedHeight(box.sizeHint().height() + ui_scale.px(2))

    def _history_row(self, rec: dict) -> QWidget:
        score = self._as_int(rec.get("score", 0))
        total = self._as_int(rec.get("total", 0))
        minutes = self._as_int(rec.get("minutes", 0))
        obj = "scoreOk" if score >= 85 else ("scoreWarn" if score >= 60 else "scoreBad")
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 6)
        row.setSpacing(10)
        score_lbl = QLabel(str(score))
        score_lbl.setObjectName(obj)
        score_lbl.setFixedWidth(34)
        row.addWidget(score_lbl)
        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(1)
        info.addWidget(self._label(f"{total} 题 · {minutes} 分钟", "aux"))
        day = str(rec.get("at") or "")[:10]
        info.addWidget(self._label(day or "—", "muted"))
        row.addLayout(info)
        row.addStretch()
        return self._row_widget(row)

    # ===================== 答题页 =====================
    def _build_quiz(self):
        body, layout = self._page_body(spacing=10)

        self.quiz_main = QHBoxLayout()
        self.quiz_main.setContentsMargins(0, 0, 0, 0)
        self.quiz_main.setSpacing(12)

        left = QWidget()
        left.setObjectName("row")
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(10)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        # v2.0.4.6：考试沉浸模式下左上角就是退出入口（练习页仍用底部的「退出练习」）
        self.quiz_quit_btn = QPushButton("← 退出考试")
        self.quiz_quit_btn.setObjectName("ghost")
        self.quiz_quit_btn.setCursor(Qt.PointingHandCursor)
        self.quiz_quit_btn.setToolTip("退出考试（会先确认，退出即自动交卷）")
        self.quiz_quit_btn.clicked.connect(self.exit_quiz)
        self.quiz_quit_btn.hide()
        top.addWidget(self.quiz_quit_btn)
        self.quiz_type_chip = self._type_chip(0, "题目")
        top.addWidget(self.quiz_type_chip)
        self.quiz_idx = QLabel("1 / 1")
        self.quiz_idx.setObjectName("h1")
        top.addWidget(self.quiz_idx)
        self.quiz_score = QLabel("✔ 0  ✘ 0")
        self.quiz_score.setObjectName("aux")
        top.addWidget(self.quiz_score)
        self.timer_lbl = QLabel("60:00")
        self.timer_lbl.setObjectName("timerLbl")
        self.timer_lbl.hide()
        top.addWidget(self.timer_lbl)
        self.answered_lbl = QLabel("已答 0")
        self.answered_lbl.setObjectName("aux")
        self.answered_lbl.hide()
        top.addWidget(self.answered_lbl)
        top.addStretch()

        self.quiz_card_btn = QPushButton("答题卡 0/0")
        self.quiz_card_btn.setObjectName("ghost")
        self.quiz_card_btn.setCursor(Qt.PointingHandCursor)
        self.quiz_card_btn.clicked.connect(self.open_answer_sheet)
        self.quiz_card_btn.hide()
        top.addWidget(self.quiz_card_btn)

        self.mark_btn = QPushButton("标记")
        self.mark_btn.setObjectName("ghost")
        self.mark_btn.setCursor(Qt.PointingHandCursor)
        self.mark_btn.clicked.connect(self.toggle_mark)
        top.addWidget(self.mark_btn)

        self.fav_btn = QPushButton("☆")
        self.fav_btn.setObjectName("iconBtn")
        self.fav_btn.setCursor(Qt.PointingHandCursor)
        self.fav_btn.setToolTip("收藏本题")
        self.fav_btn.clicked.connect(self.toggle_fav)
        top.addWidget(self.fav_btn)
        self.quiz_top_row = top
        left_layout.addLayout(top)

        card, card_layout = self._card(margins=(18, 16, 18, 16), spacing=10)
        card.setMinimumHeight(300)
        self.title_lbl = QLabel("")
        self.title_lbl.setObjectName("qTitle")
        self.title_lbl.setWordWrap(True)
        self.title_lbl.setTextFormat(Qt.PlainText)
        card_layout.addWidget(self.title_lbl)

        self.options_container = QWidget()
        self.options_container.setObjectName("row")
        self.options_layout = QVBoxLayout(self.options_container)
        self.options_layout.setContentsMargins(0, 0, 0, 0)
        self.options_layout.setSpacing(6)
        self.options_container.hide()
        card_layout.addWidget(self.options_container)

        self.fill_input = QLineEdit()
        self.fill_input.setPlaceholderText("在这里输入答案…")
        self.fill_input.hide()
        card_layout.addWidget(self.fill_input)


        self.feedback_lbl = QLabel("")
        self.feedback_lbl.setObjectName("feedback")
        self.feedback_lbl.setWordWrap(True)
        self.feedback_lbl.hide()
        card_layout.addWidget(self.feedback_lbl)

        self.analysis_lbl = QLabel("")
        self.analysis_lbl.setObjectName("analysisBox")
        self.analysis_lbl.setWordWrap(True)
        self.analysis_lbl.hide()
        card_layout.addWidget(self.analysis_lbl)

        # 本题信息条：题型 / 来源 / 累计作答，用来填充题卡下半部分
        self.q_info_lbl = QLabel("")
        self.q_info_lbl.setObjectName("aux")
        self.q_info_lbl.setWordWrap(True)
        card_layout.addWidget(self.q_info_lbl)

        # 本组进度：位置感 + 已答统计，顺带把题卡下半部分的留白填起来
        prog_head = QHBoxLayout()
        prog_head.setContentsMargins(0, 8, 0, 0)
        prog_head.setSpacing(6)
        prog_title = QLabel("本组进度")
        prog_title.setObjectName("aux")
        self.quiz_prog_lbl = QLabel("第 0 / 0 题")
        self.quiz_prog_lbl.setObjectName("muted")
        prog_head.addWidget(prog_title)
        prog_head.addStretch()
        prog_head.addWidget(self.quiz_prog_lbl)
        card_layout.addLayout(prog_head)

        self.quiz_prog_bar = ProgressBar(0, "", 8)
        card_layout.addWidget(self.quiz_prog_bar)

        self.quiz_tip_lbl = QLabel("")
        self.quiz_tip_lbl.setObjectName("aux")
        self.quiz_tip_lbl.setWordWrap(True)
        card_layout.addWidget(self.quiz_tip_lbl)
        card_layout.addStretch()

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.btn_prev = QPushButton("← 上一题")
        self.btn_prev.setCursor(Qt.PointingHandCursor)
        self.btn_prev.clicked.connect(self.prev_q)
        self.btn_submit = QPushButton("提交答案")
        self.btn_submit.setObjectName("primary")
        self.btn_submit.setCursor(Qt.PointingHandCursor)
        self.btn_submit.clicked.connect(self.submit)
        self.btn_next = QPushButton("下一题 →")
        self.btn_next.setObjectName("primary")
        self.btn_next.setCursor(Qt.PointingHandCursor)
        self.btn_next.clicked.connect(self.next_q)
        self.btn_reveal = QPushButton("查看答案")
        self.btn_reveal.setObjectName("ghost")
        self.btn_reveal.setCursor(Qt.PointingHandCursor)
        self.btn_reveal.clicked.connect(self.reveal_answer)
        actions.addWidget(self.btn_prev)
        actions.addWidget(self.btn_next)
        actions.addWidget(self.btn_submit)
        actions.addWidget(self.btn_reveal)
        actions.addStretch()
        self.quiz_exit_btn = QPushButton("退出练习")
        self.quiz_exit_btn.setObjectName("ghost")
        self.quiz_exit_btn.setCursor(Qt.PointingHandCursor)
        self.quiz_exit_btn.clicked.connect(self.exit_quiz)
        actions.addWidget(self.quiz_exit_btn)
        card_layout.addLayout(actions)
        left_layout.addWidget(card, 1)

        # v2.0.3：「单栏」布局下组件横排铺在题卡下方（组件会在右栏与这里之间搬）
        self.quiz_widget_row = QWidget()
        self.quiz_widget_row.setObjectName("row")
        row_host_layout = QHBoxLayout(self.quiz_widget_row)
        row_host_layout.setContentsMargins(0, 0, 0, 0)
        row_host_layout.setSpacing(0)
        self.quiz_widget_row.setVisible(False)
        left_layout.addWidget(self.quiz_widget_row, 0)

        self.quiz_main.addWidget(left, 1)

        # 右栏：答题卡
        answer_col = QWidget()
        answer_col.setObjectName("row")
        answer_col.setFixedWidth(ANSWER_COL_WIDTH)
        answer_layout = QVBoxLayout(answer_col)
        answer_layout.setContentsMargins(0, 0, 0, 0)
        # v2.0.4.6：原来这里是 0，导致「答题卡」和下面第一个组件贴死，
        # 而组件之间是 12——同一列里两种间距。统一成 12。
        answer_layout.setSpacing(12)
        answer_card_frame, answer_card_layout = self._card(
            margins=(12, 12, 12, 12), spacing=8)
        self.answer_card = AnswerCard()
        self.answer_card.jumped.connect(self.jump_to)
        # 顶部对齐：格子有多少占多少，不要被卡片拉伸成一大片空灰底。
        # v1.9：卡片高度跟着内容走（不再撑满整列），按钮紧贴图例，
        #      滚动区高度由 _align_answer_card 对齐到左侧选项区底部。
        answer_card_layout.addWidget(self.answer_card, 0, Qt.AlignTop)
        # v2.0.4.8：图例从卡片里挪出来，紧贴交卷上方
        self.answer_card.set_legend_visible(False)
        self.answer_legend = QLabel("")
        self.answer_legend.setObjectName("legend")
        self.answer_legend.setTextFormat(Qt.RichText)
        self.answer_legend.setWordWrap(True)
        # v2.0.5：QLabel 默认竖向 Preferred，会被布局拉高 → 图例与按钮之间
        # 出现 80~90px 空白。锁成 Fixed，图例就贴着按钮。
        self.answer_legend.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.answer_action_btn = QPushButton("交卷")
        self.answer_action_btn.setObjectName("handin")
        self.answer_action_btn.setCursor(Qt.PointingHandCursor)
        self.answer_action_btn.clicked.connect(self.on_answer_action)
        # v2.0.5：图例 + 交卷/退出练习 收成一个贴底块，两者之间不再留空隙
        self.answer_bottom = QWidget()
        self.answer_bottom.setObjectName("row")
        bottom_lay = QVBoxLayout(self.answer_bottom)
        bottom_lay.setContentsMargins(0, 0, 0, 0)
        bottom_lay.setSpacing(8)
        # v2.0.5 RP4：图例 + 按钮整块贴底，两者只隔 8px；按钮宽度恢复整列
        bottom_lay.addWidget(self.answer_legend)
        bottom_lay.addWidget(self.answer_action_btn)
        # 这块不能被拉伸，否则图例和按钮之间会被抻出上百像素空白
        self.answer_bottom.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        answer_card_layout.addStretch(1)
        answer_card_layout.addWidget(self.answer_bottom, 0)
        self.answer_card_frame = answer_card_frame
        answer_layout.addWidget(answer_card_frame, 0, Qt.AlignTop)

        # v1.0.0.1：答题页组件区已移除，右栏只有「答题卡 + 图例 + 交卷/退出练习」
        answer_layout.addStretch(1)
        self._answer_layout = answer_layout
        self.answer_col = answer_col
        self.quiz_main.addWidget(answer_col, 0)

        layout.addLayout(self.quiz_main, 1)
        return self._wrap_scroll(body), body

    # ===================== 成绩页 =====================
    def _build_result(self):
        body, layout = self._page_body(spacing=12)

        # ---- 页面标题行 ----
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.addWidget(self._label("考试成绩", "h1"))
        self.result_aux = self._label("本次模拟考试结果", "aux")
        self.result_aux.setAlignment(Qt.AlignLeft | Qt.AlignBottom)
        head.addWidget(self.result_aux, 1)
        layout.addLayout(head)

        card, card_layout = self._card(margins=(18, 20, 18, 18), spacing=8)
        self.result_score = QLabel("0")
        self.result_score.setObjectName("scoreBig")
        self.result_score.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.result_score)
        self.result_sub = QLabel("")
        self.result_sub.setObjectName("aux")
        self.result_sub.setAlignment(Qt.AlignCenter)
        self.result_sub.setWordWrap(True)
        card_layout.addWidget(self.result_sub)

        # 一句评语：把「0 分」这种冷冰冰的数字变成可行动的建议
        self.result_verdict = WrapLabel("")
        self.result_verdict.setObjectName("emptyHint")
        self.result_verdict.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(self.result_verdict)
        layout.addWidget(card)

        type_card, type_layout = self._card()
        type_layout.addWidget(self._section("分题型成绩"))
        self.result_type_box = QVBoxLayout()
        self.result_type_box.setContentsMargins(0, 0, 0, 0)
        self.result_type_box.setSpacing(6)
        type_layout.addLayout(self.result_type_box)
        layout.addWidget(type_card)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        btn_wrong = QPushButton("查看错题")
        btn_wrong.clicked.connect(lambda: self.nav_go("wrong"))
        btn_again = QPushButton("再考一次")
        btn_again.clicked.connect(lambda: self.nav_go("exam"))
        btn_home = QPushButton("回到首页")
        btn_home.setObjectName("primary")
        btn_home.clicked.connect(lambda: self.nav_go("home"))
        actions.addWidget(btn_wrong)
        actions.addWidget(btn_again)
        actions.addStretch()
        actions.addWidget(btn_home)
        layout.addLayout(actions)
        layout.addStretch()
        return self._wrap_scroll(body), body

    # ===================== 错题·收藏页 =====================
    def _build_list(self, kind: str):
        """错题回顾 / 我的收藏：v2.0.2 起一页一类，不再用顶部标签切换。"""
        if not hasattr(self, "_list_rows"):
            self._list_rows = {}
            self._list_empty = {}
            self._list_count = {}
        wrong_side = kind == "wrong"

        body, layout = self._page_body(spacing=14)
        count = QLabel("0 道")
        count.setObjectName("aux")
        redo_all = QPushButton("重练全部")
        redo_all.setObjectName("primary")
        redo_all.setCursor(Qt.PointingHandCursor)
        redo_all.clicked.connect(lambda _=False, k=kind: self.practice_list(k))
        layout.addWidget(self._page_head(
            "错题回顾" if wrong_side else "我的收藏",
            "做错的题会自动进来，重练全对后自动移出" if wrong_side
            else "答题时点右上角的 ☆ 收藏，随时回来复习",
            extra=[count, redo_all]))
        self._list_count[kind] = count

        rows = QVBoxLayout()
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        layout.addLayout(rows)
        self._list_rows[kind] = rows

        empty = EmptyState(
            kind="check" if wrong_side else "heart",
            title="错题本还是空的" if wrong_side else "收藏夹还是空的",
            desc="做错的题会自动收进错题本，重练全对后自动移出。"
            if wrong_side else "答题时点右上角的 ☆ 就能把题收进收藏夹。",
            hint="", min_height=300)
        empty.add_button("去练习中心", True, lambda: self.nav_go("practice"))
        layout.addWidget(empty)
        self._list_empty[kind] = empty

        layout.addStretch()
        return self._wrap_scroll(body), body

    def refresh_list(self) -> None:
        if not hasattr(self, "_list_rows"):
            return
        for kind in ("wrong", "fav"):
            rows = self._list_rows.get(kind)
            if rows is None:
                continue
            mapping = self.WRONG if kind == "wrong" else self.FAV
            ids = [k for k in (mapping or {}) if str(k) in self.by_id]
            if kind == "wrong":
                ids = sorted(ids, key=lambda k: self._wrong_count(k), reverse=True)
            else:
                ids = sorted(ids, key=str, reverse=True)

            label = self._list_count.get(kind)
            if label is not None:
                label.setText(f"{len(ids)} 道")

            self._clear_layout(rows)
            empty_state = self._list_empty.get(kind)
            if empty_state is not None:
                empty_state.setVisible(not ids)
            if not ids:
                continue
            for key in ids:
                rows.addWidget(self._list_row(self.by_id[str(key)], kind))

    def _list_row(self, q: dict, kind: str = "wrong") -> QWidget:
        qid = q["id"]
        key = str(qid)
        expanded = self.list_expanded == qid

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 10, 14, 10)
        card_layout.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(self._type_chip(q["type"]))
        head.addWidget(ElidedLabel(q.get("title", "")), 1)
        if kind == "wrong":
            extra = QLabel(f"错 {max(1, self._wrong_count(qid))} 次")
            extra.setObjectName("aux")
            head.addWidget(extra)
        redo = QPushButton("重做")
        redo.setObjectName("ghost")
        redo.setCursor(Qt.PointingHandCursor)
        redo.clicked.connect(lambda _=False, i=qid: self.start_practice([i]))
        head.addWidget(redo)
        detail_btn = QPushButton("收起 ⌃" if expanded else "详情 ⌄")
        detail_btn.setObjectName("linkBtn")
        detail_btn.setCursor(Qt.PointingHandCursor)
        detail_btn.clicked.connect(lambda _=False, i=qid: self.toggle_detail(i))
        head.addWidget(detail_btn)
        card_layout.addLayout(head)

        if expanded:
            card_layout.addWidget(self._detail_panel(q, key))
        return card

    def _detail_panel(self, q: dict, key: str) -> QWidget:
        panel = QWidget()
        panel.setObjectName("row")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)

        rec = (self.WRONG or {}).get(key) or {}
        answer_text = self._format_answer(rec.get("last_answer"))
        if not answer_text:
            answer_text = "未记录（v1.6 前的错题未保存选项）"
        right_text = self._format_answer(q.get("answer"))

        pills = QHBoxLayout()
        pills.setContentsMargins(0, 0, 0, 0)
        pills.setSpacing(8)
        pill_wrong = QLabel(f"你的答案 {answer_text}")
        pill_wrong.setObjectName("answerPill")
        pill_wrong.setProperty("kind", "wrong")
        pill_wrong.setWordWrap(True)
        pill_right = QLabel(f"正确答案 {right_text}")
        pill_right.setObjectName("answerPill")
        pill_right.setProperty("kind", "right")
        pill_right.setWordWrap(True)
        pills.addWidget(pill_wrong)
        pills.addWidget(pill_right)
        pills.addStretch()
        layout.addLayout(pills)

        options = q.get("options") or []
        if options:
            layout.addWidget(self._label("选项回顾", "cardTitle"))
            answers = set(q.get("answer") or [])
            for option in options:
                label = str(option.get("label", ""))
                mark = "  ✓ 正确答案" if label in answers else ""
                item = QLabel(f"{label}. {option.get('content', '')}{mark}")
                item.setObjectName("aux")
                item.setWordWrap(True)
                layout.addWidget(item)

        analysis = plain_text(q.get("analysis"))
        if analysis:
            box = QLabel(analysis)
            box.setObjectName("analysisBox")
            box.setWordWrap(True)
            layout.addWidget(box)
        return panel

    def toggle_detail(self, qid) -> None:
        # 题目 id 现在是字符串（外部题库可能是哈希串），不要转 int
        self.list_expanded = None if self.list_expanded == qid else str(qid)
        self.refresh_list()

    # ===================== 统计页 =====================
    # ===================== 设置页 =====================
    def _build_settings(self):
        body, layout = self._page_body(spacing=14)

        # v2.0.4.7：数据目录的快捷入口放在页头右侧，不用滚到「关于」底部去找
        data_btn = QPushButton("打开数据目录")
        data_btn.setObjectName("sm")
        data_btn.setCursor(Qt.PointingHandCursor)
        data_btn.setToolTip(str(EXE_DIR))
        data_btn.clicked.connect(lambda: self.open_path(EXE_DIR))
        layout.addWidget(self._page_head(
            "设置", "外观、答题、题库与 AI 都在这儿，改完立即生效",
            extra=data_btn))

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        row.setAlignment(Qt.AlignTop)

        # 左侧分类：和侧栏同一套彩色条目样式（v2.0.4.1：height 贴内容）
        cat_col = QFrame()
        cat_col.setObjectName("softPanel")
        cat_col.setFixedWidth(132)
        # 纵向 Maximum：高度只包住 5 个条目，不再被右栏的页面拉成一整条灰带
        cat_col.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
        cat_layout = QVBoxLayout(cat_col)
        cat_layout.setContentsMargins(6, 6, 6, 6)
        cat_layout.setSpacing(2)
        self.settings_cats = {}
        for key, text, kind in (
                ("appearance", "外观", "theme"),
                ("bank", "题库管理", "bank"),
                ("ai", "AI 出题", "ai"),
                ("quiz", "答题", "quiz"),
                ("about", "关于", "info")):
            btn = NavButton(text, kind, current_tokens())
            btn.clicked.connect(lambda _=False, k=key: self.show_settings_cat(k))
            cat_layout.addWidget(btn)
            self.settings_cats[key] = btn
        # 不 addStretch：面板高度贴合条目（v2.0.4.1）
        row.addWidget(cat_col, 0, Qt.AlignTop)

        # v2.0.4.4：左栏固定，只有右侧每个分类页自己滚动。
        # 以前整页套一个滚动条，往下翻会把左侧分类一起推走，很别扭。
        self.settings_stack = QStackedWidget()
        for factory in (self._settings_appearance, self._settings_bank,
                        self._settings_ai, self._settings_quiz,
                        self._settings_about):
            self.settings_stack.addWidget(self._settings_scroll(factory()))
        row.addWidget(self.settings_stack, 1)
        layout.addLayout(row)

        self.settings_cats["appearance"].setChecked(True)
        # 外层不再包滚动区：左栏与页头固定，滚动交给右侧分类页
        return body, body

    _SETTINGS_ORDER = ["appearance", "bank", "ai", "quiz", "about"]

    def show_settings_cat(self, key: str) -> None:
        if key not in self._SETTINGS_ORDER:
            return
        index = self._SETTINGS_ORDER.index(key)
        btn = self.settings_cats.get(key)
        if btn is not None:
            btn.setChecked(True)
        if index == self.settings_stack.currentIndex():
            return
        self.settings_stack.setCurrentIndex(index)
        # v2.0.4.1：分类切换做个 160ms 淡入，硬切的突兀感没了
        self._fade_in(self.settings_stack.currentWidget(), 160, 0.2)

    def _fade_in(self, widget, duration: int = 160, start: float = 0.2) -> None:
        """给控件套一个临时不透明度动画，结束后立刻摘掉 effect。

        常驻 QGraphicsOpacityEffect 会让控件一直走合成路径（滚动变卡），
        所以只在动画这一两百毫秒里挂上。
        """
        if widget is None or getattr(self, "_anim_off", False):
            return
        try:
            old = getattr(self, "_fade_anim", None)
            if old is not None:
                old.stop()
            widget.setGraphicsEffect(None)
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", self)
            anim.setDuration(duration)
            anim.setStartValue(float(start))
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)

            def _done():
                try:
                    widget.setGraphicsEffect(None)
                except Exception:
                    pass
                if getattr(self, "_fade_anim", None) is anim:
                    self._fade_anim = None

            anim.finished.connect(_done)
            self._fade_anim = anim
            anim.start()
        except Exception:
            pass

    def _settings_appearance(self) -> QWidget:
        card, layout = self._card(margins=(18, 14, 18, 16), spacing=10)
        # 外观页内容最短，让它纵向撑满，避免底部一大块空白
        card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.appearance_summary = self._label("", "aux")
        layout.addWidget(self._panel_head(
            "外观", "sun", "#f59e0b",
            "配色、缩放、窗口与首页形态，改完立即生效", self.appearance_summary))

        layout.addWidget(self._divider())

        layout.addWidget(section_title("深浅模式", "moon", "#6366f1"))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.theme_cards = {}
        for mode, title, desc, kind, color in (
                ("auto", "跟随系统", "随 Windows 自动切换", "auto", "#8a93a3"),
                ("light", "浅色", "白天用，浅灰底白卡片", "sun", "#f59e0b"),
                ("dark", "深色", "夜间用，深灰底不刺眼", "moon", "#6366f1")):
            item = ClickCard(object_name="themeCard")
            item.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            item.clicked.connect(lambda m=mode: self.set_theme_mode(m))
            item_layout = QVBoxLayout(item)
            item_layout.setContentsMargins(12, 10, 12, 10)
            item_layout.setSpacing(3)
            head_row = QHBoxLayout()
            head_row.setContentsMargins(0, 0, 0, 0)
            head_row.setSpacing(8)
            icon_lbl = QLabel()
            icon_lbl.setPixmap(glyph_icon(kind, 17, color).pixmap(QSize(17, 17)))
            head_row.addWidget(icon_lbl)
            head_row.addWidget(self._label(title, "body"))
            head_row.addStretch()
            item_layout.addLayout(head_row)
            item_layout.addWidget(self._label(desc, "muted", wrap=True))
            self.theme_cards[mode] = item
            row.addWidget(item, 1)
        layout.addLayout(row)

        self.theme_note = self._label("", "aux", wrap=True)
        layout.addWidget(self.theme_note)

        layout.addWidget(self._divider())

        # ============ 主页形态：经典（默认） / 极简，缩略图所见即所得 ============
        style_head = QHBoxLayout()
        style_head.setContentsMargins(0, 0, 0, 0)
        style_head.setSpacing(8)
        style_head.addWidget(section_title("主页形态", "layers", "#0ea5e9"))
        style_head.addStretch()
        self.home_style_note = self._label("", "aux")
        style_head.addWidget(self.home_style_note)
        layout.addLayout(style_head)
        layout.addWidget(self._label(
            "经典：插画 + 日历 + 题型分布 + 打卡，一屏看全；"
            "极简：一句话 + 四个入口，干扰最少。切换后首页立刻变。",
            "aux", wrap=True))

        self.home_style_cards = {}
        self.home_style_thumbs = {}
        style_row = QHBoxLayout()
        style_row.setContentsMargins(0, 0, 0, 0)
        style_row.setSpacing(10)
        for mode, title, desc, color in (
                ("dashboard", "经典主页", "仪表盘：题型分布、正确率、打卡、近 7 天", "#3b82f6"),
                ("minimal", "极简主页", "一句话 + 四个入口，打开就能开始刷", "#14b8a6")):
            item = ClickCard(object_name="themeCard")
            # 纵向也允许伸展，让缩略图吃掉卡片剩余高度（v2.0.4.5）
            item.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
            item.clicked.connect(lambda m=mode: self.set_home_style(m))
            item_layout = QVBoxLayout(item)
            item_layout.setContentsMargins(12, 12, 12, 12)
            item_layout.setSpacing(7)
            thumb = HomeStyleThumb(mode, current_tokens())
            item_layout.addWidget(thumb)
            tit_row = QHBoxLayout()
            tit_row.setContentsMargins(0, 0, 0, 0)
            tit_row.setSpacing(6)
            dot = QLabel()
            dot.setPixmap(glyph_icon("check", 13, color).pixmap(QSize(13, 13)))
            tit_row.addWidget(dot)
            tit_row.addWidget(self._label(title, "body"))
            tit_row.addStretch()
            item_layout.addLayout(tit_row)
            item_layout.addWidget(self._label(desc, "muted", wrap=True))
            style_row.addWidget(item, 1)
            self.home_style_cards[mode] = item
            self.home_style_thumbs[mode] = thumb
        layout.addLayout(style_row)

        layout.addWidget(self._divider())

        # ============ 两列：左「缩放」 / 右「窗口」，省掉一屏的纵向留白 ============
        two = QHBoxLayout()
        two.setContentsMargins(0, 0, 0, 0)
        two.setSpacing(22)
        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(7)
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(7)

        left_col.addWidget(section_title("缩放", "zoom", "#3b82f6"))
        left_col.addWidget(self._label(
            "拖动即刻生效：界面缩放连控件、间距、圆角一起放大；"
            "字体大小只放大文字。", "aux", wrap=True))

        self.ui_scale_slider, self.ui_scale_val = self._scale_row(
            left_col, "界面缩放", int(self._gui_setting), self.set_gui_scale)
        self.font_scale_slider, self.font_scale_val = self._scale_row(
            left_col, "字体大小", int(self._font_setting), self.set_font_scale)

        self.scale_hint = self._label("", "scaleTick", wrap=True)
        left_col.addWidget(self.scale_hint)

        # 快捷档位用流式布局：150% 缩放下 7 个按钮放不进一行会自动折行
        chip_row = FlowLayout(h_spacing=6, v_spacing=6)
        self.scale_chips = {}
        for value in (100, 110, 120, 130, 140, 150):
            chip = QPushButton(f"{value}%")
            chip.setObjectName("scaleChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _=False, v=value: self.set_gui_scale(v))
            chip_row.addWidget(chip)
            self.scale_chips[value] = chip
        reset_chip = QPushButton("恢复默认")
        reset_chip.setObjectName("scaleChip")
        reset_chip.setCursor(Qt.PointingHandCursor)
        reset_chip.clicked.connect(lambda: self.reset_scale())
        chip_row.addWidget(reset_chip)
        left_col.addLayout(chip_row)

        # v2.0.4.2：界面动画开关（切页位移 / 启动入场 / 分类淡入）
        self.anim_check = QCheckBox("界面动画（切页位移、启动入场）")
        self.anim_check.setChecked(
            bool((self.ui_cfg or {}).get("animations", True)))
        self.anim_check.toggled.connect(self.set_animations)
        left_col.addWidget(self.anim_check)
        left_col.addStretch()

        right_col.addWidget(section_title("窗口", "window", "#14b8a6"))
        right_col.addWidget(self._label(
            "窗口固定 3:2，点上面的档位直接换尺寸；拖动边角也只等比变化。",
            "aux", wrap=True))

        # v2.0.5：窗口比例锁死 3:2，这里不再选比例，改成 3:2 的分辨率档位
        ratio_row = QGridLayout()
        ratio_row.setHorizontalSpacing(6)
        ratio_row.setVerticalSpacing(6)
        self.ratio_chips = {}
        for index, (w, h) in enumerate(
                ((960, 640), (1080, 720), (1200, 800),
                 (1440, 960), (1680, 1120), (1920, 1280))):
            chip = QPushButton(f"{w}×{h}")
            chip.setObjectName("scaleChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(
                lambda _=False, w=w, h=h: self.set_window_size(w, h))
            ratio_row.addWidget(chip, index // 3, index % 3)
            self.ratio_chips[(w, h)] = chip
        for col in range(3):
            ratio_row.setColumnStretch(col, 1)
        right_col.addLayout(ratio_row)

        ratio_action = QHBoxLayout()
        ratio_action.setContentsMargins(0, 0, 0, 0)
        ratio_action.setSpacing(8)
        self.ratio_note = self._label("", "scaleTick", wrap=True)
        ratio_action.addWidget(self.ratio_note, 1)
        fit_btn = QPushButton("按屏幕重新适配")
        fit_btn.setObjectName("sm")
        fit_btn.setCursor(Qt.PointingHandCursor)
        fit_btn.clicked.connect(self.fit_window_to_screen)
        ratio_action.addWidget(fit_btn)
        right_col.addLayout(ratio_action)
        right_col.addStretch()

        two.addLayout(left_col, 1)
        two.addLayout(right_col, 1)
        layout.addLayout(two)

        layout.addWidget(self._divider())

        # ============ 两列：左「背景色」 / 右「首页插图」，再省半屏纵向留白 ============
        low = QHBoxLayout()
        low.setContentsMargins(0, 0, 0, 0)
        low.setSpacing(22)
        bg_col = QVBoxLayout()
        bg_col.setContentsMargins(0, 0, 0, 0)
        bg_col.setSpacing(7)
        art_col = QVBoxLayout()
        art_col.setContentsMargins(0, 0, 0, 0)
        art_col.setSpacing(7)

        # ---- 背景色 ----
        bg_col.addWidget(section_title("背景色", "theme", "#8b5cf6"))
        bg_col.addWidget(self._label(
            "整站统一染色：页面、侧栏、卡片一起换，描边与文字亮度自动跟随。",
            "aux", wrap=True))

        bg_row = FlowLayout(h_spacing=6, v_spacing=6)
        self.bg_chips = {}
        for mode, text in (("system", "跟随系统"), ("white", "纯白"),
                           ("black", "纯黑"), ("custom", "自定义")):
            chip = QPushButton(text)
            chip.setObjectName("scaleChip")
            chip.setCheckable(True)
            chip.setCursor(Qt.PointingHandCursor)
            chip.clicked.connect(lambda _=False, m=mode: self.pick_bg_mode(m))
            bg_row.addWidget(chip)
            self.bg_chips[mode] = chip
        bg_col.addLayout(bg_row)

        swatch_row = FlowLayout(h_spacing=8, v_spacing=8)
        self.bg_swatches = {}
        for color in ("#eef1f5", "#f6f3ee", "#e9f1ec", "#eef0fb",
                      "#1a1d23", "#15171c", "#1f2430"):
            btn = QPushButton()
            btn.setObjectName("bgSwatch")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedSize(28, 28)
            btn.setToolTip(color)
            btn.setStyleSheet(
                "QPushButton { background:%s; border:1px solid rgba(0,0,0,.24);"
                " border-radius:8px; }"
                "QPushButton:checked { border:2px solid #2f6fed; }" % color)
            btn.clicked.connect(lambda _=False, c=color: self.pick_bg_color(c))
            swatch_row.addWidget(btn)
            self.bg_swatches[color.lower()] = btn
        custom_btn = QPushButton("取色…")
        custom_btn.setObjectName("sm")
        custom_btn.setCursor(Qt.PointingHandCursor)
        custom_btn.clicked.connect(self.pick_bg_color_dialog)
        swatch_row.addWidget(custom_btn)
        bg_col.addLayout(swatch_row)
        bg_col.addStretch()

        # ---- 首页插图 ----
        art_col.addWidget(section_title("首页插图", "home", "#3b82f6"))
        art_col.addWidget(self._label(
            "图片已内置在程序里，换机器也能正常显示；不支持自定义替换。",
            "aux", wrap=True))
        self.show_art_box = QCheckBox("在首页显示插图")
        self.show_art_box.toggled.connect(self.set_show_art)
        art_col.addWidget(self.show_art_box)
        art_col.addWidget(self._label(
            "关掉后经典主页第一行只留欢迎卡与日历，窄窗口下更从容。",
            "muted", wrap=True))
        art_col.addStretch()

        low.addLayout(bg_col, 3)
        low.addLayout(art_col, 2)
        layout.addLayout(low)

        self._ensure_scale_panel_built()
        layout.addWidget(self._divider())


        layout.addStretch()
        return card

    def _update_home_style_cards(self) -> None:
        """高亮当前主页形态（默认经典）。"""
        current = str(self.ui_cfg.get("home_style") or "dashboard").lower()
        if current not in ("dashboard", "minimal"):
            current = "dashboard"
        tok = current_tokens()
        for mode, card in (getattr(self, "home_style_cards", None) or {}).items():
            card.setProperty("active", "1" if mode == current else "0")
            repolish(card)
        for thumb in (getattr(self, "home_style_thumbs", None) or {}).values():
            thumb.set_tokens(tok)
        note = getattr(self, "home_style_note", None)
        if note is not None:
            note.setText("当前：经典" if current == "dashboard" else "当前：极简")
        summary = getattr(self, "appearance_summary", None)
        if summary is not None:
            theme = {"auto": "跟随系统", "light": "浅色",
                     "dark": "深色"}.get(self._theme_mode, "跟随系统")
            style = "经典" if current == "dashboard" else "极简"
            try:
                pct = effective_scale_pct(int(getattr(self, "_gui_setting", 120)))
            except Exception:
                pct = int(getattr(self, "_gui_setting", 120))
            summary.setText(f"{theme} · {pct}% · {style}主页")

    def _settings_bank(self) -> QWidget:
        card, layout = self._card(margins=(18, 16, 18, 16), spacing=10)
        layout.addWidget(self._label("题库管理", "panelTitle"))
        layout.addWidget(self._label(
            "程序本身不含任何题目：题目全部来自你导入的题库文件，"
            "换题库不需要改程序。", "aux", wrap=True))

        summary = QFrame()
        summary.setObjectName("softPanel")
        summary_layout = QVBoxLayout(summary)
        summary_layout.setContentsMargins(12, 10, 12, 10)
        summary_layout.setSpacing(4)
        self.db_summary = self._label("当前没有题库", "cardTitle")
        summary_layout.addWidget(self.db_summary)
        self.db_summary_sub = self._label(
            "去题库中心导入一份 .json 题库文件即可开始刷题", "aux", wrap=True)
        summary_layout.addWidget(self.db_summary_sub)
        layout.addWidget(summary)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        btn_open = QPushButton("打开题库中心")
        btn_open.setObjectName("primary")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.clicked.connect(lambda: self.nav_go("banks"))
        row.addWidget(btn_open)
        btn_clear = QPushButton("清空当前题库进度")
        btn_clear.setObjectName("danger")
        btn_clear.setCursor(Qt.PointingHandCursor)
        btn_clear.clicked.connect(self.reset_progress)
        row.addWidget(btn_clear)
        row.addStretch()
        layout.addLayout(row)

        layout.addWidget(self._label(
            "清空进度会删掉这本题库的错题本、收藏、统计与考试记录，题库本身与其它题库不受影响。",
            "muted", wrap=True))
        layout.addWidget(self._divider())
        layout.addWidget(self._label(
            "题库文件：一份 .json 就是一本题库，格式见「题库中心 → 下载空白模板」。"
            "题库与其进度分别存放在程序目录的 banks/ 与 progress/ 下。", "muted", wrap=True))
        layout.addStretch()
        return card

    def _settings_ai(self) -> QWidget:
        card, layout = self._card(margins=(18, 16, 18, 16), spacing=10)
        layout.addWidget(self._label("AI 出题", "panelTitle"))
        layout.addWidget(self._label(
            "填自己账号的接口地址与 Key。保存后不需要重启，AI 出题立即使用新配置。",
            "aux", wrap=True))

        self.ai_enabled = QCheckBox("启用 AI 出题")
        layout.addWidget(self.ai_enabled)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)

        grid.addWidget(self._label("接口地址", "aux"), 0, 0)
        self.ai_base_url = QLineEdit()
        self.ai_base_url.setPlaceholderText("https://api.deepseek.com/v1")
        grid.addWidget(self.ai_base_url, 0, 1, 1, 2)

        grid.addWidget(self._label("API Key", "aux"), 1, 0)
        self.ai_api_key = QLineEdit()
        self.ai_api_key.setEchoMode(QLineEdit.Password)
        self.ai_api_key.setPlaceholderText("sk-...")
        grid.addWidget(self.ai_api_key, 1, 1)
        self.ai_key_toggle = QPushButton("显示")
        self.ai_key_toggle.setObjectName("ghost")
        self.ai_key_toggle.setCheckable(True)
        self.ai_key_toggle.setCursor(Qt.PointingHandCursor)
        self.ai_key_toggle.clicked.connect(self.toggle_api_key_visible)
        grid.addWidget(self.ai_key_toggle, 1, 2)

        grid.addWidget(self._label("模型", "aux"), 2, 0)
        self.ai_model = QComboBox()
        self.ai_model.setEditable(True)
        self.ai_model.addItems(["deepseek-chat", "deepseek-reasoner",
                               "gpt-4o-mini", "qwen-plus"])
        grid.addWidget(self.ai_model, 2, 1, 1, 2)

        grid.addWidget(self._label("超时（秒）", "aux"), 3, 0)
        self.ai_timeout = QSpinBox()
        self.ai_timeout.setRange(5, 300)
        self.ai_timeout.setSingleStep(5)
        grid.addWidget(self.ai_timeout, 3, 1, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)

        self.ai_hint_lbl = self._label("", "muted", wrap=True)
        layout.addWidget(self.ai_hint_lbl)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        test_btn = QPushButton("测试连接")
        test_btn.clicked.connect(self.test_ai_connection)
        save_btn = QPushButton("保存")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self.save_ai_config)
        row.addWidget(test_btn)
        row.addWidget(save_btn)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        return card

    def _settings_quiz(self) -> QWidget:
        card, layout = self._card(margins=(18, 16, 18, 16), spacing=12)

        layout.addWidget(self._label("答题", "sectionTitle"))
        layout.addWidget(self._label(
            "答题页布局、每日目标与答题卡下面的组件，改完立即生效。", "aux"))
        layout.addWidget(self._divider())

        # ---- 答题页布局：练习 / 模拟考试各选各的，配缩略图 ----
        layout.addWidget(self._label("答题页布局", "modeTitle"))
        layout.addWidget(self._label(
            "「单栏」选项铺满宽度，专注做题；「左题右答题卡」右边多一列答题卡，"
            "点数字就能跳题。练习和模拟考试各自记住自己的选择。", "aux", wrap=True))

        self.layout_cards = {}
        self.layout_thumbs = {}
        for scope, scope_title in (("practice", "练习"),
                                   ("exam", "模拟考试")):
            scope_row = QHBoxLayout()
            scope_row.setContentsMargins(0, 2, 0, 0)
            scope_row.setSpacing(12)
            tag = QLabel(scope_title)
            tag.setObjectName("aux")
            tag.setFixedWidth(56)
            scope_row.addWidget(tag, 0, Qt.AlignTop)
            for mode, title, desc in (
                    ("single", "单栏", "选项占满宽度"),
                    ("card", "左题右答题卡", "右侧显示答题卡")):
                item = ClickCard(object_name="themeCard")
                item.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                item.clicked.connect(
                    lambda m=mode, sc=scope: self.set_quiz_layout(m, sc))
                item_layout = QVBoxLayout(item)
                item_layout.setContentsMargins(10, 10, 10, 10)
                item_layout.setSpacing(6)
                thumb = LayoutThumb(mode, current_tokens())
                item_layout.addWidget(thumb)
                item_layout.addWidget(self._label(title, "body"))
                item_layout.addWidget(self._label(desc, "muted"))
                scope_row.addWidget(item, 1)
                self.layout_cards[(scope, mode)] = item
                self.layout_thumbs[(scope, mode)] = thumb
            scope_row.addStretch()
            layout.addLayout(scope_row)

        self.layout_hint = self._label("", "muted")
        layout.addWidget(self.layout_hint)
        layout.addWidget(self._divider())

        # ---- 每日目标 ----
        goal_row = QHBoxLayout()
        goal_row.setContentsMargins(0, 0, 0, 0)
        goal_row.setSpacing(10)
        goal_row.addWidget(self._label("每日目标", "modeTitle"))
        goal_row.addWidget(self._label("首页与今日进度按这个数字算完成度", "aux"))
        goal_row.addStretch()
        self.daily_goal_spin = QSpinBox()
        self.daily_goal_spin.setRange(1, 500)
        self.daily_goal_spin.setSingleStep(5)
        self.daily_goal_spin.setSuffix(" 题")
        self.daily_goal_spin.valueChanged.connect(self.set_daily_goal)
        goal_row.addWidget(self.daily_goal_spin)
        layout.addLayout(goal_row)
        layout.addWidget(self._divider())

        # v2.0.5 RP3：答题页不再有组件区，设置里的组件勾选一并删除

        layout.addStretch()
        return card

    def _about_row(self, kind: str, color: str, label: str, value: str,
                   copy_text: str = "", obj: str = "body") -> QWidget:
        """关于页的一行：小图标 + 标签 + 值 + 可选「复制」。"""
        row = QWidget()
        row.setObjectName("row")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 5, 0, 5)
        lay.setSpacing(9)

        icon = QLabel()
        icon.setPixmap(glyph_icon(kind, 15, color).pixmap(QSize(15, 15)))
        icon.setFixedSize(15, 15)
        lay.addWidget(icon, 0, Qt.AlignVCenter)

        name = QLabel(label)
        name.setObjectName("aux")
        name.setFixedWidth(78)
        lay.addWidget(name)
        lay.addWidget(self._label(value, obj), 0)

        if copy_text:
            btn = QPushButton("复制")
            btn.setObjectName("linkBtn")
            btn.setCursor(Qt.PointingHandCursor)
            hint = QLabel("")
            hint.setObjectName("muted")
            hint.setFixedWidth(42)
            btn.clicked.connect(
                lambda _=False, t=copy_text, h=hint: self.copy_text(t, h))
            lay.addWidget(btn)
            lay.addWidget(hint)
        # 「复制」紧跟内容，多余空间收在行尾，避免按钮飘到最右边
        lay.addStretch(1)
        return row

    def copy_text(self, text: str, hint: QLabel = None) -> None:
        """复制到剪贴板：只复制内容本身，不带任何前缀。"""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(text))
        if hint is not None:
            hint.setText("已复制")
            QTimer.singleShot(1600, lambda: hint.setText(""))

    def _settings_about(self) -> QWidget:
        card, layout = self._card(margins=(18, 16, 18, 16), spacing=10)

        # ---- 1. 应用信息 ----
        app_row = QHBoxLayout()
        app_row.setContentsMargins(0, 0, 0, 0)
        app_row.setSpacing(12)
        self.about_icon = ArtImage(ASSETS / "logo_avatar.png", size=44, radius=10)
        app_row.addWidget(self.about_icon)
        app_text = QVBoxLayout()
        app_text.setContentsMargins(0, 0, 0, 0)
        app_text.setSpacing(3)
        app_text.addWidget(self._label("Star刷题工具", "h1"))
        self.about_sub = self._label(f"{APP_VERSION} · 通用刷题外壳 · 0 道", "aux")
        app_text.addWidget(self.about_sub)
        app_row.addLayout(app_text)
        app_row.addStretch()
        layout.addLayout(app_row)

        # ---- 2. 使用声明（按要求上移到最前面）----
        warn = QFrame()
        warn.setObjectName("warnBar")
        warn_layout = QVBoxLayout(warn)
        warn_layout.setContentsMargins(12, 10, 12, 10)
        warn_layout.setSpacing(4)
        warn_title_row = QHBoxLayout()
        warn_title_row.setContentsMargins(0, 0, 0, 0)
        warn_title_row.setSpacing(7)
        warn_icon = QLabel()
        warn_icon.setPixmap(glyph_icon("shield", 15, "#c2410c").pixmap(QSize(15, 15)))
        warn_title_row.addWidget(warn_icon)
        warn_title = QLabel("使用声明")
        warn_title.setObjectName("cardTitle")
        warn_title_row.addWidget(warn_title)
        warn_title_row.addStretch()
        warn_layout.addLayout(warn_title_row)
        warn_body = QLabel(
            '本软件仅供学习与交流使用，<b>禁止用于任何商业用途</b>。'
            '题库内容版权归原作者所有，如有侵权请联系删除。')
        warn_body.setObjectName("aux")
        warn_body.setWordWrap(True)
        warn_body.setTextFormat(Qt.RichText)
        warn_layout.addWidget(warn_body)
        layout.addWidget(warn)

        # ---- 3. 联系与反馈：一行一条 ----
        layout.addWidget(section_title("联系与反馈", "user", "#3b82f6"))
        layout.addWidget(self._about_row("user", "#3b82f6", "制作者",
                                         "星漾 StarYoung"))
        layout.addWidget(self._about_row("copy", "#8b5cf6", "反馈 QQ",
                                         "2901841435", copy_text="2901841435"))
        layout.addWidget(self._about_row("mail", "#0d9488", "反馈邮箱",
                                         "xystaryonug@outlook.com",
                                         copy_text="xystaryonug@outlook.com"))
        layout.addWidget(self._divider())

        # ---- 4. 功能：一行一条，带图标 ----
        layout.addWidget(section_title("能做什么", "spark", "#f59e0b"))
        feats = (
            ("practice", TYPE_COLORS[2], "四种练习", "顺序 / 随机 / 只练错题 / 只练收藏"),
            ("exam", "#f59e0b", "模拟考试", "随机组卷、限时作答、答题卡跳题"),
            ("ai", ACCENT_PINK, "AI 智能考试", "按当前题库风格现场出新题，不入库"),
            ("list", "#ef4444", "错题与收藏", "自动收题、详情解析、单独重练"),
            ("stats", "#14b8a6", "数据图表", "正确率、近 7 天、活跃热力图、考试趋势"),
            ("settings", "#8a93a3", "外观与设置", "浅色 / 深色 / 跟随系统，界面与字号缩放"),
        )
        for kind, color, title, desc in feats:
            row = QWidget()
            row.setObjectName("row")
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 4, 0, 4)
            row_lay.setSpacing(9)
            icon = QLabel()
            icon.setPixmap(glyph_icon(kind, 15, color).pixmap(QSize(15, 15)))
            icon.setFixedSize(15, 15)
            row_lay.addWidget(icon, 0, Qt.AlignTop)
            name = QLabel(title)
            name.setObjectName("aux")
            name.setFixedWidth(78)
            row_lay.addWidget(name)
            row_lay.addWidget(self._label(desc, "body"), 1)
            layout.addWidget(row)
        layout.addWidget(self._divider())

        # ---- 5. 技术栈：一行一条，版本号运行时探测（v2.0.4.1） ----
        layout.addWidget(section_title("技术栈", "layers", "#6366f1"))
        layout.addWidget(self._label(
            "下面这些是程序实际在用的东西，不是宣传词——版本号在启动时从运行环境里读，"
            "换机器、换 Python 都会跟着变。", "aux", wrap=True))
        for label, value in tech_rows():
            row = QWidget()
            row.setObjectName("row")
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 3, 0, 3)
            row_lay.setSpacing(9)
            name = QLabel(label)
            name.setObjectName("aux")
            name.setFixedWidth(78)
            row_lay.addWidget(name)
            row_lay.addWidget(self._label(value, "body", wrap=True), 1)
            layout.addWidget(row)
        layout.addWidget(self._divider())

        # ---- 5.5 备份与恢复（v2.0.4.8）----
        layout.addWidget(section_title("备份与恢复", "folder", "#14b8a6"))
        backup_row = QHBoxLayout()
        backup_row.setContentsMargins(0, 0, 0, 0)
        backup_row.setSpacing(8)
        export_btn = QPushButton("导出备份…")
        export_btn.setObjectName("sm")
        export_btn.setCursor(Qt.PointingHandCursor)
        export_btn.clicked.connect(self.export_backup)
        import_btn = QPushButton("导入备份…")
        import_btn.setObjectName("sm")
        import_btn.setCursor(Qt.PointingHandCursor)
        import_btn.clicked.connect(self.import_backup)
        backup_row.addWidget(export_btn)
        backup_row.addWidget(import_btn)
        backup_row.addStretch()
        layout.addLayout(backup_row)
        layout.addWidget(self._label(
            "备份包含题库与练习进度，配置里的 AI Key 不会写进备份。"
            "导入是覆盖式的，导入前会自动把当前数据另存一份到 backups/。",
            "aux", wrap=True))

        # ---- 6. 数据位置（v2.0.4.7：一行拆成四行，路径中间省略 + 打开/复制）----
        layout.addWidget(section_title("数据位置", "folder", "#8a93a3"))
        self.about_path_hint = QLabel("")
        self.about_path_hint.setObjectName("muted")
        self.about_path_hint.setFixedWidth(42)
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(8)
        open_all = QPushButton("打开应用数据目录")
        open_all.setObjectName("sm")
        open_all.setCursor(Qt.PointingHandCursor)
        open_all.clicked.connect(lambda: self.open_path(EXE_DIR))
        head_row.addWidget(open_all)
        head_row.addWidget(self.about_path_hint)
        head_row.addStretch()
        layout.addLayout(head_row)

        log_path = EXE_DIR / "star_shuati.log"
        for name, target in (
                ("题库目录", EXE_DIR / "banks"),
                ("进度缓存", EXE_DIR / "progress"),
                ("应用数据", EXE_DIR),
                ("运行日志", log_path)):
            row = QWidget()
            row.setObjectName("row")
            row_lay = QHBoxLayout(row)
            row_lay.setContentsMargins(0, 3, 0, 3)
            row_lay.setSpacing(9)
            tag = QLabel(name)
            tag.setObjectName("aux")
            tag.setFixedWidth(70)
            row_lay.addWidget(tag)
            val = ElidedLabel(str(target), color_key="text2",
                              elide=Qt.ElideMiddle)
            # Ignored：宽度完全交给布局分配，长路径不会把整行撑宽
            val.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            val.setMinimumWidth(40)
            val.setToolTip(str(target))
            row_lay.addWidget(val, 1)
            btn_open = QPushButton("打开")
            btn_open.setObjectName("linkBtn")
            btn_open.setCursor(Qt.PointingHandCursor)
            btn_open.clicked.connect(lambda _=False, p=target: self.open_path(p))
            row_lay.addWidget(btn_open)
            btn_copy = QPushButton("复制")
            btn_copy.setObjectName("linkBtn")
            btn_copy.setCursor(Qt.PointingHandCursor)
            btn_copy.clicked.connect(
                lambda _=False, p=target: self.copy_text(str(p),
                                                         self.about_path_hint))
            row_lay.addWidget(btn_copy)
            layout.addWidget(row)
            if name == "应用数据":
                # 保留旧属性名，外部（截图脚本/旧代码）还能取到
                self.about_path = val

        layout.addStretch()
        return card

    def refresh_settings(self) -> None:
        self._update_theme_cards()
        self._update_layout_cards()
        self._update_scale_cards()
        if hasattr(self, "show_art_box"):
            self.show_art_box.blockSignals(True)
            self.show_art_box.setChecked(bool(self.ui_cfg.get("show_art", True)))
            self.show_art_box.blockSignals(False)
        counts = {}
        for q in self.all:
            counts[q["type"]] = counts.get(q["type"], 0) + 1
        kinds = sum(1 for value in counts.values() if value > 0)
        bank = next((b for b in getattr(self, "BANKS", [])
                     if b.get("id") == getattr(self, "BANK_CURRENT", "")), None)
        if bank:
            self.db_summary.setText(
                f"当前：{bank.get('name', '')} · {len(self.all)} 道 · {kinds} 种题型")
            self.db_summary_sub.setText(
                f"导入于 {str(bank.get('added_at') or '').replace('T', ' ')[:16]}"
                f" · 文件 {self._fmt_size(bank.get('size'))}")
        else:
            self.db_summary.setText("当前没有题库")
            self.db_summary_sub.setText("去题库中心导入一份 .json 题库文件即可开始刷题")
        self.about_sub.setText(f"{APP_VERSION} · 通用刷题外壳 · {len(self.all)} 道")

        ai = (CONFIG.get("ai") or {})
        self.ai_enabled.setChecked(bool(ai.get("enabled", True)))
        self.ai_base_url.setText(str(ai.get("base_url") or ""))
        self.ai_api_key.setText(str(ai.get("api_key") or ""))
        model = str(ai.get("model") or "deepseek-chat")
        index = self.ai_model.findText(model)
        if index >= 0:
            self.ai_model.setCurrentIndex(index)
        else:
            self.ai_model.setEditText(model)
        try:
            self.ai_timeout.setValue(int(ai.get("timeout") or 90))
        except (TypeError, ValueError):
            self.ai_timeout.setValue(90)

        goal = self._as_int(self.ui_cfg.get("daily_goal", 50))
        self.daily_goal_spin.blockSignals(True)
        self.daily_goal_spin.setValue(max(5, goal))
        self.daily_goal_spin.blockSignals(False)

    def _update_theme_cards(self) -> None:
        for mode, card in (getattr(self, "theme_cards", None) or {}).items():
            card.setProperty("active", "1" if mode == self._theme_mode else "0")
            repolish(card)
        if hasattr(self, "theme_note"):
            mode = str(self.ui_cfg.get("bg_mode") or "system")
            if mode == "system":
                self.theme_note.setText(
                    f"跟随系统时会随 Windows 深浅色自动切换；当前："
                    f"{'深色' if self._dark else '浅色'}")
            else:
                self.theme_note.setText(
                    "背景色已选为「%s」，整站配色由它接管，深浅模式只在"
                    "「跟随系统」时生效。" % {
                        "white": "纯白", "black": "纯黑",
                        "custom": "自定义"}.get(mode, mode))
        self._update_home_style_cards()

    def _update_layout_cards(self) -> None:
        practice = str(self.ui_cfg.get("practice_layout")
                       or self.ui_cfg.get("quiz_layout") or "single")
        exam = str(self.ui_cfg.get("exam_layout")
                   or self.ui_cfg.get("quiz_layout") or "card")
        current = {"practice": practice, "exam": exam}
        for key, card in (getattr(self, "layout_cards", None) or {}).items():
            scope, mode = key if isinstance(key, tuple) else ("practice", key)
            active = current.get(scope, "single") == mode
            card.setProperty("active", "1" if active else "0")
            repolish(card)
        hint = getattr(self, "layout_hint", None)
        if hint is not None:
            label = {"single": "单栏", "card": "左题右答题卡"}
            hint.setText(
                f"当前：练习用「{label.get(practice, '单栏')}」，"
                f"模拟考试用「{label.get(exam, '左题右答题卡')}」。")
        tok = current_tokens()
        for thumb in (getattr(self, "layout_thumbs", None) or {}).values():
            thumb.set_tokens(tok)

    def _update_scale_cards(self) -> None:
        """兼容旧调用名：现在叫 sync_scale_panel。"""
        self.sync_scale_panel()

    # ---------------- v1.8 缩放面板 ----------------
    def _scale_row(self, layout, title: str, value: int, slot):
        """一行「标签 + 滑块 + 数值」，5% 一档。"""
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)
        name = self._label(title, "body")
        name.setMinimumWidth(72)
        row.addWidget(name)
        slider = QSlider(Qt.Horizontal)
        slider.setObjectName("uiScale")
        slider.setRange(SCALE_MIN, SCALE_MAX)
        slider.setSingleStep(SCALE_STEP)
        slider.setPageStep(SCALE_STEP * 2)
        slider.setValue(int(value))
        slider.setMinimumWidth(180)
        row.addWidget(slider, 1)
        val = self._label(f"{int(value)}%", "scaleValue")
        val.setMinimumWidth(56)
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(val)
        slider.valueChanged.connect(
            lambda v: (val.setText(f"{int(v)}%"), slot(int(v))))
        layout.addLayout(row)
        return slider, val

    def _ensure_scale_panel_built(self) -> None:
        """面板控件都就位后，把当前值刷上去（构建期调用一次）。"""
        self.sync_scale_panel()

    def sync_scale_panel(self) -> None:
        """把 config 里的值同步到滑块 / 档位 / 色块（不触发回调）。"""
        gui = int(getattr(self, "_gui_setting", 120))
        font = int(getattr(self, "_font_setting", 100))
        for slider, value, label in (
                (getattr(self, "ui_scale_slider", None), gui,
                 getattr(self, "ui_scale_val", None)),
                (getattr(self, "font_scale_slider", None), font,
                 getattr(self, "font_scale_val", None))):
            if slider is None:
                continue
            if slider.value() != value:
                slider.blockSignals(True)
                slider.setValue(value)
                slider.blockSignals(False)
            if label is not None:
                label.setText(f"{value}%")

        for value, chip in (getattr(self, "scale_chips", None) or {}).items():
            chip.setChecked(value == gui)

        sys_pct = int(getattr(self, "_sys_scale", 100))
        eff = effective_scale_pct(gui, sys_pct)
        if hasattr(self, "scale_hint"):
            if eff != gui:
                self.scale_hint.setText(
                    f"系统缩放 {sys_pct}% · 实际生效 {eff}%"
                    f"（系统已是 {sys_pct}%，为避免界面过大，总倍率封顶 220%）")
            else:
                self.scale_hint.setText(
                    f"系统缩放 {sys_pct}% · 实际生效 {eff}% · 100%–150%，5% 一档")

        # v2.0.5：比例锁死 3:2，档位按"当前窗口尺寸"高亮
        cur = (self.width(), self.height())
        for key, chip in (getattr(self, "ratio_chips", None) or {}).items():
            chip.setChecked(key == cur)
        if hasattr(self, "ratio_note"):
            self.ratio_note.setText(
                f"当前 {self.width()}×{self.height()} · 固定 3:2")

        mode = str(self.ui_cfg.get("bg_mode") or "system")
        for key, chip in (getattr(self, "bg_chips", None) or {}).items():
            chip.setChecked(key == mode)
        current = str(self.ui_cfg.get("bg_color") or "").lower()
        for color, btn in (getattr(self, "bg_swatches", None) or {}).items():
            btn.setChecked(mode == "custom" and color == current)

    def reset_scale(self) -> None:
        """恢复默认：界面 120%、字体 100%。"""
        self.set_gui_scale(120)
        self.set_font_scale(100)
        self.sync_scale_panel()

    def fit_window_to_screen(self) -> None:
        """按当前屏幕重新算一次首次尺寸，并居中。"""
        width, height = self._first_size()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.setGeometry(avail.x() + (avail.width() - width) // 2,
                             avail.y() + (avail.height() - height) // 2,
                             width, height)
        else:
            self.resize(width, height)
        self._apply_ratio_lock()
        self.ui_cfg["win_geometry"] = "%d,%d,%d,%d" % (
            self.width(), self.height(), self.x(), self.y())
        CONFIG.setdefault("ui", {})["win_geometry"] = self.ui_cfg["win_geometry"]
        save_config()

    def pick_bg_mode(self, mode: str) -> None:
        """跟随系统 / 纯白 / 纯黑 / 自定义。"""
        self.set_bg_mode(mode)

    def pick_bg_color(self, color: str) -> None:
        """点预设色块：等于选了自定义 + 这个颜色。"""
        self.set_bg_mode("custom", color)

    def pick_bg_color_dialog(self) -> None:
        """打开系统取色器选任意颜色。"""
        current = QColor(str(self.ui_cfg.get("bg_color") or "#eef1f5"))
        chosen = QColorDialog.getColor(current, self, "选择背景色")
        if chosen.isValid():
            self.set_bg_mode("custom", chosen.name())

    def set_show_art(self, checked: bool) -> None:
        on = bool(checked)
        self.ui_cfg["show_art"] = on
        CONFIG.setdefault("ui", {})["show_art"] = on
        save_config()
        card = getattr(self, "home_art_card", None)
        if card is not None:
            card.setVisible(on)

    # ---------- 设置项回调 ----------
    def set_quiz_layout(self, mode: str, scope: str = "practice") -> None:
        """设置答题页布局；scope = practice / exam，两者互不影响。"""
        mode = "card" if str(mode) == "card" else "single"
        key = "exam_layout" if scope == "exam" else "practice_layout"
        self.ui_cfg[key] = mode
        CONFIG.setdefault("ui", {})[key] = mode
        # 老配置里只有一个 quiz_layout，这里顺手同步，避免旧版本读不到
        self.ui_cfg["quiz_layout"] = mode
        CONFIG.setdefault("ui", {})["quiz_layout"] = mode
        save_config()
        self._update_layout_cards()
        self._apply_quiz_layout()

    def set_daily_goal(self, value: int) -> None:
        goal = max(1, int(value))
        self.ui_cfg["daily_goal"] = goal
        CONFIG.setdefault("ui", {})["daily_goal"] = goal
        save_config()
        self.refresh_home()
        self.refresh_practice()

    def export_backup(self) -> None:
        """把题库 + 进度 + 配置打包成一个 zip（v2.0.4.8）。"""
        import time
        from pathlib import Path

        from backup import export_backup as do_export
        from PySide6.QtWidgets import QFileDialog

        default = str(Path.home() / "Downloads"
                      / f"刷题备份-{time.strftime('%Y%m%d_%H%M')}.zip")
        path, _ = QFileDialog.getSaveFileName(
            self, "导出备份", default, "备份包 (*.zip)")
        if not path:
            return
        try:
            do_export(EXE_DIR, path, APP_VERSION)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, _APP_TITLE, f"导出失败：{exc}")
            return
        QMessageBox.information(
            self, "备份完成",
            f"已导出到：\n{path}\n\n"
            f"换电脑或重装后，用「导入备份…」把它选回来即可。")
        self.open_path(Path(path).parent)

    def import_backup(self) -> None:
        """导入备份包：覆盖题库与进度，导入前先自动存一份旧的（v2.0.4.8）。"""
        from pathlib import Path

        from backup import import_backup as do_import, read_manifest
        from PySide6.QtWidgets import QFileDialog

        path, _ = QFileDialog.getOpenFileName(
            self, "选择备份包", str(Path.home() / "Downloads"),
            "备份包 (*.zip)")
        if not path:
            return
        try:
            info = read_manifest(path)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, _APP_TITLE, str(exc))
            return
        ret = QMessageBox.question(
            self, "导入备份",
            f"备份由 {info.get('app_version') or '未知版本'} 于 "
            f"{info.get('exported_at') or '?'} 导出，含 "
            f"{info.get('bank_files', 0)} 个题库文件。\n\n"
            f"导入会覆盖本机题库与练习进度，导入前会自动备份当前数据。\n"
            f"确定导入？")
        if ret != QMessageBox.Yes:
            return
        try:
            rollback, _info = do_import(EXE_DIR, path,
                                        EXE_DIR / "backups", APP_VERSION)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, _APP_TITLE, f"导入失败：{exc}")
            return
        QMessageBox.information(
            self, "导入完成",
            "备份已导入，重启程序后生效。\n\n"
            f"导入前的数据已另存到：\n{rollback}")

    def open_path(self, target) -> None:
        """在资源管理器里打开目录，或定位到某个文件（v2.0.4.7）。

        一律走 ``explorer.exe``：目录不存在时先建再开，
        文件则用 ``/select,`` 直接选中，比只打开父目录更好用。
        """
        import subprocess
        from pathlib import Path

        path = Path(str(target))
        try:
            if path.suffix:                       # 文件
                path.parent.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["explorer.exe", "/select,", str(path)])
            else:                                 # 目录
                path.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(["explorer.exe", str(path)])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, _APP_TITLE, f"打开失败：{exc}")

    def toggle_api_key_visible(self) -> None:
        showing = self.ai_key_toggle.isChecked()
        self.ai_api_key.setEchoMode(
            QLineEdit.Normal if showing else QLineEdit.Password)
        self.ai_key_toggle.setText("隐藏" if showing else "显示")

    def save_ai_config(self) -> None:
        ai = CONFIG.setdefault("ai", {})
        ai["enabled"] = bool(self.ai_enabled.isChecked())
        ai["base_url"] = self.ai_base_url.text().strip()
        ai["api_key"] = self.ai_api_key.text().strip()
        ai["model"] = (self.ai_model.currentText() or "deepseek-chat").strip()
        ai["timeout"] = int(self.ai_timeout.value())
        save_config()
        self.ai_hint_lbl.setText("已保存。AI 出题会立即使用新配置。")

    def test_ai_connection(self) -> None:
        payload = {
            "base_url": self.ai_base_url.text().strip(),
            "api_key": self.ai_api_key.text().strip(),
            "model": (self.ai_model.currentText() or "").strip(),
            "timeout": min(20, int(self.ai_timeout.value())),
        }
        self.ai_hint_lbl.setText("正在测试连接…")
        result = {}

        def work():
            try:
                from qt_app import api_post
                result.update(api_post("/api/ai/test", payload, timeout=40))
            except Exception as exc:  # noqa: BLE001 - 任何异常都要变成可见提示
                result.update({"ok": False,
                               "error": f"{type(exc).__name__}: {exc}"})

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        # v2.0.4.1：连点「测试连接」时先把上一轮的 timer 停掉，
        # 否则旧线程的结果会回写、把新结果盖掉
        prev = getattr(self, "_ai_test_timer", None)
        if prev is not None:
            try:
                prev.stop()
            except Exception:
                pass

        timer = QTimer(self)
        timer.setInterval(250)

        def poll():
            if not result:
                if thread.is_alive():
                    return
                result.update({"ok": False, "error": "测试超时或没有返回"})
            if result.get("ok"):
                self.ai_hint_lbl.setText("连接正常")
            else:
                self.ai_hint_lbl.setText(
                    f"连接失败：{result.get('error', '未知原因')}")
            timer.stop()

        timer.timeout.connect(poll)
        timer.start()
        self._ai_test_timer = timer

