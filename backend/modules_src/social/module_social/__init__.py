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
    store.py       social.db: schema, names, profiles, privacy, follows, channels,
                   messages, red packets, the bridge
    team_store.py  social.db: teams, requests, blacklist, member history, pool
    web.py         the website extension: widgets and /api/ext/social/…
    profiles.py, channels.py, dms.py, teams.py, exports.py, packets.py
                   the /api/ext/social/… routes, one area each (mixins of web.py)
    rich.py        message text: the allow-listed HTML subset, plain text, exports
    redpackets.py  splitting a red packet (even / random with a standard deviation)
    profile_css.py the CSS a profile popup is drawn with
    web/common.js  requests, dialogs, Markdown / rich text, the profile popup
    web/chat.js    the chat view; web/composer.js the input and its toolbar
    web/social.js  the personal widgets; web/teams.js the team widgets
"""
from .module import SocialModule, setup  # noqa: F401
