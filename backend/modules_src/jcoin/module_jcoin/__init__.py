"""module_jcoin: an in-game currency bound to Minecraft names, and tasks that pay it.

Needs module_MCwebsite (the widgets 代币 / 任务 / 代币管理 are added through its
"website" service); with module_MCserver and a 2.0.0-alpha.2+ plugin the tasks
are checked on every server and %jcoin_value% / %jcoin_top% are filled in game.

Tree:
    module.py      JcoinModule: check loop, balance sync to the plugins, setup()
    store.py       jcoin.db: balances, ledger, settings, tags, tasks, completions, progress
    conditions.py  the condition text of a task (papi / ajlb / parkour / server / start / progress)
    tasks.py       periods (once / daily / weekly / monthly / hours:N) and the example tasks
    web.py         the website extension: widgets, /api/ext/jcoin/…, the 账号信息 line
    web/jcoin.js   the widgets in the browser
"""
from .module import JcoinModule, setup  # noqa: F401
