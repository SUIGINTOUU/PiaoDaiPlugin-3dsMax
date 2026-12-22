# 飘带插件 · PiaoDaiPlugin (3ds Max 2022–2027)

[![Version](https://img.shields.io/badge/version-v2.6.3-7b68ee.svg)](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/tag/v2.6.3)
[![3ds Max](https://img.shields.io/badge/3ds%20Max-2022%20--%202027-0696d7.svg)](#安装方式)
[![Core](https://img.shields.io/badge/Core-C%2B%2B17%20%2B%20Python-4d6bfe.svg)](#c17-极速核编译说明)

面向 **Autodesk 3ds Max 2022–2027**（兼容 PySide2 / PySide6，支持普通 Bone、FK 控制器与 Character Studio Biped 骨骼）的骨骼飘带惯性跟随、局部蒙皮防穿模碰撞、多层衣摆自动队列、曲线精修与独立动作姿态库一站式动画插件。

> **开箱即用**：直接前往 [Releases](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/latest) 下载 `PiaoDaiPlugin_v2.6.3.zip`（已内置预编译 64 位通用 x64 SSE2 C++17 极速核 `piaodai_core.dll`）。

---

## 核心特性

1. **双引擎惯性跟随 + 柔顺锚点（v2.6.2 重塑）**
   - 默认 **SpringMagic 子帧几何追踪** + 经典弹簧跟随双引擎，支持 Aim/自转硬度解耦、刚度分布、真实世界重力、迎面相对风与视口 3D 风向示意箭头。
   - **Pass 1 纯物理 + Pass 2 升余弦逐节错峰补差**：彻底消除临近关键帧突然发硬、首尾猛拉顿挫，同时保持防穿模连续安全保护。
   - **「无缝循环」与「仅首尾 / 趋近 K 帧」完美共存**：支持走跑循环首尾 0.0000° 严格闭环与手 K 剪影引导。
2. **局部蒙皮防穿模 + 多层衣摆队列（道袍 / 汉服 / 多片裙摆）**
   - 支持球、胶囊、锥台胶囊、椭球、盒体 (OBB)、内凹容纳套筒、单向挡板及**从骨骼直接反查截取局部 Skin 蒙皮面片**（模型冻结亦可直接抓取）。
   - **紧贴初始不炸开**、所见即所得安全边距壳、双链布面桥接防穿、拖地自动外铺与分层抬高。
   - 独立**多层衣摆队列**窗：按里 → 中 → 外一键全自动串联烘焙，支持镜头级循环/对齐覆盖与单层缩略图预览。
3. **曲线精修 + 独立动作与姿态库 + 非破坏骨骼动画层**
   - **曲线精修**：幅度/分轴倍率、3D 父空间平滑去抖、整体与逐节阶梯错帧（保原帧 / 自动抽帧 / 逐帧三模式），深度兼容 Biped 共用轨道。
   - **动作与姿态库**：可独立于主面板运行，支持目录树、Pose/Anim/选择集存取、封面抓拍、实时混合、L↔R 镜像粘贴与 `.pdslot.zip` 分享。
   - **全列表 Ctrl/Shift 多选**：碰撞体列表、多层衣摆队列与动作库目录树/卡片全面支持多选与批量操作。
   - **纯外部本地持久化**：所有主题、预设、镜头记忆与动作库均保存在用户文档 `3ds Max <年份>\PiaoDaiPlugin\` 目录，**绝不污染 `.max` 场景文件**。
4. **C++17 多线程极速核**
   - 内置常驻线程池、BVH 增量 Refit 与多线程法线柔滑（`piaodai_core.dll`），并在 `%TEMP%` 影子副本加载以确保热升级零崩溃；缺失 DLL 时自动回退纯 Python 兼容核。
5. **18 套界面主题与精抠透明立绘背景**
   - 默认 **Gemini 星辉**，内置 16 套主流 AI 娘印象色主题 + 精抠透明 RGBA 全身立绘（支持 5%–70% 可见度调节、自定义背景图与一键关闭）及 2 套纯色工作主题（深灰专业 / 浅色日间），支持 10px–16px 全局字号缩放。

---

## 安装方式

1. 下载并**完整解压** [PiaoDaiPlugin_v2.6.3.zip](https://github.com/SUIGINTOUU/PiaoDaiPlugin-3dsMax/releases/latest)（切勿在压缩软件预览窗口内直接拖动）。
2. **永久安装（推荐）**：将 `飘带插件/拖入3dsMax安装_PiaoDaiPlugin.ms` 直接拖入 3ds Max 视口即可自动覆盖安装并弹出主面板（升级自动保留个人偏好）。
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
├── 使用说明.txt                        # 详细使用与更新说明
└── piaodai_max/
    ├── main_window.py                 # 主窗口、底栏控制台与交互总调度
    ├── mw_theme.py                    # 18 套主题预设、QSS 构建与零读盘背景缓存
    ├── mw_persistence.py              # 外部 JSON 原子落盘、预设与姿态库序列化
    ├── mw_help.py                     # 内置功能上手指南弹窗
    ├── wave_follow_solver.py          # SpringMagic / 弹簧跟随 / 柔顺锚点求解器
    ├── collision_solver.py            # 全代理体 + 局部蒙皮单面片防穿模碰撞
    ├── max_rig_adapter.py             # 3ds Max 采样/烘焙与 Biped 深度适配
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
    │   └── piaodai_core.dll           # 预编译 64 位通用 x64 SSE2 加速核
    └── themes/                        # 16 位社区 AI 娘透明底立绘 (RGBA PNG)
```

---

## C++17 极速核编译说明

安装包已自带通用 x64 SSE2 预编译核心 `piaodai_max/native/piaodai_core.dll`（开箱即用）。若修改了 `piaodai_core.cpp` 或想针对本机 CPU 编译 AVX2 版本，直接运行：

```bat
飘带插件\编译C++极速核_build_dll.bat
REM 如需针对本机开启 AVX2 指令集优化：
飘带插件\编译C++极速核_build_dll.bat --avx2
```

脚本会自动检测本机 64 位 Visual Studio (MSVC) 或 MinGW-w64 `g++`。

---

## 致谢与立绘素材协议声明

- `飘带插件/piaodai_max/themes/` 目录内置的 16 张 AI 娘角色透明立绘，源自社区二创设定（**ZipZipPipe / 上善无形 / [genderswapai.com AI 娘化图鉴](https://genderswapai.com/zh-CN/ai-gijinka)**），经透明抠像与暗色背景去白边处理后仅作为插件界面非商业装饰主题使用。
- 上述角色立绘素材遵循 **[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans)**（署名-非商业性使用-相同方式共享 4.0 国际）协议，请勿将内置立绘素材用于商业用途；如用于商业分发或自定义外观，可在插件「设」弹窗中关闭立绘背景或替换为自有背景图。
