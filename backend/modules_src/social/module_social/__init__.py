"""module_social: profiles, the public channel, follows / friends and private
messages, teams, privacy settings and the block list.

Needs module_MCwebsite 2.1.0+ (the widgets come through its "website"
service). With module_MCserver 1.5.0+ and 2.1.0+ plugins the public channel
shows the chat of every server (and sends to the servers chosen by the
moderators), and private messages reach players in game (and in-game
whispers between friends appear on the website). Red packets and team coins
need module_jcoin.

Tree:
    module.py      SocialModule: background loops (retention, red packet refunds,
                   inactive team leaders, social.enable), game events, setup()
    store.py       social.db
    rich.py        message text: the allow-listed HTML subset, plain text, exports
    redpackets.py  splitting a red packet (even / random with a standard deviation)
    web.py         the website extension: widgets and /api/ext/social/…
    web/social.js  the widgets in the browser
"""
from .module import SocialModule, setup  # noqa: F401
