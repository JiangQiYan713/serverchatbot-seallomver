"""module_resourcepack: resource pack hosting on the website (owner only).

Needs module_MCwebsite 2.11.0-beta.12+ (its "website" service: the 材质包托管 widget, uploads streamed to
disk, and /pub/resourcepack/<sha1>.zip which the Minecraft client downloads without logging in).

Tree:
    module.py      ResourcePackModule: options, setup()
    packs.py       zip checks (pack.mcmeta, pack_format, description), sha1, server.properties escaping
    store.py       resourcepack.db: folders (a tree) and packs; the zips are data/packs/<sha1>.zip
    web.py         the website extension: widget, /api/ext/resourcepack/…, public downloads
    web/resourcepack.js  the widget in the browser
"""
from .module import ResourcePackModule, setup  # noqa: F401
