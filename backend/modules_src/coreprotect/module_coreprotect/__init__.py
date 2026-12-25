"""module_coreprotect: CoreProtect lookups, rollbacks and restores on the website.

Needs module_MCserver, module_MCwebsite (the CoreProtect widget) and a 2.12.0-beta.14+ plugin (coreprotect.*) on
servers with CoreProtect (2.12.0-beta.16+ and CoreProtect CE 23+ for the kinds besides block / click / kill:
chat, command, container, item, inventory, session, sign, username). The plugin calls CoreProtect's API (the database stays CoreProtect's own: SQLite, MySQL
or DuckDB) and checks the website account's coreprotect.lookup / .rollback / .restore on that server.

Tree:
    module.py      CoreProtectModule: options, servers with CoreProtect, plugin requests, setup()
    web.py         the website extension: widget, /api/ext/coreprotect/…
    web/coreprotect.js  the widget in the browser
"""
from .module import CoreProtectModule, setup  # noqa: F401
