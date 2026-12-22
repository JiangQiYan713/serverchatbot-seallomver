"""module_FAWE: FastAsyncWorldEdit schematic libraries on the website.

Needs module_MCwebsite (widgets 结构文件库 / 结构文件管理 through its "website" service), module_MCserver and a
2.12.0-beta.9+ plugin (fawe.*) on servers with FastAsyncWorldEdit.

Tree:
    module.py      FaweModule: options, servers with FAWE, plugin requests, setup()
    schem.py       safe gzip / NBT reading of uploads (limits), Sponge v1–v3 and MCEdit layouts, danger scan
    store.py       fawe.db: website quotas, permissions seen while online, security alerts
    web.py         the website extension: widgets, /api/ext/fawe/…
    web/fawe.js    the widgets in the browser; web/viewer.js the 3D preview; web/schem-worker.js parsing + meshes
"""
from .module import FaweModule, setup  # noqa: F401
