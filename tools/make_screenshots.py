# -*- coding: utf-8 -*-
"""生成 docs/screenshots 下的界面截图（离屏渲染，不需要真实显示器）。

用法（仓库根目录）::

    python tools/make_screenshots.py

会临时起一个后端、导入一份演示题库、逐页截图，然后退出；
数据全部落在系统临时目录，不会在仓库里留下 banks/ 或 progress/。
"""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from PySide6.QtCore import QEventLoop, QTimer          # noqa: E402
from PySide6.QtWidgets import QApplication             # noqa: E402

import bank                                            # noqa: E402
import qt_app                                          # noqa: E402
import qt_ui                                           # noqa: E402
import ui_scale                                        # noqa: E402

OUT = ROOT / "docs" / "screenshots"
PAGES = ("home", "banks", "practice", "exam", "wrong", "settings")
WIDTH, HEIGHT = 1440, 960
_APP = None                      # QApplication 实例，必须在整个进程内存活

DEMO = [
    {"id": 1, "type": 1, "title": "ModelArts 中负责数据标注与预处理的服务是？",
     "image": "", "analysis": "数据标注服务提供人工与智能标注能力。",
     "options": [{"label": "A", "side": "L", "content": "数据管理"},
                 {"label": "B", "side": "L", "content": "自动学习"},
                 {"label": "C", "side": "L", "content": "ModelArts Studio"},
                 {"label": "D", "side": "L", "content": "AI Gallery"}],
     "answer": ["A"], "pairs": []},
    {"id": 2, "type": 1, "title": "下列哪项不属于昇腾 AI 处理器的特点？",
     "image": "", "analysis": "昇腾面向 AI 训练与推理，不提供通用桌面图形渲染。",
     "options": [{"label": "A", "side": "L", "content": "达芬奇架构"},
                 {"label": "B", "side": "L", "content": "支持混合精度"},
                 {"label": "C", "side": "L", "content": "内置光线追踪单元"},
                 {"label": "D", "side": "L", "content": "支持 MindSpore"}],
     "answer": ["C"], "pairs": []},
    {"id": 3, "type": 6, "title": "MindSpore 支持端、边、云全场景部署。",
     "image": "", "analysis": "",
     "options": [{"label": "A", "side": "L", "content": "正确"},
                 {"label": "B", "side": "L", "content": "错误"}],
     "answer": ["A"], "pairs": []},
    {"id": 4, "type": 6, "title": "华为云 EI 只提供图像类服务。", "image": "",
     "analysis": "EI 覆盖图像、语音、自然语言、知识图谱等多个方向。",
     "options": [{"label": "A", "side": "L", "content": "正确"},
                 {"label": "B", "side": "L", "content": "错误"}],
     "answer": ["B"], "pairs": []},
    {"id": 5, "type": 3, "title": "华为 AI 认证体系中，HCIA 的 I 代表 ____。", "image": "",
     "analysis": "HCIA = Huawei Certified ICT Associate。", "options": [],
     "answer": ["Associate"], "pairs": []},
    {"id": 6, "type": 2, "title": "以下哪些属于华为云 AI 服务？（多选）", "image": "",
     "analysis": "",
     "options": [{"label": "A", "side": "L", "content": "ModelArts"},
                 {"label": "B", "side": "L", "content": "HiLens"},
                 {"label": "C", "side": "L", "content": "CloudTable"},
                 {"label": "D", "side": "L", "content": "MindSpore"}],
     "answer": ["A", "B", "D"], "pairs": []},
]


def settle(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="star_shots_"))
    qt_app.EXE_DIR = tmp                       # 数据不落仓库
    qt_app.CONFIG["server"]["port"] = 0        # 交给 pick_free_port 选
    qt_app.CONFIG["ui"]["theme"] = "light"

    global _APP
    _APP = QApplication([])          # 必须存活到退出，否则 Qt 对象会被回收
    family = qt_app.load_app_fonts()
    port = qt_app.start_backend()
    qt_app.CONFIG["server"]["port"] = port
    print("font :", family, "| port:", port)

    payload = bank.to_payload("华为 AI 认证 · 演示题库", DEMO, "截图用的演示数据")
    src = tmp / "demo.json"
    src.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    qt_app.api_post("/api/banks/import",
                    {"path": str(src), "name": "华为 AI 认证 · 演示题库", "make_current": True})

    win = qt_ui.MainWindow()
    win.show()
    win._ratio_guard = True
    win.resize(WIDTH, HEIGHT)
    win._ratio_guard = False
    ui_scale.apply(win)
    settle(1200)

    OUT.mkdir(parents=True, exist_ok=True)
    for name in PAGES:
        win.nav_go(name)
        settle(900)
        path = OUT / f"{name}.png"
        ok = win.grab().save(str(path))
        print(f"  {name:9s} saved={ok}  {path.stat().st_size / 1024:6.1f} KB")

    print("done ->", OUT)


if __name__ == "__main__":
    main()
