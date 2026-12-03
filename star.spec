# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 · onedir（文件夹）版。

用法（仓库根目录）::

    python -m PyInstaller --noconfirm --clean star.spec

产物：dist/Star刷题工具/（exe + _internal/），把 config.json 放在 exe 同级即可运行。
onedir 比 onefile 冷启动快一倍，也不会有"每次启动解压一百多兆"的问题。

体积精简
--------
程序只 import QtCore / QtGui / QtWidgets，其余 Qt 库一律用不到：

* excludes          排掉 Python 层的大件（tkinter / unittest / numpy / PIL ...）
* KEEP_PLUGINS      只保留平台、样式、图片格式三组 Qt 插件
* DROP_FILES        按文件名剔除原生 DLL —— excludes 只管 Python 模块，
                    排不掉 PySide6 hook 从一个完整 PySide6 安装里收进来的 DLL
                    （实测能省约 30 MB，含 QML / Quick / PDF / OpenGL 全家桶）
"""
EXCLUDES = [
    "webview", "pythonnet", "clr", "clr_loader",
    "sqlite3",                      # 程序不用数据库
    "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtOpenGL", "PySide6.QtPrintSupport", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtDBus", "PySide6.QtXml",
    "PySide6.QtMultimedia", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
    "tkinter", "_tkinter", "turtle", "turtledemo", "idlelib",
    "pydoc", "pydoc_data", "doctest", "unittest", "test", "tests",
    "lib2to3", "distutils", "setuptools", "pip", "wheel", "pkg_resources",
    "numpy", "pandas", "matplotlib", "PIL",
]

# 只保留这些 Qt 插件（groups → 文件名白名单）
KEEP_PLUGINS = {
    "platforms": {"qwindows.dll", "qminimal.dll", "qoffscreen.dll"},
    "styles": {"qmodernwindowsstyle.dll"},
    "imageformats": {"qico.dll", "qjpeg.dll"},
}

# 直接丢掉的原生 DLL（程序不用；SPDX 体积参考见上方说明）
DROP_FILES = {
    "opengl32sw.dll", "Qt6Network.dll", "Qt6Svg.dll",
    "Qt6Quick.dll", "Qt6Qml.dll", "Qt6Pdf.dll", "Qt6OpenGL.dll",
    "Qt6QmlModels.dll", "Qt6VirtualKeyboard.dll",
    "Qt6QmlMeta.dll", "Qt6QmlWorkerScript.dll",
}


def _norm(path):
    return str(path).replace("/", "\\")


def _keep_binary(entry):
    name = _norm(entry[0])
    base = name.rsplit("\\", 1)[-1]
    if base in DROP_FILES:
        return False
    if "\\plugins\\" in name:
        parts = name.split("\\")
        idx = parts.index("plugins")
        if len(parts) <= idx + 2:
            return False
        group, fname = parts[idx + 1], parts[idx + 2]
        return fname in KEEP_PLUGINS.get(group, set())
    return True


def _keep_data(entry):
    name = _norm(entry[0])
    # Qt 自带翻译：界面全中文硬编码，从不加载 QTranslator
    if "PySide6\\translations" in name:
        return False
    # 只认 0.5 MB 的 Bold 子集，避免把 16 MB 全量字重塞进包
    base = name.rsplit("\\", 1)[-1].lower()
    if base == "sourcehansanssc-bold.otf":
        return False
    if "\\plugins\\" in name:
        return _keep_binary(entry)
    return True


a = Analysis(
    ["app/qt_main.py"],
    pathex=["app"],
    binaries=[],
    # 随包资源只有 assets：图标、字体、首页插画
    datas=[("app/assets", "assets")],
    # doc2bank 里 openpyxl / docx / pypdf 是函数内 import，静态分析抓不到
    hiddenimports=[
        "bank", "doc2bank",
        "openpyxl", "docx", "pypdf",
        "PySide6.QtWidgets", "PySide6.QtCore", "PySide6.QtGui",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)

_before = len(a.binaries), len(a.datas)
a.binaries = [b for b in a.binaries if _keep_binary(b)]
a.datas = [d for d in a.datas if _keep_data(d)]
print(f"[star] 精简：binaries {_before[0]} → {len(a.binaries)}，"
      f"datas {_before[1]} → {len(a.datas)}")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Star刷题工具",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="app/assets/icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Star刷题工具",
)
