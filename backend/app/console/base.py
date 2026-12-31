"""Console constants: stop words, the restart signal, the help text."""
from __future__ import annotations

import logging

LOGGER = logging.getLogger("matrix_bridge.console")


STOP_COMMANDS = {"stop", "end", "exit", "quit"}


RESTART_SIGNAL = "\x00restart"


SHELL_HELP = [
    "stop  停止机器人",
    "status  状态（后台、Matrix 连接、模块、已连接服务器与插件版本）",
    "matrix retry  Matrix 未连接、正在等待重试时立即重试",
    "reload  重新读取配置并重新加载全部模块（不重启进程、不重装依赖）",
    "module  查看已加载模块和未能加载的原因",
    "module check  检查 GitHub 上各模块的新版本和可安装的模块",
    "module update <模块名>|all  更新一个或全部可更新的模块（完成后自动 reload）",
    "module install <模块名>  安装新模块（完成后自动 reload）",
    "vpnlist / vpnlist scan  查看线路 / 立即重新检测",
    "update check / update confirm  检查更新 / 下载更新并重启",
    "migrate dataandconfig [confirm]  把旧版 config.yml + data/ 拆分到 DataAndConfig/",
    "help  查看本帮助",
]
