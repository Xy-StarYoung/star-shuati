#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""题库外壳：star-bank v1 格式的解析、校验、导入与本地存储。

设计前提：**程序本身不含任何题目**。所有题目都来自用户导入的题库文件，
换题库不需要改程序。本模块只认格式，不认内容。

磁盘布局（都在 exe 同目录）::

    banks/index.json          题库索引 [{id,name,file,added_at,count,by_type,desc,origin}]
    banks/<id>.json           导入时落盘的规范化副本（v1 格式，可再次导出）
    progress/<id>.json        这本题库独占的错题 / 收藏 / 统计 / 考试成绩

进度的 key 是题目 id，两本题库的 id 必然重名，所以进度必须按题库隔离。
"""
import hashlib
import json
import re
import time
from pathlib import Path

SCHEMA = "star-bank"
SCHEMA_VERSION = 1
# 兼容 1.x 时期导出的题库（只改标识名，字段结构完全一致）
LEGACY_SCHEMAS = ("firefly-bank",)
ACCEPTED_SCHEMAS = (SCHEMA,) + LEGACY_SCHEMAS
MAX_BYTES = 20 * 1024 * 1024
MAX_TITLE_WARN = 500

# 对外：字符串枚举；对内：沿用旧版数字（UI 里大量 `type == 1` 的判断依赖它）
TYPE_LABELS = {"single": "单选", "multiple": "多选", "judge": "判断", "blank": "填空"}
TYPE_LEGACY = {"single": 1, "multiple": 2, "blank": 3, "judge": 6}
LEGACY_TYPE_NAMES = {1: "单选", 2: "多选", 3: "填空", 6: "判断"}

_TYPE_ALIASES = {
    "single": "single", "单选": "single", "单选题": "single", "1": "single",
    "multiple": "multiple", "multi": "multiple", "多选": "multiple",
    "多选题": "multiple", "2": "multiple",
    "blank": "blank", "fill": "blank", "填空": "blank", "填空题": "blank",
    "3": "blank",
    "judge": "judge", "tf": "judge", "判断": "judge", "判断题": "judge",
    "6": "judge",
}

# 判断题的两种写法都接受
_TRUE_WORDS = {"对", "正确", "是", "true", "t", "yes", "1", "A", "a"}
_FALSE_WORDS = {"错", "错误", "否", "false", "f", "no", "0", "B", "b"}


def _short_hash(text: str, size: int = 12) -> str:
    return hashlib.sha1(text.encode("utf-8", "replace")).hexdigest()[:size]


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return ""
    return str(value).strip()


def norm_type(value):
    """把各种写法的题型归一成 single / multiple / judge / blank，认不出返回 None。"""
    if isinstance(value, bool):
        return None
    key = str(value).strip().lower() if not isinstance(value, int) else str(value)
    return _TYPE_ALIASES.get(key)


def _parse_options(raw_options):
    """[{"label","text"}] 或 ["选项一","选项二"] 都接受，统一成 [{"label","content"}]。"""
    out = []
    if not isinstance(raw_options, list):
        return out
    for index, item in enumerate(raw_options):
        default_label = chr(ord("A") + index)
        if isinstance(item, dict):
            label = _text(item.get("label") or item.get("key") or default_label)
            content = _text(item.get("text") or item.get("content") or item.get("title"))
        else:
            label, content = default_label, _text(item)
        if content:
            out.append({"label": label, "content": content})
    return out


def _judge_options():
    return [{"label": "A", "content": "对"}, {"label": "B", "content": "错"}]


def _parse_answer(raw_answer, qtype, options):
    """返回 (答案 label 列表, 错误说明)。"""
    if raw_answer is None:
        return [], "缺少 answer"
    if qtype == "judge":
        words = raw_answer if isinstance(raw_answer, list) else [raw_answer]
        if not words:
            return [], "判断题缺少答案"
        word = str(words[0]).strip()
        low = word.lower()
        if word in _TRUE_WORDS or low in _TRUE_WORDS:
            return ["A"], ""
        if word in _FALSE_WORDS or low in _FALSE_WORDS:
            return ["B"], ""
        return [], f'判断题答案 "{word}" 不是 对/错'

    values = raw_answer if isinstance(raw_answer, list) else [raw_answer]
    values = [str(v).strip() for v in values if str(v).strip()]
    if not values:
        return [], "答案为空"
    if qtype == "blank":
        return values, ""

    labels = [o["label"] for o in options]
    upper = {lab.upper(): lab for lab in labels}
    picked, missing = [], []
    for value in values:
        hit = upper.get(value.upper())
        if hit is None and value in labels:
            hit = value
        if hit is None:
            missing.append(value)
        elif hit not in picked:
            picked.append(hit)
    if missing:
        return [], f'答案 {"/".join(missing)} 不在选项（{"".join(labels)}）里'
    if qtype == "single" and len(picked) != 1:
        return [], f"单选题答案必须是 1 项，当前 {len(picked)} 项"
    return picked, ""


def _fingerprint(title: str, options) -> str:
    parts = [title] + [f'{o["label"]}.{o["content"]}' for o in options]
    return _short_hash("|".join(parts), 16)


def validate(raw, source_name: str = ""):
    """校验一份题库数据（已 json.loads 的对象）。

    返回 ``(questions, report)``：questions 是规范化后的题目（内部结构，type 用旧数字），
    report 里带错误 / 警告清单，供导入向导展示。
    """
    report = {
        "ok": False, "source": source_name, "name": "", "total": 0,
        "valid": 0, "by_type": {},
        "errors": [], "warnings": [],
    }

    def err(index, field, message):
        if len(report["errors"]) < 30:
            report["errors"].append({"index": index, "field": field, "message": message})

    def warn(index, field, message):
        if len(report["warnings"]) < 30:
            report["warnings"].append({"index": index, "field": field, "message": message})

    # 裸数组：旧版导出的格式，包一层当题库
    if isinstance(raw, list):
        raw = {"questions": raw}
        warn(0, "schema", "文件是裸数组，已按题库处理（建议补上 schema 头）")
    if not isinstance(raw, dict):
        report["errors"].append({"index": 0, "field": "file", "message": "文件内容不是对象或数组"})
        return [], report

    schema = _text(raw.get("schema"))
    if schema and schema not in ACCEPTED_SCHEMAS:
        err(0, "schema", f'schema 为 "{schema}"，不是 {SCHEMA}')
    elif schema in LEGACY_SCHEMAS:
        warn(0, "schema",
             f'旧格式标识 "{schema}"，已按 {SCHEMA} 读取（下次导出会写成新标识）')
    version = raw.get("schema_version", raw.get("version"))
    try:
        version_int = int(version) if version is not None else SCHEMA_VERSION
    except (TypeError, ValueError):
        version_int = SCHEMA_VERSION
        warn(0, "schema_version", "schema_version 不是数字，按 1 处理")
    if version_int > SCHEMA_VERSION:
        err(0, "schema_version",
            f"该题库由更高版本生成（v{version_int}），请升级软件")
        return [], report
    if not schema:
        warn(0, "schema", f"缺少 schema 字段（应为 \"{SCHEMA}\"）")

    report["name"] = _text(raw.get("name")) or Path(source_name).stem
    questions_raw = raw.get("questions")
    if not isinstance(questions_raw, list):
        err(0, "questions", "缺少 questions 数组")
        return [], report
    report["total"] = len(questions_raw)
    if not questions_raw:
        err(0, "questions", "题库里一道题都没有")
        return [], report

    seen_ids, seen_fp = set(), {}
    out = []
    for i, item in enumerate(questions_raw, start=1):
        if not isinstance(item, dict):
            err(i, "item", "这一项不是对象")
            continue

        raw_type = item.get("type", item.get("qtype"))
        qtype = norm_type(raw_type)
        if qtype is None:
            err(i, "type", f'type 为 "{raw_type}"，不在支持范围（single/multiple/judge/blank）')
            continue

        title = _text(item.get("title") or item.get("stem") or item.get("question"))
        title = re.sub(r"<[^>]+>", "", title) if "<" in title else title
        if not title:
            err(i, "title", "题干为空")
            continue
        if len(title) > MAX_TITLE_WARN:
            warn(i, "title", f"题干 {len(title)} 字，超过建议的 {MAX_TITLE_WARN} 字")

        options = _judge_options() if qtype == "judge" else _parse_options(item.get("options"))
        if qtype in ("single", "multiple"):
            if len(options) < 2:
                err(i, "options", f"只有 {len(options)} 个选项，选择题至少 2 个")
                continue

        answer, why = _parse_answer(item.get("answer"), qtype, options)
        if why:
            err(i, "answer", why)
            continue

        # id：缺省用「题干+选项」哈希，同一份内容重复导入能继承进度
        qid = _text(item.get("id"))
        if not qid:
            qid = "q" + _fingerprint(title, options)
        if qid in seen_ids:
            err(i, "id", f"id 重复：{qid} 与前面的题相同")
            continue
        seen_ids.add(qid)

        fp = _fingerprint(title, options)
        if fp in seen_fp:
            warn(i, "title", f"与第 {seen_fp[fp]} 题的题干和选项完全相同，疑似重复")
        else:
            seen_fp[fp] = i

        analysis = _text(item.get("analysis") or item.get("explain"))
        if "<img" in analysis.lower():
            warn(i, "analysis", "解析里含外链图片，离线时不会显示")

        out.append({
            "id": qid,
            "type": TYPE_LEGACY[qtype],
            "title": title,
            "image": _text(item.get("image")),
            "analysis": analysis,
            "src": _text(item.get("src")) or report["name"],
            "options": [{"label": o["label"], "side": "L", "content": o["content"]}
                        for o in options],
            "answer": answer,
            "pairs": [],
            "_type": qtype,
            "_tags": [str(t) for t in (item.get("tags") or []) if str(t).strip()],
        })

    by_type = {}
    for q in out:
        label = TYPE_LABELS[q["_type"]]
        by_type[label] = by_type.get(label, 0) + 1

    report["valid"] = len(out)
    report["by_type"] = by_type
    report["ok"] = bool(out) and not report["errors"]
    return out, report


def load_file(path):
    """读文件 → (questions, report)。编码按 UTF-8（含 BOM）→ GB18030 兜底。"""
    path = Path(path)
    name = path.name
    if not path.exists():
        return [], {"ok": False, "source": name, "name": "", "total": 0, "valid": 0,
                    "by_type": {}, "warnings": [],
                    "errors": [{"index": 0, "field": "file", "message": "文件不存在"}]}
    size = path.stat().st_size
    if size > MAX_BYTES:
        return [], {"ok": False, "source": name, "name": "", "total": 0, "valid": 0,
                    "by_type": {}, "warnings": [],
                    "errors": [{"index": 0, "field": "file",
                                "message": f"文件 {size / 1048576:.1f} MB，超过 20 MB 上限"}]}
    raw_bytes = path.read_bytes()
    text = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = raw_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return [], {"ok": False, "source": name, "name": "", "total": 0, "valid": 0,
                    "by_type": {}, "warnings": [],
                    "errors": [{"index": 0, "field": "file",
                                "message": "文件编码无法识别（请存成 UTF-8）"}]}
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], {"ok": False, "source": name, "name": "", "total": 0, "valid": 0,
                    "by_type": {}, "warnings": [],
                    "errors": [{"index": 0, "field": "file",
                                "message": f"JSON 语法错误：第 {exc.lineno} 行第 {exc.colno} 列，{exc.msg}"}]}
    return validate(raw, name)


def to_payload(name, questions, description="", author=""):
    """把内部题目写回 star-bank v1（导出 / 落盘都用它，可 round-trip）。"""
    items = []
    for q in questions:
        qtype = q.get("_type") or next(
            (k for k, v in TYPE_LEGACY.items() if v == q.get("type")), "single")
        item = {"id": q["id"], "type": qtype, "title": q.get("title", "")}
        if qtype == "judge":
            item["answer"] = "对" if q.get("answer") and q["answer"][0] == "A" else "错"
        elif qtype == "blank":
            item["answer"] = list(q.get("answer") or [])
        else:
            item["options"] = [{"label": o["label"], "text": o["content"]}
                               for o in (q.get("options") or [])]
            item["answer"] = list(q.get("answer") or [])
        if q.get("analysis"):
            item["analysis"] = q["analysis"]
        if q.get("image"):
            item["image"] = q["image"]
        if q.get("_tags"):
            item["tags"] = q["_tags"]
        items.append(item)
    payload = {"schema": SCHEMA, "schema_version": SCHEMA_VERSION, "name": name}
    if description:
        payload["description"] = description
    if author:
        payload["author"] = author
    payload["questions"] = items
    return payload


class BankStore:
    """题库目录 + 当前题库 + 每库独立进度。"""

    def __init__(self, root):
        self.root = Path(root)
        self.dir = self.root / "banks"
        self.progress_dir = self.root / "progress"
        self.index_path = self.dir / "index.json"

    # ---------- 索引 ----------
    def _ensure_dirs(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.progress_dir.mkdir(parents=True, exist_ok=True)

    def index(self):
        if not self.index_path.exists():
            return {"current": "", "banks": []}
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except Exception:
            return {"current": "", "banks": []}
        if not isinstance(data, dict):
            return {"current": "", "banks": []}
        data.setdefault("banks", [])
        data.setdefault("current", "")
        return data

    def _save_index(self, data):
        self._ensure_dirs()
        self.index_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def banks(self):
        return list(self.index().get("banks") or [])

    def current_id(self):
        idx = self.index()
        cur = idx.get("current") or ""
        if cur and any(b.get("id") == cur for b in idx.get("banks") or []):
            return cur
        banks = idx.get("banks") or []
        return banks[0].get("id", "") if banks else ""

    def current(self):
        cur = self.current_id()
        return next((b for b in self.banks() if b.get("id") == cur), None)

    def set_current(self, bank_id):
        idx = self.index()
        if not any(b.get("id") == bank_id for b in idx.get("banks") or []):
            return False
        idx["current"] = bank_id
        self._save_index(idx)
        return True

    # ---------- 题目 ----------
    def _bank_path(self, bank_id):
        return self.dir / f"{bank_id}.json"

    def questions(self, bank_id=None):
        bank_id = bank_id or self.current_id()
        if not bank_id:
            return []
        path = self._bank_path(bank_id)
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []
        questions, _report = validate(raw, path.name)
        return questions

    def _write_bank(self, bank_id, name, questions, description=""):
        self._ensure_dirs()
        payload = to_payload(name, questions, description)
        self._bank_path(bank_id).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _unique_name(self, name):
        names = {b.get("name") for b in self.banks()}
        if name not in names:
            return name
        n = 2
        while f"{name} ({n})" in names:
            n += 1
        return f"{name} ({n})"

    def add_bank(self, name, questions, origin="", description=""):
        self._ensure_dirs()
        bank_id = "b" + _short_hash(f"{name}|{time.time()}", 10)
        name = self._unique_name(name or "未命名题库")
        self._write_bank(bank_id, name, questions, description)
        idx = self.index()
        by_type = {}
        for q in questions:
            qtype = q.get("_type") or next(
                (k for k, v in TYPE_LEGACY.items() if v == q.get("type")), "single")
            label = TYPE_LABELS.get(qtype, "其他")
            by_type[label] = by_type.get(label, 0) + 1
        entry = {
            "id": bank_id, "name": name, "file": f"{bank_id}.json",
            "added_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "count": len(questions), "by_type": by_type,
            "desc": description, "origin": origin,
            "size": self._bank_path(bank_id).stat().st_size,
        }
        idx.setdefault("banks", []).append(entry)
        if not idx.get("current"):
            idx["current"] = bank_id
        self._save_index(idx)
        return entry

    def remove_bank(self, bank_id):
        idx = self.index()
        banks = [b for b in idx.get("banks") or [] if b.get("id") != bank_id]
        if len(banks) == len(idx.get("banks") or []):
            return False
        idx["banks"] = banks
        if idx.get("current") == bank_id:
            idx["current"] = banks[0]["id"] if banks else ""
        self._save_index(idx)
        for path in (self._bank_path(bank_id), self.progress_path(bank_id)):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        return True

    def rename_bank(self, bank_id, name):
        name = _text(name)
        if not name:
            return False
        idx = self.index()
        hit = None
        for bank in idx.get("banks") or []:
            if bank.get("id") == bank_id:
                hit = bank
                break
        if hit is None:
            return False
        hit["name"] = self._unique_name(name) if name != hit.get("name") else name
        self._save_index(idx)
        # 同步写回题库文件里的 name，导出时才不会串名
        path = self._bank_path(bank_id)
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                raw["name"] = hit["name"]
                path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        return True

    # ---------- 进度（按题库隔离） ----------
    def progress_path(self, bank_id=None):
        bank_id = bank_id or self.current_id()
        if not bank_id:
            return self.root / "progress" / "_none.json"
        return self.progress_dir / f"{bank_id}.json"

    def read_progress(self, bank_id=None):
        path = self.progress_path(bank_id)
        empty = {"wrong": {}, "fav": {}, "log": {}, "daily": {}, "exams": [],
                 "resume": {}, "notes": {}}
        if not path.exists():
            return empty
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return empty
        data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
        if not isinstance(data, dict):
            return empty
        for key, default in empty.items():
            data.setdefault(key, default)
        return data

    def write_progress(self, data, bank_id=None):
        path = self.progress_path(bank_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 2, "bank": bank_id or self.current_id(),
                   "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "data": data}
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
