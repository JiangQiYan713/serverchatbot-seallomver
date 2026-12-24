"""module_export: 数据导出 (moved out of module_MCwebsite in its 2.12.0-beta.1).

A player packs their own data (account and Matrix binding, PlaceholderAPI values, inventory, player data files,
skin library, website records) into a password-protected zip, in the background; the widget ``export`` follows
the job, downloads and deletes the package and can open a package to look inside. URLs: /api/exports… (as before).

Tree:
    module.py   ExportModule: options (config_export.yml, else the old ``export`` settings), the job queue,
                moving module_MCwebsite's jobs and packages over once
    store.py    export.db
    queue.py    ExportQueue: runs the jobs a few at a time
    collect.py  what goes into a package
    pack.py     the encrypted zip, MANIFEST.json, 说明.txt
    inspect.py  reading a package back for the page
    web.py      the website extension
"""
from .module import ExportModule, setup  # noqa: F401
