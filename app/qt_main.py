#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Star刷题工具 · 桌面版入口。

打包成 windowed 程序（console=False）后 sys.stdout / sys.stderr 会是 None，
任何 print 或日志输出都会抛 AttributeError 导致程序起不来，因此这里统一兜底：
把缺失的标准流重定向到 exe 同目录的日志文件，写不了文件就丢弃到 devnull。

主题由 config.json 的 ``ui.theme`` 决定（auto / light / dark），
这里先按配置铺一层全局样式，避免窗口出现前闪一下浅色再变深色。
"""
import json
import os
import sys
from pathlib import Path

# 默认使用 windows 平台插件；测试时可通过 QT_QPA_PLATFORM=offscreen 覆盖
os.environ.setdefault("QT_QPA_PLATFORM", "windows")

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402  (需先设平台变量再导入)

from qt_app import (ASSETS, CONFIG, enable_windows_dpi_awareness,  # noqa: E402
                    load_app_fonts, start_backend_async)
from qt_style import build_palette, qss, resolve_dark  # noqa: E402
from qt_ui import APP_TITLE, MainWindow  # noqa: E402

_APP_ID = "StarShuati.Desktop.1"

_LOG_NAME = "star_shuati.log"
_MAX_LOG_BYTES = 1024 * 1024


class _NullWriter:
    """标准流不可用时的空写入器，保证 print 不抛异常。"""

    def write(self, _text):
        return 0

    def flush(self):
        pass

    def isatty(self):
        return False

    def fileno(self):
        raise OSError("stream is not available")


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def setup_streams():
    """保证 sys.stdout / sys.stderr 可用，并返回日志文件对象（可能为 None）。"""
    log_stream = None
    if sys.stdout is None or sys.stderr is None:
        log_path = _app_dir() / _LOG_NAME
        try:
            if log_path.exists() and log_path.stat().st_size > _MAX_LOG_BYTES:
                log_path.write_text("", encoding="utf-8")
            log_stream = open(log_path, "a", encoding="utf-8", buffering=1)
        except Exception:
            try:
                log_stream = open(os.devnull, "w", encoding="utf-8", buffering=1)
            except Exception:
                log_stream = None
    if sys.stdout is None:
        sys.stdout = log_stream if log_stream is not None else _NullWriter()
    if sys.stderr is None:
        sys.stderr = log_stream if log_stream is not None else _NullWriter()
    return log_stream


def setup_windows_app_id():
    """给进程一个独立 AppUserModelID，任务栏才会用我们自己的图标而不是宿主的。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_APP_ID)
    except Exception:
        pass


_DOC2BANK_USAGE = (
    "用法： Star刷题工具.exe --doc2bank <Excel/Word/PDF/TXT 文件> [-o 输出.json] [--check]\n"
    "  --doc2bank <文件>   把文档转成 star-bank JSON（默认输出到同目录同名 .json）\n"
    "  -o <路径>           指定输出文件\n"
    "  --check             只解析、不写文件\n"
    "  --name <题库名>     覆盖题库名（默认取文件名）\n"
    "说明：程序是窗口版，命令行看不到输出时，去 exe 同目录的 star_shuati.log 末尾看，\n"
    "      每次转换的识别结果都会追加在那里。"
)


