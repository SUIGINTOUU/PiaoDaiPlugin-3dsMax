# -*- coding: utf-8 -*-
"""飘带插件 · 内置功能上手指南弹窗叶子模块。"""

from . import __version__
from .qt_compat import QtWidgets

HELP_HTML_ZH_BASE = f"""
<h2 style="color:#7dd3f5; margin-bottom:4px;">飘带插件 v{__version__} · 上手指南</h2>
<p style="color:#aeb8c4;">支持 3ds Max 2022 ~ 2027，普通 Bone、FK 控制器和 Biped (CS) 骨骼都能直接用。</p>
<hr/>

<h3 style="color:#f5c26b;">一、三步出效果</h3>
<ol>
  <li><b>选骨骼链</b>：在视口里选一条或多条飘带的第一节根骨，点<b>「自动拾取子链」</b>就会把整串子骨一起抓进来。</li>
  <li><b>开实时预览</b>：点<b>「▶ 开启实时预览」</b>，直接播放时间轴或拖角色身体，飘带会边拖边动；按住底栏<b>「原画」</b>可随时对比未加飘带前的原姿态。</li>
  <li><b>烘焙交付</b>：调顺眼了点<b>「烘焙惯性跟随到骨骼」</b>即可把旋转写进关键帧（绝不打乱位置和缩放轨道）。</li>
</ol>

<h3 style="color:#f5c26b;">二、常用页签说明</h3>
<ul>
  <li><b>跟随 (Follow)</b>：默认用原版手感 SpringMagic 子帧追踪，调<b>跟随硬度</b>和<b>首节摆幅</b>就能出大部分效果；动作特别快时把<b>子帧细分 (Subs)</b> 调到 2~4，弧线更圆顺。走跑循环直接勾<b>「无缝循环」</b>；需要微风可展开<b>「进阶微调」</b>调风力和风向。</li>
  <li><b>多层衣摆队列</b>：做道袍、汉服等里外多层分片裙摆时，可点跟随页底部<b>「多层衣摆队列 ↗」</b>打开平级独立窗口（最小化或关闭主面板均不受影响），按里→中→外存好各层，点一次由里到外依次烘焙，外层会自动避开刚烘好的里层蒙皮模型。</li>
  <li><b>造型 (Shape)</b>：拖圆盘可以快速拗出 C 弯/S 弯，拖圆盘左侧竖条只调前后、底边横条只调左右，上面框里可以直接敲度数。</li>
  <li><b>波浪 (Wave)</b>：做风吹起伏循环，支持首帧渐入、中间手 K 对齐和多链错开。</li>
  <li><b>曲线精修（独立页签）</b>：针对烘焙后满帧或稀疏曲线（Bone/FK 与 Biped 通用），提供 ① 总幅度 + X/Y/Z 三轴独立旋转倍率 (默认 1.0，支持压平/放大/反向) + 末梢递进 + 3D 平滑去抖（默认父骨骼局部空间，角色转身不甩炸）；② 整段重采样错帧（整体偏移 + 逐节阶梯 + 循环卷绕）；③ 默认「保原帧」三选一模式（保原帧 / 自动抽帧 / 逐帧）+ 红X/绿Y/蓝Z 色标 + ◄ ► 推拉错帧；完整接入底栏「实时预览」与「原画」对比，全面兼容 CS (Biped) 共用轨道脊椎与普通 Bone/FK。</li>
  <li><b>动作与姿态库（顶栏「库」或独立工具栏「飘带动作库」）</b>：完全脱离主面板运行的 Studio Library 风格窗口，支持目录树、卡片尺寸调节、右键移动/复制到目录、Anim 悬停搓帧与质心镜像。</li>
</ul>
"""

