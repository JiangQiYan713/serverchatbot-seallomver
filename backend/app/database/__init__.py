"""Console database (``DataAndConfig/data_console/bridge.db`` / module data).

Tree:
    models.py      row dataclasses
    store.py       Database: the connection + row converters, composed of
    schema.py      table creation and upgrades
    admins.py      Matrix administrators
    servers.py     registered servers, tokens, audit log
    bindings.py    Matrix ⇄ game account bindings
    reconnect.py   reconnect-guard mutes
    settings.py    key/value settings
    ledger.py      processed message IDs
    avatars.py     cached player avatars

``from app.database import Database, Binding, …`` keeps working for modules.
"""
from .models import (  # noqa: F401
                     AuditEntry,
                     Binding,
                     BindingConflict,
                     MatrixAdmin,
                     PlayerAvatar,
                     ReconnectMute,
                     Server,
)
from .store import Database  # noqa: F401
