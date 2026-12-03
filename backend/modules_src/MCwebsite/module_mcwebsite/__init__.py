"""module_MCwebsite: an HTTPS page for players.

Players log in with their Minecraft name and AuthMe password (checked by the
MC plugin on the authentication server through module_MCserver), or enter as
guests. Player data (placeholders, inventories, skins, data files) comes from
every connected server that runs the plugin.

Tree:
    module.py          WebsiteModule (start / stop / loops / console) and setup()
    config/options.py  config_MCwebsite.yml → WebsiteOptions
    https/certs.py     self-signed / files / Cloudflare Origin CA certificates
    bundled/sync.py    copies web/ and scripts/ into the data folder
    core/              app.py (WebApp + routes), http.py (ApiError, limits), security.py
                       (headers, CSRF, client IP), store.py + records.py (website.db)
    auth/              access.py (sessions, roles), routes.py (login / me), sessions.py and
                       logins.py (tables), password.py (AuthMe password changes)
    servers/           directory.py (authentication server, data servers, plugin requests)
    widgets/           catalog.py (widgets, viewer settings), routes.py (/api/widget/…)
    settings/          accounts.py (table), routes.py (settings, custom CSS)
    skins/             store.py, routes.py (skin library through SkinsRestorer)
    inventory/         routes.py; icons/ layers.py, resolve.py, render.py, download.py
    players/           cache.py (last online values)
    export/            data export jobs: store.py, collect.py, pack.py, queue.py, routes.py
    share/             file sharing: store.py, files.py, routes.py
    audit/             sensitive-operation log: store.py, routes.py
    web/               static files (index.html, assets/)
    scripts/           certificate renewal scripts
"""
from .module import WebsiteModule, setup  # noqa: F401