HELP_HTML_ZH_COLLISION = """
<h3 style="color:#f5c26b;">三、防穿模（局部蒙皮 / 贴身不炸开 / 所见即所得力场）</h3>
<ul>
  <li><b>从骨骼抓蒙皮</b>：在碰撞页选中 CS 大腿/小腿或里裙骨骼，点<b>「+ 从骨骼抓蒙皮」</b>，即使角色模型被冻结，也能自动只截取这些骨骼驱动的局部皮肤面片当作精确变形碰撞体。</li>
  <li><b>全 7 种代理体 + 容纳与独立边距</b>：支持球、胶囊、锥台胶囊、椭球、盒体 (OBB)、容纳套筒与单向挡板；每条碰撞体均可独立切换<b>「内凹容纳」</b>（紫色示意壳，把飘带锁在套筒/腔体内部）与<b>「独立边距」</b>。</li>
  <li><b>紧贴初始不炸开</b>：默认勾选，第 0 帧本来就紧贴身体的裙子/衣袖不会猛地鼓包炸开，但腿踢过来时照样零穿模挡住。</li>
  <li><b>所见即所得边距壳</b>：半透明壳画到哪，碰撞力场就只作用到哪（壳外零隐形推力）；调大<b>「软缓冲」</b>是在壳内提前柔和滑开。</li>
  <li><b>双链中间不穿帮</b>：点<b>「拾取飘带模型 (Skin)」</b>（冻结时选着骨骼也能自动反查），两条骨链中间的布面会一起算避让；勾<b>「显布面点」</b>可直观检查采样点。</li>
  <li><b>拖地道袍 / 汉服</b>：勾上<b>「地面防穿」</b>后会展开<b>下蹲自动外铺</b>、<b>拖地摩擦</b>和<b>分层抬高</b>，蹲下不内折、走路顺滑拖地、多层落地不叠穿。</li>
</ul>
"""

HELP_HTML_ZH_TIPS = """
<h3 style="color:#f5c26b;">小技巧</h3>
<ul>
  <li>鼠标停在任何按钮或滑块上都有白话说明；<b>双击滑块名字</b>恢复默认；<b>双击圆盘或边条</b>直接归零。</li>
  <li>碰撞体列表、多层衣摆队列以及动作库的目录树/卡片全部支持 <b>Ctrl / Shift 多选</b>、<b>Delete 批量删除</b>与右键批量操作。</li>
  <li><b>「无缝循环」</b>可与底栏<b>「仅首尾 / 趋近K帧」</b>同时开启，多层衣摆队列窗内也支持镜头级一键覆盖。</li>
  <li>顶栏<b>「字」</b>可调文字大小，<b>「设」</b>可切换 16 套 AI 娘主题立绘背景（另含 2 套纯色主题）、调节可见度或自选背景图，窗口和分界线拖完会自动记住。</li>
  <li>想做非破坏修改，可以点顶栏<b>「层」</b>展开骨骼动画层新建一层再烘焙，不满意随时删层或回 Base 层对比。</li>
</ul>
"""


class HelpManualDialog(QtWidgets.QDialog):
    """内置功能说明弹窗。"""

    def __init__(self, has_collision=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("飘带插件 · 功能说明")
        self.resize(510, 540)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)

        viewer = QtWidgets.QTextBrowser()
        viewer.setOpenExternalLinks(False)
        viewer.setStyleSheet(
            "QTextBrowser { background-color: #202429; color: #dde3ea; border: 1px solid #3f454e; "
            "border-radius: 6px; padding: 10px; line-height: 1.5; }"
        )
        html = HELP_HTML_ZH_BASE + (HELP_HTML_ZH_COLLISION if has_collision else "") + HELP_HTML_ZH_TIPS
        viewer.setHtml(html)
        lay.addWidget(viewer, 1)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch()
        btn_ok = QtWidgets.QPushButton("关闭")
        btn_ok.setObjectName("primaryBtn")
        btn_ok.setMinimumWidth(72)
        btn_ok.setToolTip("关闭当前功能上手指南窗口，返回主面板继续操作。")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        lay.addLayout(btn_row)
