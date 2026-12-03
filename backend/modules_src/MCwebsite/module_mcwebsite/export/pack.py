"""Packs a staging folder into a password-protected zip (WinZip AES-256).

AES zips open in 7-Zip, WinRAR, Bandizip, macOS Archive Utility (Keka) and
`7z x`; Windows Explorer's built-in zip support cannot open AES-encrypted
archives — 说明 inside the package says so.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

README = """MatrixChatBridge 游戏数据导出
==============================

玩家：{name}（UUID {uuid}）
生成时间：{created}
网站：{title}（module_MCwebsite {version}）

本压缩包使用 AES-256 加密，请用 7-Zip、WinRAR、Bandizip 等软件打开
（Windows 资源管理器自带的“解压缩”不支持 AES 加密）。

每个文件的来源（哪台服务器、插件的哪个请求或网站的哪张表、采集时间、SHA-256）
都写在 MANIFEST.json 里，下面是简表：

{table}
{warnings}"""


def pack(staging: Path, target: Path, password: str, manifest: dict[str, Any]) -> int:
    """Writes ``target``; returns its size."""
    import pyzipper

    lines = []
    for entry in manifest["files"]:
        source = entry["source"]
        where = (f"服务器 {source.get('serverName', '')}（{source.get('server', '')}）· 插件请求 {source.get('request', '')}"
                 if source.get("type") == "plugin" else f"网站数据库表 {source.get('table', '')}")
        lines.append(f"- {entry['path']}  ←  {where}  · {source.get('collected', '')}")
    warnings = ""
    if manifest.get("warnings"):
        warnings = "\n未能采集的内容：\n" + "\n".join(f"- {w}" for w in manifest["warnings"]) + "\n"
    readme = README.format(table="\n".join(lines) or "（没有数据）", warnings=warnings, **manifest["meta"])
    temporary = target.with_name(target.name + ".part")
    with pyzipper.AESZipFile(temporary, "w", compression=pyzipper.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as archive:
        archive.setpassword(password.encode("utf-8"))
        archive.setencryption(pyzipper.WZ_AES, nbits=256)
        archive.writestr("说明.txt", readme.replace("\n", "\r\n").encode("utf-8"))
        archive.writestr("MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
        for entry in manifest["files"]:
            archive.write(staging / entry["path"], entry["path"])
    temporary.replace(target)
    return target.stat().st_size
