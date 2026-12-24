"""module_plugins: 插件检测 (moved out of module_MCwebsite in its 2.12.0-beta.1).

The widget ``plugins`` lists every plugin of the servers the viewer is OP of (from module_MCwebsite's cached
web.plugins reports), sorts them by what the website needs and looks newest versions up on request
(``POST /api/plugins/check``, the URL it always had).

Tree:
    module.py   PluginsModule: options (config_plugins.yml, else the old ``plugins`` settings)
    catalog.py  which plugins the website needs / can use, per server role
    latest.py   newest versions from Modrinth, Hangar, SpigotMC, GitHub (cached)
    web.py      the website extension
"""
from .module import PluginsModule, setup  # noqa: F401
