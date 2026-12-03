# -*- coding: utf-8 -*-
"""无界面冒烟测试：直接起后端，跑通题库 / 进度 / AI 错误路径 / 文档解析。

跑法（仓库根目录）::

    python -m unittest discover -s tests -v

测试会在临时目录里建 banks/ 与 progress/，不会污染仓库。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import bank  # noqa: E402
import qt_app  # noqa: E402


SAMPLE = [
    {"id": 1, "type": 1, "title": "单选题干", "image": "", "analysis": "解析",
     "options": [{"label": "A", "side": "L", "content": "甲"},
                 {"label": "B", "side": "L", "content": "乙"}],
     "answer": ["A"], "pairs": []},
    {"id": 2, "type": 6, "title": "判断题干", "image": "", "analysis": "",
     "options": [{"label": "A", "side": "L", "content": "正确"},
                 {"label": "B", "side": "L", "content": "错误"}],
     "answer": ["A"], "pairs": []},
    {"id": 3, "type": 3, "title": "填空题干 ____", "image": "", "analysis": "",
     "options": [], "answer": ["答案"], "pairs": []},
]


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="star_test_")
        cls.data_dir = Path(cls.tmp.name)
        qt_app.EXE_DIR = cls.data_dir           # 数据落到临时目录
        cls.port = qt_app.start_backend()
        qt_app.CONFIG["server"]["port"] = cls.port
        cls.work = Path(tempfile.mkdtemp(prefix="star_files_"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # ---------- 基础 ----------
    def test_health(self):
        data = qt_app.api_get("/api/health")
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 0)
        self.assertIn("ui", data)

    # ---------- 题库全链路 ----------
    def test_bank_lifecycle(self):
        src = self.work / "bank.json"
        src.write_text(json.dumps(bank.to_payload("测试题库", SAMPLE, ""), ensure_ascii=False),
                       encoding="utf-8")

        preview = qt_app.api_post("/api/banks/preview", {"path": str(src)})
        self.assertTrue(preview["ok"])
        self.assertEqual(preview["report"]["valid"], 3)

        imported = qt_app.api_post("/api/banks/import",
                                   {"path": str(src), "name": "测试题库", "make_current": True})
        self.assertTrue(imported["ok"])
        bank_id = imported["bank"]["id"]

        listed = qt_app.api_get("/api/banks")
        self.assertEqual(listed["current"], bank_id)
        self.assertNotIn("samples", listed)

        questions = qt_app.api_get("/api/questions")
        self.assertEqual(sorted(q["type"] for q in questions), [1, 3, 6])

        renamed = qt_app.api_post("/api/banks/rename", {"id": bank_id, "name": "改名后"})
        self.assertTrue(renamed["ok"])
        self.assertIn("改名后", [b["name"] for b in qt_app.api_get("/api/banks")["banks"]])

        target = self.work / "exported.json"
        exported = qt_app.api_post("/api/banks/export", {"id": bank_id, "path": str(target)})
        self.assertTrue(exported["ok"])
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], bank.SCHEMA)
        self.assertEqual(len(payload["questions"]), 3)

        self.assertTrue(qt_app.api_post("/api/banks/delete", {"id": bank_id})["ok"])
        self.assertEqual(qt_app.api_get("/api/banks")["banks"], [])

    # ---------- 进度 ----------
    def test_progress_roundtrip(self):
        record = {"wrong": {"1": 2}, "fav": {"3": 1}, "log": {"2026-12-03": 5},
                  "daily": {}, "exams": [], "resume": {"index": 2}}
        self.assertTrue(qt_app.api_post("/api/progress", {"data": record})["ok"])
        got = qt_app.api_get("/api/progress")["data"]
        self.assertEqual(got["wrong"], {"1": 2})
        self.assertEqual(got["fav"], {"3": 1})
        self.assertEqual(got["resume"], {"index": 2})
        self.assertTrue(qt_app.api_post("/api/banks/clear-progress", {})["ok"])

    # ---------- AI 未配置时的错误路径 ----------
    def test_ai_unconfigured_returns_400(self):
        import urllib.error
        import urllib.request

        for path, body in (("/api/ai/exam", {"type": 1, "count": 2}),
                           ("/api/ai/explain?id=1", None)):
            url = f"http://127.0.0.1:{self.port}{path}"
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(url, data=data,
                                         headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=10)
            self.assertEqual(ctx.exception.code, 400)


class FormatTest(unittest.TestCase):
    def test_to_payload_schema(self):
        payload = bank.to_payload("x", SAMPLE, "d")
        self.assertEqual(payload["schema"], bank.SCHEMA)
        self.assertEqual(payload["schema_version"], bank.SCHEMA_VERSION)

    def test_legacy_schema_accepted(self):
        payload = bank.to_payload("旧题库", SAMPLE, "")
        payload["schema"] = bank.LEGACY_SCHEMAS[0]
        path = Path(tempfile.mkdtemp(prefix="star_legacy_")) / "legacy.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        questions, report = bank.load_file(str(path))
        self.assertEqual(len(questions), 3)
        self.assertEqual(report["errors"], [])
        self.assertTrue(any("旧格式标识" in w["message"] for w in report["warnings"]))

    def test_xlsx_parse(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("未安装 openpyxl")
        import doc2bank

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["题型", "题干", "选项A", "选项B", "答案", "解析"])
        ws.append(["单选题", "题干一", "甲", "乙", "A", "因为甲"])
        ws.append(["判断题", "题干二", "正确", "错误", "A", ""])
        path = Path(tempfile.mkdtemp(prefix="star_xlsx_")) / "t.xlsx"
        wb.save(path)

        result = doc2bank.parse(str(path))
        self.assertEqual(result.total, 2)
        self.assertEqual(result.ok_count, 2)
        self.assertEqual(len(result.payload("t")["questions"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
