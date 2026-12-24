"""module_birthday: 生日 (moved out of module_MCwebsite in its 2.12.0-beta.1).

Players set their birthday once (the widget ``birthday``); managers change anyone's and set gifts — console
commands run on chosen servers when the player is online on the day (``birthdays``, 生日管理). On the day the
page celebrates (module_MCwebsite asks :meth:`BirthdayWeb.is_birthday` for /api/me) and the servers greet.

Tree:
    module.py   BirthdayModule: options (config_birthday.yml, else the old ``birthdays`` settings),
                moving module_MCwebsite's tables over once, the greeting loop
    store.py    birthday.db
    days.py     dates (29 February, days to / since)
    gifts.py    gift commands
    web.py      the website extension
"""
from .module import BirthdayModule, setup  # noqa: F401
