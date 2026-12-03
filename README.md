# Star刷题工具 · Star Quiz Tool

> 一个**离线、免安装、题库全靠自己导入**的桌面刷题器。双击即用，不需要 Python、不需要数据库、不联网也能刷。
>
> An **offline, install-free desktop quiz app** — it ships with zero questions; you import your own. Double-click and go. No Python, no database, no internet required.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/Xy-StarYoung/star-shuati/actions/workflows/ci.yml/badge.svg)](https://github.com/Xy-StarYoung/star-shuati/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/PySide6-6.x-41CD52?logo=qt&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4)

**简体中文** · [English](#english)

**不想装 Python？直接下载 Windows 免安装版 → [Releases](https://github.com/Xy-StarYoung/star-shuati/releases/latest)**
**No Python? Grab the prebuilt Windows build → [Releases](https://github.com/Xy-StarYoung/star-shuati/releases/latest)**

![首页 / Home](docs/screenshots/home.png)

---

## 简体中文

### 特性

- **题库与程序分离**：程序里一道题都没有，题库是普通的 JSON / Excel / Word / PDF / TXT，
  换题库不用换程序，也不会覆盖你的进度。
- **四种题型**：单选、多选、判断、填空；支持题目配图与解析。
- **两种练习方式**：顺序/随机练习（边做边看解析）、模拟考试（限时、沉浸式、交卷才出成绩）。
- **错题本与收藏**：自动收录错题，支持只练错题、只练收藏。
- **数据看板**：正确率、题库进度、近 7 天柱状图、近 30 天热力图、打卡天数。
- **AI 出题 / 讲题**（可选）：填一个 OpenAI 兼容的 API Key，就能按当前题库风格现场出题、
  讲解错题。不填也完全不影响使用。
- **界面**：无边框沉浸式窗口、浅色/深色/跟随系统、100%~150% 五档缩放、经典/极简两种主页。
- **数据可带走**：一键导出/导入备份，题库与进度都是纯文本，随时能看能改。

| 题库中心 | 练习中心 |
|---|---|
| ![题库中心](docs/screenshots/banks.png) | ![练习](docs/screenshots/practice.png) |

更多截图见 [`docs/screenshots`](docs/screenshots)。

### 快速开始

**方式一：下载即用（推荐给普通用户）**

去 [Releases](https://github.com/Xy-StarYoung/star-shuati/releases/latest) 下载
`StarShuati_v1.0.0_Windows_x64.zip`，解压到任意目录，双击 `Star刷题工具.exe`。
无需安装 Python，也无需管理员权限。

**方式二：从源码运行**

需要 Python 3.9+（推荐 3.12 / 3.13）。

```bash
git clone https://github.com/Xy-StarYoung/star-shuati.git
cd star-shuati
python -m venv .venv
.venv/Scripts/activate
pip install -r requirements.txt
python app/qt_main.py
```

第一次打开是空的，去「题库中心 → 从 Excel / Word / PDF / TXT 转换」或
「从文件导入新的题库」加一本题库就能开始刷。

**打包成 exe**

```bash
pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean star.spec
```

产物在 `dist/Star刷题工具/`，把 `config.example.json` 复制过去改名成 `config.json`
（可选，程序没有配置也能启动），整个文件夹压缩发给别人即可。

### 数据放在哪

全部在 **exe（或 `app/` 目录）同级**，绿色软件，不写注册表：

```
config.json        配置（端口、主题、缩放、AI Key）
banks/             导入的题库（index.json + 每本一个 json）
progress/          每本题库独立的错题 / 收藏 / 成绩
backups/           一键备份的 zip
star_shuati.log    运行日志（只在打包版且出现异常时生成）
```

`config.json` 已在 `.gitignore` 里——**不要把自己的 API Key 提交上去**。
新机器上程序会自动用内置默认值，改设置时才落盘。

### 项目结构

```
app/
  qt_main.py      入口：日志兜底、DPI 感知、--doc2bank 命令行
  qt_app.py       配置读写、Flask 后端（只监听 127.0.0.1 的 /api/*）
  qt_ui.py        主窗口：判题、考试计时、进度持久化
  ui_pages.py     页面长相（首页/题库/练习/考试/错题/设置...）
  ui_widgets.py   自绘组件（环形图、热力图、答题卡、图标）
  qt_style.py     QSS 模板与配色令牌
  bank.py         题库格式、校验、本地存储
  doc2bank.py     Excel/Word/PDF/TXT → 题库
  backup.py       备份与恢复
  assets/         图标、字体、首页插画（由 tools/make_assets.py 生成）
docs/             用户手册、题库格式、截图
tests/            无界面冒烟测试（后端 API + 格式解析）
tools/            资源与截图生成脚本
star.spec         PyInstaller 打包配置
```

分层约定：**页面只管长相，判题与状态在 `qt_ui`，后端在 `qt_app`，格式与存储只认 `bank`**。
详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

### 题库格式

见 [docs/题库格式.md](docs/题库格式.md)。最小示例：

```json
{
  "schema": "star-bank",
  "schema_version": 1,
  "name": "示例题库",
  "questions": [
    { "type": "single", "title": "1 + 1 = ?",
      "options": [{ "label": "A", "side": "L", "content": "1" },
                  { "label": "B", "side": "L", "content": "2" }],
      "answer": ["B"], "analysis": "显然" }
  ]
}
```

### 开发与测试

```bash
python -m compileall -q app tests
python -m unittest discover -s tests -v     # 全程离屏，不需要显示器
python tools/make_assets.py                 # 重新生成图标与首页插画
python tools/make_screenshots.py            # 重新生成 docs/screenshots
```

### 常见问题

完整使用手册（安装升级、导入细则、备份恢复、全部 FAQ）见 [docs/使用说明.md](docs/使用说明.md)。

**启动后窗口一闪就没了？**
看 exe 同目录的 `star_shuati.log`；日志也没有，说明更早就挂了，
用 `console=True` 重新打包一次能看到真实报错。

**端口被占用？**
默认 `8011`，被占用时会自动往后找空闲端口，不影响使用。

**杀毒软件报毒？**
PyInstaller 打包的程序常见的误报，加白名单即可；也可以直接跑源码。

**界面字体不是我想要的？**
删掉 `app/assets/fonts/` 就会回退到系统的微软雅黑，程序不会崩。

**AI 功能用不了？**
设置 → AI 出题，填 `base_url` / `api_key` / `model`（任何 OpenAI 兼容接口都行），
点「测试连接」确认可用。

### 已知限制

- 打包产物目前只针对 Windows；源码在 macOS / Linux 上未做适配验证。
- 一个进程只服务一份数据目录（`banks/` 与 exe 同级），多开时会自动换端口但共用数据。
- Word / PDF 的解析依赖原文档排版，复杂表格需要人工在预览里核对。

### 许可证

代码以 [MIT](LICENSE) 授权。随包的思源黑体为 SIL OFL 1.1，
图标与插画由 `tools/make_assets.py` 生成、不含第三方素材。
**程序不附带任何题库**，用户自行导入的题库内容版权归其原作者所有。

---

## English

### Features

- **Question banks live outside the app.** It ships with no questions at all. Banks are plain
  JSON / Excel / Word / PDF / TXT — swap banks without reinstalling, and your progress stays intact.
- **Four question types:** single choice, multiple choice, true/false, fill-in-the-blank, with
  optional images and explanations.
- **Two practice modes:** sequential/random practice with instant explanations, or a timed,
  immersive mock exam that reveals your score only after you submit.
- **Mistake book & favourites:** wrong answers are collected automatically; practise only those.
- **Dashboard:** accuracy, bank progress, 7-day bar chart, 30-day activity heatmap, streak counter.
- **AI question generation & explanations** (optional): plug in any OpenAI-compatible API key to
  generate questions in your bank's style or explain a question. Works fine without it.
- **UI:** frameless immersive window, light/dark/follow-system themes, 100%–150% scaling,
  two home layouts (dashboard / minimal).
- **Portable data:** one-click backup/restore; banks and progress are plain text you can edit.

| Question banks | Practice |
|---|---|
| ![Banks](docs/screenshots/banks.png) | ![Practice](docs/screenshots/practice.png) |

More screenshots in [`docs/screenshots`](docs/screenshots).

### Quick start

**Option 1 — Download the prebuilt build (recommended for end users)**

Grab `StarShuati_v1.0.0_Windows_x64.zip` from
[Releases](https://github.com/Xy-StarYoung/star-shuati/releases/latest), extract it anywhere, then
double-click `Star刷题工具.exe`. No Python, no admin rights required.

**Option 2 — Run from source**

Python 3.9+ (3.12 / 3.13 recommended).

```bash
git clone https://github.com/Xy-StarYoung/star-shuati.git
cd star-shuati
python -m venv .venv
.venv/Scripts/activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app/qt_main.py
```

The app starts empty. Open **Question banks → Convert from Excel / Word / PDF / TXT**, or
**Import a bank file**, then start practising.

**Build a Windows executable**

```bash
pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean star.spec
```

The output lands in `dist/Star刷题工具/`. Copy `config.example.json` there as `config.json`
(optional — the app runs without it) and zip the folder to share.

### Where data lives

Everything sits **next to the executable** (or under `app/` when running from source).
No registry writes:

```
config.json        settings (port, theme, scaling, AI key)
banks/             imported banks (index.json + one json per bank)
progress/          per-bank mistakes / favourites / exam records
backups/           one-click backup zips
star_shuati.log    runtime log (frozen builds only, created on trouble)
```

`config.json` is git-ignored — **never commit your API key**. On a fresh machine the app falls back
to built-in defaults and only writes the file when you change a setting.

### Project layout

```
app/
  qt_main.py      entry point: log fallback, DPI awareness, --doc2bank CLI
  qt_app.py       config I/O + Flask backend (127.0.0.1-only /api/*)
  qt_ui.py        main window: grading, exam timer, progress persistence
  ui_pages.py     page layouts (home / banks / practice / exam / mistakes / settings ...)
  ui_widgets.py   custom-painted widgets (ring gauge, heatmap, answer card, icons)
  qt_style.py     QSS template and colour tokens
  bank.py         bank format, validation, local storage
  doc2bank.py     Excel/Word/PDF/TXT → bank JSON
  backup.py       backup & restore
  assets/         icons, fonts, home illustration (generated by tools/make_assets.py)
docs/             user manual, bank format spec, screenshots
tests/            headless smoke tests (backend API + parsing)
tools/            asset and screenshot generators
star.spec         PyInstaller build configuration
```

Layering rule: **pages only describe appearance, grading/state lives in `qt_ui`, the backend in
`qt_app`, and the format/storage only in `bank`**. See [CONTRIBUTING.md](CONTRIBUTING.md).

### Bank format

Full spec: [docs/题库格式.md](docs/题库格式.md) (bilingual; English section included). Minimal example:

```json
{
  "schema": "star-bank",
  "schema_version": 1,
  "name": "Demo bank",
  "questions": [
    { "type": "single", "title": "1 + 1 = ?",
      "options": [{ "label": "A", "side": "L", "content": "1" },
                  { "label": "B", "side": "L", "content": "2" }],
      "answer": ["B"], "analysis": "Obviously." }
  ]
}
```

Legacy files created before the rename use `"schema": "firefly-bank"` and are still accepted.

### Development & tests

```bash
python -m compileall -q app tests
python -m unittest discover -s tests -v     # fully headless, no display needed
python tools/make_assets.py                 # regenerate icon and home illustration
python tools/make_screenshots.py            # regenerate docs/screenshots
```

### FAQ

Full user manual (installation, upgrade, import details, backup/restore, complete FAQ):
[docs/manual.en.md](docs/manual.en.md).

**The window flashes and disappears.** Check `star_shuati.log` next to the exe. No log at all means
it crashed even earlier — rebuild with `console=True` to see the real traceback.

**Port already in use?** The default is `8011`; the app automatically picks the next free port.

**Antivirus flags it.** A common false positive for PyInstaller builds — whitelist it, or just run
from source.

**I don't like the bundled font.** Delete `app/assets/fonts/` and the app falls back to the system
Chinese font. It will not crash.

**AI features don't work.** Settings → AI, fill in `base_url` / `api_key` / `model` (any
OpenAI-compatible endpoint), then hit "Test connection".

### Known limitations

- The prebuilt binary targets Windows only; macOS/Linux are untested.
- One process serves one data directory. Multiple instances fall back to different ports but share
  the same `banks/` and `progress/`.
- Word/PDF parsing depends on the source layout — check the preview for complex tables.

### License

Code is [MIT](LICENSE). The bundled Source Han Sans font is SIL OFL 1.1. The icon and illustration
are generated by `tools/make_assets.py` and contain no third-party artwork.
**No question banks are bundled**; imported content remains the property of its original authors.
