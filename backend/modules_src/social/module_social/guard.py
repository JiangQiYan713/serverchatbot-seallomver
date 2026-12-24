"""Silent security checks (1.9): script attempts in messages and profiles, and profile links that could
cost other players their account.

Nothing here refuses anything: the message is sent as before (the allow-list in rich.clean has already
taken the script out, so others get the harmless rest), the profile is saved, and the management team
gets a silent alert (敏感操作记录 → 安全提醒, through module_MCwebsite's ``security_alert``).

A suspicious link in a profile is only shown to its author; everybody else sees its text without the
link (the browser gets the list in ``blockedLinks``). A link is suspicious when it

* hides its real host behind ``@`` (``https://mc.example.com@evil.top/``: the site is ``evil.top``);
* looks like this site's address without being it (``mc-example.com``, ``example.com.evil.top``,
  ``exarnple.com``), or uses a punycode (``xn--``) name, which can look like any other name;
* goes to a bare IP address (not this site's);
* downloads a program (.exe .jar .bat .apk … : token stealers come as "mods" and "tools");
* points at this site's own ``/api/`` (a link that pretends to be an action of the site).
"""
from __future__ import annotations

import html
import ipaddress
import re
from urllib.parse import unquote, urlsplit

# what the browser's Markdown makes a link (web/common.js INLINE, groups 9 and 10); tried at every "[", so every
# link the browser could make is looked at, with exactly the URL the browser puts in href
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", re.I)
_PROGRAM = re.compile(r"\.(exe|scr|bat|cmd|com|msi|msix|ps1|vbs|vbe|js|jse|wsf|hta|jar|apk|xapk|lnk|reg|dll|cpl|"
                      r"pif|appimage|dmg|pkg|deb|rpm|sh|run)$", re.I)
_SCRIPT = [
    (re.compile(r"<\s*script\b", re.I), "<script>"),
    (re.compile(r"<[^>]*[\s/\"']on[a-z]{3,}\s*=", re.I), "事件属性（onerror= / onclick= …）"),
    (re.compile(r"(javascript|vbscript|livescript)\s*:", re.I), "javascript: 网址"),
    (re.compile(r"data\s*:\s*text/html", re.I), "data:text/html"),
    (re.compile(r"<\s*(iframe|frame|frameset|object|embed|applet|base|meta|form|link|template)\b", re.I), "危险标签"),
    (re.compile(r"\bsrcdoc\s*=", re.I), "srcdoc="),
    (re.compile(r"expression\s*\(", re.I), "CSS expression()"),
]


def script_attempt(raw: object) -> list[str]:
    """What in this text tried to run code in other players' browsers ([] = nothing)."""
    if not isinstance(raw, str) or "<" not in raw and ":" not in raw:
        return []
    text = html.unescape(unquote(html.unescape(raw)))
    compact = re.sub(r"[\x00-\x20]+", "", text)        # jav&#9;ascript: — browsers ignore tabs and line breaks there
    return [label for pattern, label in _SCRIPT if pattern.search(text) or pattern.search(compact)]


def snippet(raw: str, limit: int = 300) -> str:
    return raw if len(raw) <= limit else raw[:limit] + "…"


def _ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _base(host: str) -> str:
    """The registered domain: mc.example.com → example.com, play.example.com.cn → example.com.cn."""
    labels = [p for p in host.lower().split(".") if p]
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in {"com", "net", "org", "gov", "edu", "co", "ac", "or", "ne"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _site_names(hosts: frozenset[str] | set[str]) -> list[tuple[str, str]]:
    """(host, its main name) for each of this site's host names that is a real domain: mc.example.com → example."""
    names = []
    for host in hosts:
        if _ip(host) or "." not in host:
            continue
        main = _base(host).split(".")[0]
        if len(main) >= 3:
            names.append((host.lower(), main))
    return names


def _near(a: str, b: str) -> bool:
    """One letter changed, added or left out (exarnple / exampe), or rn↔m, 0↔o, 1↔l look-alikes."""
    if a == b:
        return False
    swap = str.maketrans({"0": "o", "1": "l", "3": "e", "5": "s", "@": "a"})
    if a.replace("rn", "m").translate(swap) == b.replace("rn", "m").translate(swap):
        return True
    if abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 5:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def link_reason(url: str, hosts: frozenset[str] | set[str]) -> str:
    """Why this link could harm someone's account ("" = it looks fine)."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return "无法解析的网址"
    if "@" in parts.netloc:
        return f"网址里带 @：真正打开的是 @ 后面的 {host or '?'}，前面的只是伪装"
    if not host:
        return "没有主机名的网址"
    own = {h.lower() for h in hosts}
    same_site = host in own or any(_base(host) == _base(h) for h in own if not _ip(h) and "." in h)
    if same_site:
        path = unquote(parts.path).lower()
        if path.startswith("/api/") and not path.startswith("/api/ext/social/file/"):
            return "指向本站接口的链接（可能伪装成本站的操作）"
        return ""
    if any(label.startswith("xn--") for label in host.split(".")):
        return "国际化域名（xn--），字形可能仿冒其他网站"
    if _ip(host):
        return "直接用 IP 地址的网址"
    labels = host.split(".")
    for site, main in _site_names(own):
        if (len(main) >= 4 and main in host) or any(_near(label, main) for label in labels):
            return f"和本站地址（{site}）相似但不是本站"
    if _PROGRAM.search(unquote(parts.path)):
        return "下载可执行程序（可能是盗号木马）"
    return ""


def link_problems(markdown: str, hosts: frozenset[str] | set[str]) -> dict[str, str]:
    """{url: reason} of the suspicious links in a profile."""
    found: dict[str, str] = {}
    text = markdown or ""
    start = text.find("[")
    while start != -1 and len(found) < 200:
        match = _LINK.match(text, start)
        if match and match.group(2) not in found:
            reason = link_reason(match.group(2), hosts)
            if reason:
                found[match.group(2)] = reason
        start = text.find("[", start + 1)
    return found
