-- 飘带插件 v2.6.2 · 拖入 3ds Max 视口卸载脚本
(
    local thisFile = getSourceFileName()
    if thisFile == undefined or thisFile == "" then (
        messageBox "请将此 .ms 文件直接拖入 3ds Max 视口运行。" title:"飘带插件卸载"
    ) else (
        global g_piaodai_max_src_dir = getFilenamePath thisFile
        global g_piaodai_max_user_scripts = getDir #userScripts
        global g_piaodai_max_user_macros = getDir #userMacros
        global g_piaodai_max_action = "uninstall"
        local pyInstaller = g_piaodai_max_src_dir + "piaodai_max\\installer.py"
        if doesFileExist pyInstaller then (
            python.ExecuteFile pyInstaller
        ) else (
            messageBox ("未找到卸载模块：\n" + pyInstaller) title:"飘带插件卸载失败"
        )
    )
)
