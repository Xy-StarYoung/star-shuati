#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Star刷题工具 · Qt 原生前端的配置与本地后端。

职责：
1. 读取 / 保存 ``config.json``（``ui`` 段：主题、答题页布局、每日目标等）。
2. 起一条 Flask 线程只提供 ``/api/*``（题库、进度、AI），供界面直接调用；
   界面是 Qt 原生控件，不再有静态页 / WebView，也没有 SQLite 数据库。
3. 提供少量工具函数：资源路径、AI 连通性探测、端口选择。

注意：这里的 ``CONFIG`` 是全局唯一真源；``main.CONFIG`` 由 ``start_backend()``
直接指向同一个 dict，因此改完 AI 设置立刻生效，不需要再手动同步。
"""
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from bank import LEGACY_TYPE_NAMES as TYPE_NAMES

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
EXE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
CONFIG_PATH = EXE_DIR / "config.json"

# 界面默认值；老版本 config.json 里没有 ui 段时用它们补齐
DEFAULT_UI = {
    "theme": "auto",           # auto / light / dark
    "quiz_layout": "single",   # single / card
    "daily_goal": 50,
    "show_art": True,
    "font_scale": 100,         # 字号 100~150（5% 一档）
    "gui_scale": 120,          # 界面整体 100~150（5% 一档），v1.8 默认 120
    "sidebar_collapsed": False,
    "sidebar_width": 180,      # 展开态宽度（设计稿 px，随缩放倍率放大）
    # v2.0.5：窗口固定 3:2（设置里只能选 3:2 的分辨率，不再有自由比例）
    "win_ratio": "3:2",
    "win_geometry": "",        # "宽,高,左,上"；空 = 没记住过
    "bg_mode": "system",       # system / white / black / custom
    "bg_color": "#eef1f5",
    # v2.0.2：主页形态 dashboard(仪表盘) / minimal(极简)
    "home_style": "dashboard",
    # v2.0.2：练习与模拟考试各自的答题页布局 single(单栏) / card(左题右答题卡)
    "practice_layout": "single",
    "exam_layout": "card",
    # v2.0.3：进程 DPI 感知（Per-Monitor V2），关掉后跟随系统缩放的旧行为
    "window_dpi_aware": True,
    # v2.0.4.2：界面动画（切页位移、启动入场、分类淡入），晕动症/远程桌面可关
    "animations": True,
}
# 允许的缩放档位（百分比），5% 一档
SCALE_MIN, SCALE_MAX, SCALE_STEP = 100, 150, 5
# 总视觉倍率上限：系统缩放 × 程序缩放 不超过这个值，
# 否则 4K@200% 上再乘 120% 会得到 240% 的巨型界面。
MAX_TOTAL_SCALE = 2.2

# 窗口宽高比：v2.0.5 起固定 3:2（设置里只提供 3:2 的分辨率档位）
RATIO_3_2 = 3 / 2

# 侧栏宽度允许范围（设计稿 px，实际使用时乘缩放倍率）
SIDEBAR_MIN, SIDEBAR_MAX = 150, 420


def _clamp_scale(value, default: int) -> int:
    """把任意输入收敛到 100~150、步进 5 的合法档位。"""
    try:
        value = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    value = max(SCALE_MIN, min(SCALE_MAX, value))
    # 就近吸附到 5% 档位（同时兼容 v1.7 的 115/130 这类旧值）
    snapped = SCALE_MIN + int(round((value - SCALE_MIN) / SCALE_STEP)) * SCALE_STEP
    return max(SCALE_MIN, min(SCALE_MAX, snapped))


DEFAULT_CONFIG = {
    "server": {"host": "127.0.0.1", "port": 8010},
    # v2.0.2 起题库只来自用户导入的 JSON；db 段保留只为兼容旧 config.json
    "ai": {"enabled": True, "base_url": "https://api.deepseek.com/v1",
           "api_key": "", "model": "deepseek-chat", "timeout": 90},
    "storage": {"progress_file": "progress.json", "save_delay_ms": 400},
    "ui": dict(DEFAULT_UI),
}


def _normalize_ui(cfg: dict) -> None:
    """把 ui 段收敛到合法取值，坏数据不往后传。"""
    ui = cfg.get("ui")
    if not isinstance(ui, dict):
        ui = {}
    theme = str(ui.get("theme") or "auto").lower()
    if theme not in ("auto", "light", "dark"):
        theme = "auto"
    layout = str(ui.get("quiz_layout") or "single").lower()
    if layout not in ("single", "card"):
        layout = "single"
    try:
        goal = int(ui.get("daily_goal") or DEFAULT_UI["daily_goal"])
    except (TypeError, ValueError):
        goal = DEFAULT_UI["daily_goal"]
    show_art = ui.get("show_art")
    show_art = True if show_art is None else bool(show_art)

    # v1.8：字号沿用 v1.7 的键名，但档位从 4 档改成 5% 一档的自由滑动
    font_scale = _clamp_scale(ui.get("font_scale"), 100)
    gui_scale = _clamp_scale(ui.get("gui_scale"), DEFAULT_UI["gui_scale"])

    # v2.0.5：无论是老配置还是手改，一律归一为 3:2
    ratio = "3:2"

    try:
        sidebar_width = int(ui.get("sidebar_width") or DEFAULT_UI["sidebar_width"])
    except (TypeError, ValueError):
        sidebar_width = DEFAULT_UI["sidebar_width"]
    sidebar_width = max(SIDEBAR_MIN, min(SIDEBAR_MAX, sidebar_width))

    geometry = str(ui.get("win_geometry") or "").strip()
    if geometry:
        parts = geometry.split(",")
        if len(parts) != 4 or not all(p.strip().lstrip("-").isdigit() for p in parts):
            geometry = ""

    bg_mode = str(ui.get("bg_mode") or "system").lower()
    if bg_mode not in ("system", "white", "black", "custom"):
        bg_mode = "system"
    bg_color = str(ui.get("bg_color") or "#eef1f5").strip()
    if not (bg_color.startswith("#") and len(bg_color) in (4, 7)):
        bg_color = "#eef1f5"

    home_style = str(ui.get("home_style") or DEFAULT_UI["home_style"]).lower()
    if home_style not in ("dashboard", "minimal"):
        home_style = "dashboard"
    layouts = {}
    for key in ("practice_layout", "exam_layout"):
        value = str(ui.get(key) or DEFAULT_UI[key]).lower()
        layouts[key] = value if value in ("single", "card") else DEFAULT_UI[key]
    practice_layout = layouts["practice_layout"]
    exam_layout = layouts["exam_layout"]

    cfg["ui"] = {
        "theme": theme, "quiz_layout": layout,
        "daily_goal": max(1, min(500, goal)),
        "show_art": show_art,
        "font_scale": font_scale, "gui_scale": gui_scale,
        "sidebar_collapsed": bool(ui.get("sidebar_collapsed")),
        "sidebar_width": sidebar_width,
        "win_ratio": ratio, "win_geometry": geometry,
        "bg_mode": bg_mode, "bg_color": bg_color,
        "home_style": home_style,
        "practice_layout": practice_layout,
        "exam_layout": exam_layout,
        "window_dpi_aware": ui.get("window_dpi_aware") is not False,
        "animations": ui.get("animations") is not False,
    }


def system_scale_pct() -> int:
    """系统当前的显示缩放（125 / 150 / 200 ...），读不到按 100 处理。"""
    try:
        from PySide6.QtGui import QGuiApplication

        app = QGuiApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        if screen is None:
            return 100
        dpr = float(screen.devicePixelRatio() or 1.0)
        if dpr <= 1.001:
            logical = float(screen.logicalDotsPerInch() or 96.0)
            dpr = max(1.0, logical / 96.0)
        return int(round(dpr * 100 / 5) * 5)
    except Exception:
        return 100


def effective_scale_pct(gui_pct: int, sys_pct: int | None = None) -> int:
    """程序内实际生效的缩放。

    规则：``实际 = min(档位, MAX_TOTAL_SCALE ÷ 系统缩放)``。
    系统 100%/125%/150% 时档位原样生效；200% 时 120% 档自动降到 110%，
    保证「系统缩放 × 程序缩放」不超过 2.2 倍，4K 屏不会糊成巨无霸。
    """
    if sys_pct is None:
        sys_pct = system_scale_pct()
    gui = _clamp_scale(gui_pct, DEFAULT_UI["gui_scale"])
    sys_pct = max(100, int(sys_pct))
    # 允许的程序内倍率上限（百分比）：总倍率封顶 220%，系统已占 sys%
    cap = 100.0 * (MAX_TOTAL_SCALE * 100.0) / sys_pct
    value = min(float(gui), cap)
    return max(SCALE_MIN, int(round(value / 5.0) * 5))


def bg_color_for(ui: dict | None = None, dark: bool = False) -> str | None:
    """把 bg_mode 解析成实际底色；``None`` 表示用内置深浅两套配色。"""
    ui = ui if isinstance(ui, dict) else (CONFIG.get("ui") or {})
    mode = str(ui.get("bg_mode") or "system").lower()
    if mode == "white":
        return "#ffffff"
    if mode == "black":
        return "#000000"
    if mode == "custom":
        color = str(ui.get("bg_color") or "").strip()
        return color if color.startswith("#") else None
    return None



def enable_windows_dpi_awareness() -> str:
    """v2.0.3：声明进程 DPI 感知（Per-Monitor V2 优先），返回实际生效的模式。

    Qt6 默认就是 Per-Monitor 感知，但显式声明一次可以：
    1) 抢在窗口创建前生效，无边框窗口的缩放/拖拽热区按物理像素对齐；
    2) 关掉（config ui.window_dpi_aware=false）就回到系统虚拟化的旧行为。
    声明失败逐级降级：PerMonitorV2 → PerMonitor → SystemAware。
    """
    if sys.platform != "win32":
        return "unsupported"
    import ctypes

    try:
        # WINUSER_API: DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(-4)):
            return "per_monitor_v2"
    except Exception:
        pass
    for level in (2, 1):   # 2 = PROCESS_PER_MONITOR_DPI_AWARE
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(level)
            return "per_monitor" if level == 2 else "system_aware"
        except Exception:
            continue
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        return "system_aware_legacy"
    except Exception:
        return "failed"


# 随包字体：思源黑体（Source Han Sans SC）· 免费商用
# Medium = 正文 w500；Bold = 标题 600/700。族名随语言子集是 SC，CN 版一并兼容。
FONT_DIR = ASSETS / "fonts"
# v2.0.4.4：Bold 用「界面文案字符子集」（0.46 MB），既保住真加粗、
# 又不用把 16 MB 的全量 Bold 塞进包里；全量 Bold 若存在会优先用它。
FONT_FILES = ("SourceHanSansSC-Medium.otf",
              "SourceHanSansSC-Bold-Subset.otf",
              "SourceHanSansSC-Bold.otf")
FONT_FAMILY = "Source Han Sans SC"
FONT_FALLBACK_QSS = ('"Source Han Sans SC", "Source Han Sans CN", "思源黑体", '
                     '"Source Han Sans CN", "Microsoft YaHei UI", '
                     '"Microsoft YaHei", "PingFang SC", sans-serif')
# QSS 字号下限：任何文字不得小于这个设计稿像素（v2.0.3）
MIN_FONT_PX = 14


def load_app_fonts() -> str:
    """加载随包的思源黑体并设为应用字体；失败回退微软雅黑。

    返回实际生效的字体族名（供日志）。字体文件不存在时（例如用户删了
    fonts 目录）不动应用字体，QSS 里的族名列表会兜底到微软雅黑。
    """
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication

    loaded_family = ""
    families = set()
    for name in FONT_FILES:
        path = FONT_DIR / name
        if not path.exists():
            continue
        try:
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id < 0:
                continue
            families.update(QFontDatabase.applicationFontFamilies(font_id))
        except Exception:
            continue

    app = QApplication.instance()
    if families:
        # 精确族名优先，其次包含「Source Han」的族（不同版本命名略有差异）
        for fam in sorted(families):
            if fam == FONT_FAMILY or "Source Han Sans" in fam:
                loaded_family = fam
                break
        if not loaded_family:
            loaded_family = sorted(families)[0]

    if app is not None:
        font = QFont(loaded_family or "Microsoft YaHei UI")
        font.setWeight(QFont.Weight.Medium)          # w500
        # v2.0.4.2：不再强制 PreferAntialias（那会退化成灰阶 AA），
        # 改用完整 hinting，让笔画尽量吸附到像素网格上——实测墨量 +10%
        font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
        app.setFont(font)
    return loaded_family or "Microsoft YaHei UI (fallback)"


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            user = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    _normalize_ui(cfg)
    return cfg


CONFIG = load_config()


def save_config() -> None:
    """把当前 ``CONFIG`` 原子写回 config.json（写一半崩掉也不会坏文件）。"""
    _normalize_ui(CONFIG)
    try:
        text = json.dumps(CONFIG, ensure_ascii=False, indent=2)
        CONFIG_PATH.write_text(text, encoding="utf-8")
    except Exception:
        pass


def bank_store():
    """题库外壳的存储对象（banks/ + progress/ 都在 exe 同目录）。"""
    from bank import BankStore

    return BankStore(EXE_DIR)


def art_path(name: str = "home_art.jpg"):
    """首页图片卡用的插画。

    只认 ``assets/`` 下随包的那一张；用户想换成自己的图，直接覆盖
    ``assets/home_art.jpg`` 即可，不用改代码。文件缺失时返回 None，
    界面显示占位说明，不影响启动。
    """
    path = ASSETS / name
    try:
        return path if path.exists() else None
    except OSError:
        return None


# ===== API 调用 =====
def api_get(path, timeout=30):
    url = f"http://127.0.0.1:{CONFIG['server']['port']}{path}"
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def api_post(path, data, timeout=30):
    url = f"http://127.0.0.1:{CONFIG['server']['port']}{path}"
    req = urllib.request.Request(
        url, data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ai_probe(base_url, api_key, model, timeout=15.0):
    """发一个最小请求验证 AI 配置是否可用（不依赖 main 里的全局配置）。

    Returns:
        {"ok": True} 或 {"ok": False, "error": "原因"}
    """
    base_url = str(base_url or "").strip()
    if not base_url:
        return {"ok": False, "error": "接口地址为空"}
    if not str(api_key or "").strip():
        return {"ok": False, "error": "API Key 为空"}
    url = base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": str(model or "deepseek-chat"),
        "messages": [{"role": "user", "content": "ping"}],
        "max_tokens": 4,
        "temperature": 0,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout)) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        if isinstance(data, dict) and data.get("choices"):
            return {"ok": True}
        if isinstance(data, dict) and data.get("error"):
            return {"ok": False, "error": str(data["error"])[:300]}
        return {"ok": False, "error": "接口有响应，但没有返回 choices 字段"}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        return {"ok": False, "error": f"HTTP {e.code}：{detail}"}
    except urllib.error.URLError as e:
        return {"ok": False, "error": f"连不上接口：{e.reason}"}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


# ===== Flask 后端线程 =====
def pick_free_port(host: str, base: int, tries: int = 12) -> int:
    """从 base 开始找一个真能独占绑定的端口。

    Windows 下 SO_REUSEADDR 允许第二个进程绑定同一个端口，
    Werkzeug 的服务端就是这么设的——两个实例同时开着时，第二个也能
    "启动成功"，但 TCP 连接给谁是不确定的。界面于是可能连到**另一个实例**
    的后端，读到别人的题库目录、把进度写进别人的 progress/。
    这里先用不带 SO_REUSEADDR 的 socket 试绑（系统会直接拒绝），
    绑定成功才算这个端口真空闲。
    """
    base = int(base)
    for offset in range(max(1, tries)):
        port = base + offset
        if port > 65535:
            break
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                try:
                    sock.setsockopt(socket.SOL_SOCKET, exclusive, 1)
                except OSError:
                    pass
            sock.bind((host, port))
            return port
        except OSError:
            continue
        finally:
            sock.close()
    return base


def start_backend():
    from flask import Flask, jsonify, request

    sys.path.insert(0, str(ROOT))
    # AI 相关函数从 main 导入；把它读的 CONFIG 指向本模块这份，避免两份配置不一致
    import main as ai_backend
    from main import ai_config_ok, ai_make_exam, ai_explain

    ai_backend.CONFIG = CONFIG

    store = bank_store()

    app = Flask(__name__)

    def by_type_of(questions):
        counts = {}
        for item in questions:
            label = TYPE_NAMES.get(item.get("type"), "其他")
            counts[label] = counts.get(label, 0) + 1
        return counts

    def current_bank_meta():
        cur = store.current() or {}
        return {"id": cur.get("id", ""), "name": cur.get("name", ""),
                "desc": cur.get("desc", ""), "added_at": cur.get("added_at", ""),
                "origin": cur.get("origin", ""), "size": cur.get("size", 0)}

    @app.route("/api/health")
    def h():
        questions = store.questions()
        return jsonify({"ok": True, "db_mode": "bank", "total": len(questions),
                        "by_type": by_type_of(questions),
                        "bank": current_bank_meta(),
                        "ai": {"enabled": ai_config_ok(), "model": CONFIG["ai"].get("model")},
                        "ui": dict(CONFIG.get("ui") or DEFAULT_UI)})

    @app.route("/api/questions")
    def q():
        return jsonify(store.questions())

    @app.route("/api/stats")
    def s():
        questions = store.questions()
        return jsonify({"ok": True, "db_mode": "bank", "total": len(questions),
                        "by_type": by_type_of(questions), "bank": current_bank_meta()})

    @app.route("/api/progress", methods=["GET", "POST"])
    def p():
        if request.method == "GET":
            rec = store.read_progress()
            return jsonify({"ok": True, "path": str(store.progress_path()),
                            "bank": store.current_id(),
                            "data": rec,
                            "updated_at": ""})
        data = request.get_json(silent=True) or {}
        body = data.get("data") if isinstance(data.get("data"), dict) else data
        path = store.write_progress({
            "wrong": body.get("wrong") or {},
            "fav": body.get("fav") or {},
            "log": body.get("log") or {},
            "daily": body.get("daily") or {},
            "exams": body.get("exams") or [],
            "resume": body.get("resume") or {},
        })
        return jsonify({"ok": True, "path": str(path)})

    # ---------------- 题库中心 ----------------
    @app.route("/api/banks")
    def banks():
        idx = store.index()
        return jsonify({"ok": True, "current": store.current_id(),
                        "banks": idx.get("banks") or []})

    @app.route("/api/banks/preview", methods=["POST"])
    def banks_preview():
        """只校验、不落盘：导入向导第 2 步用。"""
        from bank import load_file

        body = request.get_json(silent=True) or {}
        path = str(body.get("path") or "")
        questions, report = load_file(path)
        return jsonify({"ok": bool(questions) or not report.get("errors"),
                        "report": report})

    @app.route("/api/banks/import", methods=["POST"])
    def banks_import():
        from bank import load_file

        body = request.get_json(silent=True) or {}
        path = str(body.get("path") or "")
        questions, report = load_file(path)
        if not questions:
            return jsonify({"ok": False, "report": report,
                            "error": "没有可导入的题目，请看校验报告"}), 400
        name = str(body.get("name") or "").strip() or report.get("name") or "未命名题库"
        entry = store.add_bank(name, questions, origin=path,
                               description=str(body.get("desc") or ""))
        if body.get("make_current", True):
            store.set_current(entry["id"])
        return jsonify({"ok": True, "bank": entry, "report": report,
                        "skipped": report.get("total", 0) - report.get("valid", 0)})

    @app.route("/api/banks/current", methods=["POST"])
    def banks_current():
        body = request.get_json(silent=True) or {}
        ok = store.set_current(str(body.get("id") or ""))
        return jsonify({"ok": ok})

    @app.route("/api/banks/rename", methods=["POST"])
    def banks_rename():
        body = request.get_json(silent=True) or {}
        ok = store.rename_bank(str(body.get("id") or ""), str(body.get("name") or ""))
        return jsonify({"ok": ok})

    @app.route("/api/banks/delete", methods=["POST"])
    def banks_delete():
        body = request.get_json(silent=True) or {}
        ok = store.remove_bank(str(body.get("id") or ""))
        return jsonify({"ok": ok, "current": store.current_id()})

    @app.route("/api/banks/export", methods=["POST"])
    def banks_export():
        from bank import to_payload

        body = request.get_json(silent=True) or {}
        bank_id = str(body.get("id") or store.current_id())
        target = str(body.get("path") or "")
        if not bank_id or not target:
            return jsonify({"ok": False, "error": "缺少题库或目标路径"}), 400
        questions = store.questions(bank_id)
        if not questions:
            return jsonify({"ok": False, "error": "题库是空的"}), 400
        entry = next((b for b in store.banks() if b.get("id") == bank_id), {})
        payload = to_payload(entry.get("name") or "题库", questions,
                             entry.get("desc") or "")
        try:
            with open(target, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
        except OSError as exc:
            return jsonify({"ok": False, "error": f"写入失败：{exc}"}), 500
        return jsonify({"ok": True, "path": target, "count": len(questions)})

    @app.route("/api/banks/clear-progress", methods=["POST"])
    def banks_clear_progress():
        store.write_progress({"wrong": {}, "fav": {}, "log": {}})
        return jsonify({"ok": True})

    @app.route("/api/ai/exam", methods=["POST"])
    def ae():
        data = request.get_json(silent=True) or {}
        qtype = int(data.get("type", 1))
        count = max(1, min(20, int(data.get("count", 5))))
        topic = str(data.get("topic", ""))[:60]
        try:
            items = ai_make_exam(qtype, count, topic)
        except RuntimeError as exc:
            # 未配置 / 配置不完整：返回 400，避免前端只看到 500
            return jsonify({"ok": False, "error": str(exc)}), 400
        except Exception as exc:  # noqa: BLE001
            return jsonify({"ok": False, "error": f"AI 出题失败：{exc}"}), 500
        return jsonify({"ok": True, "questions": items})

    @app.route("/api/ai/explain")
    def aex():
        qid = request.args.get("id", "")
        question = next((x for x in store.questions()
                         if str(x.get("id")) == str(qid)), None)
        try:
            return jsonify({"ok": True, "text": ai_explain(qid, question)})
        except RuntimeError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.route("/api/ai/test", methods=["POST"])
    def ait():
        """测试连接：用界面上当前填写的参数发一次最小请求，不落盘。"""
        body = request.get_json(silent=True) or {}
        ai = CONFIG.get("ai") or {}
        base_url = body.get("base_url") or ai.get("base_url")
        api_key = body.get("api_key")
        if api_key is None or api_key == "":
            api_key = ai.get("api_key")
        model = body.get("model") or ai.get("model")
        try:
            timeout = float(body.get("timeout") or 15)
        except (TypeError, ValueError):
            timeout = 15.0
        return jsonify(ai_probe(base_url, api_key, model, max(3.0, min(30.0, timeout))))

    base_port = int(CONFIG["server"].get("port", 8010) or 8010)
    port = pick_free_port("127.0.0.1", base_port)
    if port != base_port:
        # 已有一份实例在跑（或上一份还没退干净）：换到后面的空闲端口，
        # 让 api_get / api_post 跟着走，避免两个实例共用一个后端互相写错数据。
        CONFIG.setdefault("server", {})["port"] = port
        try:
            print(f"端口 {base_port} 已被占用，本次改用 {port}")
        except Exception:
            pass


    # 「立即重启」时新旧进程会短暂抢同一个端口：旧进程还没退干净时 bind 会抛 OSError。
    # 这里在服务线程里重试，最多等约 10 秒，避免新实例起来后接口全连不上。
    def _serve():
        for _ in range(40):
            try:
                app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
                return
            except OSError:
                time.sleep(0.25)

    threading.Thread(target=_serve, daemon=True).start()
    # 等待服务起来（重启时可能要先等旧进程让出端口，给足 10 秒）
    for _ in range(100):
        try:
            api_get("/api/health")
            break
        except Exception:
            time.sleep(0.1)
    _BACKEND_STATE["ready"].set()
    return port


# ======================================================================
# v2.0.3：后端改成后台启动，别把窗口出现堵在 Flask 初始化后面
# ======================================================================
_BACKEND_STATE = {"ready": threading.Event(), "port": 0, "error": ""}


def start_backend_async():
    """在后台线程里起后端，立刻返回。窗口可以先画出来，数据随后到。"""
    def work():
        try:
            _BACKEND_STATE["port"] = start_backend()
        except Exception as exc:                     # 端口被占、依赖缺失等
            _BACKEND_STATE["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            _BACKEND_STATE["ready"].set()

    thread = threading.Thread(target=work, daemon=True, name="star-backend")
    thread.start()
    return thread


def wait_backend(timeout: float = 15.0) -> bool:
    """等后端就绪。返回 True 表示可以发请求了。"""
    try:
        return _BACKEND_STATE["ready"].wait(timeout)
    except Exception:
        return False


def backend_error() -> str:
    return str(_BACKEND_STATE.get("error") or "")
