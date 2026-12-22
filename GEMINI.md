# PiaoDaiPlugin (飘带插件 · 3ds Max) 工程开发与协作固化规则

本规则随仓库自动加载，适用于本工程内所有开发、重构、调试、测试与发版任务。

---

## 一、工程主线与环境基线
- **开发主路径**：本 Git 仓库根目录（`PiaoDaiPlugin-3dsMax`，`main` 分支）。历史归档包与旧版本目录只增不覆写。
- **插件载体与安装入口**：发布包仅包含顶层目录 `飘带插件/`（`piaodai_max/` + `使用说明.txt` + `启动飘带插件_Max.py` + `拖入3dsMax安装_PiaoDaiPlugin.ms` + `拖入3dsMax卸载_PiaoDaiPlugin.ms` + `编译C++极速核_build_dll.bat`）。
- **宿主与兼容**：Autodesk 3ds Max 2022–2027（PySide2 与 PySide6 双兼容），支持普通 Bone、FK 控制器及 Character Studio (Biped) 骨骼。
- **原生加速核**：`piaodai_max/native/piaodai_core.cpp` + 预编译 64 位通用 SSE2 核心 `piaodai_core.dll`（运行期经 `%TEMP%\PiaoDaiPlugin_native\` 影子副本加载）。
- **外观与立绘基线**：当前内置 **18 套主题**（默认 `Gemini 星辉`），包含 **16 张精抠透明底 RGBA 全身立绘**（`piaodai_max/themes/*.png`，CC BY-NC-SA 4.0 社区二创署名，默认开启、可见度 34%）与 2 套纯色专业主题，保留 `THEME_LEGACY_ALIASES` 旧名无痛迁移。

---

## 二、核心工作纪律（效率与质量）

1. **零号门禁（先定位后对齐，严禁夹带）**
   - 修改任何模块架构、交互或求解逻辑前，必须先定位精准文件与行号（若仓库根存在 `.codegraph/` 优先用 `codegraph`，否则用精确检索 + 区间 `read_file`，禁止盲读万行整文件），向用户简明复述：
     1. 定位到的根因与具体 `文件:行号`；
     2. 不可破坏的不变量与门面契约；
     3. 发现的边界风险与本批仅修改的文件清单。
   - 未经用户确认，严禁修改代码；严禁夹带本批任务之外的顺手改动。

2. **外合内拆 · 渐进模块化**
   - 巨石文件（`main_window.py`、`collision_solver.py`、`wave_follow_solver.py`）按“每批抽 1~2 个高内聚叶子模块”节奏推进（如 `mw_theme.py`、`mw_persistence.py`、`mw_help.py`），**严禁继续往 `main_window.py` 和 `collision_solver.py` 堆大块新功能**。
   - 叶子模块 **严禁顶层导入** `main_window.py`、`anim_library.py` 或 `layer_queue_dialog.py`，防止循环依赖。
   - `main_window.py` 必须保留并重新导出被迁走的全部原符号，保证外部模块与历史测试脚本 100% 门面兼容。

3. **Git 小步存档与外部协作规范**
   - 每次动工前先 `git status --short` 确认工作区干净；**纯结构搬家与改逻辑分次提交**；**未经允许严禁执行 `git reset --hard` 或 `git clean`**；关键节点做本地小步 commit 以便 `git diff` 溯源；`.codegraph/`、`__pycache__/`、`*.pyc`、`user_prefs.json`、`*.zip`、`*.rar` 与编译中间产物严禁纳入版本跟踪。
   - 接收外部网页版/协作者产出时，只采纳接口明确的小范围改动/补丁，合入后必须完整跑通本地第一层红线门禁。

4. **技术红线（绝对零容忍）**
   - **PySide2 / PySide6 兼容与绘图红线**：
     - 所有 Qt 导入统一走 `from .qt_compat import ...`。
     - 全包严禁调用 `.style()`、`.unpolish()`、`.polish()`，以及在 `qt_compat.py` 外裸调 `.exec_()`（避免 Max 2024/2027 崩溃）。
     - 所有 `QPainter` 必须严格包裹 `try: ... finally: painter.end()`。
     - UI 交互控件维持 **100% 悬停 ToolTip 覆盖**，并按 **16px 字号**验算宽度防截字；保留用户可关闭/调透明度的设计，不删除现有主题立绘。
   - **性能与加密盘友好红线**：
     - 主面板、动作库与多层衣摆队列在稳态重绘（`paintEvent`）期间：**磁盘读取次数 = 0、`os.stat` 调用次数 = 0**；主题配置与背景立绘（含高 DPI 缩放）必须走带上限的内存缓存。
   - **3ds Max / MAXScript / DLL 安全红线**：
     - Python（`pymxs`）侧严禁直写 `.pos` / `.position` / `.rotation` / `.scale` 的 `.controller`、严禁 `rt.BitArray(...)`、裸调 `rt.AnimLayerManager.*`、使用 `in coordsys parent`（须封装在 `_MXS_*_SCRIPT` 原生 MAXScript 函数内执行，并包裹 `rc.value = q` 等安全赋值）。
     - 全部 `_MXS_*_SCRIPT` 全局脚本块：顶层严禁包裹 `(...)`、括号必须绝对配平（`balance == 0`）、`try (...) catch (...)` 严禁裸 `catch`（返回值一律加括号如 `catch (undefined)`）。
     - 预览护盾与符号标定必须包裹 `with animate off ( with undo off ( ... ) )`，绝不污染 Max 撤销栈，绝不修改场景原有 CS/PRS 骨骼线框颜色。
     - `live_preview.py` 的 `_cleanup_preview_layer()` 严禁按 `__PiaoDai_` 通用前缀通删，只能精确按预览专属名称/前缀清理，避免误删风向箭头和碰撞体边距壳。
     - `installer.py` 与 `启动飘带插件_Max.py` 热重载时 **严禁调用 `FreeLibrary` / `unload_native_lib()`**，须保留锁死 `.dll` 跳过与原地逐文件覆盖兜底。
   - **零场景污染红线**：
     - 所有主题、预设、镜头记忆（`scene_configs.json`）、队列方案与动作库全部存放在用户文档 `3ds Max <年份>\PiaoDaiPlugin\` 外部目录，严禁向 `.max` 场景写入自定义属性或插件垃圾数据。

5. **三层验证与反向破坏闭环（实证优先，绝不口头通过）**
   - **第一层（< 1 秒本地门禁）**：改完代码优先运行工程根目录质检脚本（`python release_check_and_pack.py`，每次交付必须跑通并贴出真实终端输出）：AST/编译、未定义/重复符号、AST 级红线零命中、MAXScript 块校验、UI 100% ToolTip 审计。**本地任何一项红灯，绝不启动 `3dsmaxbatch.exe`。**
   - **第二层（合并单次真机回归 + 反向搞崩）**：`3dsmaxbatch.exe` 冷启动约 30~40 秒，应将全量功能回归、IO 零读盘计数探针与**极端反向测试**（配置 JSON 损坏/缺失、自定义背景被删、窗口宽高为 0、热重载模块）合并在单次 `3dsmaxbatch.exe` 脚本内执行；测试结束务必还原用户原 `ui_theme_config.json`。若通过 3ds Max MCP 实时探测，注意 Max 2027 安全策略会拦截文件加载型 `python.Execute`。
   - **第三层（真实截图与发版输出）**：涉及界面/视口改动须实机抓图核查效果。

6. **纯净打包与按需同步存档**
   - 发布 ZIP 只包含 `飘带插件/` 目录，强制剔除 `__pycache__/`、`*.pyc`、`*.pyo`、`*.lnk` 与 `user_prefs.json`，**强制开启 UTF-8 文件名标记（`flag_bits |= 0x800`）**，打包后必须通过 `zipfile.testzip() is None` 及零脏文件校验。
   - **GitHub 严禁默认自动上传**：平时开发与发版仅在本地 Git 提交/打标签，**默认绝不推送或上传到 GitHub**，只有用户明确手动提起“上传/推送到 GitHub”时才执行推送或发 Release。
   - **Google 云端硬盘版本留存与定期清理**：每个版本在云端硬盘 `PiaoDaiPlugin` 目录留存 **纯净安装包 ZIP + 完整含 `.git` 工程备份 ZIP**（及最新固化规则存档）；遵循**滚动留存与阶段清理**原则——每隔一段版本（如累积超过 4~5 个小版本或跨稳定里程碑版本时），主动筛选出已被后续稳定版覆盖的过渡小版本（保留关键里程碑基线版 + 最近 2~3 个版本），向用户列出可废弃的旧版清单并提醒/协助清理（清理前先给清单确认）。
