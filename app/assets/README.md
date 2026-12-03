# assets 说明 · Assets

**简体中文** · [English](#assets)

## 简体中文

### fonts/

| 文件 | 用途 |
|---|---|
| `SourceHanSansSC-Medium.otf` | 界面正文（w500），启动时由 `qt_app.load_app_fonts()` 加载 |
| `SourceHanSansSC-Bold-Subset.otf` | 标题/强调（w700），只保留界面文案用到的字符，0.5 MB |

两者都是 **思源黑体（Source Han Sans SC）**，由 Adobe 发布，采用
[SIL Open Font License 1.1](https://scripts.sil.org/OFL)，允许随软件自由分发与嵌入。

字体文件缺失不会导致程序崩溃：`load_app_fonts()` 会自动回退到系统的
「Microsoft YaHei UI / 微软雅黑」。想让安装包更小，可以直接删掉整个 `fonts/` 目录，
代价是非 Windows 平台上会退化成系统默认中文字体。

### 图片资源

`icon.ico`、`icon_256.png`、`logo_avatar.png`、`home_art.jpg` 全部由
`tools/make_assets.py` 用 Qt 现场绘制生成，不含任何第三方美术素材，
因此可以随仓库一起按 MIT 分发。

想换成自己的插画或头像：

1. 覆盖 `home_art.jpg`（建议 1:1、512px 以上）；
2. 覆盖 `logo_avatar.png`（96×96，圆角外的区域请留透明）；
3. 想要自己的 exe 图标，改 `tools/make_assets.py` 里的配色/图形后重跑：

   ```bash
   python tools/make_assets.py
   ```

图标是 9 档 PNG 打包成的多尺寸 ICO，重跑后需要重新打包 exe 才会写进 PE 资源
（窗口左上角与任务栏图标会立刻生效）。

---

## Assets

### fonts/

| File | Purpose |
|---|---|
| `SourceHanSansSC-Medium.otf` | body text (w500), loaded at startup by `qt_app.load_app_fonts()` |
| `SourceHanSansSC-Bold-Subset.otf` | headings/emphasis (w700), subset to the glyphs used in the UI, 0.5 MB |

Both are **Source Han Sans SC** by Adobe, licensed under the
[SIL Open Font License 1.1](https://scripts.sil.org/OFL), which allows redistribution and embedding.

A missing font never crashes the app: `load_app_fonts()` falls back to the system
"Microsoft YaHei UI". To shrink the package, delete the whole `fonts/` directory — the cost is
falling back to the platform's default Chinese font.

### Images

`icon.ico`, `icon_256.png`, `logo_avatar.png` and `home_art.jpg` are all drawn at build time by
`tools/make_assets.py` using Qt. They contain no third-party artwork, so they ship under the
repository's MIT license.

To use your own artwork:

1. Replace `home_art.jpg` (square, 512 px or larger recommended).
2. Replace `logo_avatar.png` (96×96, keep corners transparent).
3. For a custom exe icon, tweak colours/shapes in `tools/make_assets.py` and re-run:

   ```bash
   python tools/make_assets.py
   ```

The icon is a 9-size ICO built from PNGs. Rebuilding the exe is required for the PE resource (window
and taskbar icon) to change; the in-app logo updates immediately.
