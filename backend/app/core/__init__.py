"""The running bot.

Tree:
    bot.py        BotCore: state, run loop, WebSocket listener; composed of
    host.py         ModuleHost: load / check / start / stop modules (LoadedModule)
    rooms.py        MatrixSession: login, main room, aliases, sync callbacks
    messages.py     MatrixMessages: incoming messages, outgoing notices
    admin.py        ShellCommands: #help #module #admin
    console.py      ConsoleBridge: status and module console commands
    watch.py        UpdateWatch: shell / module release checks
    commands.py   command words and parse_command()
    layout.py     where config and data live (legacy config.yml or DataAndConfig/)
    migrate.py    migrate dataandconfig: legacy layout → DataAndConfig/
"""
from .bot import BotCore  # noqa: F401
from .commands import parse_command  # noqa: F401
from .host import LoadedModule  # noqa: F401
