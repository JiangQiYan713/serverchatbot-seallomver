"""Birthday gifts: commands the console runs on chosen servers when a player
whose birthday it is is online (once per server and day).

The text is close to an mcfunction file, with a few differences:
- one command per line, the leading / is optional; lines starting with # are comments;
- {player}, {server} and {date} are replaced (player names come from the
  server's own online list, so they are plain Minecraft names);
- ``wait <seconds>`` delays the commands after it (fractions allowed, at most
  600 seconds in total);
- each command runs as the console, not as the player or a function.
"""
from __future__ import annotations

import re
from typing import Any

MAX_COMMANDS = 50
MAX_LINE = 1000
MAX_WAIT = 600.0
_WAIT = re.compile(r"wait\s+(\d+(?:\.\d+)?)\s*s?", re.IGNORECASE)

EXAMPLE = """# 生日礼物示例：玩家生日当天上线时，在选定的服务器上由控制台依次执行下面的命令。
# 写法（和 mcfunction 相似，但有区别）：
#   · 每行一条命令，开头的 / 可写可不写；# 开头的是注释
#   · {player} 换成过生日的玩家名，{server} 换成服务器名称，{date} 换成今天的日期
#   · wait 秒数：等几秒再执行后面的命令（合计最多 600 秒）
#   · 由控制台执行；每台服务器每天只执行一次，玩家不在线时等他上线
#   · 下面是 1.20.5+ 的写法，更旧的版本请按对应版本的命令格式修改

# 原版标题
title {player} title {"text":"生日快乐！","color":"gold","bold":true}
title {player} subtitle {"text":"{player}，今天是你的生日","color":"yellow"}

# 聊天栏全服公告
tellraw @a ["",{"text":"[生日] ","color":"light_purple"},{"text":"今天是 {player} 的生日，大家快来祝福 TA 吧！","color":"yellow"}]

wait 2
# 原版粒子：玩家周围一圈不死图腾粒子
execute at {player} run particle minecraft:totem_of_undying ~ ~1 ~ 0.6 1 0.6 0.4 200 force
# 原版烟花：在玩家头顶 8 格处生成（烟花爆炸会伤到 5 格内的生物，所以放高一点）
execute at {player} run summon firework_rocket ~ ~8 ~ {LifeTime:15,FireworksItem:{id:"minecraft:firework_rocket",count:1,components:{"minecraft:fireworks":{flight_duration:1,explosions:[{shape:"large_ball",colors:[I;16711680,16766720,65535],has_twinkle:true}]}}}}
wait 1
execute at {player} run summon firework_rocket ~2 ~8 ~2 {LifeTime:15,FireworksItem:{id:"minecraft:firework_rocket",count:1,components:{"minecraft:fireworks":{flight_duration:1,explosions:[{shape:"star",colors:[I;16738740,11141375],has_trail:true}]}}}}

# 联动粒子插件（PlayerParticles；装了才有效，去掉行首的 # 启用）
# ppo {player} add heart normal

# 礼物：一块蛋糕
give {player} minecraft:cake 1
"""


class GiftError(ValueError):
    pass


def parse_commands(text: str) -> list[dict[str, Any]]:
    """[{"delay": seconds, "command": text}, …]; raises GiftError naming the line."""
    commands: list[dict[str, Any]] = []
    delay = 0.0
    for number, raw in enumerate(str(text).splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        wait = _WAIT.fullmatch(line)
        if wait:
            delay += float(wait.group(1))
            if delay > MAX_WAIT:
                raise GiftError(f"第 {number} 行：wait 合计不能超过 {int(MAX_WAIT)} 秒")
            continue
        if line.lower().startswith("wait"):
            raise GiftError(f"第 {number} 行：wait 后面要写秒数，例如 wait 2")
        line = line.lstrip("/").strip()
        if not line:
            raise GiftError(f"第 {number} 行：只有 /，没有命令")
        if len(line) > MAX_LINE:
            raise GiftError(f"第 {number} 行：命令太长（最多 {MAX_LINE} 个字符）")
        if any(ord(ch) < 32 for ch in line):
            raise GiftError(f"第 {number} 行：含有控制字符")
        commands.append({"delay": round(delay, 2), "command": line})
        if len(commands) > MAX_COMMANDS:
            raise GiftError(f"最多 {MAX_COMMANDS} 条命令")
    return commands


def fill(commands: list[dict[str, Any]], player: str, server: str, date: str) -> list[dict[str, Any]]:
    values = {"{player}": player, "{server}": server, "{date}": date}
    result = []
    for item in commands:
        text = item["command"]
        for key, value in values.items():
            text = text.replace(key, value)
        result.append({"delay": item["delay"], "command": text})
    return result
