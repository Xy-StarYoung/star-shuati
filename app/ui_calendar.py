#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""首页日历卡（v2.0.1 beta）。

首页原来是一张「插画 + 欢迎语」的长条卡，v2.0.1 拆成三块独立矩形：
插画卡 | 欢迎卡 | 日历卡（本文件）。

日历卡内容（方案 B）：
* 左侧：大日期（今天几号）+ 星期 + 年月
* 右侧：迷你月历，练过的日子用浅色块标出来，今天用实心蓝块
* 底部：实时时钟，每 20 秒走一次

尺寸全部按「设计稿 px」保存，由 :meth:`DateCard.apply_scale` 按当前界面倍率
换算；配合 ``ff_self_scale`` 标记让 ``ui_scale.apply()`` 跳过二次缩放
（v1.9 环形图踩过的坑）。

月历固定建 6 行 × 7 列 = 42 个格子，换月只改文字和配色，不重建控件——
行数少的月份把没用到的行 hide 掉即可。
"""
import calendar
from datetime import date, datetime

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout

import ui_scale

# 设计稿尺寸（100% 界面缩放下）
CARD_W = 392
CARD_H = 168
CELL_W = 26
CELL_H = 19
WEEK_HEAD_H = 15
ROWS = 6

_WEEK_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


class DateCard(QFrame):
    """大日期 + 迷你月历 + 时钟。"""

    def __init__(self, tok: dict, daily: dict = None, parent=None):
        super().__init__(parent)
        self._tok = tok or {}
        self._daily = daily or {}
        self._cells = []          # 42 个 QLabel，按 6×7 排列
        self._head = []
        self._today = date.today()
        self._year = self._today.year
        self._month = self._today.month

        self.setObjectName("card")
        # 自己管尺寸，别让 ui_scale.apply() 再乘一次
        self.setProperty("ff_self_scale", True)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(12)

        # ---------- 左：大日期 ----------
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        self.month_lbl = QLabel("")
        self.month_lbl.setObjectName("calMonth")
        self.day_lbl = QLabel("")
        self.day_lbl.setObjectName("calDay")
        self.week_lbl = QLabel("")
        self.week_lbl.setObjectName("calWeek")
        self.clock_lbl = QLabel("")
        self.clock_lbl.setObjectName("calClock")
        left.addWidget(self.month_lbl)
        left.addWidget(self.day_lbl)
        left.addWidget(self.week_lbl)
        left.addStretch(1)
        left.addWidget(self.clock_lbl)
        root.addLayout(left, 0)

        # ---------- 右：迷你月历 ----------
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(1)
        self.grid.setVerticalSpacing(1)
        for col, text in enumerate(("一", "二", "三", "四", "五", "六", "日")):
            lbl = QLabel(text)
            lbl.setObjectName("calHead")
            lbl.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(lbl, 0, col)
            self._head.append(lbl)
        for index in range(ROWS * 7):
            lbl = QLabel("")
            lbl.setObjectName("calCell")
            lbl.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(lbl, index // 7 + 1, index % 7)
            self._cells.append(lbl)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.addLayout(self.grid)
        right.addStretch(1)
        root.addLayout(right, 1)

        self.apply_scale()
        self.refresh(self._daily)

        self._timer = QTimer(self)
        self._timer.setInterval(20_000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    # ------------------------------------------------------------------
    def apply_scale(self) -> None:
        """按当前倍率重算尺寸（换缩放档位时由主窗口调用）。"""
        self.setFixedWidth(ui_scale.px(CARD_W))
        self.setFixedHeight(ui_scale.px(CARD_H))
        for lbl in self._head:
            lbl.setFixedSize(ui_scale.px(CELL_W), ui_scale.px(WEEK_HEAD_H))
        for lbl in self._cells:
            lbl.setFixedSize(ui_scale.px(CELL_W), ui_scale.px(CELL_H))

    def set_tokens(self, tok: dict) -> None:
        self._tok = tok or {}
        self.refresh(self._daily)

    # ------------------------------------------------------------------
    def refresh(self, daily: dict = None) -> None:
        """按今天的日期 + 练过的日子重画（跨天、切题库、答完一题都会调）。"""
        if daily is not None:
            self._daily = daily or {}
        self._today = date.today()
        self._year, self._month = self._today.year, self._today.month

        first_weekday, days = calendar.monthrange(self._year, self._month)
        for index, lbl in enumerate(self._cells):
            day_num = index - first_weekday + 1
            if 1 <= day_num <= days:
                lbl.setText(str(day_num))
                lbl.setVisible(True)
            else:
                lbl.setText("")
                lbl.setVisible(False)

        self.month_lbl.setText(f"{self._year} 年 {self._month} 月")
        self.day_lbl.setText(f"{self._today.day:02d}")
        self.week_lbl.setText(_WEEK_CN[self._today.weekday()])
        self._tick()
        self._paint()

    def _paint(self) -> None:
        """配色：今天实心、练过的浅色、其余透明。"""
        tok = self._tok
        accent = tok.get("accent", "#3b82f6")
        on_accent = tok.get("onAccent", "#f2f2f2")
        soft = tok.get("accentSoft", "#e8f0ff")
        soft_text = tok.get("accentText", accent)
        normal = tok.get("text2") or tok.get("text", "#1f2937")
        today_bg = (f"background: {accent}; color: {on_accent};"
                    "border: 0; border-radius: 5px; font-weight: 700;")
        done_bg = (f"background: {soft}; color: {soft_text};"
                   "border: 0; border-radius: 5px;")
        plain = f"background: transparent; color: {normal}; border: 0;"

        first_weekday, days = calendar.monthrange(self._year, self._month)
        for index, lbl in enumerate(self._cells):
            day_num = index - first_weekday + 1
            if not (1 <= day_num <= days):
                continue
            cell_date = date(self._year, self._month, day_num)
            if cell_date == self._today:
                lbl.setStyleSheet(today_bg)
                lbl.setToolTip("今天")
            elif (self._daily.get(cell_date.isoformat()) or {}).get("t", 0):
                done = (self._daily.get(cell_date.isoformat()) or {}).get("t", 0)
                lbl.setStyleSheet(done_bg)
                lbl.setToolTip(f"{cell_date.isoformat()} 练了 {done} 题")
            else:
                lbl.setStyleSheet(plain)
                lbl.setToolTip("")

    def _tick(self) -> None:
        self.clock_lbl.setText(datetime.now().strftime("%H:%M"))

    # ------------------------------------------------------------------
    def sizeHint(self) -> QSize:
        return QSize(ui_scale.px(CARD_W), ui_scale.px(CARD_H))
