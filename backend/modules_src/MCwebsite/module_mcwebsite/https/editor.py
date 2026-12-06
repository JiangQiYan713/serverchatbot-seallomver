"""Changing the HTTPS settings from the website (owner only).

The owner picks a mode and fills in what it needs; the new certificate is
obtained first (a Cloudflare request, a self-signed certificate, or the
files are checked), and only when that works are the `https` keys of
config_MCwebsite.yml rewritten in place (comments and the rest of the file
stay) and the running site switched to the new certificate.

`https.renew.command` runs a shell command, so it is never set from the
website; it stays as the config file says.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from .certs import CLOUDFLARE_VALIDITY, MODES, HttpsOptions

HOSTNAME = re.compile(r"(\*\.)?[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*")
# Ports Cloudflare proxies HTTPS on (others need an Origin Rule or a direct connection).
CLOUDFLARE_PORTS = (443, 2053, 2083, 2087, 2096, 8443)
TOKEN_FILE = "certs/cloudflare-token.txt"


class HttpsEditError(Exception):
    pass


def _hostnames(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(",", "\n").splitlines()
    result = []
    for item in items:
        host = str(item).strip().lower()
        if not host:
            continue
        if len(host) > 253 or not (HOSTNAME.fullmatch(host) or _is_ip(host)):
            raise HttpsEditError(f"域名或 IP 无效：{host}")
        if host not in result:
            result.append(host)
    if len(result) > 20:
        raise HttpsEditError("最多 20 个域名")
    return result


def _is_ip(host: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _data_path(value: Any, default: str) -> str:
    """A certificate path inside data_MCwebsite/ (relative, no "..")."""
    text = str(value or "").strip().replace("\\", "/") or default
    pure = PurePosixPath(text)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts or re.match(r"^[A-Za-z]:", text):
        raise HttpsEditError("证书文件路径只能是 data_MCwebsite/ 里的相对路径（例如 certs/fullchain.pem）")
    return pure.as_posix()


def current_settings(raw_https: Any, options: HttpsOptions, port: int) -> dict[str, Any]:
    """What the form shows (never the token itself)."""
    raw = raw_https if isinstance(raw_https, dict) else {}
    files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
    renew = raw.get("renew") if isinstance(raw.get("renew"), dict) else {}
    return {
        "mode": options.mode,
        "modes": list(MODES),
        "hostnames": list(options.hostnames),
        "certFile": str(files.get("cert", "") or "certs/fullchain.pem"),
        "keyFile": str(files.get("key", "") or "certs/privkey.pem"),
        "tokenSet": bool(options.cloudflare_token),
        "validityDays": options.cloudflare_validity_days,
        "validityChoices": list(CLOUDFLARE_VALIDITY),
        "renewBeforeDays": options.renew_before_days,
        "useRouteProxy": options.use_route_proxy,
        "renewCommand": bool(str(renew.get("command", "") or "").strip()),
        "port": port,
        "cloudflarePorts": list(CLOUDFLARE_PORTS),
    }


def plan_update(data: dict[str, Any], raw_https: Any, options: HttpsOptions) -> tuple[dict[str, Any], str | None]:
    """(the new raw `https` section, a new Cloudflare token to save or None)."""
    raw = json.loads(json.dumps(raw_https if isinstance(raw_https, dict) else {}))
    mode = str(data.get("mode", "")).strip()
    if mode not in MODES:
        raise HttpsEditError("请选择证书方式")
    hostnames = _hostnames(data.get("hostnames"))
    if mode != "files" and not hostnames:
        raise HttpsEditError("请至少填写一个域名或 IP")
    raw["mode"] = mode
    raw["hostnames"] = hostnames
    files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
    raw["files"] = files
    if mode == "files":
        files["cert"] = _data_path(data.get("certFile"), "certs/fullchain.pem")
        files["key"] = _data_path(data.get("keyFile"), "certs/privkey.pem")
    cloudflare = raw.get("cloudflare") if isinstance(raw.get("cloudflare"), dict) else {}
    raw["cloudflare"] = cloudflare
    token = str(data.get("token", "") or "").strip()
    new_token = None
    if token:
        if len(token) > 200 or not re.fullmatch(r"[A-Za-z0-9_\-.]+", token):
            raise HttpsEditError("Cloudflare API 令牌格式不对（只含字母、数字、-、_、.）")
        new_token = token
    try:
        validity = int(data.get("validityDays", options.cloudflare_validity_days))
    except (TypeError, ValueError) as error:
        raise HttpsEditError("证书有效期无效") from error
    if validity not in CLOUDFLARE_VALIDITY:
        raise HttpsEditError("证书有效期只能是 " + " / ".join(map(str, CLOUDFLARE_VALIDITY)) + " 天")
    cloudflare["validity_days"] = validity
    if mode == "cloudflare_origin" and not new_token and not options.cloudflare_token:
        raise HttpsEditError("请填写 Cloudflare API 令牌")
    try:
        renew_before = int(data.get("renewBeforeDays", options.renew_before_days))
    except (TypeError, ValueError) as error:
        raise HttpsEditError("续期提前天数无效") from error
    raw["renew_before_days"] = max(1, min(365, renew_before))
    renew = raw.get("renew") if isinstance(raw.get("renew"), dict) else {}
    raw["renew"] = renew
    renew["use_route_proxy"] = bool(data.get("useRouteProxy", options.use_route_proxy))
    return raw, new_token


def save_token(data_dir: Path, config_base: Path, token: str) -> str:
    """Writes the token to data_MCwebsite/certs/cloudflare-token.txt (only
    the owner of the process can read it) and returns the path to put in
    https.cloudflare.api_token_file (relative to DataAndConfig/)."""
    path = data_dir / TOKEN_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    os.replace(temporary, path)
    try:
        return Path(os.path.relpath(path, config_base)).as_posix()
    except ValueError:  # another drive on Windows
        return str(path)


# ------------------------------------------------------------ YAML rewriting


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _content(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def _find(lines: list[str], path: list[str]) -> tuple[int, int, int] | None:
    """(key line, end of its block, indent) of a dotted path in block YAML."""
    start, end, indent = -1, len(lines), -1
    for key in path:
        child = next((_indent(lines[i]) for i in range(start + 1, end) if _content(lines[i])), None)
        if child is None or child <= indent:
            return None
        pattern = re.compile(rf"^ {{{child}}}{re.escape(key)}\s*:")
        found = next((i for i in range(start + 1, end) if pattern.match(lines[i])), None)
        if found is None:
            return None
        block_end = found + 1
        while block_end < end and (not _content(lines[block_end]) or _indent(lines[block_end]) > child):
            block_end += 1
        while block_end > found + 1 and not _content(lines[block_end - 1]):
            block_end -= 1
        start, end, indent = found, block_end, child
    return start, end, indent


def _render(key: str, value: Any, indent: int) -> list[str]:
    pad = " " * indent
    if isinstance(value, list):
        if not value:
            return [f"{pad}{key}: []"]
        return [f"{pad}{key}:"] + [f"{pad}  - {json.dumps(item, ensure_ascii=False)}" for item in value]
    return [f"{pad}{key}: {json.dumps(value, ensure_ascii=False)}"]


def set_value(text: str, path: list[str], value: Any) -> str:
    """``text`` with the key at ``path`` set to ``value`` (scalar or list of
    scalars); a missing key is added at the end of its parent block."""
    lines = text.splitlines()
    found = _find(lines, path)
    if found is not None:
        start, end, indent = found
        # keep a trailing comment on the key line out: the value changed
        lines[start:end] = _render(path[-1], value, indent)
        return "\n".join(lines) + "\n"
    parent = _find(lines, path[:-1]) if len(path) > 1 else (-1, len(lines), -2)
    if parent is None:
        if len(path) > 1:
            text = set_value(text, path[:-1], {})
            return set_value(text, path, value)
        raise HttpsEditError("无法修改配置文件")
    start, end, indent = parent
    child = next((_indent(lines[i]) for i in range(start + 1, end) if _content(lines[i])), indent + 2)
    if isinstance(value, dict):
        block = [f"{' ' * child}{path[-1]}:"]
    else:
        block = _render(path[-1], value, child)
    if start >= 0 and lines[start].rstrip().endswith("{}"):
        lines[start] = lines[start].rstrip()[:-2].rstrip()
    lines[end:end] = block
    return "\n".join(lines) + "\n"


EDITED_KEYS = (
    ("mode",), ("hostnames",), ("files", "cert"), ("files", "key"),
    ("cloudflare", "api_token"), ("cloudflare", "api_token_file"), ("cloudflare", "validity_days"),
    ("renew_before_days",), ("renew", "use_route_proxy"),
)


def write_config(config_path: Path, backup_dir: Path, raw_https: dict[str, Any]) -> None:
    """Rewrites the https keys of config_MCwebsite.yml (backup first) and
    checks the result reads back as intended."""
    from app.config.settings import load_yaml

    text = config_path.read_text(encoding="utf-8")
    for keys in EDITED_KEYS:
        value: Any = raw_https
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        if value is None:
            continue
        text = set_value(text, ["https", *keys], value)
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(config_path, backup_dir / f"{config_path.stem}-{datetime.now():%Y%m%d-%H%M%S}-https{config_path.suffix}")
    temporary = config_path.with_name(config_path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    written = load_yaml(temporary)
    check = (written or {}).get("https") if isinstance(written, dict) else None
    for keys in EDITED_KEYS:
        want: Any = raw_https
        got: Any = check
        for key in keys:
            want = want.get(key) if isinstance(want, dict) else None
            got = got.get(key) if isinstance(got, dict) else None
        if want is not None and want != got:
            temporary.unlink(missing_ok=True)
            raise HttpsEditError("配置文件的格式无法自动修改，请直接编辑 config_MCwebsite.yml 的 https 部分")
    os.replace(temporary, config_path)
