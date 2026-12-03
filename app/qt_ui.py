#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Star刷题工具 · 主窗口（PySide6）。

结构
----
左侧 168px 侧栏 + 右侧 ``QStackedWidget``：0 首页 / 1 练习 / 2 模拟考试 /
3 错题·收藏 / 4 统计 / 5 设置 / 6 答题 / 7 成绩。答题与成绩不进侧栏，
进入时侧栏保持来源页高亮（练习 → 练习，考试 → 模拟考试）。

职责划分
--------
* 页面长什么样：``ui_pages.PageMixin``
* 自绘组件：``ui_widgets``
* 判题 / 考试计时 / 进度持久化 / 导入导出：本文件
"""
import random
import threading
from datetime import date, datetime

from PySide6.QtCore import (
    QEasingCurve, QParallelAnimationGroup, QPauseAnimation,
    QPropertyAnimation, QSequentialAnimationGroup, QSize, QTimer, Property, Qt,
)
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QComboBox,
    QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QRadioButton, QSizePolicy, QStackedWidget, QVBoxLayout,
    QWidget,
)

import ui_scale
from qt_app import (
    ASSETS, CONFIG, RATIO_3_2,
    SIDEBAR_MAX, SIDEBAR_MIN, TYPE_NAMES,
    _clamp_scale, api_get, api_post, bg_color_for, effective_scale_pct,
    save_config, system_scale_pct,
)
from qt_style import (
    TYPE_COLORS, TYPE_ORDER, build_palette, qss, resolve_dark, tokens,
)
from ui_dialog import DialogShell, QMessageBox
from ui_pages import (CALENDAR_MIN_WIDTH, EXAM_HISTORY_KEEP, NARROW_WIDTH,
                      PageMixin, ProgressBar, norm_text, plain_text)
from ui_titlebar import TitleBar, apply_window_chrome, install_resize_grips
from ui_widgets import repolish, set_global_tokens, state_for

# 侧栏品牌头像
BRAND_ICON_SIZE = 30
_BRAND_ICON_FILE = "logo_avatar.png"
# 窗口最小尺寸（内容靠滚动访问）
MIN_WIDTH = 720
MIN_HEIGHT = 520
# 应用名 / 窗口标题
APP_TITLE = "Star刷题工具"
# 页面索引（v2.0.2：删掉统计页，错题与收藏拆成两页）
PAGES = {"home": 0, "banks": 1, "practice": 2, "exam": 3, "wrong": 4,
         "fav": 5, "settings": 6, "quiz": 7, "result": 8, "format": 9}


def brand_pixmap(logical: int = BRAND_ICON_SIZE):
    """加载侧栏品牌头像；按屏幕缩放比采样，避免高分屏发虚。"""
    pm = QPixmap(str(ASSETS / _BRAND_ICON_FILE))
    if pm.isNull():
        return None
    screen = QGuiApplication.primaryScreen()
    dpr = screen.devicePixelRatio() if screen is not None else 1.0
    side = max(1, int(round(logical * dpr)))
    pm = pm.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


class PageWrap(QWidget):
    """页面容器：只为了做切换动画。

    直接对 QStackedWidget 里的页面做透明度/位移动画会和它自己的布局打架，
    所以每个页面外面套一层：外层负责动画（``offset`` 属性驱动上边距），
    内层还是原来的页面，``refresh_*`` 与 ``show_view`` 的目标一个都不用改。
    """

    def __init__(self, page: QWidget, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(page)
        self._page = page
        self._offset = 0.0
        self._xoffset = 0.0

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value) -> None:
        self._offset = float(value)
        self._apply_pos()

    def get_xoffset(self) -> float:
        return self._xoffset

    def set_xoffset(self, value) -> None:
        """横向位移（v2.0.4.1）：直接 move 内层页面，不改外边距。

        走外边距会让 QScrollArea 每帧重新排版（长页面尤其卡），
        move 只是挪位置，布局不会重算；动画结束回 0 即与布局对齐。
        """
        self._xoffset = float(value)
        self._apply_pos()

    def _apply_pos(self) -> None:
        y = int(round(self._offset))
        x = int(round(self._xoffset))
        if x == 0 and y == 0:
            self._page.move(0, 0)
            return
        self._page.move(x, y)

    offset = Property(float, get_offset, set_offset)
    xoffset = Property(float, get_xoffset, set_xoffset)


class MainWindow(PageMixin, QMainWindow):
    """主窗口：导航 + 页面栈 + 全部业务逻辑。"""

    def __init__(self):
        super().__init__()
        self._resp_scheduled = False
        # v2.0.4.2：动画总开关（设置 → 外观 → 界面动画），关掉后所有位移/淡入
        # 直接跳过，低配机或远程桌面下更省
        self._anim_off = not bool((CONFIG.get("ui") or {}).get("animations", True))
        self.setWindowTitle(APP_TITLE)
        # v2.0.5：锁 3:2 后的最小可用尺寸
        self.setMinimumSize(ui_scale.px(960), ui_scale.px(640))
        self.resize(1080, 720)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        # v2.0.2：去掉系统标题栏，改用自绘的沉浸式顶栏（见 ui_titlebar）
        self.setWindowFlag(Qt.FramelessWindowHint, True)
        self.setAttribute(Qt.WA_StyledBackground, True)

        # ---- 数据状态 ----
        self.all = []
        self.by_id = {}
        self.WRONG = {}
        self.FAV = {}
        self.LOG = {}
        self.DAILY = {}
        self.EXAMS = []
        self.RESUME = {}

        # ---- 答题状态 ----
        self.queue = []
        self.pos = 0
        self.ans = {}
        self.sel = []
        self.judged = False
        self.right_n = 0
        self.wrong_n = 0

        # ---- 列表状态 ----
        self.list_kind = "wrong"
        self.list_expanded = None

        # ---- 考试状态 ----
        self.exam_active = False
        self.exam_ids = []
        self.exam_start = 0
        self.exam_dur = 0
        self.exam_timer = None
        self.exam_count = 60
        self.exam_minutes = 60

        # ---- 导航状态 ----
        self._nav_sticky = "home"

        # ---- 主题 / 配置 ----
        self.ui_cfg = dict(CONFIG.get("ui") or {})
        self._theme_mode = str(self.ui_cfg.get("theme") or "auto")
        if self._theme_mode not in ("auto", "light", "dark"):
            self._theme_mode = "auto"
        self._dark = resolve_dark(self._theme_mode)

        # ---- 缩放（v1.8）：先算出倍率再搭界面，重建时控件直接是目标尺寸 ----
        self._sys_scale = system_scale_pct()
        self._scale_locked_ratio = 0.0     # 0 = 不锁定
        self._ratio_guard = False
        self._sync_scale_from_cfg()
        self._apply_style()

        self._build()
        # 页面构建完成后再下发一次主题令牌：自绘组件（环、柱图、热力图）
        # 是在 _build 里创建的，只靠前面那次会一直用默认浅色令牌。
        # 这里不重刷 QSS——控件刚建出来还没有旧样式要洗，省一轮 repolish。
        self._apply_style(full=False)
        # 记下所有布局的原始度量，再按当前倍率铺开
        ui_scale.capture(self)
        ui_scale.apply(self)
        self._apply_sidebar()
        self._apply_metrics()
        self._restore_geometry()
        self._hook_system_theme()
        self._load_data()

    # ==================================================================
    # 主题
    # ==================================================================
    @staticmethod
    def _brand_pixmap(logical: int = BRAND_ICON_SIZE):
        return brand_pixmap(logical)

    def _apply_style(self, full: bool = True) -> None:
        """套用当前主题：全局 QSS + 调色板 + 通知自绘组件重绘。

        ``full=False`` 只下发令牌、让自绘控件重画，不重刷 QSS——
        页面刚构建完调用一次即可，能省掉一轮 1500 多个控件的 repolish。
        """
        bg = bg_color_for(self.ui_cfg, self._dark)
        tok = tokens(self._dark, bg)
        set_global_tokens(tok)

        if full:
            sheet = qss(self._dark, bg=bg, scale=self._k,
                        font_scale=self._font_k)
            palette = build_palette(self._dark, bg)
            app = QApplication.instance()
            if app is not None:
                # 只在应用层设一次：窗口层再设一遍会触发整棵树二次 repolish
                app.setStyleSheet(sheet)
                app.setPalette(palette)

        for widget in self.findChildren(QWidget):
            if full:
                try:
                    repolish(widget)
                except Exception:
                    pass
            setter = getattr(widget, "set_tokens", None)
            if callable(setter):
                try:
                    setter(tok)
                except Exception:
                    pass
        bar = getattr(self, "title_bar", None)
        if bar is not None:
            try:
                bar.apply_tokens(tok, dark=self._dark)
                bar.set_active(self.isActiveWindow())
            except Exception:
                pass
        self._update_theme_cards()

    # ==================================================================
    # 缩放（v1.8）
    # ==================================================================
    def _sync_scale_from_cfg(self) -> None:
        """从 ui_cfg 读出两个档位，算出实际倍率下发给 ui_scale。"""
        self._gui_setting = _clamp_scale(self.ui_cfg.get("gui_scale"), 120)
        self._font_setting = _clamp_scale(self.ui_cfg.get("font_scale"), 100)
        self._eff_scale = effective_scale_pct(self._gui_setting, self._sys_scale)
        self._k = self._eff_scale / 100.0
        self._font_k = self._font_setting / 100.0
        ui_scale.set_k(self._k)
        # 窗口最小尺寸跟着缩放走，但不能超过屏幕可用区域，否则小屏上拉不开
        min_w, min_h = ui_scale.px(MIN_WIDTH), ui_scale.px(MIN_HEIGHT)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            min_w = min(min_w, int(avail.width() * 0.92))
            min_h = min(min_h, int(avail.height() * 0.92))
        self.setMinimumSize(max(560, min_w), max(420, min_h))

    def _apply_metrics(self) -> None:
        """按当前倍率重排写死在代码里的尺寸。

        QSS 里的像素由 ``scale_qss`` 处理，这里补的是布局边距、间距，
        以及几个按窗口宽度动态计算的栏宽（侧栏、答题卡）。
        """
        ui_scale.apply(self)
        # 环形图自己管尺寸（不走统一缩放通道），换档时单独重算
        for ring in (getattr(self, "type_rings", None) or {}).values():
            ring.apply_scale()
        cal = getattr(self, "home_date_card", None)
        if cal is not None:
            cal.apply_scale()
        heat = getattr(self, "home_heatmap", None)
        if heat is not None:
            heat.apply_scale()
        bar = getattr(self, "title_bar", None)
        if bar is not None:
            bar.apply_scale()
            bar.set_avatar(self._brand_pixmap(ui_scale.px(20)))
        self._apply_sidebar()
        self._apply_quiz_layout()
        self._set_home_stacked(self.width() < ui_scale.px(NARROW_WIDTH))

    def _schedule_style_apply(self, delay: int = 140) -> None:
        """合并连续的样式刷新：拖缩放缓动条时只重刷一次 QSS。

        一次 ``setStyleSheet`` 要重排 1500 多个控件（实测约 0.7 秒），
        每动一格都刷会卡成幻灯片，这里攒 140ms 一起做。
        """
        timer = getattr(self, "_style_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._apply_style)
            self._style_timer = timer
        timer.start(delay)

    def set_gui_scale(self, value: int) -> None:
        """界面整体缩放：即时重构布局，不需要重启。"""
        value = _clamp_scale(value, self._gui_setting)
        if value == self._gui_setting:
            return
        self._gui_setting = value
        self.ui_cfg["gui_scale"] = value
        CONFIG.setdefault("ui", {})["gui_scale"] = value
        save_config()
        self._sync_scale_from_cfg()
        self._apply_metrics()
        self._schedule_style_apply()
        self._schedule_responsive()
        self._refresh_scale_ui()

    def set_font_scale(self, value: int) -> None:
        """字号单独放大：只影响文字，不动控件与间距。"""
        value = _clamp_scale(value, self._font_setting)
        if value == self._font_setting:
            return
        self._font_setting = value
        self.ui_cfg["font_scale"] = value
        CONFIG.setdefault("ui", {})["font_scale"] = value
        save_config()
        self._sync_scale_from_cfg()
        self._schedule_style_apply()
        self._refresh_scale_ui()

    def _refresh_scale_ui(self) -> None:
        sync = getattr(self, "sync_scale_panel", None)
        if callable(sync):
            try:
                sync()
            except Exception:
                pass

    # ==================================================================
    # 背景色（v1.8）
    # ==================================================================
    def set_bg_mode(self, mode: str, color: str = "") -> None:
        """背景色：system / white / black / custom，改完立即重绘。"""
        mode = mode if mode in ("system", "white", "black", "custom") else "system"
        self.ui_cfg["bg_mode"] = mode
        if color:
            self.ui_cfg["bg_color"] = color
        CONFIG.setdefault("ui", {})["bg_mode"] = mode
        CONFIG["ui"]["bg_color"] = self.ui_cfg.get("bg_color") or "#eef1f5"
        save_config()
        self._apply_style()
        self._refresh_scale_ui()

    # ==================================================================
    # 窗口几何 / 比例锁定（v1.8）
    # ==================================================================
    _FIRST_SIZES = ((3600, 1920, 1200), (2400, 1680, 1050),
                    (1600, 1440, 900), (0, 1180, 700))

    def _first_size(self) -> tuple:
        """首次启动的窗口尺寸：按屏幕逻辑分辨率分档，给任务栏留位置。"""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return 1180, 700
        avail = screen.availableGeometry()
        for threshold, width, height in self._FIRST_SIZES:
            if avail.width() >= threshold:
                break
        # 屏幕比档位还小时按可用区域的 92% 收一下
        max_w = int(avail.width() * 0.94)
        max_h = int(avail.height() * 0.94)
        width = min(width, max(max_w, ui_scale.px(760)))
        height = min(height, max(max_h, ui_scale.px(520)))
        return width, height

    def _restore_geometry(self) -> None:
        """恢复上次的窗口大小与位置；没记过就按屏幕自适应。"""
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        saved = str(self.ui_cfg.get("win_geometry") or "")
        if saved and avail is not None:
            try:
                width, height, x, y = (int(p) for p in saved.split(","))
            except (TypeError, ValueError):
                width = height = 0
            # 至少留一半在屏幕里，否则上次用副屏、这次拔了会跑到看不见的地方
            visible = (x + width // 2 >= avail.x()
                       and x + width // 2 <= avail.x() + avail.width()
                       and y + height // 3 >= avail.y()
                       and y + height // 3 <= avail.y() + avail.height())
            if width >= ui_scale.px(MIN_WIDTH) and height >= ui_scale.px(MIN_HEIGHT) and visible:
                self.setGeometry(x, y, width, height)
                self._apply_ratio_lock()
                return
        width, height = self._first_size()
        x = (avail.x() + (avail.width() - width) // 2) if avail else 80
        y = (avail.y() + (avail.height() - height) // 2) if avail else 60
        self.setGeometry(x, y, width, height)
        self._apply_ratio_lock()

    def _save_geometry(self) -> None:
        geo = self.geometry()
        self.ui_cfg["win_geometry"] = "%d,%d,%d,%d" % (
            geo.width(), geo.height(), geo.x(), geo.y())
        CONFIG.setdefault("ui", {})["win_geometry"] = self.ui_cfg["win_geometry"]
        CONFIG["ui"]["sidebar_collapsed"] = bool(self.ui_cfg.get("sidebar_collapsed"))
        save_config()

    def _ratio_value(self) -> float:
        """窗口宽高比：v2.0.5 起固定 3:2，不再有其它档位。"""
        return RATIO_3_2

    def set_window_size(self, width: int, height: int) -> None:
        """按 3:2 的分辨率档位改窗口尺寸（v2.0.5）。

        宽高比锁死 3:2，所以只认宽度，高度按 2/3 算；超出屏幕就压到可用区域内。
        """
        width = max(ui_scale.px(960), int(width))
        screen = self.screen()
        if screen is not None:
            avail = screen.availableGeometry()
            width = min(width, max(ui_scale.px(960), avail.width() - ui_scale.px(40)))
        height = int(round(width * 2 / 3))
        self._ratio_guard = True
        self.resize(width, height)
        self._ratio_guard = False
        self._apply_ratio_lock()
        try:
            self._save_geometry()
        except Exception:
            pass
        self.refresh_settings()
        self._refresh_scale_ui()

    def _apply_ratio_lock(self) -> None:
        ratio = self._ratio_value()
        self._scale_locked_ratio = ratio
        if ratio <= 0:
            return
        self._resize_to_ratio(ratio)

    def _ratio_size(self, ratio: float) -> tuple:
        """按当前宽度推高度；撞到最小尺寸时反过来推宽度，保证比例精确。"""
        width = self.width()
        height = int(round(width / ratio))
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        if height < min_h:
            height = min_h
            width = int(round(height * ratio))
        if width < min_w:
            width = min_w
            height = int(round(width / ratio))
        return width, height

    def _resize_to_ratio(self, ratio: float) -> None:
        width, height = self._ratio_size(ratio)
        if self.width() == width and self.height() == height:
            return
        self._ratio_guard = True
        self.resize(width, height)
        self._ratio_guard = False

    def _enforce_ratio(self) -> None:
        """拖动窗口时把形状拉回锁定的比例（延后一拍，避免和鼠标事件打架）。"""
        ratio = self._scale_locked_ratio
        if ratio <= 0 or self._ratio_guard:
            return
        width, height = self.width(), self.height()
        if width <= 0 or height <= 0:
            return
        if abs(width / height - ratio) < 0.004:
            return
        self._resize_to_ratio(ratio)

    # ==================================================================
    # 侧栏折叠（v1.8）
    # ==================================================================
    def _sidebar_width(self) -> int:
        """展开态宽度：用户拖过的值（设计稿 px × 缩放倍率），夹在 150~420。

        用户没拖过时用默认 180px（v1.8 的 270px 的 2/3）。
        再叠一层「不超过窗口 45%」的保护，窄窗口下不会把内容挤没。
        """
        stored = self.ui_cfg.get("sidebar_width", SIDEBAR_MIN)
        try:
            stored = int(stored)
        except (TypeError, ValueError):
            stored = SIDEBAR_MIN
        stored = max(SIDEBAR_MIN, min(SIDEBAR_MAX, stored))
        width = ui_scale.px(stored)
        floor = ui_scale.px(SIDEBAR_MIN)
        ceiling = max(floor, min(width, int(self.width() * 0.45)))
        return max(floor, ceiling)

    def set_sidebar_width(self, width: int) -> None:
        """拖动边缘时实时改宽度（松手才落盘）。"""
        if width < 0:
            width = ui_scale.px(SIDEBAR_MIN)
        stored = int(round(width / max(0.1, ui_scale.k())))
        stored = max(SIDEBAR_MIN, min(SIDEBAR_MAX, stored))
        if stored == self.ui_cfg.get("sidebar_width"):
            return
        self.ui_cfg["sidebar_width"] = stored
        self._apply_sidebar()
        self._apply_quiz_layout()

    def commit_sidebar_width(self, width: int) -> None:
        """松手：把当前宽度写进 config.json。-1 表示双击恢复默认。"""
        if width < 0:
            self.ui_cfg["sidebar_width"] = 180
        else:
            stored = int(round(width / max(0.1, ui_scale.k())))
            self.ui_cfg["sidebar_width"] = max(SIDEBAR_MIN,
                                               min(SIDEBAR_MAX, stored))
        CONFIG.setdefault("ui", {})["sidebar_width"] = self.ui_cfg["sidebar_width"]
        save_config()
        self._apply_sidebar()
        self._apply_quiz_layout()
        self._refresh_scale_ui()

    def _place_grip(self) -> None:
        """把拖拽带贴到侧栏右边缘（它是子控件，不占布局）。"""
        grip = getattr(self, "nav_grip", None)
        bar = getattr(self, "sidebar", None)
        if grip is None or bar is None:
            return
        from ui_widgets import SidebarGrip

        collapsed = bool(self.ui_cfg.get("sidebar_collapsed"))
        grip.setVisible(not collapsed)
        if collapsed:
            return
        grip.setGeometry(bar.width() - SidebarGrip.WIDTH, 0,
                         SidebarGrip.WIDTH, bar.height())
        grip.raise_()

    def _apply_sidebar(self) -> None:
        bar = getattr(self, "sidebar", None)
        if bar is None:
            return
        collapsed = bool(self.ui_cfg.get("sidebar_collapsed"))
        bar.setFixedWidth(ui_scale.px(64) if collapsed else self._sidebar_width())
        for key, btn in (getattr(self, "nav_buttons", None) or {}).items():
            scaler = getattr(btn, "apply_scale", None)
            if callable(scaler):
                try:
                    scaler()
                except Exception:
                    pass
            if hasattr(btn, "set_collapsed"):
                btn.set_collapsed(collapsed)
            else:
                text = self._nav_texts.get(key, "")
                btn.setText("" if collapsed else text)
                btn.setToolTip(text if collapsed else "")
        toggle = getattr(self, "nav_collapse", None)
        if toggle is not None:
            from ui_widgets import glyph_icon

            toggle.setIcon(glyph_icon("chevRight" if collapsed else "chevLeft",
                                      13, "#8a93a3"))
            toggle.setIconSize(QSize(13, 13))
            toggle.setToolTip("展开侧边栏" if collapsed else "收起侧边栏")
        self._place_grip()

    def toggle_sidebar(self) -> None:
        """折叠 / 展开侧栏，状态写进 config.json。"""
        collapsed = not bool(self.ui_cfg.get("sidebar_collapsed"))
        self.ui_cfg["sidebar_collapsed"] = collapsed
        CONFIG.setdefault("ui", {})["sidebar_collapsed"] = collapsed
        save_config()
        self._apply_sidebar()
        self._apply_quiz_layout()

    def closeEvent(self, event):
        # v2.0.4.8：关闭程序要确认；考试中关闭等同于交卷
        if not getattr(self, "_closing_confirmed", False):
            if self.exam_active:
                answered = self._card_states()[1]
                ret = QMessageBox.question(
                    self, "退出程序",
                    f"考试进行中，退出将自动交卷。\n"
                    f"当前已答 {answered}/{len(self.exam_ids)} 题。\n\n"
                    f"确定退出？")
                if ret != QMessageBox.Yes:
                    event.ignore()
                    return
                self._closing_confirmed = True
                self.handin(auto=True)
            elif self.queue:
                answered = self._card_states()[1]
                ret = QMessageBox.question(
                    self, "退出程序",
                    f"练习进度已保存，下次打开可以接着做。\n"
                    f"当前已完成 {answered}/{len(self.queue)} 题。\n\n"
                    f"确定退出？")
                if ret != QMessageBox.Yes:
                    event.ignore()
                    return
                self._closing_confirmed = True
        try:
            self._save_geometry()
        except Exception:
            pass
        super().closeEvent(event)

    def set_theme_mode(self, mode: str) -> None:
        """切换主题（auto / light / dark），立即生效并落盘。"""
        mode = mode if mode in ("auto", "light", "dark") else "auto"
        self._theme_mode = mode
        self.ui_cfg["theme"] = mode
        CONFIG.setdefault("ui", {})["theme"] = mode
        save_config()
        self._dark = resolve_dark(mode)
        self._apply_style()

    def _hook_system_theme(self) -> None:
        """跟随系统深浅色：优先用系统信号，拿不到才退回低频轮询。

        v2.0.4.1：原来信号 + 2 秒轮询两条通道同时跑，等于每秒都在做一次
        无用的系统调用；现在信号可用就不开定时器，不可用才 5 秒兜一次。
        """
        app = QGuiApplication.instance()
        connected = False
        if app is not None:
            try:
                app.styleHints().colorSchemeChanged.connect(self._on_scheme_changed)
                connected = True
            except Exception:
                connected = False
        if connected:
            self._theme_timer = None
            return
        self._theme_timer = QTimer(self)
        self._theme_timer.setInterval(5000)
        self._theme_timer.timeout.connect(self._on_scheme_changed)
        self._theme_timer.start()

    def _on_scheme_changed(self, *_args) -> None:
        if self._theme_mode != "auto":
            return
        dark = resolve_dark("auto")
        if dark != self._dark:
            self._dark = dark
            self._apply_style()

    # ==================================================================
    # 界面装配
    # ==================================================================
    def _build(self) -> None:
        central = QWidget()
        central.setObjectName("shell")
        self.setCentralWidget(central)
        shell = QVBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # v2.0.2 沉浸式顶栏：整窗通栏，下面是「侧栏 + 页面」
        self.title_bar = TitleBar(self, APP_TITLE,
                                  avatar=self._brand_pixmap(ui_scale.px(20)))
        shell.addWidget(self.title_bar)
        self._install_grips = install_resize_grips(self)

        body = QWidget()
        body.setObjectName("shellBody")
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        shell.addWidget(body, 1)

        self.sidebar = self._build_sidebar()
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self.home_scroll, self.home_body = self._build_home()
        self.banks_scroll, self.banks_body = self._build_banks()
        self.format_scroll, self.format_body = self._build_bank_format()
        self.practice_scroll, self.practice_body = self._build_practice()
        self.exam_scroll, self.exam_body = self._build_exam()
        self.wrong_scroll, self.wrong_body = self._build_list("wrong")
        self.fav_scroll, self.fav_body = self._build_list("fav")
        self.settings_page, self.settings_body = self._build_settings()
        self.quiz_scroll, self.quiz_body = self._build_quiz()
        self.result_scroll, self.result_body = self._build_result()

        # 首页两种形态装在一个小栈里：仪表盘 / 极简（设置里切换）
        self.home_stack = QStackedWidget()
        self.home_minimal = self._build_home_minimal()
        self.home_stack.addWidget(self.home_scroll)
        self.home_stack.addWidget(self.home_minimal)

        for page in (self.home_stack, self.banks_scroll,
                     self.practice_scroll, self.exam_scroll,
                     self.wrong_scroll, self.fav_scroll,
                     self.settings_page, self.quiz_scroll,
                     self.result_scroll, self.format_scroll):
            self.stack.addWidget(PageWrap(page))

        self.nav_buttons["home"].setChecked(True)
        self._update_theme_cards()
        self._apply_quiz_layout()
        # v2.0.4.3：启动就按配置切好首页形态。
        # 以前只有 nav_go("home") 才调 _apply_home_style()，所以选过「极简」的用户
        # 重启后看到的还是第 0 页（经典），只有再点一次首页才会变回来。
        self._apply_home_style()

    # ==================================================================
    # 响应式
    # ==================================================================
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_responsive()
        place = getattr(self, "_install_grips", None)
        if callable(place):
            place()
        if not getattr(self, "_ratio_guard", False):
            # 锁比例时延后一拍再纠正，避免在 resize 事件里递归
            QTimer.singleShot(0, self._enforce_ratio)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_responsive()
        # 无边框窗口的圆角要等 winId 真正存在后再交给 DWM
        apply_window_chrome(self, dark=self._dark,
                            border=tokens(self._dark).get("border", ""))
        place = getattr(self, "_install_grips", None)
        if callable(place):
            place()
        # v2.0.4.1：首帧之后再放进场动画（此时布局已算好，位移才准）
        if not getattr(self, "_entrance_done", False):
            QTimer.singleShot(0, self._play_entrance)

    def changeEvent(self, event):  # noqa: N802
        etype = event.type()
        if etype == event.Type.WindowStateChange:
            bar = getattr(self, "title_bar", None)
            if bar is not None:
                bar.set_maximized(self.isMaximized())
            place = getattr(self, "_install_grips", None)
            if callable(place):
                place()
        elif etype in (event.Type.ActivationChange, event.Type.WindowActivate,
                       event.Type.WindowDeactivate):
            # 窗口失焦时标题栏按钮变淡，和 Win11 一致
            bar = getattr(self, "title_bar", None)
            if bar is not None:
                bar.set_active(self.isActiveWindow())
        super().changeEvent(event)

    def _schedule_responsive(self) -> None:
        if getattr(self, "_resp_scheduled", False):
            return
        self._resp_scheduled = True
        QTimer.singleShot(0, self._apply_responsive)

    def _apply_responsive(self) -> None:
        self._resp_scheduled = False
        if not hasattr(self, "home_row1"):
            return
        self._apply_sidebar()
        self._set_home_stacked(self.width() < ui_scale.px(NARROW_WIDTH))
        self._apply_quiz_layout()

    def _home_style(self) -> str:
        value = str(self.ui_cfg.get("home_style") or "dashboard").lower()
        return value if value in ("dashboard", "minimal") else "dashboard"

    def _apply_home_style(self) -> None:
        """切换首页形态：0 = 仪表盘，1 = 极简。"""
        stack = getattr(self, "home_stack", None)
        if stack is None:
            return
        index = 1 if self._home_style() == "minimal" else 0
        if stack.currentIndex() != index:
            stack.setCurrentIndex(index)
        if index == 1:
            self.refresh_minimal()

    def set_home_style(self, style: str) -> None:
        style = style if style in ("dashboard", "minimal") else "dashboard"
        self.ui_cfg["home_style"] = style
        CONFIG.setdefault("ui", {})["home_style"] = style
        save_config()
        self._apply_home_style()
        self._update_home_style_cards()
        refresh = getattr(self, "refresh_home_cards", None)
        if callable(refresh):
            refresh()

    def _set_home_stacked(self, stacked: bool) -> None:
        """窄窗口下首页第 1 行两张卡改为上下堆叠。"""
        direction = QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
        if self.home_row1.direction() != direction:
            self.home_row1.setDirection(direction)
        # 插画卡固定设计宽度；堆叠时也不拉满整行（168 高的窄条会被拉成一条空带子）
        self.home_art_card.setFixedWidth(ui_scale.px(160))

        # v2.0.1：窗口不够宽就收起日历卡，别把欢迎卡挤成一列字
        cal = getattr(self, "home_date_card", None)
        if cal is not None:
            show = (not stacked) and self.width() >= ui_scale.px(CALENDAR_MIN_WIDTH)
            cal.setVisible(show)

    def _quiz_layout_mode(self) -> str:
        """v2.0.2：练习和模拟考试各自记住自己的答题页布局。"""
        key = "exam_layout" if self.exam_active else "practice_layout"
        value = str(self.ui_cfg.get(key) or "").lower()
        if value not in ("single", "card"):
            # 兼容老配置：v2.0.1 只有一个 quiz_layout
            fallback = str(self.ui_cfg.get("quiz_layout") or "single").lower()
            value = fallback if fallback in ("single", "card") else "single"
        return value

    def _place_mark_fav(self, in_answer_card: bool) -> None:
        """「标记 / 收藏」跟着布局走（v2.0.5）。

        宽窗（左题右卡）时挂到答题卡标题行右边，省出题目区顶部的位置；
        窄窗单栏时答题卡收进抽屉，这两个按钮就回到题卡顶部，不能丢。
        """
        mark = getattr(self, "mark_btn", None)
        fav = getattr(self, "fav_btn", None)
        top = getattr(self, "quiz_top_row", None)
        card = getattr(self, "answer_card", None)
        if mark is None or fav is None or top is None:
            return
        parent = mark.parentWidget()
        if in_answer_card and card is not None:
            if parent is not card:
                top.removeWidget(mark)
                top.removeWidget(fav)
                card.add_header_widget(mark)
                card.add_header_widget(fav)
        else:
            if parent is card:
                card._header.removeWidget(mark)
                card._header.removeWidget(fav)
                top.addWidget(mark)
                top.addWidget(fav)

    def _set_exam_immersive(self, on: bool) -> None:
        """考试沉浸模式（v2.0.4.6）：只隐藏左侧栏，顶栏保留（窗口仍可拖动）。

        组件区在考试里一律不显示——顶部已经有倒计时，右边的
        「本轮计时 / 本组数据 / 连续答对」在考试场景是重复信息，
        腾出来的高度全给答题卡。
        """
        self._exam_immersive = bool(on)
        bar = getattr(self, "sidebar", None)
        if bar is not None:
            bar.setVisible(not on)
        btn = getattr(self, "quiz_quit_btn", None)
        if btn is not None:
            btn.setVisible(bool(on))
        self._apply_exam_card_fill(on)
        self._apply_quiz_layout()
        self._schedule_quiz_align()

    def _apply_exam_card_fill(self, on: bool) -> None:
        """考试时让答题卡卡片铺满整列（v2.0.4.7）。

        默认是 ``AlignTop`` + 内容高度，题少时卡片只有半屏、下面是页面底色；
        考试没有别的组件占位，直接把卡片拉满、把格子留在顶部（靠上，顺序不跳）。
        """
        frame = getattr(self, "answer_card_frame", None)
        col = getattr(self, "answer_col", None)
        lay = getattr(self, "_answer_layout", None)
        if frame is None or col is None:
            return
        if on:
            frame.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            if lay is not None:
                lay.setAlignment(frame, Qt.Alignment())
                # 尾部弹簧原本把剩余高度全吃了，卡片只能拿到内容高度；
                # 考试时把弹簧拉伸清零、把拉伸因子给卡片
                for i in range(lay.count()):
                    item = lay.itemAt(i)
                    if item is not None and item.spacerItem() is not None:
                        lay.setStretch(i, 0)
                lay.setStretchFactor(frame, 1)
            # 首帧布局还没算完，延后一拍按最终列高设一次下限
            QTimer.singleShot(0, lambda: frame.setMinimumHeight(
                max(ui_scale.px(240),
                    self.answer_col.height() - ui_scale.px(8))))
        else:
            frame.setMinimumHeight(0)
            frame.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            if lay is not None:
                lay.setAlignment(frame, Qt.AlignTop)
                lay.setStretchFactor(frame, 0)
                for i in range(lay.count()):
                    item = lay.itemAt(i)
                    if item is not None and item.spacerItem() is not None:
                        lay.setStretch(i, 1)

    def _apply_quiz_layout(self) -> None:
        """按「答题页布局」设置与窗口宽度决定答题卡右栏是否显示。"""
        if not hasattr(self, "answer_col"):
            return
        narrow = self.width() < ui_scale.px(NARROW_WIDTH)
        has_queue = bool(self.queue)
        prefer_col = self._quiz_layout_mode() == "card"
        show_col = has_queue and prefer_col and not narrow
        self.answer_col.setVisible(show_col)
        self.quiz_card_btn.setVisible(has_queue and prefer_col and narrow)
        self.quiz_exit_btn.setVisible(not show_col)
        # v2.0.1：右栏答题卡下面的组件
        # v2.0.3：单栏布局也有了——组件横排铺在题卡下方，不再只有右栏能看见
        self._place_mark_fav(show_col)
        # 答题卡固定占「去掉侧栏后的内容区」1/3（v1.8）
        if show_col:
            bar = getattr(self, "sidebar", None)
            side = bar.width() if bar is not None else ui_scale.px(168)
            content = (self.width() - side
                       - 2 * ui_scale.px(18)      # 页面左右内边距
                       - ui_scale.px(12))         # 两栏之间的间距
            self.answer_col.setFixedWidth(
                max(ui_scale.px(238), int(content / 3)))
        # 交卷是危险动作（红），退出练习是普通动作（描边）——样式跟着文案走
        self.answer_action_btn.setText("交卷" if self.exam_active else "退出练习")
        self.answer_action_btn.setObjectName(
            "handin" if self.exam_active else "ghost")
        repolish(self.answer_action_btn)
        self._schedule_quiz_align()

    # ==================================================================
    # 导航
    # ==================================================================
    def _gate_nav(self, name: str) -> None:
        """侧栏点击的闸门（v2.0.4.8）：答题中切页要先确认。

        只挂在侧栏按钮上——程序内部与测试直接调 ``nav_go()`` 不该弹窗。
        """
        if self._nav_sticky == "quiz" and name != "quiz":
            if self.exam_active:
                answered = self._card_states()[1]
                ret = QMessageBox.question(
                    self, "离开考试",
                    f"切到其他页面会结束本场考试并自动交卷。\n"
                    f"当前已答 {answered}/{len(self.exam_ids)} 题。\n\n"
                    f"确定离开？")
                if ret != QMessageBox.Yes:
                    return
                self.handin(auto=True)
            elif self.queue:
                answered = self._card_states()[1]
                ret = QMessageBox.question(
                    self, "离开练习",
                    f"练习进度已保存，下次可以接着做。\n"
                    f"当前已完成 {answered}/{len(self.queue)} 题。\n\n"
                    f"确定离开？")
                if ret != QMessageBox.Yes:
                    return
        self.nav_go(name)

    def nav_go(self, name: str) -> None:
        """侧栏导航：切页前先把该页数据刷新到最新。"""
        if name in ("wrong", "fav"):
            self.refresh_list()
            self.show_view(name)
        elif name == "home":
            self.refresh_home()
            self.show_view("home")
        elif name == "banks":
            self.refresh_banks()
            self.show_view("banks")
        elif name == "practice":
            self.refresh_practice()
            self.show_view("practice")
        elif name == "exam":
            self.refresh_exam()
            self.show_view("exam")
        elif name == "settings":
            self.refresh_settings()
            self.show_view("settings")
        else:
            self.show_view(name)

    def _sync_nav(self, name: str) -> None:
        btn = (getattr(self, "nav_buttons", None) or {}).get(name)
        if btn is not None and not btn.isChecked():
            btn.setChecked(True)

    def show_view(self, name: str) -> None:
        index = PAGES.get(name, 0)
        prev = self.stack.currentIndex()
        changed = index != prev
        # v2.0.4.1：往后翻从右进、往回翻从左进
        forward = index >= prev
        self.stack.setCurrentIndex(index)
        if name == "home":
            self._apply_home_style()
        if changed:
            self._animate_page(self.stack.currentWidget(), forward)
        if name in ("quiz", "result"):
            # 答题 / 成绩不出现在侧栏：保持来源页高亮
            self._sync_nav(self._nav_sticky or "practice")
        elif name == "format":
            # 格式说明页从题库中心进入：保持题库中心高亮
            self._sync_nav("banks")
        else:
            self._nav_sticky = name
            self._sync_nav(name)
        if name == "quiz":
            self._schedule_quiz_align()
        self._schedule_responsive()

    def set_animations(self, on: bool) -> None:
        """界面动画总开关（v2.0.4.2）。关掉后不再有切页位移与启动入场。"""
        self._anim_off = not bool(on)
        CONFIG.setdefault("ui", {})["animations"] = bool(on)
        save_config()
        if self._anim_off:
            for attr in ("_page_anim", "_entrance_anim", "_fade_anim"):
                anim = getattr(self, attr, None)
                try:
                    if anim is not None:
                        anim.stop()
                except Exception:
                    pass
                setattr(self, attr, None)

    def _animate_page(self, wrap, forward: bool = True) -> None:
        """切页动画：方向性横移 + 淡入 + 微上浮（v2.0.4.1 加强）。

        往前翻（首页 → 题库 → 练习 …）内容从右侧滑进来，往回翻从左侧，
        位移 20px / 260ms / OutQuint——先快后慢地"停住"，比原来的垂直
        浮起更有方向感。位移用 move 实现（见 PageWrap.set_xoffset），
        不触发 QScrollArea 重排，长页面也不掉帧。
        """
        if not isinstance(wrap, PageWrap):
            return
        if getattr(self, "_anim_off", False):
            return
        old = getattr(self, "_page_anim", None)
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass

        wrap.setGraphicsEffect(None)
        effect = QGraphicsOpacityEffect(wrap)
        wrap.setGraphicsEffect(effect)

        # v2.0.4.5：横向位移会让人晕，改回纯淡入（位移保持 0）
        wrap.set_xoffset(0.0)
        wrap.set_offset(0.0)

        group = QParallelAnimationGroup(self)

        fade = QPropertyAnimation(effect, b"opacity", group)
        fade.setDuration(180)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)
        group.addAnimation(fade)


        def _done():
            try:
                wrap.setGraphicsEffect(None)
            except Exception:
                pass
            wrap.set_offset(0)
            wrap.set_xoffset(0)
            if getattr(self, "_page_anim", None) is group:
                self._page_anim = None

        group.finished.connect(_done)
        self._page_anim = group
        group.start()

    def _play_entrance(self) -> None:
        """首次显示时的进场动画（v2.0.4.1）：页面滑入 + 侧栏条目依次落位。

        只跑一次；侧栏用错峰（每条 26ms）做出"逐个点亮"的节奏，
        动画结束后摘掉 QGraphicsOpacityEffect——常驻 effect 会让整窗
        一直走合成路径，反而拖慢重绘。
        """
        if getattr(self, "_entrance_done", False):
            return
        self._entrance_done = True
        self._animate_page(self.stack.currentWidget(), True)

        btns = [b for b in (getattr(self, "nav_buttons", None) or {}).values()
                if b is not None]
        if not btns:
            return
        group = QParallelAnimationGroup(self)
        for i, btn in enumerate(btns):
            eff = QGraphicsOpacityEffect(btn)
            btn.setGraphicsEffect(eff)
            seq = QSequentialAnimationGroup(group)
            seq.addAnimation(QPauseAnimation(40 + i * 26, seq))
            fade = QPropertyAnimation(eff, b"opacity", seq)
            fade.setDuration(170)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.OutCubic)
            seq.addAnimation(fade)
            group.addAnimation(seq)

        def _done():
            for b in btns:
                try:
                    b.setGraphicsEffect(None)
                except Exception:
                    pass
            if getattr(self, "_entrance_anim", None) is group:
                self._entrance_anim = None

        group.finished.connect(_done)
        self._entrance_anim = group
        group.start()

    def refresh_all(self) -> None:
        # 题库元信息（名字/当前题库）是首页文案的来源，必须先刷新
        self.refresh_banks()
        self.refresh_home()
        self.refresh_practice()
        self.refresh_exam()
        self.refresh_list()
        self.refresh_settings()

    # ==================================================================
    # 数据
    # ==================================================================
    def _load_data(self) -> None:
        """取题库与进度。

        v2.0.4.1：原来在 ``__init__`` 里同步 ``wait_backend(15)``——后端
        端口被占或 Flask 起不来时，窗口要白等 15 秒才显示，而且失败后
        一声不吭。现在分两条路：
        * 后端已就绪（绝大多数情况）→ 同步取，启动首帧就有数据；
        * 还没就绪 → 窗口立刻显示，数据在后台线程等，回来再刷界面。
        """
        try:
            from qt_app import wait_backend
            ready = bool(wait_backend(0.0))
        except Exception:
            ready = False

        if ready:
            try:
                data = api_get("/api/questions")
                self.all = data if isinstance(data, list) else []
                self.by_id = {q["id"]: q for q in self.all}
            except Exception:
                self.all = []
                self.by_id = {}
            self._load_progress()
            self.refresh_all()
            return

        self._load_async()

    def _load_async(self) -> None:
        """后台等后端就绪再取题库（不阻塞 UI 线程）。"""
        result = {}

        def work():
            try:
                from qt_app import wait_backend
                wait_backend(15.0)
            except Exception:
                pass
            try:
                result["data"] = api_get("/api/questions")
            except Exception as exc:  # noqa: BLE001
                result["error"] = "%s: %s" % (type(exc).__name__, exc)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        timer = QTimer(self)
        timer.setInterval(120)

        def poll():
            if thread.is_alive() and not result:
                return
            timer.stop()
            data = result.get("data")
            if isinstance(data, list):
                self.all = data
                self.by_id = {q["id"]: q for q in data}
            self._load_progress()
            self.refresh_all()
            try:
                from qt_app import backend_error
                err = result.get("error") or backend_error()
            except Exception:
                err = result.get("error")
            if err and not self.all:
                # 只有真出问题才打扰用户：窗口已经在了，弹个提示即可
                try:
                    QMessageBox.warning(
                        self, "本地服务未启动",
                        "内置数据服务没起来，题库和进度可能读不到。\n\n"
                        "原因：%s\n\n"
                        "常见解法：关掉再开一次；或检查 8010 端口是否被别的"
                        "程序占用。" % err)
                except Exception:
                    pass

        timer.timeout.connect(poll)
        timer.start()
        self._load_timer = timer

    def _load_progress(self) -> None:
        try:
            payload = api_get("/api/progress")
        except Exception:
            return
        data = (payload or {}).get("data") or {}
        self.WRONG = data.get("wrong") if isinstance(data.get("wrong"), dict) else {}
        self.FAV = data.get("fav") if isinstance(data.get("fav"), dict) else {}
        self.LOG = data.get("log") if isinstance(data.get("log"), dict) else {}
        self.DAILY = data.get("daily") if isinstance(data.get("daily"), dict) else {}
        self.EXAMS = data.get("exams") if isinstance(data.get("exams"), list) else []
        self.RESUME = data.get("resume") if isinstance(data.get("resume"), dict) else {}

    def save_progress(self) -> None:
        try:
            api_post("/api/progress", {
                "wrong": self.WRONG,
                "fav": self.FAV,
                "log": self.LOG,
                "daily": self.DAILY,
                "exams": self.EXAMS,
                "resume": self.RESUME,
            })
        except Exception:
            pass

    # ==================================================================
    # 开始练习
    # ==================================================================
    def start_mode(self, kind: str) -> None:
        if not self._require_bank():
            return
        if kind == "seq":
            self.start_practice([q["id"] for q in self.all])
        elif kind == "random":
            self.start_random_practice()
        elif kind == "wrong":
            self.start_practice([str(k) for k in (self.WRONG or {})])
        elif kind == "fav":
            self.start_practice([str(k) for k in (self.FAV or {})])

    def start_type(self, qtype: int) -> None:
        if not self._require_bank():
            return
        ids = [q["id"] for q in self.all if q["type"] == qtype]
        random.shuffle(ids)
        self.start_practice(ids)

    def start_random_practice(self) -> None:
        ids = [q["id"] for q in self.all]
        random.shuffle(ids)
        self.start_practice(ids)

    def continue_practice(self) -> None:
        """继续练习：回到上次退出的题型与题号。"""
        resume = self.RESUME if isinstance(self.RESUME, dict) else {}
        rtype = self._as_int(resume.get("type", 0))
        pos = self._as_int(resume.get("pos", 0))
        if rtype in TYPE_NAMES and pos > 0:
            ids = [q["id"] for q in self.all if q["type"] == rtype]
            if ids:
                self.start_practice(ids, pos - 1)
                return
        self.start_random_practice()

    def start_practice(self, ids, pos: int = 0) -> None:
        valid = []
        for qid in ids or []:
            # 题目 id 统一按字符串处理：外部题库的 id 可能是哈希串，不能转 int
            value = str(qid)
            if value in self.by_id:
                valid.append(value)
        if not valid:
            if not self.all:
                self._require_bank()
            else:
                QMessageBox.information(self, "提示", "这里还没有题目")
            return

        self.exam_active = False
        self.stop_timer()
        self.timer_lbl.hide()
        self.answered_lbl.hide()
        self.queue = valid
        self.pos = max(0, min(int(pos), len(valid) - 1))
        self.ans = {}
        self.right_n = 0
        self.wrong_n = 0
        self._nav_sticky = "practice"
        self.show_view("quiz")
        self._apply_quiz_layout()
        self.render_q()

    # ==================================================================
    # 渲染题目
    # ==================================================================
    def render_q(self) -> None:
        if not self.queue:
            return
        self.pos = max(0, min(self.pos, len(self.queue) - 1))
        qid = self.queue[self.pos]
        q = self.by_id.get(qid)
        if not q:
            return

        rec = self.ans.setdefault(qid, {})
        self.sel = list(rec.get("sel") or [])
        judged = (rec.get("ok") is not None) or bool(rec.get("revealed"))
        if self.exam_active:
            judged = False
        self.judged = judged

        # 顶栏
        self.quiz_type_chip.setText(TYPE_NAMES.get(q["type"], "题目"))
        self.quiz_type_chip.setProperty(
            "qt", str(q["type"] if q["type"] in TYPE_COLORS else 0))
        repolish(self.quiz_type_chip)
        self.quiz_idx.setText(f"{self.pos + 1} / {len(self.queue)}")
        self.quiz_score.setText(f"✔ {self.right_n}  ✘ {self.wrong_n}")
        self.title_lbl.setText(q.get("title", ""))

        # 题卡下半部分的信息条
        k = self._key(qid)
        log_rec = self.LOG.get(k) or {}
        tries = self._as_int(log_rec.get("t", 0))
        wrong_n = self._as_int((self.WRONG.get(k) or {}).get("n", 0))
        detail = [f"题型 {TYPE_NAMES.get(q.get('type'), '题目')}"]
        source = str(q.get("source") or q.get("src") or "").strip()
        if source:
            detail.append(f"来源 {source}")
        detail.append(f"累计作答 {tries} 次" if tries else "还没作答过")
        if wrong_n:
            detail.append(f"答错 {wrong_n} 次")
        if hasattr(self, "q_info_lbl"):
            self.q_info_lbl.setText("　·　".join(detail))

        # 本组进度（位置 + 已答统计）
        if hasattr(self, "quiz_prog_lbl"):
            total = len(self.queue)
            answered_n = 0
            for qid_i in self.queue:
                rec_i = self.ans.get(qid_i) or {}
                if (rec_i.get("ok") is not None or rec_i.get("revealed")
                        or rec_i.get("sel") or str(rec_i.get("text") or "").strip()):
                    answered_n += 1
            self.quiz_prog_lbl.setText(
                f"第 {self.pos + 1} / {total} 题　·　已答 {answered_n} 题")
            self.quiz_prog_bar.set_value(
                int(answered_n * 100 / total) if total else 0)
            # v2.0.3：单栏布局没有右侧答题卡，提示文案跟着布局走
            has_sheet = self.answer_col.isVisible() if hasattr(
                self, "answer_col") else False
            if has_sheet:
                tip = ("交卷前点右侧「答题卡」，可以快速定位还没作答的题目。"
                       if self.exam_active else
                       "点右侧「答题卡」可以随时跳题；标记过的题目会留在"
                       "「错题·收藏」里方便回看。")
            else:
                tip = ("按 1-4 选答案、Enter 提交、← → 切题；"
                       "交卷前可以用「答题卡」按钮看还剩哪些没做。"
                       if self.exam_active else
                       "按 1-4 选答案、Enter 提交、← → 切题、F 收藏；"
                       "标记过的题目会留在「错题·收藏」里方便回看。")
            self.quiz_tip_lbl.setText(tip)

        key = self._key(qid)
        self.fav_btn.setText("★" if key in self.FAV else "☆")
        marked = bool(rec.get("marked"))
        self.mark_btn.setText("已标记" if marked else "标记")
        self.mark_btn.setProperty("active", "1" if marked else "0")
        repolish(self.mark_btn)

        # 清空上一题的控件
        self._clear_layout(self.options_layout)
        self.options_container.hide()
        self.fill_input.hide()
        self.feedback_lbl.hide()
        self.analysis_lbl.hide()
        self.btn_submit.hide()
        self.btn_reveal.hide()

        if q["type"] == 3:
            self.fill_input.show()
            self.fill_input.setText(str(rec.get("text") or ""))
            self.fill_input.setEnabled(not judged)
        else:
            self.options_container.show()
            answers = set(q.get("answer") or [])
            for option in q.get("options") or []:
                rb = QRadioButton(f"{option['label']}. {option['content']}")
                rb.setProperty("label", option["label"])
                rb.setProperty("state", "")
                checked = option["label"] in self.sel
                if checked:
                    rb.setChecked(True)
                if judged:
                    if option["label"] in answers:
                        rb.setProperty("state", "right")
                    elif checked:
                        rb.setProperty("state", "wrong")
                rb.clicked.connect(
                    lambda _=False, lbl=option["label"], btn=rb, qq=q:
                    self.pick_option(qq, lbl, btn))
                self.options_layout.addWidget(rb)

        if judged:
            ok = rec.get("ok")
            answer_text = self._answer_text(q)
            if ok is None:
                self._show_feedback(
                    f"正确答案：{answer_text}（已查看答案，本题不计入统计）", "")
            else:
                self._show_feedback(
                    f"{'✔ 回答正确' if ok else '✘ 回答错误'}    "
                    f"正确答案：{answer_text}", "ok" if ok else "err")
            self._show_analysis(q)
        else:
            if not self.exam_active and q["type"] in (2, 3, 5):
                self.btn_submit.show()
            if not self.exam_active:
                self.btn_reveal.show()

        self.btn_prev.setVisible(True)
        self.btn_next.setVisible(True)
        if self.exam_active and self.pos >= len(self.queue) - 1:
            self.btn_next.setText("交卷")
        elif not self.exam_active and self.pos >= len(self.queue) - 1:
            self.btn_next.setText("完成练习")
        else:
            self.btn_next.setText("下一题 →")

        self._refresh_answer_card()
        if self.exam_active:
            self.update_exam_bar()
        else:
            self._save_resume(q)

    def _answer_text(self, q: dict) -> str:
        answers = q.get("answer") or []
        if q["type"] == 3:
            return str(answers[0]) if answers else ""
        return "".join(str(a) for a in answers)

    def _show_feedback(self, text: str, state: str) -> None:
        self.feedback_lbl.setText(text)
        self.feedback_lbl.setProperty("state", state)
        repolish(self.feedback_lbl)
        self.feedback_lbl.show()

    def _show_analysis(self, q: dict) -> None:
        analysis = plain_text(q.get("analysis"))
        if not analysis:
            self.analysis_lbl.hide()
            return
        self.analysis_lbl.setText("解析\n" + analysis)
        self.analysis_lbl.show()

    def _option_buttons(self):
        """当前题卡里的选项按钮（判题时统一打状态标记）。"""
        buttons = []
        for index in range(self.options_layout.count()):
            item = self.options_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if isinstance(widget, QRadioButton):
                buttons.append(widget)
        return buttons

    # ==================================================================
    # 作答 / 判题
    # ==================================================================
    def pick_option(self, q: dict, label: str, rb: QRadioButton) -> None:
        if self.judged:
            return
        rec = self.ans.setdefault(q["id"], {})
        if q["type"] == 2:
            sel = list(rec.get("sel") or [])
            if label in sel:
                sel.remove(label)
                rb.setChecked(False)
            else:
                sel.append(label)
                rb.setChecked(True)
            rec["sel"] = sel
            self.sel = list(sel)
            if self.exam_active:
                self._refresh_answer_card()
            return

        rec["sel"] = [label]
        self.sel = [label]
        for widget in self._option_buttons():
            widget.setChecked(False)
        rb.setChecked(True)
        if self.exam_active:
            self._refresh_answer_card()
            return
        self.judge(q)

    def judge(self, q: dict) -> None:
        if self.judged:
            return
        if q["type"] == 3:
            ok = norm_text(self.fill_input.text()) == norm_text(
                (q.get("answer") or [""])[0])
        else:
            ok = sorted(q.get("answer") or []) == sorted(self.sel) and len(self.sel) > 0
        ok = bool(ok)
        self.judged = True

        rec = self.ans.setdefault(q["id"], {})
        rec["ok"] = ok
        rec["revealed"] = False
        if q["type"] == 3:
            rec["text"] = self.fill_input.text().strip()
        else:
            rec["sel"] = list(self.sel)

        # 标注选项 / 锁定输入
        answers = set(q.get("answer") or [])
        for widget in self._option_buttons():
            label = widget.property("label")
            if label in answers:
                widget.setProperty("state", "right")
            elif label in self.sel:
                widget.setProperty("state", "wrong")
            else:
                widget.setProperty("state", "")
            repolish(widget)
        if q["type"] == 3:
            self.fill_input.setEnabled(False)

        self._show_feedback(
            f"{'✔ 回答正确' if ok else '✘ 回答错误'}    "
            f"正确答案：{self._answer_text(q)}", "ok" if ok else "err")
        self._show_analysis(q)

        if ok:
            self.right_n += 1
        else:
            self.wrong_n += 1
        self.quiz_score.setText(f"✔ {self.right_n}  ✘ {self.wrong_n}")
        self.btn_submit.hide()
        self.btn_reveal.hide()
        self.record_result(q, ok)
        self._refresh_answer_card()
        self._save_resume(q)

    def submit(self) -> None:
        if not self.queue:
            return
        q = self.by_id.get(self.queue[self.pos])
        if not q or self.judged:
            return
        if q["type"] == 2 and not self.sel:
            QMessageBox.warning(self, "提示", "至少选一项")
            return
        if q["type"] == 3 and not self.fill_input.text().strip():
            QMessageBox.warning(self, "提示", "先填写答案")
            return
        self.judge(q)

    def reveal_answer(self) -> None:
        """查看答案：展示答案与解析，但不计入统计（不影响正确率）。"""
        if self.exam_active or not self.queue:
            return
        q = self.by_id.get(self.queue[self.pos])
        if not q:
            return
        rec = self.ans.setdefault(q["id"], {})
        if rec.get("ok") is not None or rec.get("revealed"):
            return
        rec["revealed"] = True
        if q["type"] == 3:
            rec["text"] = self.fill_input.text().strip()
        else:
            rec["sel"] = list(self.sel)
        self.judged = True

        answers = set(q.get("answer") or [])
        for widget in self._option_buttons():
            label = widget.property("label")
            if label in answers:
                widget.setProperty("state", "right")
            elif label in self.sel:
                widget.setProperty("state", "wrong")
            else:
                widget.setProperty("state", "")
            repolish(widget)
        if q["type"] == 3:
            self.fill_input.setEnabled(False)

        self._show_feedback(
            f"正确答案：{self._answer_text(q)}（已查看答案，本题不计入统计）", "")
        self._show_analysis(q)
        self.btn_submit.hide()
        self.btn_reveal.hide()
        self._refresh_answer_card()
        self._save_resume(q)

    def next_q(self) -> None:
        if not self.queue:
            return
        if self.pos >= len(self.queue) - 1:
            if self.exam_active:
                self.handin()
            else:
                self._finish_practice()
            return
        self.pos += 1
        self.render_q()

    def prev_q(self) -> None:
        if not self.queue or self.pos <= 0:
            return
        self.pos -= 1
        self.render_q()

    def _finish_practice(self) -> None:
        answered = self._card_states()[1]
        QMessageBox.information(
            self, "练习完成",
            f"答对 {self.right_n} 题 · 答错 {self.wrong_n} 题\n"
            f"共 {len(self.queue)} 题，作答 {answered} 题")
        self.queue = []
        self.ans = {}
        self.refresh_home()
        self.refresh_practice()
        self.show_view("practice")

    def exit_quiz(self) -> None:
        if self.exam_active:
            # v2.0.4.6：考试里退出 = 交卷，必须先确认，并说清楚会自动交卷
            answered = self._card_states()[1]
            ret = QMessageBox.question(
                self, "退出考试",
                f"退出后本场考试将自动交卷，已答题目照常计分。\n"
                f"当前已答 {answered}/{len(self.exam_ids)} 题。\n\n"
                f"确定退出？")
            if ret != QMessageBox.Yes:
                return
            self.handin(auto=True)
            return
        if not self.queue:
            self.show_view("practice")
            return
        ret = QMessageBox.question(
            self, "退出练习",
            f"退出当前练习？进度已保存，下次可以接着做。\n"
            f"已完成 {self._card_states()[1]}/{len(self.queue)} 题。")
        if ret != QMessageBox.Yes:
            return
        self.queue = []
        self.ans = {}
        self.refresh_home()
        self.refresh_practice()
        self.show_view("practice")

    def jump_to(self, index: int) -> None:
        if not self.queue:
            return
        index = max(0, min(int(index), len(self.queue) - 1))
        if index == self.pos:
            return
        self.pos = index
        self.render_q()

    def on_answer_action(self) -> None:
        if self.exam_active:
            self.handin()
        else:
            self.exit_quiz()

    def toggle_fav(self) -> None:
        if not self.queue:
            return
        key = self._key(self.queue[self.pos])
        if key in self.FAV:
            self.FAV.pop(key)
        else:
            self.FAV[key] = True
        self.save_progress()
        self.fav_btn.setText("★" if key in self.FAV else "☆")
        self.refresh_list()

    def toggle_mark(self) -> None:
        if not self.queue:
            return
        qid = self.queue[self.pos]
        rec = self.ans.setdefault(qid, {})
        rec["marked"] = not bool(rec.get("marked"))
        self.mark_btn.setText("已标记" if rec["marked"] else "标记")
        self.mark_btn.setProperty("active", "1" if rec["marked"] else "0")
        repolish(self.mark_btn)
        self._refresh_answer_card()

    # ==================================================================
    # 答题卡
    # ==================================================================
    def _card_states(self):
        answered = set()
        marked = set()
        results = {}
        for index, qid in enumerate(self.queue):
            rec = self.ans.get(qid) or {}
            if (rec.get("ok") is not None or rec.get("revealed")
                    or rec.get("sel") or str(rec.get("text") or "").strip()
                    or rec.get("pairs")):
                answered.add(index)
            if rec.get("ok") is not None:
                results[index] = bool(rec.get("ok"))
            if rec.get("marked"):
                marked.add(index)
        states = [state_for(i, self.pos, answered, marked, results)
                  for i in range(len(self.queue))]
        return states, len(answered)

    def _refresh_answer_card(self) -> None:
        states, answered = self._card_states()
        self.answer_card.set_states(states)
        legend = getattr(self, "answer_legend", None)
        if legend is not None:
            legend.setText(self.answer_card.legend_html())
        self.quiz_card_btn.setText(f"答题卡 {answered}/{len(states)}")
        self.answered_lbl.setText(f"已答 {answered}/{len(self.queue)}")
        # 题干长短会变，选项区底部跟着移动，滚动区要重新对齐
        self._schedule_quiz_align()

    def _schedule_quiz_align(self) -> None:
        if getattr(self, "_align_pending", False):
            return
        self._align_pending = True

        def _run():
            self._align_pending = False
            self._align_answer_card()

        # 布局还没走完时算出来的位置会偏，动画结束（180ms）后再校一次
        QTimer.singleShot(0, _run)
        QTimer.singleShot(220, _run)

    def _align_answer_card(self) -> None:
        """右栏排版（v2.0.5 重写）。

        目标：整列底部与左侧题卡对齐，且「图例 + 交卷/退出练习」这一块
        始终贴在卡片底部（两者之间不留大空隙）。

        做法：先按"列高"给卡片定高，再把答题卡的滚动视口
        设成"卡片高 − 底部块高"，于是上面是格子、下面是固定的图例和按钮。
        """
        card = getattr(self, "answer_card", None)
        col = getattr(self, "answer_col", None)
        frame = getattr(self, "answer_card_frame", None)
        bottom = getattr(self, "answer_bottom", None)
        if card is None or col is None or frame is None:
            return
        if not col.isVisible() or not card.isVisible():
            card.set_height_limit(0)
            return

        # 用两栏容器的实际高度做基准：col 自身高度在首帧可能还没定下来
        base = self.quiz_main.geometry().height() or col.height()
        target = max(ui_scale.px(200), base)
        if getattr(self, "exam_active", False):
            target = base
        frame.setMinimumHeight(target)
        frame.setMaximumHeight(target)

        pad = bottom.height() + ui_scale.px(20) if bottom is not None else ui_scale.px(20)
        card.set_height_limit(max(ui_scale.px(150), target - pad))

    def open_answer_sheet(self) -> None:
        """窄窗口下的答题卡抽屉。"""
        dialog = DialogShell(self, "答题卡", dark=self._dark)
        dialog.setMinimumWidth(280)
        layout = dialog.body
        layout.setContentsMargins(12, 8, 12, 12)
        layout.setSpacing(8)
        card = self.answer_card.__class__()
        card.set_tokens(tokens(self._dark))
        states, _answered = self._card_states()
        card.set_states(states)

        def on_jump(index: int):
            dialog.accept()
            self.jump_to(index)

        card.jumped.connect(on_jump)
        layout.addWidget(card, 1)
        action = QPushButton("交卷" if self.exam_active else "退出练习")
        action.setObjectName("handin")
        action.clicked.connect(lambda: (dialog.accept(), self.on_answer_action()))
        layout.addWidget(action)
        dialog.exec()

    # ==================================================================
    # 记录与持久化
    # ==================================================================
    @staticmethod
    def _key(qid) -> str:
        """错题 / 收藏 / 记录表统一使用字符串键，与 JSON 持久化保持一致。"""
        return str(qid)

    def _wrong_count(self, qid) -> int:
        rec = (self.WRONG or {}).get(self._key(qid)) or {}
        return self._as_int(rec.get("n", 0))

    def _answer_for_record(self, q: dict):
        """把用户的作答整理成可持久化的形式（字符串 / 数组 / 映射）。"""
        if q["type"] == 3:
            return str(self.fill_input.text()).strip()
        return list(self.sel)

    def _bump_records(self, key: str, ok: bool, last_answer=None) -> None:
        """LOG / DAILY / WRONG 的唯一落账口（v2.0.4.2）。

        原来 ``record_result``（练习）和 ``_record_exam_answer``（考试）各写
        一遍同样的三段落账逻辑，加字段时极易只改一处。现在只有这里改数据，
        两处调用方各自决定「答错时的作答」从哪来。
        """
        now = datetime.now().isoformat(timespec="seconds")
        rec = self.LOG.setdefault(key, {"t": 0, "c": 0})
        rec["t"] = self._as_int(rec.get("t", 0)) + 1
        if ok:
            rec["c"] = self._as_int(rec.get("c", 0)) + 1
        rec["last"] = now
        rec["ok"] = bool(ok)

        day = date.today().isoformat()
        daily = self.DAILY.setdefault(day, {"t": 0, "c": 0})
        daily["t"] = self._as_int(daily.get("t", 0)) + 1
        if ok:
            daily["c"] = self._as_int(daily.get("c", 0)) + 1

        if not ok:
            wrong = self.WRONG.setdefault(key, {"n": 0})
            wrong["n"] = self._as_int(wrong.get("n", 0)) + 1
            wrong["last"] = now
            wrong["last_answer"] = last_answer

    def record_result(self, q: dict, ok: bool) -> None:
        self._bump_records(self._key(q["id"]), ok,
                           self._answer_for_record(q) if not ok else None)

        self.save_progress()

    def _save_resume(self, q: dict) -> None:
        if self.exam_active or not self.queue:
            return
        self.RESUME = {"type": q["type"], "pos": self.pos + 1, "qid": q["id"]}
        self.save_progress()

    # ==================================================================
    # 模拟考试
    # ==================================================================
    def build_exam(self, count: int):
        """按题型比例组卷，再用其它题型补齐差额。"""
        by_type = {}
        for q in self.all:
            by_type.setdefault(q["type"], []).append(q["id"])
        plan = [(1, 0.40), (2, 0.25), (6, 0.20), (3, 0.12)]
        ids = []
        for qtype, ratio in plan:
            pool = list(by_type.get(qtype) or [])
            random.shuffle(pool)
            need = max(2 if qtype != 5 else 1, int(count * ratio))
            ids.extend(pool[:need])
        rest = count - len(ids)
        if rest > 0:
            used = set(ids)
            pool = [q["id"] for q in self.all if q["id"] not in used]
            random.shuffle(pool)
            ids.extend(pool[:rest])
        random.shuffle(ids)
        return ids[:count]

    def start_exam(self, count: int, minutes: int) -> None:
        total = len(self.all)
        if total <= 0:
            self._require_bank()
            return
        count = max(1, min(int(count), total))
        self.exam_ids = self.build_exam(count)
        self.exam_active = True
        self.exam_start = datetime.now().timestamp() * 1000
        self.exam_dur = int(minutes) * 60 * 1000
        self.exam_count = int(count)
        self.exam_minutes = int(minutes)
        self.queue = list(self.exam_ids)
        self.pos = 0
        self.ans = {}
        self.right_n = 0
        self.wrong_n = 0
        self._nav_sticky = "exam"
        self.timer_lbl.show()
        self.answered_lbl.show()
        self._set_exam_immersive(True)
        self.show_view("quiz")
        self._apply_quiz_layout()
        self.render_q()
        self.start_timer()

    def start_timer(self) -> None:
        self.stop_timer()
        self.update_exam_bar()
        self.exam_timer = QTimer(self)
        self.exam_timer.timeout.connect(self.tick_timer)
        self.exam_timer.start(1000)

    def stop_timer(self) -> None:
        if self.exam_timer is not None:
            self.exam_timer.stop()
            self.exam_timer = None

    def tick_timer(self) -> None:
        left = self.exam_dur - (datetime.now().timestamp() * 1000 - self.exam_start)
        if left <= 0:
            self.stop_timer()
            self.handin(auto=True)
            return
        self.update_exam_bar(left)

    def update_exam_bar(self, left=None) -> None:
        if not self.exam_active:
            return
        if left is None:
            left = self.exam_dur - (datetime.now().timestamp() * 1000 - self.exam_start)
        sec = max(0, int(left // 1000))
        self.timer_lbl.setText(f"{sec // 60:02d}:{sec % 60:02d}")
        _states, answered = self._card_states()
        self.answered_lbl.setText(f"已答 {answered}/{len(self.exam_ids)}")

    def handin(self, auto: bool = False) -> None:
        if not self.exam_active:
            return
        if not auto:
            answered = self._card_states()[1]
            total = len(self.exam_ids)
            ret = QMessageBox.question(
                self, "确认交卷",
                f"确定交卷吗？\n已答 {answered}/{total} 题，"
                f"未答 {max(0, total - answered)} 题。")
            if ret != QMessageBox.Yes:
                return

        self.stop_timer()
        right = 0
        by_type = {}
        for qid in self.exam_ids:
            q = self.by_id.get(qid)
            if not q:
                continue
            rec = self.ans.get(qid) or {}
            if q["type"] == 3:
                ok = norm_text(rec.get("text", "")) == norm_text(
                    (q.get("answer") or [""])[0])
            else:
                sel = rec.get("sel") or []
                ok = sorted(q.get("answer") or []) == sorted(sel) and len(sel) > 0
            bucket = by_type.setdefault(q["type"], {"t": 0, "c": 0})
            bucket["t"] += 1
            if ok:
                bucket["c"] += 1
                right += 1
            self._record_exam_answer(q, rec, ok)

        total = len(self.exam_ids)
        score = int(right / total * 100) if total else 0
        minutes = max(0, int(round(
            (datetime.now().timestamp() * 1000 - self.exam_start) / 60000)))
        exams = list(self.EXAMS or [])
        exams.append({
            "score": score, "total": total, "minutes": minutes,
            "at": datetime.now().isoformat(timespec="seconds"),
        })
        # 只保留最近 10 条，超出丢最旧的
        self.EXAMS = exams[-EXAM_HISTORY_KEEP:]

        self.exam_active = False
        self._set_exam_immersive(False)
        self.timer_lbl.hide()
        self.answered_lbl.hide()
        self.save_progress()
        self.refresh_home()
        self.refresh_exam()
        self.show_result(score, right, total, by_type, minutes)

    def _record_exam_answer(self, q: dict, rec: dict, ok: bool) -> None:
        """考试判分后的记录：落账走 _bump_records，作答来自考试暂存。"""
        last_answer = None
        if not ok:
            if q["type"] == 3:
                last_answer = str(rec.get("text") or "")
            else:
                last_answer = list(rec.get("sel") or [])
        self._bump_records(self._key(q["id"]), ok, last_answer)

    def show_result(self, score: int, right: int, total: int,
                    by_type: dict, minutes: int) -> None:
        self.result_score.setText(str(score))
        self.result_sub.setText(f"答对 {right} / {total} 题 · 用时 {minutes} 分钟")
        if hasattr(self, "result_verdict"):
            if score >= 85:
                verdict = "发挥不错，保持这个节奏。"
            elif score >= 60:
                verdict = "基本过关，建议把这次错的题过一遍再考一次。"
            else:
                verdict = "这次偏弱，先去错题本把错题重练一遍再来。"
            self.result_verdict.setText(verdict)

        self._clear_layout(self.result_type_box)
        if not by_type:
            self.result_type_box.addWidget(self._label("没有可统计的数据", "muted"))
        else:
            for qtype in TYPE_ORDER:
                bucket = by_type.get(qtype)
                if not bucket:
                    continue
                pct = int(bucket["c"] / bucket["t"] * 100) if bucket["t"] else 0
                row = QHBoxLayout()
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(8)
                name = QLabel(TYPE_NAMES[qtype])
                name.setObjectName("aux")
                name.setFixedWidth(26)
                bar = ProgressBar(pct, TYPE_COLORS[qtype])
                value = QLabel(f"{bucket['c']}/{bucket['t']} · {pct}%")
                value.setObjectName("aux")
                row.addWidget(name)
                row.addWidget(bar, 1)
                row.addWidget(value)
                self.result_type_box.addWidget(self._row_widget(row))

        self._nav_sticky = "exam"
        self.show_view("result")

    # ==================================================================
    # AI 出题
    # ==================================================================
    def open_ai_dialog(self) -> None:
        ai = CONFIG.get("ai") or {}
        ready = bool(ai.get("enabled") and ai.get("api_key") and ai.get("base_url"))
        if not ready:
            # 没配好接口时直接引导去设置，避免发一个注定失败的请求
            self.show_view("settings")
            self.show_settings_cat("ai")
            QMessageBox.information(
                self, "先配置 AI 接口",
                "AI 出题需要接口地址与 API Key。\n"
                "已为你打开「设置 → AI 出题」，填好后点保存即可。")
            return
        dialog = DialogShell(self, "AI 智能考试", dark=self._dark,
                             minimum=(360, 0))
        layout = dialog.body

        hint = QLabel("根据题库风格，让 AI 现场出几道新题。")
        hint.setObjectName("pageSub")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        layout.addWidget(QLabel("题型"))
        type_combo = QComboBox()
        type_combo.addItem("单选题", 1)
        type_combo.addItem("多选题", 2)
        type_combo.addItem("判断题", 6)
        layout.addWidget(type_combo)

        layout.addWidget(QLabel("题目数量"))
        count_combo = QComboBox()
        count_combo.addItems(["3", "5", "10"])
        count_combo.setCurrentIndex(1)
        layout.addWidget(count_combo)

        layout.addWidget(QLabel("考点方向（可留空）"))
        topic_input = QLineEdit()
        topic_input.setPlaceholderText("例如：MindSpore、昇腾芯片")
        layout.addWidget(topic_input)

        self.ai_hint = QLabel("")
        self.ai_hint.setObjectName("muted")
        self.ai_hint.setWordWrap(True)
        layout.addWidget(self.ai_hint)

        layout.addStretch()
        buttons = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.clicked.connect(dialog.reject)
        start = QPushButton("开始生成")
        start.setObjectName("primary")
        start.clicked.connect(lambda: self.run_ai_exam(
            int(type_combo.currentData()), int(count_combo.currentText()),
            topic_input.text().strip(), dialog, start))
        buttons.addWidget(cancel)
        buttons.addWidget(start)
        layout.addLayout(buttons)
        dialog.exec()

    def run_ai_exam(self, qtype: int, count: int, topic: str,
                    dialog=None, button=None) -> None:
        """让 AI 现场出题（v2.0.4.1：改后台线程 + 轮询）。

        原来直接在主线程 ``api_post(timeout=180)``：模型慢的时候整个
        窗口冻住最长 3 分钟，连「取消」都点不动。现在请求在后台跑，
        窗口照常响应，收齐了再回主线程开练。
        """
        if getattr(self, "_ai_exam_busy", False):
            return
        self._ai_exam_busy = True
        if button is not None:
            button.setEnabled(False)
        try:
            self.ai_hint.setText("AI 正在出题…（最长 3 分钟，窗口可以正常操作）")
        except Exception:
            pass

        payload = {"type": qtype, "count": count, "topic": topic}
        result = {}

        def work():
            try:
                from qt_app import api_post
                result.update(api_post("/api/ai/exam", payload, timeout=180) or {})
            except Exception as exc:  # noqa: BLE001
                result.update({"ok": False,
                               "error": "%s: %s" % (type(exc).__name__, exc)})

        thread = threading.Thread(target=work, daemon=True)
        thread.start()

        timer = QTimer(self)
        timer.setInterval(250)

        def poll():
            if not result:
                if thread.is_alive():
                    return
                result.update({"ok": False, "error": "出题超时或没有返回"})
            timer.stop()
            self._ai_exam_busy = False
            self._ai_exam_timer = None

            # 用户中途关掉了对话框：结果照样收下，但不再自动开练
            dialog_alive = True
            if dialog is not None:
                try:
                    dialog_alive = bool(dialog.isVisible())
                except RuntimeError:      # 对话框对象已被 C++ 侧销毁
                    dialog_alive = False

            if result.get("ok"):
                questions = result.get("questions") or []
                for question in questions:
                    try:
                        self.by_id[question["id"]] = question
                    except Exception:
                        continue
                if dialog is not None and dialog_alive:
                    try:
                        dialog.accept()
                    except Exception:
                        pass
                if questions:
                    self.start_practice([q["id"] for q in questions])
                elif dialog_alive:
                    try:
                        self.ai_hint.setText("AI 返回了 0 道题，换个考点再试")
                    except Exception:
                        pass
            else:
                if dialog is not None:
                    try:
                        button.setEnabled(True) if button is not None else None
                    except Exception:
                        pass
                try:
                    self.ai_hint.setText(
                        str(result.get("error") or "AI 没有返回题目"))
                except Exception:
                    pass

        timer.timeout.connect(poll)
        timer.start()
        self._ai_exam_timer = timer

    # ==================================================================
    # 错题 / 收藏
    # ==================================================================
    def practice_list(self, kind: str = "") -> None:
        kind = kind or self.list_kind
        mapping = self.FAV if kind == "fav" else self.WRONG
        ids = [str(k) for k in (mapping or {})]
        if kind == "wrong":
            random.shuffle(ids)
        self._nav_sticky = "fav" if kind == "fav" else "wrong"
        self.start_practice(ids)

    # ==================================================================
    # 题库管理（导入 / 导出 / 删除都在「题库中心」页面里做）
    # ==================================================================
    def reset_progress(self) -> None:
        ret = QMessageBox.question(
            self, "确认", "确定清空练习进度、错题本、收藏与考试记录？")
        if ret != QMessageBox.Yes:
            return
        self.WRONG = {}
        self.FAV = {}
        self.LOG = {}
        self.DAILY = {}
        self.EXAMS = []
        self.RESUME = {}
        self.save_progress()
        self.refresh_all()
        QMessageBox.information(self, "完成", "已清空")
