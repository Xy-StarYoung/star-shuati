# assets 说明

## fonts/

| 文件 | 用途 |
|---|---|
| `SourceHanSansSC-Medium.otf` | 界面正文（w500），启动时由 `qt_app.load_app_fonts()` 加载 |
| `SourceHanSansSC-Bold-Subset.otf` | 标题/强调（w700），只保留界面文案用到的字符，0.5 MB |

两者都是 **思源黑体（Source Han Sans SC）**，由 Adobe 发布，采用
[SIL Open Font License 1.1](https://scripts.sil.org/OFL)，允许随软件自由分发与嵌入。

字体文件缺失不会导致程序崩溃：`load_app_fonts()` 会自动回退到系统的
「Microsoft YaHei UI / 微软雅黑」。想让安装包更小，可以直接删掉整个 `fonts/` 目录，
代价是非 Windows 平台上会退化成系统默认中文字体。

## 图片资源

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
