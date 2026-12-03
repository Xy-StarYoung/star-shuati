# -*- coding: utf-8 -*-
"""文档 → 题库 JSON 转换核心（v2.0.2）。

支持 Excel（.xlsx/.xlsm/.csv）、Word（.docx，表格版与文本块版）、PDF（仅文本型）、
纯文本（.txt/.md）。

设计约定
--------
* 这里只做解析，不碰界面、不写文件；界面层拿到 ``ParseResult`` 后自己决定
  怎么展示、要不要改、导不导入。
* 产出的题目结构与 ``bank.validate()`` 完全对齐（type/title/options/answer/
  analysis），所以最后可以直接丢给 ``bank.validate`` 复用同一套校验。
* 解析不确定的题不丢弃，标 ``warn`` / ``error`` 并给出人话说明，让用户自己修
  ——静默吞题比报错更难排查。
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXT = {
    ".xlsx": "xlsx", ".xlsm": "xlsx", ".csv": "csv",
    ".docx": "docx", ".pdf": "pdf",
    ".txt": "txt", ".md": "txt", ".text": "txt",
}

SCHEMA = "star-bank"
SCHEMA_VERSION = 1

# ---- 表头关键词 → 目标字段 ----
_HEAD_KEYS = (
    ("title", ("题干", "题目", "问题", "试题", "题面", "题目内容")),
    ("answer", ("正确答案", "参考答案", "答案")),
    ("analysis", ("答案解析", "解析", "分析", "说明")),
    ("type", ("题型", "类型", "题目类型")),
)

_OPT_HEAD = re.compile(r"^\s*(?:选项|答案|选项内容|选项文本)?\s*([A-Ha-h])\s*(?:选项)?\s*$")
_OPT_INLINE = re.compile(r"(?:^|\s)([A-Ha-h])\s*[.、．)）]\s*")

_Q_START = re.compile(r"^\s*(?:第\s*)?(\d{1,4})\s*[.、．)）:：]\s*(?!\d)(.*)$")
_OPT_LINE = re.compile(r"^\s*([A-Ha-h])\s*[.、．)）:：]\s*(.+)$")
_ANS_LINE = re.compile(r"^\s*(?:参考)?(?:正确)?答案\s*[:：]?\s*(.*)$")
_ANA_LINE = re.compile(r"^\s*(?:答案)?解析\s*[:：]?\s*(.*)$")
_TYPE_LINE = re.compile(r"^\s*[\[【(（]?\s*(单选|多选|判断|填空)题?\s*[\]】)）]?\s*$")
_PAGE_NOISE = re.compile(r"^\s*(?:第\s*\d+\s*页|\d+\s*/\s*\d+|-?\s*\d+\s*-?)\s*$")
# PDF 抽出来的文字常常没有换行，靠这些标记重新切开
_SPLIT_BEFORE = re.compile(
    r"(?=(?<![A-Za-z0-9])[A-H]\s*[.、．)）]\s*)"
    r"|(?=(?:参考)?(?:正确)?答案\s*[:：])"
    r"|(?=(?:答案)?解析\s*[:：])"
)
# 章节标题：「一、选择题」「第二部分 判断题」
_SECTION = re.compile(r"^\s*(?:[一二三四五六七八九十]+\s*[、.．]|第\s*[一二三四五六七八九十百\d]+\s*[部分章节])\s*\S{0,20}$")
_SECTION_WORDS = {"选择题", "单选题", "多选题", "判断题", "填空题", "一、选择题",
                  "二、多选题", "三、判断题", "四、填空题"}


_LABEL_ONLY = re.compile(r"^\s*[A-Ha-h]\s*[.、．)）]\s*$")
_ANS_ONLY = re.compile(r"^\s*(?:参考)?(?:正确)?答案\s*[:：]?\s*$")


def _merge_fragments(lines):
    """PDF/Word 抽出来的文字常把「A.」和选项内容拆成两行，这里拼回去。"""
    out = []
    i = 0
    total = len(lines)
    while i < total:
        line = _text(lines[i])
        nxt = _text(lines[i + 1]) if i + 1 < total else ""
        if line and nxt and _LABEL_ONLY.match(line) and not _LABEL_ONLY.match(nxt) \
                and not _ANS_ONLY.match(nxt) and not _Q_START.match(nxt):
            out.append(f"{line} {nxt}")
            i += 2
            continue
        if line and nxt and _ANS_ONLY.match(line) and not _ANS_ONLY.match(nxt):
            out.append(f"答案：{nxt}")
            i += 2
            continue
        out.append(line)
        i += 1
    return out


def _segment(line):
    """把「…？A. 甲 B. 乙 答案：A」这种一整行拆成多行。"""
    parts = [x for x in _SPLIT_BEFORE.split(line) if x and x.strip()]
    return parts or [line]

_TRUE_WORDS = {"对", "正确", "是", "√", "✓", "t", "true", "yes", "y", "1"}
_FALSE_WORDS = {"错", "错误", "否", "×", "✗", "x", "f", "false", "no", "n", "0"}

_TYPE_CN = {"single": "单选", "multiple": "多选", "judge": "判断", "blank": "填空"}


# ======================================================================
# 数据结构
# ======================================================================
@dataclass
class ParsedItem:
    """一道解析出来的题（raw 就是 bank 的 JSON 结构）。"""

    raw: dict
    row: int = 0
    status: str = "ok"          # ok / warn / error
    note: str = ""

    @property
    def type(self) -> str:
        return self.raw.get("type", "single")

    @property
    def type_label(self) -> str:
        return _TYPE_CN.get(self.type, self.type)

    @property
    def title(self) -> str:
        return self.raw.get("title", "")

    @property
    def answer_text(self) -> str:
        ans = self.raw.get("answer") or []
        if self.type == "blank":
            return " / ".join(ans) if ans else "—"
        return "".join(ans) if ans else "—"


@dataclass
class ParseResult:
    kind: str = ""
    source: str = ""
    sheet: str = ""
    items: list = field(default_factory=list)
    messages: list = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def ok_count(self) -> int:
        return sum(1 for it in self.items if it.status == "ok")

    @property
    def warn_count(self) -> int:
        return sum(1 for it in self.items if it.status == "warn")

    @property
    def error_count(self) -> int:
        return sum(1 for it in self.items if it.status == "error")

    def by_type(self) -> dict:
        out = {}
        for it in self.items:
            out[it.type] = out.get(it.type, 0) + 1
        return out

    def payload(self, name: str = "") -> dict:
        """转成 star-bank v1 的完整 JSON（可直接喂给 bank.validate）。"""
        items = [it.raw for it in self.items if it.status != "error"]
        return {
            "schema": SCHEMA,
            "schema_version": SCHEMA_VERSION,
            "name": name or (Path(self.source).stem if self.source else "导入的题库"),
            "description": f"由 {self.kind.upper()} 转换 · 共 {len(items)} 题",
            "questions": items,
        }


# ======================================================================
# 小工具
# ======================================================================
def _text(value) -> str:
    if value is None:
        return ""
    s = str(value)
    s = s.replace("\u00a0", " ").replace("\u3000", " ")
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def _cell(value) -> str:
    """Excel 单元格取值：数字去掉多余的 .0。"""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return _text(value)


def _norm_answer(raw, options, qtype):
    """把「A / ABD / A、B、D / 对 / √」统一成答案数组。"""
    raw = _text(raw)
    if not raw:
        return [], "答案为空"

    if qtype == "judge":
        token = raw.strip().lower().replace(" ", "")

        def _judge_of(text):
            """把各种写法归到 对 / 错；认不出来返回空串。"""
            t = _text(text).lower().replace(" ", "")
            if t in _FALSE_WORDS:
                return "错"
            if t in _TRUE_WORDS:
                return "对"
            if "不" in t:                      # 不正确 / 不对 / 不是
                return "错"
            if "正确" in t or "对" in t:
                return "对"
            if "错误" in t or "错" in t:
                return "错"
            return ""

        # 判断题写成「答案：A」、选项是「对/错」的题库很常见，按选项内容翻一次
        if len(token) == 1 and "a" <= token <= "h" and options:
            labels = [o["label"].upper() for o in options]
            if token.upper() in labels:
                hit = _judge_of(options[labels.index(token.upper())]["text"])
                if hit:
                    return [hit], ""
        hit = _judge_of(raw)
        if hit:
            return [hit], ""
        return [], f'判断题答案「{raw}」认不出来'

    if qtype == "blank":
        parts = [p for p in re.split(r"[|｜;；\n]+", raw) if p.strip()]
        if len(parts) <= 1:
            parts = [p for p in re.split(r"[,，、/]+", raw) if p.strip()]
        return [p.strip() for p in parts if p.strip()], ""

    labels = [o["label"] for o in options]
    letters = [c for c in raw.upper() if "A" <= c <= "H"]
    if len(letters) <= 1 and len(raw) > 1:
        # 形如「选项A」「A.」这种情况
        letters = [c for c in re.findall(r"[A-H]", raw.upper())]
    letters = [c for c in dict.fromkeys(letters)]
    if not letters:
        return [], f'答案「{raw}」里找不到选项字母'
    missing = [c for c in letters if labels and c not in labels]
    if missing:
        return letters, f"答案 {''.join(missing)} 不在选项里"
    return letters, ""


def _infer_type(options, answer_letters, hint, title=""):
    """有题型列就用；没有就按「选项 + 答案字母个数」反推。"""
    if hint in _TYPE_CN:
        return hint, ""
    hint_key = _text(hint)
    if hint_key:
        for key, label in _TYPE_CN.items():
            if hint_key.startswith(label) or hint_key == key:
                return key, ""
    if not options:
        return ("blank" if answer_letters else "judge"), ""
    texts = {o["text"] for o in options}
    if len(options) <= 2 and texts & {"对", "错"}:
        return "judge", ""
    if texts <= {"对", "错", "正确", "错误", "是", "否", "√", "×"} and texts:
        return "judge", ""
    if len(answer_letters) > 1:
        return "multiple", ""
    if not answer_letters:
        return "single", "没有答案，已按单选题处理"
    return "single", ""


def _build_question(title, options, answer_raw, analysis, type_hint, row):
    title = _text(title)
    if not title:
        return None
    opts = [o for o in options if o["text"]]
    item = ParsedItem(raw={}, row=row)

    letters = re.findall(r"[A-H]", _text(answer_raw).upper())
    letters = [c for c in dict.fromkeys(letters)]
    qtype, type_note = _infer_type(opts, letters, type_hint, title)
    if qtype == "judge" and not opts:
        opts = [{"label": "A", "text": "对"}, {"label": "B", "text": "错"}]
    answer, ans_note = _norm_answer(answer_raw, opts, qtype)
    # 答案形态可能反过来修正题型（比如没填题型但答案有多个字母）
    if not _text(type_hint) and len(answer) > 1 and qtype == "single":
        qtype = "multiple"

    notes = [n for n in (type_note, ans_note) if n]
    item.raw = {
        "type": qtype,
        "title": title,
        "options": [{"label": o["label"], "text": o["text"]} for o in opts],
        "answer": answer,
        "analysis": _text(analysis),
    }
    if not answer:
        item.status = "error"
        item.note = notes[0] if notes else "答案缺失"
    elif ans_note or type_note:
        item.status = "warn"
        item.note = "；".join(notes)
    else:
        item.status = "ok"
    # 选择题选项不足
    if qtype in ("single", "multiple") and len(opts) < 2:
        item.status = "error"
        item.note = f"只有 {len(opts)} 个选项"
    return item


# ======================================================================
# 表格类：Excel / CSV
# ======================================================================
def _detect_header(rows):
    """找表头行：前 6 行里同时出现「题干类」和「答案」关键词的那行。"""
    limit = min(len(rows), 6)
    for idx in range(limit):
        cells = [_text(c).lower() for c in rows[idx]]
        hit_title = any(any(k in c for k in key) for key in
                        (_HEAD_KEYS[0][1],) for c in cells if c)
        hit_answer = any(any(k in c for k in _HEAD_KEYS[1][1]) for c in cells if c)
        if hit_title and hit_answer:
            return idx
        if hit_title:
            return idx
    return -1


def _map_columns(header):
    """表头 → {字段: 列号}。识别不出来就返回空，交给兜底顺序。"""
    mapping = {}
    for col, cell in enumerate(header):
        key = _text(cell)
        if not key:
            continue
        low = key.lower()
        if "title" not in mapping and any(k in key for k in _HEAD_KEYS[0][1]):
            mapping["title"] = col
            continue
        if "answer" not in mapping and any(k in key for k in _HEAD_KEYS[1][1]):
            mapping["answer"] = col
            continue
        if "analysis" not in mapping and any(k in key for k in _HEAD_KEYS[2][1]):
            mapping["analysis"] = col
            continue
        if "type" not in mapping and any(k in key for k in _HEAD_KEYS[3][1]):
            mapping["type"] = col
            continue
        m = _OPT_HEAD.match(low)
        if m:
            mapping.setdefault("options", {})[m.group(1).upper()] = col
    return mapping


def _default_mapping(width):
    """没有表头时的兜底：题干 | A | B | C | D | 答案 | 解析。"""
    mapping = {"title": 0, "answer": min(5, width - 1)}
    opts = {}
    for i, label in enumerate(("A", "B", "C", "D", "E", "F")):
        col = 1 + i
        if col < width - 1:
            opts[label] = col
    if opts:
        mapping["options"] = opts
    if width >= 7:
        mapping["analysis"] = 6
    return mapping


def _rows_to_items(rows, mapping, startRow):
    items = []
    opt_map = mapping.get("options") or {}
    for offset, row in enumerate(rows):
        def take(key):
            col = mapping.get(key)
            if col is None or col >= len(row):
                return ""
            return row[col]

        options = []
        for label in sorted(opt_map):
            col = opt_map[label]
            if col < len(row):
                text = row[col]
                if text:
                    options.append({"label": label, "text": text})

        item = _build_question(
            take("title"), options, take("answer"), take("analysis"),
            take("type"), startRow + offset,
        )
        if item is not None:
            items.append(item)
    return items


def parse_xlsx(path):
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    result = ParseResult(kind="xlsx", source=str(path))
    best = None
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            rows.append([_cell(v) for v in row])
        rows = [r for r in rows if any(c for c in r)]
        if len(rows) < 2:
            continue
        head = _detect_header(rows)
        if head >= 0:
            mapping = _map_columns(rows[head])
            body = rows[head + 1:]
            start = head + 2
        else:
            mapping = _default_mapping(len(rows[0]))
            body = rows
            start = 1
        items = _rows_to_items(body, mapping, start)
        if best is None or len(items) > len(best[0]):
            best = (items, ws.title, head)
    wb.close()

    if best is None:
        result.messages.append("这个工作簿里没读到有效数据")
        return result
    items, title, head = best
    result.items = items
    result.sheet = title
    if head < 0:
        result.messages.append("没找到表头，已按「题干 / A~D / 答案 / 解析」的列顺序读取，可在映射里改")
    return result


def parse_csv(path):
    result = ParseResult(kind="csv", source=str(path))
    rows = []
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            with open(path, newline="", encoding=enc) as fh:
                rows = [[_text(c) for c in row] for row in csv.reader(fh)]
            break
        except UnicodeDecodeError:
            continue
    rows = [r for r in rows if any(r)]
    if len(rows) < 2:
        result.messages.append("CSV 里没读到有效数据")
        return result
    head = _detect_header(rows)
    if head >= 0:
        mapping = _map_columns(rows[head])
        result.items = _rows_to_items(rows[head + 1:], mapping, head + 2)
    else:
        mapping = _default_mapping(len(rows[0]))
        result.items = _rows_to_items(rows, mapping, 1)
        result.messages.append("没找到表头，已按默认列顺序读取")
    return result


# ======================================================================
# 文本类：Word / PDF
# ======================================================================
def _split_inline_options(text):
    """把「A. 甲  B. 乙  C. 丙」这种一行多个选项拆开。"""
    marks = list(_OPT_INLINE.finditer(text))
    if len(marks) < 2:
        return None
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end].strip(" \t、，,;；")
        if body:
            out.append({"label": m.group(1).upper(), "text": body})
    return out or None


def _lines_to_items(lines, blank_separates=False):
    """文本块 → 题目。认「1. 题干 / A. 选项 / 答案：A / 解析：…」这套模式。

    ``blank_separates``：整行空白就当成一道题的分隔（纯文本里很常见），
    只在“这一题已经看出答案或选项”时才断开，避免把题干的空行误判成新题。
    """
    items = []
    cur = None

    def flush():
        nonlocal cur
        if cur is None:
            return
        item = _build_question(
            cur["title"], cur["options"], cur["answer"], cur["analysis"],
            cur["type"], cur["row"],
        )
        if item is not None:
            items.append(item)
        cur = None

    expanded = []
    for lineno, raw_line in enumerate(lines, start=1):
        for piece in _segment(_text(raw_line)):
            expanded.append((lineno, piece))

    for lineno, raw_line in expanded:
        line = _text(raw_line)
        if not line or _PAGE_NOISE.match(line):
            if blank_separates and cur is not None and (cur["answer"] or cur["options"]):
                flush()
            continue
        if _SECTION.match(line):
            flush()
            continue

        m = _Q_START.match(line)
        if m and not _OPT_LINE.match(line):
            head_text = _text(m.group(2))
            if head_text in _SECTION_WORDS or _TYPE_LINE.match(head_text):
                flush()
                continue
            flush()
            cur = {"title": m.group(2), "options": [], "answer": "",
                   "analysis": "", "type": "", "row": lineno}
            continue

        if cur is None:
            # 没有题号的第一段，也当题干收着
            cur = {"title": line, "options": [], "answer": "",
                   "analysis": "", "type": "", "row": lineno}
            continue

        m = _TYPE_LINE.match(line)
        if m:
            cur["type"] = m.group(1)
            continue

        m = _ANA_LINE.match(line)
        if m:
            cur["analysis"] = (cur["analysis"] + " " + m.group(1)).strip()
            continue

        m = _ANS_LINE.match(line)
        if m:
            cur["answer"] = m.group(1)
            continue

        inline = _split_inline_options(line)
        if inline:
            cur["options"].extend(inline)
            continue

        m = _OPT_LINE.match(line)
        if m:
            cur["options"].append({"label": m.group(1).upper(), "text": m.group(2)})
            continue

        # 续行：没有选项就当题干续写，有选项就当上一个选项续写
        if cur["options"]:
            cur["options"][-1]["text"] += line
        else:
            cur["title"] += line
    flush()
    return items


def parse_docx(path):
    import docx

    result = ParseResult(kind="docx", source=str(path))
    doc = docx.Document(str(path))

    # 1) 优先按表格读（每行一题）
    table_items = []
    for table in doc.tables:
        rows = [[_text(c.text) for c in row.cells] for row in table.rows]
        rows = [r for r in rows if any(r)]
        if len(rows) < 2:
            continue
        head = _detect_header(rows)
        if head >= 0:
            mapping = _map_columns(rows[head])
            table_items.extend(_rows_to_items(rows[head + 1:], mapping, head + 2))
        else:
            mapping = _default_mapping(len(rows[0]))
            table_items.extend(_rows_to_items(rows, mapping, 1))

    if table_items:
        result.items = table_items
        result.messages.append("按 Word 表格解析")
        return result

    # 2) 没有表格就按文本块读
    lines = _merge_fragments([p.text for p in doc.paragraphs])
    result.items = _lines_to_items(lines)
    result.messages.append("按文本块解析（题号 + 选项 + 答案）")
    return result


def parse_pdf(path):
    from pypdf import PdfReader

    result = ParseResult(kind="pdf", source=str(path))
    reader = PdfReader(str(path))
    lines = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            continue
        lines.extend(text.splitlines())
    if not any(_text(l) for l in lines):
        result.messages.append("这份 PDF 里没有可提取的文字，可能是扫描件")
        return result
    result.items = _lines_to_items(_merge_fragments(lines))
    result.messages.append("PDF 没有结构，靠题号/选项/答案的模式匹配，请务必逐条核对")
    return result


# ======================================================================
# 纯文本：TXT / MD
# ======================================================================
# 模版里的说明行用 # 或 // 开头，解析时直接跳过
_COMMENT_LINE = re.compile(r"^\s*(?:#\s|#$|//)")


def _decode_text(path):
    """按 BOM / 常见编码把文本文件读成行列表，尽量不挑编码。"""
    data = Path(path).read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encodings = ["utf-16"]
    elif data[:3] == b"\xef\xbb\xbf":
        encodings = ["utf-8-sig"]
    else:
        encodings = ["utf-8", "gbk", "big5"]
    for enc in encodings:
        try:
            return data.decode(enc).splitlines(), enc
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").splitlines(), "utf-8(有乱码)"


def parse_txt(path):
    result = ParseResult(kind="txt", source=str(path))
    lines, enc = _decode_text(path)
    if not any(_text(l) for l in lines):
        result.messages.append("这个文本文件是空的")
        return result

    body = [l for l in lines if not _COMMENT_LINE.match(l)]
    result.items = _lines_to_items(_merge_fragments(body), blank_separates=True)
    if not result.items:
        result.messages.append(
            "没认出题目。文本请按「1. 题干 / A. 选项 / 答案：A」排版，"
            "题与题之间空一行")
        return result
    result.messages.append(f"按纯文本解析（{enc} · 题号 + 选项 + 答案），请逐条核对")
    return result


def make_template_txt() -> str:
    """给「下载 TXT 模版」用：说明 + 三道示例题。"""
    return (
        "# Star 题库 · 纯文本模版\n"
        "# 以 # 或 // 开头的行是说明，不会导入；删掉也不会影响解析。\n"
        "# 一题一块，块与块之间空一行。题号可写 1. / 1、/ 1)；选项写 A. A、 A)；\n"
        "# 答案写 答案：A（多选写 答案：ABD，判断写 答案：对 或 答案：错）；\n"
        "# 解析写 解析：……（可以省略）；没有选项、只有一两个字的答案会按判断题处理。\n"
        "\n"
        "1. 以下哪一项是 ModelArts 中可以做的任务？\n"
        "A. 模型部署\n"
        "B. 模型管理\n"
        "C. 模型训练\n"
        "D. 以上都可以\n"
        "答案：D\n"
        "解析：ModelArts 覆盖训练、部署、管理的全流程\n"
        "\n"
        "2. 关于盘古大模型的说法正确的是\n"
        "A. 支持中文\n"
        "B. 只能做文本\n"
        "C. 不能微调\n"
        "D. 仅限内部使用\n"
        "答案：AB\n"
        "解析：盘古支持中文，也确实能做文本以外的多模态\n"
        "\n"
        "3. TensorFlow2.0 中 PIL 模块用来对图像进行操作\n"
        "A. 对\n"
        "B. 错\n"
        "答案：A\n"
        "解析：PIL 就是 Python 的图像处理库\n"
    )


def write_template_txt(path):
    Path(path).write_text(make_template_txt(), encoding="utf-8-sig")
    return path


# ======================================================================
# 入口
# ======================================================================
def kind_of(path) -> str:
    return SUPPORTED_EXT.get(Path(path).suffix.lower(), "")


def parse(path) -> ParseResult:
    """按扩展名分派。不支持的格式返回带说明的空结果。"""
    p = Path(path)
    kind = kind_of(p)
    if not p.exists():
        res = ParseResult(kind=kind, source=str(p))
        res.messages.append("文件不存在")
        return res
    if kind == "xlsx":
        return parse_xlsx(p)
    if kind == "csv":
        return parse_csv(p)
    if kind == "docx":
        return parse_docx(p)
    if kind == "pdf":
        return parse_pdf(p)
    if kind == "txt":
        return parse_txt(p)
    res = ParseResult(kind="", source=str(p))
    res.messages.append(
        f"暂不支持 {p.suffix or '该'} 格式，请用 Excel / Word / PDF / TXT")
    return res


def make_template_rows():
    """给「下载模版」用：一张最小可用的表头 + 三行示例。"""
    return [
        ["题干", "选项A", "选项B", "选项C", "选项D", "答案", "解析", "题型"],
        ["以下哪一项是 ModelArts 中可以做的任务？",
         "模型部署", "模型管理", "模型训练", "以上都可以", "D",
         "ModelArts 覆盖训练、部署、管理的全流程", "单选"],
        ["关于盘古大模型的说法正确的是",
         "支持中文", "只能做文本", "不能微调", "仅限内部使用", "AB",
         "盘古支持中文，也确实能做文本以外的多模态", "多选"],
        ["TensorFlow2.0 中 PIL 模块用来对图像进行操作",
         "对", "错", "", "", "对", "", "判断"],
    ]


def write_template_xlsx(path):
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "题库模版"
    for row in make_template_rows():
        ws.append(row)
    for col, width in zip("ABCDEFGH", (42, 18, 18, 18, 18, 8, 36, 8)):
        ws.column_dimensions[col].width = width
    wb.save(str(path))
    return path
