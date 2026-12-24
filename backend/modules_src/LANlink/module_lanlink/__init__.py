"""module_LANlink: 其他功能 (moved out of module_MCwebsite in its 2.12.0-beta.1).

Owners set buttons that open a panel inside the server's LAN (a UPS panel, a router …); the website forwards
/lan/<key>/<slug>/… to it, so the address never reaches the browser (see proxy.py for the rules).

Tree:
    module.py  LANlinkModule: lanlink.db (module_MCwebsite's lan_links copied once, same slugs)
    store.py   lanlink.db
    proxy.py   address checks and rewriting (HTML, CSS, cookies, redirects)
    web.py     the website extension: widget ``links``, /api/links…, /lan/…
"""
from .module import LANlinkModule, setup  # noqa: F401
