"""module_perf: 服务器性能历史 (moved out of module_MCwebsite in its 2.12.0-beta.1).

Every ``interval_seconds`` the module asks each server for web.perf (and samples the bot backend itself) and
keeps the samples for ``keep_days``; the website widget ``perf`` draws them. The URLs stayed as they were
(``GET /api/perf``) through module_MCwebsite's extension routes.

Tree:
    module.py   PerfModule: options (config_perf.yml, else the old ``performance`` section), the sampling loop
    store.py    perf.db (samples) and the one-time copy from website.db
    metrics.py  what is kept and how the widget draws it; downsampling
    backend.py  the bot backend's own numbers
    web.py      the website extension: widget data and /api/perf
"""
from .module import PerfModule, setup  # noqa: F401
