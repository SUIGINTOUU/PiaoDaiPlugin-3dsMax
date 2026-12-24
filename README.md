# 飘带插件 · PiaoDaiPlugin (3ds Max 2022–2027)

[![Version](https://img.shields.io/badge/version-v2.6.4-7b68ee.svg)](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/tag/v2.6.4)
[![3ds Max](https://img.shields.io/badge/3ds%20Max-2022%20--%202027-0696d7.svg)](#安装方式)
[![Core](https://img.shields.io/badge/Core-C%2B%2B17%20%2B%20Python-4d6bfe.svg)](#c17-原生核编译说明)

面向 **Autodesk 3ds Max 2022–2027**（兼容 PySide2 / PySide6，支持普通 Bone、FK 控制器与 Character Studio Biped 骨骼）的骨骼飘带惯性跟随、局部蒙皮防穿模碰撞、多层衣摆队列、曲线精修与独立动作姿态库插件。

> **开箱即用**：前往 [Releases](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/latest) 下载 `PiaoDaiPlugin_v2.6.4.zip`（已内置预编译 64 位通用 x64 SSE2 原生核 `piaodai_core.dll`，`ver=263`）。

---

## 界面截图

| 跟随解算（主面板） | 碰撞与防穿模（主面板） | 独立动作与姿态库 |
| :---: | :---: | :---: |
| ![跟随解算](docs/screenshots/ui_follow.png) | ![碰撞与防穿模](docs/screenshots/ui_collision.png) | ![动作与姿态库](docs/screenshots/ui_anim_library.png) |

---

## v2.6.4 更新日志

- **极简工业风 UI 改版**：机身统一为中性深灰，去掉厚重边框套娃与多余彩色按钮，只保留单一低饱和主题强调色用于主执行按钮、激活页签与滑块。
- **顶部超薄渐隐立绘横幅**：立绘移至顶栏左上角向右平滑渐隐，下方 100% 为纯色操作区；顶栏右侧改为无框单色矢量图标（动画层 / 动作库 / 字号 / 齿轮设置 / ?）。
- **全控件配色统一**：列表/目录树选中态、勾选框、C/S 弯圆盘横纵双滑块统一跟随主题强调色，消除系统原生蓝色高亮；同步修好浅色日间主题下设置弹窗与 2D 圆盘的明暗适配。

---

## 主要功能

1. **惯性跟随与柔顺锚点**
   - 提供 **SpringMagic 子帧几何追踪** 与经典弹簧跟随两种解算方式，支持 Aim/自转硬度分离、刚度分布、世界重力、迎面相对风与视口 3D 风向箭头。
   - **Pass 1 纯物理 + Pass 2 升余弦逐节错峰补差**：解决临近关键帧突然变硬或首尾猛拉的问题，同时在过渡帧保留单链、双链纬线与蒙皮面片防穿保护。
   - **「无缝循环」与「仅首尾 / 趋近 K 帧」可同时启用**：走跑循环支持首尾 0.0000° 闭环，也支持中间手 K 剪影引导。
2. **防穿模碰撞与多层衣摆队列**
   - 支持球、胶囊、锥台胶囊、椭球、盒体 (OBB)、内凹容纳套筒、单向挡板，以及**从骨骼直接反查截取局部 Skin 蒙皮面片**（模型冻结状态也能直接抓取）。
   - 支持紧贴初始不炸开、安全边距壳可视化、双链布面桥接防穿、拖地自动外铺与分层抬高。
   - **多层衣摆队列**独立窗口：按里 → 中 → 外顺序自动串联烘焙，支持镜头级循环/对齐覆盖与单层缩略图预览。
3. **曲线精修、动作姿态库与非破坏动画层**
   - **曲线精修**：幅度/分轴缩放、3D 父空间平滑去抖、整体与逐节错帧（保原帧 / 自动抽帧 / 逐帧三模式），兼容 Biped 共用轨道。
   - **动作与姿态库**：可独立于主面板运行，支持目录树、Pose/Anim/选择集存取、封面抓拍、实时混合、L↔R 镜像粘贴与 `.pdslot.zip` 分享。
   - **全列表 Ctrl / Shift 多选**：碰撞体列表、多层衣摆队列与动作库目录树/卡片均支持多选与批量操作。
   - **外部本地持久化**：所有主题、预设、镜头记忆与动作库均保存在用户文档 `3ds Max <年份>\PiaoDaiPlugin\` 目录，不往 `.max` 场景写入任何插件数据。
4. **C++17 多线程原生核**
   - 内置常驻线程池（带外层并发派发锁）、BVH 增量 Refit 与多线程法线柔滑（`piaodai_core.dll`），通过 `%TEMP%` 影子副本加载以确保热升级不崩溃；缺失 DLL 时自动回退纯 Python 兼容核。
5. **18 套主题与透明立绘背景**
   - 默认 **Gemini 星辉**，内置 16 套 AI 娘印象色主题 + 透明 RGBA 立绘（支持 5%–70% 可见度调节、自定义背景图与一键关闭）及 2 套纯色工作主题（深灰专业 / 浅色日间），支持 10px–16px 全局字号缩放。

---

## 安装方式

1. 下载并**完整解压** [PiaoDaiPlugin_v2.6.4.zip](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/latest)（不要在压缩软件预览窗口内直接拖动）。
2. **永久安装（推荐）**：将 `飘带插件/拖入3dsMax安装_PiaoDaiPlugin.ms` 拖入 3ds Max 视口即可自动安装并打开面板（升级会保留个人偏好）。
   - 工具栏固定：`Customize → Customize User Interface → Toolbars → Category` 选择「`飘带插件`」，拖出「`飘带插件 (3ds Max)`」或「`飘带动作库`」。
3. **便携免安装**：3ds Max 顶部菜单 `Scripting → Run Script` 运行 `飘带插件/启动飘带插件_Max.py`。
4. **卸载**：将 `飘带插件/拖入3dsMax卸载_PiaoDaiPlugin.ms` 拖入视口即可清理。

---

## 目录结构

```text
飘带插件/
├── 拖入3dsMax安装_PiaoDaiPlugin.ms    # 拖入视口一键安装 / 热升级
├── 拖入3dsMax卸载_PiaoDaiPlugin.ms    # 拖入视口一键卸载
├── 启动飘带插件_Max.py                 # 免安装便携调试入口
├── 编译C++极速核_build_dll.bat         # Windows 64-bit C++17 核心编译脚本
├── 使用说明.txt                        # 使用与更新说明
└── piaodai_max/
    ├── main_window.py                 # 主窗口、底栏控制台与交互调度
    ├── mw_theme.py                    # 18 套主题预设、QSS 构建与零读盘背景缓存
    ├── mw_persistence.py              # 外部 JSON 原子落盘、预设与姿态库序列化
    ├── mw_help.py                     # 内置功能上手指南弹窗
    ├── wave_follow_solver.py          # SpringMagic / 弹簧跟随 / 柔顺锚点求解器
    ├── collision_solver.py            # 全代理体 + 局部蒙皮单面片防穿模碰撞
    ├── max_rig_adapter.py             # 3ds Max 采样/烘焙与 Biped 适配
    ├── live_preview.py                # 非破坏实时视口预览与原画对比
    ├── bk_tools.py                    # 曲线精修与错帧工具
    ├── anim_library.py                # 独立动作与姿态库弹窗
    ├── layer_queue_dialog.py          # 独立多层衣摆队列弹窗
    ├── anim_layer_manager.py          # PRS 骨骼动画层管理
    ├── pose_paste.py                  # 姿态/动画镜像与粘贴
    ├── shape_solver.py                # C/S 弯造型求解器
    ├── widgets.py / qt_compat.py      # 通用控件与 PySide2/PySide6 适配
    ├── native_bridge.py               # ctypes 绑定与影子 DLL 加载器
    ├── native/
    │   ├── piaodai_core.cpp           # C++17 原生 BVH / 碰撞 / 物理核心源码
    │   └── piaodai_core.dll           # 预编译 64 位通用 x64 SSE2 加速核 (ver=263)
    └── themes/                        # 16 位社区 AI 娘透明底立绘 (RGBA PNG)
```

---

## C++17 原生核编译说明

安装包已自带通用 x64 SSE2 预编译核心 `piaodai_max/native/piaodai_core.dll`。如果修改了 `piaodai_core.cpp` 或需要针对本机 CPU 编译 AVX2 版本，运行：

```bat
飘带插件\编译C++极速核_build_dll.bat
REM 如需针对本机开启 AVX2 指令集优化：
飘带插件\编译C++极速核_build_dll.bat --avx2
```

脚本会自动检测本机 64 位 Visual Studio (MSVC) 或 MinGW-w64 `g++`。

---

## 立绘素材协议声明

- `飘带插件/piaodai_max/themes/` 目录内置的 16 张 AI 娘角色透明立绘，源自社区二创设定（**ZipZipPipe / 上善无形 / [genderswapai.com AI 娘化图鉴](https://genderswapai.com/zh-CN/ai-gijinka)**），经透明抠像与暗色背景去白边处理后仅作为插件界面非商业装饰主题使用。
- 上述角色立绘素材遵循 **[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)**（署名-非商业性使用-相同方式共享 4.0 国际）协议，请勿将内置立绘素材用于商业用途；如用于商业分发或自定义外观，可在插件「设」弹窗中关闭立绘背景或替换为自有背景图。