def _attach_parent_console():
    """把 windowed 进程挂到启动它的控制台上，让 --check 的输出真的能看见。

    console=False 打包的程序默认没有标准输出，用户在 cmd / PowerShell 里
    敲 --check 会「什么都没打印」。AttachConsole(-1) 挂到父进程的控制台后，
    重新打开 CONOUT$ 就有真实句柄了。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        if not ctypes.windll.kernel32.AttachConsole(-1):   # ATTACH_PARENT_PROCESS
            return False
        for name in ("stdout", "stderr"):
            try:
                stream = open("CONOUT$", "w", encoding="utf-8", buffering=1)
            except Exception:
                continue
            setattr(sys, name, stream)
        return True
    except Exception:
        return False


def _cli_sinks():
    """命令行输出同时给控制台和 star_shuati.log —— 两边任一个挂了都不影响另一个。"""
    sinks = []
    try:
        if sys.stdout is not None:
            sinks.append(sys.stdout)
    except Exception:
        pass
    log = None
    # 开发态（源码直接跑）控制台本来就有，不必再落盘污染 app/ 目录
    if not getattr(sys, "frozen", False):
        return sinks, log
    try:
        log = open(_app_dir() / _LOG_NAME, "a", encoding="utf-8", buffering=1)
        sinks.append(log)
    except Exception:
        pass
    return sinks, log


def run_doc2bank_cli(args):
    """命令行转换：不启动界面，直接把文档转成题库 JSON。

    返回 True 表示命令行已经处理完毕、主程序应当退出。
    输出同时写控制台（挂到父控制台）和 exe 同目录的 star_shuati.log，
    所以 --check 既能当场看见，也能事后查。
    """
    if not args or args[0] != "--doc2bank":
        return False

    _attach_parent_console()
    sinks, log = _cli_sinks()

    def say(msg=""):
        for sink in sinks:
            try:
                sink.write(msg + "\n")
                sink.flush()
            except Exception:
                continue

    def _close_log():
        try:
            if log is not None:
                log.close()
        except Exception:
            pass

    rest = args[1:]
    if not rest:
        say(_DOC2BANK_USAGE)
        raise SystemExit(2)

    src = rest[0]
    out_path, check_only, name = None, "--check" in rest, ""
    for flag in ("-o", "--name"):
        if flag in rest:
            idx = rest.index(flag)
            if idx + 1 >= len(rest):
                say(f"{flag} 后面缺少参数\n\n{_DOC2BANK_USAGE}")
                raise SystemExit(2)
            value = rest[idx + 1]
            if flag == "-o":
                out_path = value
            else:
                name = value

    try:
        import doc2bank
    except Exception as exc:                     # 理论上不会发生，留个明确报错
        say(f"转换模块加载失败：{exc}")
        raise SystemExit(2)

    source = Path(src).expanduser()
    if not source.is_file():
        say(f"找不到文件：{source}")
        raise SystemExit(2)
    if source.suffix.lower() not in doc2bank.SUPPORTED_EXT:
        say(f"不支持的文件类型：{source.suffix}\n支持："
            + "  ".join(sorted(doc2bank.SUPPORTED_EXT)))
        raise SystemExit(2)

    try:
        result = doc2bank.parse(str(source))
    except Exception as exc:
        say(f"解析失败：{exc}")
        raise SystemExit(2)

    counts = "  ".join(f"{_TYPE_CN_ALIAS.get(k, k)} {v}" for k, v in result.by_type().items())
    say(f"文件：{source.name}")
    say(f"识别：{result.total} 题（可导入 {result.ok_count}，"
        f"待确认 {result.warn_count}，错误 {result.error_count}）")
    if counts:
        say(f"题型：{counts}")
    for msg in result.messages[:8]:
        say(f"提示：{msg}")
    for it in result.items:
        if it.status != "ok":
            say(f"  第 {it.row or '?'} 行 [{it.status}] {it.note or ''} {it.title[:40]}")

    if check_only:
        _close_log()
        return True

    target = Path(out_path).expanduser() if out_path else source.with_suffix(".json")
    payload = result.payload(name or source.stem)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    except Exception as exc:
        say(f"写入失败：{exc}")
        raise SystemExit(2)
    say(f"已输出：{target}")
    say(f"共 {len(payload['questions'])} 题写入 JSON，可在程序里「题库中心 → 导入题库」加载。")
    _close_log()
    return True


_TYPE_CN_ALIAS = {"single": "单选", "multiple": "多选", "judge": "判断", "blank": "填空"}


def main():
    setup_streams()

    if run_doc2bank_cli(sys.argv[1:]):
        return

    setup_windows_app_id()

    # v2.0.3：进程 DPI 感知（config ui.window_dpi_aware，默认开），
    # 必须在 QApplication 创建之前声明才生效。
    if (CONFIG.get("ui") or {}).get("window_dpi_aware", True):
        dpi_mode = enable_windows_dpi_awareness()
        try:
            print(f"DPI 感知模式：{dpi_mode}")
        except Exception:
            pass

    # v2.0.3：后端在后台线程里起（Flask 初始化约 0.8 秒），
    # 窗口先画出来，_load_data() 里再等它就绪，冷启动少等约 0.8 秒。
    start_backend_async()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(APP_TITLE)

    # v2.0.3：加载随包的思源黑体（w500）并设为应用字体，失败回退微软雅黑
    font_family = load_app_fonts()
    try:
        print(f"应用字体：{font_family}")
    except Exception:
        pass

    # 窗口 / 任务栏图标（.ico 内含 16~256 多档，Qt 会按需取用）
    icon_path = ASSETS / "icon.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    # 全局兜底样式：按配置里的主题先铺一层，MainWindow 起来后再统一刷新
    dark = resolve_dark((CONFIG.get("ui") or {}).get("theme", "auto"))
    app.setStyleSheet(qss(dark))
    app.setPalette(build_palette(dark))

    window = MainWindow()
    window.show()

    try:
        print(f"后端服务已启动：http://127.0.0.1:{CONFIG['server']['port']}")
        sys.stdout.flush()
    except Exception:
        pass

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
