"""其他功能 (2.11.0; module_LANlink since module_MCwebsite 2.12.0-beta.1): buttons that open a panel inside the server's LAN (a UPS panel, a router …)
through the website, in a new tab.

Owners set each button's LAN address (http / https, IP, port, optional path) and who may use it.
The address never reaches the browser: a button opens /lan/<key>/<slug>/…, where <slug> is a random
name of the button and <key> the visitor's per-session key (the one the map uses; it dies with the
session). The website forwards each request to the panel and the answer back.

* Only addresses inside the LAN are accepted (private, loopback and link-local IPs), so the website
  never becomes a proxy to the internet. https panels with self-signed certificates are accepted
  without checking the certificate (LAN only).
* ``isolate`` (default on): the panel runs like the map, with a CSP ``sandbox`` (its own origin: its
  scripts cannot read this site's cookies or call its API). A panel that needs its own login cookies
  may not work that way; turning ``isolate`` off runs it as part of this site — only for panels
  the owner trusts, because their scripts could then act as the visitor on this website.
* The login cookie of this site is never forwarded; cookies the panel sets are kept under
  /lan/<key>/<slug>/; redirects to the panel's own address are rewritten.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
from typing import Any


LOGGER = logging.getLogger("matrix_bridge.module.LANlink")
ROLES = ("guest", "player", "op", "owner")


def rank(role: str) -> int:
    return ROLES.index(role) if role in ROLES else 0

ACCESS = ("player", "op", "owner")
ACCESS_NAMES = {"player": "玩家", "op": "OP", "owner": "owner"}
MAX_LINKS = 30
MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_HTML_BYTES = 8 * 1024 * 1024
# 2.11.0-beta.3: the CSP is there for its sandbox only; any source (a panel may load its scripts or
# styles from anywhere, and 'self' does not reliably match inside a sandbox)
LAN_CSP = (
    "default-src * data: blob: 'unsafe-inline' 'unsafe-eval'; frame-ancestors 'self'; "
    "sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
)
MAX_CSS_BYTES = 4 * 1024 * 1024
# 2.11.0-beta.3: absolute paths of the panel ("/static/app.css") point at this website's root, so they
# are moved under the button's prefix: in its HTML and CSS here, and in what its scripts request by
# PATH_SHIM (fetch, XHR, WebSocket, EventSource, window.open, history, element URLs)
_HTML_URL = re.compile(rb"""(\s(?:src|href|action|poster|formaction|background|data)\s*=\s*["']?)/(?![/\\])""",
                       re.IGNORECASE)
_CSS_URL = re.compile(rb"""(url\(\s*["']?|@import\s+["'])/(?![/\\])""", re.IGNORECASE)
_HEAD_TAGS = tuple(re.compile(tag, re.IGNORECASE) for tag in
                   (rb"<head(?:\s[^>]*)?>", rb"<html(?:\s[^>]*)?>", rb"<!doctype[^>]*>"))
PATH_SHIM = """<script>(function(){var P=%(prefix)s,I=%(isolate)s,H=location.protocol+'//'+location.host,
WH=(location.protocol==='https:'?'wss:':'ws:')+'//'+location.host;
function f(u){if(u instanceof URL)u=u.href;if(typeof u!=='string')return u;
if(u.charAt(0)==='/'&&u.charAt(1)!=='/'&&u.charCodeAt(1)!==92)return u.indexOf(P)===0?u:P+u.slice(1);
for(var b of[H,WH]){if(u.indexOf(b+'/')===0){var r=u.slice(b.length);return r.indexOf(P)===0?u:b+P+r.slice(1)}}return u}
function same(u){try{return new URL(u,location.href).host===location.host}catch(e){return false}}
var F=window.fetch;if(F)window.fetch=function(i,o){if(typeof i==='string'||i instanceof URL)i=f(i);
else if(i&&i.url){var n=f(i.url);if(n!==i.url)i=new Request(n,i)}
if(I&&same(typeof i==='string'?i:i.url)){o=Object.assign({},o||{});if(!o.credentials)o.credentials='include'}
return F.call(this,i,o)};
var O=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){var a=[].slice.call(arguments);a[1]=f(String(u));
var r=O.apply(this,a);if(I&&same(a[1]))try{this.withCredentials=true}catch(e){}return r};
function wrap(N,opt){var C=window[N];if(!C)return;var W=function(u,p){var x=f(String(u));
if(opt&&I&&same(x))p=Object.assign({withCredentials:true},p||{});return p===undefined?new C(x):new C(x,p)};
W.prototype=C.prototype;['CONNECTING','OPEN','CLOSING','CLOSED'].forEach(function(k){if(k in C)W[k]=C[k]});window[N]=W}
wrap('WebSocket',false);wrap('EventSource',true);
var WO=window.open;window.open=function(){var a=[].slice.call(arguments);if(a.length)a[0]=f(a[0]);return WO.apply(this,a)};
['pushState','replaceState'].forEach(function(k){var h=history[k];history[k]=function(s,t,u){
return u==null?h.call(this,s,t):h.call(this,s,t,f(String(u)))}});
var A={src:1,href:1,action:1,poster:1,formaction:1,data:1,background:1},SA=Element.prototype.setAttribute;
Element.prototype.setAttribute=function(n,v){if(A[String(n).toLowerCase()]&&typeof v==='string')v=f(v);return SA.call(this,n,v)};
[['HTMLImageElement','src'],['HTMLScriptElement','src'],['HTMLLinkElement','href'],['HTMLAnchorElement','href'],
['HTMLFormElement','action'],['HTMLIFrameElement','src'],['HTMLSourceElement','src'],['HTMLMediaElement','src'],
['HTMLAreaElement','href'],['HTMLInputElement','src'],['HTMLButtonElement','formAction'],['HTMLEmbedElement','src'],
['HTMLObjectElement','data']].forEach(function(x){try{var p=window[x[0]].prototype,d=Object.getOwnPropertyDescriptor(p,x[1]);
if(d&&d.set)Object.defineProperty(p,x[1],{get:d.get,set:function(v){d.set.call(this,f(String(v)))},configurable:true,enumerable:d.enumerable})}catch(e){}});
function fix(e){if(!e.getAttribute)return;for(var n in A){var v=e.getAttribute(n);if(v){var w=f(v);if(w!==v)SA.call(e,n,w)}}}
new MutationObserver(function(l){l.forEach(function(m){m.addedNodes.forEach(function(e){if(e.nodeType!==1)return;fix(e);
e.querySelectorAll('[src],[href],[action],[poster],[formaction],[data]').forEach(fix)})})})
.observe(document.documentElement,{childList:true,subtree:true});})();</script>"""
_KEY = re.compile(r"[0-9a-f]{32}")
_SLUG = re.compile(r"[A-Za-z0-9_-]{8,24}")
_PATH = re.compile(r"/[A-Za-z0-9._~!$&'()*+,;=:@%/-]{0,200}")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
              "transfer-encoding", "upgrade", "host", "content-length"}
