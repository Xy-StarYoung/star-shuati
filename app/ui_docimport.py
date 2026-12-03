# -*- coding: utf-8 -*-
"""从文档导入题库 · 三步向导（v2.0）。

流程：选文件 → 核对解析结果 → 导入（或先导出 JSON 看看）。

解析交给 ``doc2bank``，导入复用主程序已有的 /api/banks/import，
所以校验规则、id 生成、进度隔离都和手动导入完全一致。
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QPushButton, QStackedWidget,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

import doc2bank
import ui_scale
from ui_dialog import DialogShell, QMessageBox
from ui_widgets import current_tokens

_FILTER = ("文档 (*.xlsx *.xlsm *.csv *.docx *.pdf *.txt *.md);;"
           "Excel (*.xlsx *.xlsm *.csv);;Word (*.docx);;PDF (*.pdf);;"
           "纯文本 (*.txt *.md)")


class DropArea(QFrame):
    """拖文件进来的区域，也可以点击选择。"""

    picked = Signal(str)
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(140)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(6)
        lay.setAlignment(Qt.AlignCenter)

        self.title = QLabel("把题库文件拖到这里")
        self.title.setObjectName("heroTitle")
        self.title.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.title)

        self.hint = QLabel("或者点击选择文件 · 单个文件 20 MB 以内")
        self.hint.setObjectName("aux")
        self.hint.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.hint)

        self.formats = QLabel("Excel · Word · PDF · TXT")
        self.formats.setObjectName("muted")
        self.formats.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.formats)

    # ---- 拖拽 ----
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragLeaveEvent(self, _event):
        self.setProperty("hover", "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.picked.emit(path)
                event.acceptProposedAction()
                return

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DocImportDialog(DialogShell):
    """选文件 → 核对 → 导入。"""

    def __init__(self, parent, importer, tok=None, dark=False):
        super().__init__(parent, "从文档导入题库", dark=dark,
                         minimum=(780, 580))
        self._importer = importer
        self._tok = tok or current_tokens()
        self._result = None
        self._path = ""

        root = self.body
        root.setContentsMargins(18, 6, 18, 16)
        root.setSpacing(12)

        steps = QHBoxLayout()
        steps.setSpacing(6)
        self._step_labels = []
        for text in ("① 选文件", "② 核对内容", "③ 导入"):
            lab = QLabel(text)
            lab.setObjectName("aux")
            steps.addWidget(lab)
            self._step_labels.append(lab)
        steps.addStretch()
        root.addLayout(steps)

        # ---- 两页 ----
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_pick_page())
        self.stack.addWidget(self._build_review_page())
        root.addWidget(self.stack, 1)

        # ---- 底部按钮 ----
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.msg = QLabel("")
        self.msg.setObjectName("muted")
        foot.addWidget(self.msg, 1)

        self.template_btn = QPushButton("下载模版")
        self.template_btn.setObjectName("ghost")
        self.template_btn.setCursor(Qt.PointingHandCursor)
        self.template_btn.clicked.connect(self.save_template)
        foot.addWidget(self.template_btn)

        self.back_btn = QPushButton("重新选择")
        self.back_btn.setObjectName("ghost")
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        foot.addWidget(self.back_btn)

        self.export_btn = QPushButton("导出 JSON")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self.export_json)
        foot.addWidget(self.export_btn)

        self.import_btn = QPushButton("导入")
        self.import_btn.setObjectName("primary")
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.clicked.connect(self.do_import)
        foot.addWidget(self.import_btn)

        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setObjectName("ghost")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.clicked.connect(self.reject)
        foot.addWidget(self.cancel_btn)
        root.addLayout(foot)

        self._sync_steps()
        ui_scale.capture(self)
        ui_scale.apply(self)

    # ==================================================================
    # 第 1 页：选文件
    # ==================================================================
    def _build_pick_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        self.drop = DropArea()
        self.drop.picked.connect(self.load_file)
        self.drop.clicked.connect(self.choose_file)
        lay.addWidget(self.drop)

        tip = QLabel(
            "Excel：第一行是表头（题干 / 选项A~D / 答案 / 解析），或按这个顺序排列。\n"
            "Word：表格版每行一题；文本版按「1. 题干 / A. 选项 / 答案：A」排版。\n"
            "TXT：同样是「1. 题干 / A. 选项 / 答案：A」，题与题之间空一行最稳。\n"
            "PDF：只支持能选中文字的文本型 PDF，扫描件读不出来。")
        tip.setObjectName("muted")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        row = QHBoxLayout()
        row.setSpacing(8)
        pick = QPushButton("选择文件…")
        pick.setObjectName("primary")
        pick.setCursor(Qt.PointingHandCursor)
        pick.clicked.connect(self.choose_file)
        row.addWidget(pick)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        return page

    # ==================================================================
    # 第 2 页：核对
    # ==================================================================
    def _build_review_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.file_lbl = QLabel("")
        self.file_lbl.setObjectName("aux")
        self.file_lbl.setWordWrap(True)
        lay.addWidget(self.file_lbl)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("docTable")
        self.table.setHorizontalHeaderLabels(["#", "题型", "题干", "答案", "说明"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 46)
        self.table.setColumnWidth(1, 62)
        self.table.setColumnWidth(3, 78)
        self.table.setColumnWidth(4, 150)
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.cellDoubleClicked.connect(self._edit_row)
        lay.addWidget(self.table, 1)

        self.sum_lbl = QLabel("")
        self.sum_lbl.setObjectName("aux")
        lay.addWidget(self.sum_lbl)

        hint = QLabel("双击任意一行可以改答案；标红的题不会导入。")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        return page

    # ==================================================================
    # 动作
    # ==================================================================
    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要转换的文档", "", _FILTER)
        if path:
            self.load_file(path)

    def load_file(self, path):
        path = str(path)
        suffix = Path(path).suffix.lower()
        if suffix not in doc2bank.SUPPORTED_EXT:
            QMessageBox.warning(self, "格式不支持",
                                f"暂不支持 {suffix or '该'} 格式。\n"
                                "请用 Excel（.xlsx/.csv）、Word（.docx）、"
                                "文本型 PDF 或纯文本（.txt）。")
            return
        self.msg.setText("正在解析…")
        QApplication_force(self)
        try:
            result = doc2bank.parse(path)
        except Exception as exc:                       # 解析库抛错也要能看到原因
            self.msg.setText("")
            QMessageBox.warning(self, "解析失败", f"这个文件读不出来：\n{exc}")
            return
        self.msg.setText("")
        if not result.items:
            detail = "\n".join(result.messages) or "没有识别到任何题目"
            QMessageBox.warning(self, "没读到题目", detail)
            return
        self._path = path
        self._result = result
        self._fill_table()
        self.stack.setCurrentIndex(1)
        self._sync_steps()

    def _fill_table(self):
        res = self._result
        self.table.setRowCount(0)
        colors = {
            "ok": QColor(self._tok["text"]),
            "warn": QColor(self._tok["mark"]),
            "error": QColor(self._tok["err"]),
        }
        for row, item in enumerate(res.items):
            self.table.insertRow(row)
            cells = [
                str(row + 1),
                item.type_label,
                item.title.replace("\n", " "),
                item.answer_text,
                item.note or "",
            ]
            for col, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setForeground(colors.get(item.status, colors["ok"]))
                cell.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                if col == 2:
                    cell.setToolTip(item.title)
                self.table.setItem(row, col, cell)

        name = Path(self._path).name
        self.file_lbl.setText(
            f"{name} · 识别到 {res.total} 题 · "
            f"{' · '.join(f'{doc2bank._TYPE_CN.get(k, k)} {v}' for k, v in res.by_type().items())}")
        parts = [f"共 {res.total} 题", f"{res.ok_count + res.warn_count} 题可导入"]
        if res.error_count:
            parts.append(f"{res.error_count} 题待处理")
        if res.messages:
            parts.append(res.messages[0])
        self.sum_lbl.setText(" · ".join(parts))
        self.import_btn.setText(f"导入 {res.ok_count + res.warn_count} 题")

    def _edit_row(self, row, _col):
        item = self._result.items[row]
        if item.type in ("judge",):
            default = item.answer_text if item.answer_text != "—" else "对"
        else:
            default = "".join(item.raw.get("answer") or [])
        text, ok = QInputDialog.getText(
            self, "修改答案",
            f"{item.title[:60]}\n\n答案（判断题写 对/错，选择题写 A 或 ABD，填空多空用 | 分隔）",
            text=default)
        if not ok:
            return
        letters = [c for c in dict.fromkeys(
            c for c in text.upper() if "A" <= c <= "H")] if item.type not in ("judge", "blank") else []
        if item.type in ("judge", "blank"):
            answer = [text.strip()] if text.strip() else []
            if item.type == "judge" and answer:
                answer = ["对"] if answer[0] in ("对", "正确", "√", "A") else ["错"]
            elif item.type == "blank":
                answer = [p.strip() for p in text.split("|") if p.strip()]
        else:
            answer = letters
        item.raw["answer"] = answer
        item.status = "ok" if answer else "error"
        item.note = "" if answer else "答案为空"
        self._fill_table()

    def export_json(self):
        default = Path(self._path).stem + ".json"
        path, _ = QFileDialog.getSaveFileName(
            self, "导出题库 JSON", default, "题库文件 (*.json)")
        if not path:
            return
        payload = self._result.payload(Path(path).stem)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        self.msg.setText(f"已导出：{Path(path).name}")

    def save_template(self):
        path, chosen = QFileDialog.getSaveFileName(
            self, "保存题库模版", "题库模版.xlsx",
            "Excel 模版 (*.xlsx);;纯文本模版 (*.txt)")
        if not path:
            return
        want_txt = "txt" in (chosen or "")
        suffix = Path(path).suffix.lower()
        if want_txt and suffix != ".txt":
            path = str(Path(path).with_suffix(".txt"))
        elif not want_txt and suffix not in (".txt", ".xlsx"):
            path = path + (".txt" if want_txt else ".xlsx")
        try:
            if str(path).lower().endswith(".txt"):
                doc2bank.write_template_txt(path)
            else:
                doc2bank.write_template_xlsx(path)
        except Exception as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        self.msg.setText(f"模版已保存：{Path(path).name}")

    def do_import(self):
        if self._result is None:
            return
        payload = self._result.payload()
        if not payload["questions"]:
            QMessageBox.warning(self, "没有可导入的题", "所有题都还没通过检查，先修一下答案。")
            return
        fd, tmp = tempfile.mkstemp(prefix="ff_doc_", suffix=".json")
        os.close(fd)
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            result = self._importer(tmp) or {}
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        if not result.get("ok"):
            QMessageBox.warning(self, "导入失败",
                                result.get("error") or "没能导入，请看校验报告。")
            return
        bank = result.get("bank") or {}
        skipped = result.get("skipped") or 0
        text = f"已导入「{bank.get('name', '')}」，共 {bank.get('count', 0)} 道题。"
        if skipped:
            text += f"\n有 {skipped} 道题没通过校验，已跳过。"
        QMessageBox.information(self, "导入完成", text)
        self.accept()

    # ==================================================================
    def _sync_steps(self):
        index = self.stack.currentIndex()
        tok = self._tok
        on = (f"background-color: {tok['accent']}; color: {tok['onAccent']};"
              "border-radius: 999px; padding: 3px 12px; font-size: 12px;")
        off = (f"background-color: transparent; color: {tok['text3']};"
               f"border: 1px solid {tok['inputBorder']};"
               "border-radius: 999px; padding: 3px 12px; font-size: 12px;")
        for i, lab in enumerate(self._step_labels):
            active = (i == index) or (index == 1 and i == 2)
            lab.setStyleSheet(on if active else off)
        reviewing = index == 1
        self.back_btn.setVisible(reviewing)
        self.export_btn.setVisible(reviewing)
        self.import_btn.setVisible(reviewing)
        self.template_btn.setVisible(not reviewing)


def QApplication_force(widget):
    """让「正在解析…」这行字先画出来，再去跑阻塞的解析。"""
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    widget.repaint()
