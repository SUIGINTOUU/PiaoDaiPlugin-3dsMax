-- 飘带插件 v2.6.2 · 拖入 3ds Max 视口自动安装脚本
(
    local thisFile = getSourceFileName()
    if thisFile == undefined or thisFile == "" then (
        messageBox "请将此 .ms 文件直接拖入 3ds Max 视口运行，或在 MAXScript 编辑器中运行。" title:"飘带插件安装"
    ) else (
        global g_piaodai_max_src_dir = getFilenamePath thisFile
        global g_piaodai_max_user_scripts = getDir #userScripts
        global g_piaodai_max_user_macros = getDir #userMacros
        global g_piaodai_max_action = "install"
        local pyInstaller = g_piaodai_max_src_dir + "piaodai_max\\installer.py"
        if doesFileExist pyInstaller then (
            python.ExecuteFile pyInstaller
        ) else (
            messageBox ("未找到安装模块：\n" + pyInstaller + "\n\n请先完整解压压缩包后再拖入安装脚本。") title:"飘带插件安装失败"
        )
    )
)