# Never sent on to the panel: this site's own headers, and ones a panel might wrongly trust
DROP_REQUEST = HOP_BY_HOP | {"cookie", "origin", "referer", "accept-encoding", "x-requested-with", "forwarded",
                             "x-real-ip", "cf-connecting-ip", "cf-ipcountry", "cf-ray", "cf-visitor", "true-client-ip"}
DROP_RESPONSE = HOP_BY_HOP | {"set-cookie", "location", "content-security-policy", "x-frame-options",
                              "content-encoding", "strict-transport-security", "access-control-allow-origin",
                              "access-control-allow-credentials"}
_COOKIE_PATH = re.compile(r";\s*path=[^;]*", re.IGNORECASE)
_COOKIE_DOMAIN = re.compile(r";\s*domain=[^;]*", re.IGNORECASE)
_COOKIE_SAMESITE = re.compile(r";\s*(?:samesite=[^;]*|secure)\s*(?=;|$)", re.IGNORECASE)


def lan_address(host: str) -> str:
    """The IP if it is inside a LAN (private / loopback / link-local), else ValueError."""
    try:
        address = ipaddress.ip_address(host.strip().strip("[]"))
    except ValueError:
        raise ValueError("请填写局域网 IP 地址（例如 192.168.1.20），不支持域名") from None
    if getattr(address, "ipv4_mapped", None):
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast or not (
            address.is_private or address.is_loopback or address.is_link_local):
        raise ValueError(f"{address} 不是局域网地址（只能转发到 10.x、172.16–31.x、192.168.x、127.x 等内网地址）")
    return str(address)


def target_origin(link: dict[str, Any]) -> str:
    host = link["host"]
    if ":" in host:
        host = f"[{host}]"
    return f"{link['scheme']}://{host}:{int(link['port'])}"


def rewrite_cookie(value: str, prefix: str, isolate: bool = False) -> str:
    """A panel cookie kept under the button's prefix (never this site's root), without Domain. An
    isolated panel has an opaque origin, so its cookies are SameSite=None (else its requests and its
    login form would go without them)."""
    path = "/"
    match = re.search(r";\s*path=([^;]*)", value, re.IGNORECASE)
    if match and match.group(1).strip().startswith("/"):
        path = match.group(1).strip()
    value = _COOKIE_DOMAIN.sub("", _COOKIE_PATH.sub("", value))
    if isolate:
        value = _COOKIE_SAMESITE.sub("", value) + "; SameSite=None; Secure"
    return f"{value}; Path={prefix.rstrip('/')}{path}"


def rewrite_location(value: str, origin: str, prefix: str) -> str:
    """Redirects to the panel's own address (or an absolute path on it) stay inside the prefix
    (2.11.0-beta.3: /lan/<key>/<slug>/x is the panel's /x)."""
    if value.startswith(origin):
        value = value[len(origin):] or "/"
    elif re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE) or value.startswith("//"):
        return value      # another site: leave it
    if not value.startswith("/"):
        return value      # relative: the browser resolves it inside the prefix already
    return prefix.rstrip("/") + value


def rewrite_html(body: bytes, prefix: str, isolate: bool, sandbox_shim: bytes = b"") -> bytes:
    """Absolute paths in the panel's page moved under the prefix, and the scripts that do the same
    for what the page asks for later (plus, isolated, in-memory cookies and storage)."""
    body = _prefixed(_CSS_URL, _prefixed(_HTML_URL, body, prefix), prefix)
    shim = (PATH_SHIM % {"prefix": json.dumps(prefix), "isolate": "true" if isolate else "false"}).replace("\n", "")
    shim_bytes = shim.encode() + (sandbox_shim if isolate else b"")
    at = 0
    for tag in _HEAD_TAGS:     # after <head>, else after <html>, else after the doctype
        match = tag.search(body, 0, 4096)
        if match:
            at = match.end()
            break
    return body[:at] + shim_bytes + body[at:]


def rewrite_css(body: bytes, prefix: str) -> bytes:
    return _prefixed(_CSS_URL, body, prefix)


def _prefixed(pattern: re.Pattern[bytes], body: bytes, prefix: str) -> bytes:
    """Each absolute path the pattern finds, moved under the prefix (once)."""
    tail = prefix.encode()[1:]

    def move(match: re.Match[bytes]) -> bytes:
        if body.startswith(tail, match.end()):
            return match.group(0)
        return match.group(1) + prefix.encode()
    return pattern.sub(move, body)
