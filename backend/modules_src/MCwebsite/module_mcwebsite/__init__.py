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
    auth/              access.py (sessions, roles), routes.py (login / me / my sessions),
                       sessions.py and logins.py (tables), password.py (AuthMe password changes)
    servers/           directory.py (authentication server, data servers, plugin requests)
    widgets/           catalog.py (widgets, sizes, viewer settings), layout.py (tabs and the
                       10-column grid), routes.py (/api/widget/…)
    settings/          accounts.py (table), routes.py (/api/settings)
    css/               store.py (public CSS library), routes.py (/api/css…)
    skins/             store.py, routes.py (copies through SkinsRestorer), library.py (server
                       skin library: SkinsRestorer custom skins)
    inventory/         routes.py (contents, potions, heads, shulker / Slimefun backpacks,
                       resource packs); icons/ layers.py, resolve.py, render.py, download.py
    plugins/           catalog.py (web required / optional / unrelated), latest.py (newest
                       versions), routes.py (plugin check widget)
    map/               routes.py (dynmap proxy, sandboxed)
    feedback/          routes.py (versions, GitHub issues)
    export/            data export jobs: store.py, collect.py, pack.py, queue.py, routes.py
    share/             file sharing: store.py, files.py, routes.py
    audit/             sensitive-operation log: store.py, routes.py
    web/               static files (index.html, assets/)
    scripts/           certificate renewal scripts
"""
from .module import WebsiteModule, setup  # noqa: F401
