# 参与贡献

感谢你愿意帮忙改进 Star刷题工具。下面是最小必要的约定，照着做能省掉很多来回。

## 环境

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`requirements-build.txt` 里额外有 PyInstaller，只在打 exe 时需要。

## 本地跑

```bash
python app/qt_main.py
```

程序是 Qt 原生窗口，启动后会自动在 `127.0.0.1:8011` 起一个只监听本机的后端线程；
关掉窗口时后端一起退出。数据（`banks/`、`progress/`）落在 `app/` 下。

## 提交前自检

```bash
python -m compileall -q app
python -m unittest discover -s tests -v
python tools/make_assets.py     # 只在改了图标/插画生成逻辑时需要
```

三条都过再发 PR。测试全程离屏运行，不需要真实显示器。

## 代码约定

- **页面只描述长相**（`ui_pages.py`），**判题与状态在 `qt_ui.py`**，**后端接口在 `qt_app.py`**，
  **格式与存储只认 `bank.py`**。跨层改动请先提 issue 说明理由。
- 中文注释写「为什么」，不要写「做了什么」——代码本身已经说明了后者。
- 不引入新的运行时依赖，除非它解决的问题确实无法用标准库 + PySide6 完成。
- 用户可见文案全中文，保持现有语气（简洁、不卖萌、不堆感叹号）。

## 新增依赖 / 改打包配置

- 运行时依赖进 `requirements.txt`；只用于构建的进 `requirements-build.txt`。
- 如果新增的包是**函数内 import**（像 `doc2bank` 里的 openpyxl），必须同步加到
  `star.spec` 的 `hiddenimports`，否则打包后会 `ModuleNotFoundError`。
- 改完 spec 请本地跑一次 `python -m PyInstaller --noconfirm --clean star.spec`，
  确认 `dist/Star刷题工具/` 体积没有明显变胖。

## 题库格式

格式定义在 `app/bank.py` 的 `SCHEMA` / `SCHEMA_VERSION`。字段结构变更必须**向后兼容**：
新代码要能读旧文件，旧版本读到新文件时应给出「请升级软件」的明确提示，而不是报一堆解析错误。

## 提交信息

```
fix(quiz): 修正答题卡在窄窗口下不显示
feat(bank): 支持导入带图片的题库
docs: 补充题库格式说明
```

冒号后用中文描述，一段话讲清「改了什么、为什么」。

## 行为准则

保持友善。对事不对人，不确定时先问，不要假定对方是恶意。
