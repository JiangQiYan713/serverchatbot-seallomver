"""Login captcha (2.11.0-beta.11): a picture drawn here with Pillow, no outside service.

After ``login.captcha_after_failures`` failed logins (default 5) for the account or from the IP within
the failure window, the next login needs one. It is answered once (right or wrong it is used up), lives
5 minutes, and an IP can ask for 30 every 10 minutes. No outside service means nothing to sign up for,
no third-party request with the visitor's IP, it works where Google / Cloudflare are slow, and the
site's CSP stays ``img-src 'self' data:``.

It stops a script from simply trying passwords one after another, also from many IPs against one
account (the account's count asks for it too). It does not stop a person typing captchas, or OCR
that is good at this; the per-IP limit (``max_failures_per_ip``) still applies to those, and
2.11.0-beta.12: an IP that answered ``login.external_captcha.after_failures`` (default 10) of these
wrong gets Cloudflare Turnstile or Google reCAPTCHA instead (when configured; :func:`verify_external`).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import math
import secrets
import time

ALPHABET = "ACDEFHJKLMNPRTUVWXY34679"     # no 0/O, 1/I/L, 2/Z, 5/S, 8/B, G/6
LENGTH = 5
LIFETIME = 300
PER_IP = 30
PER_IP_WINDOW = 600


class Captchas:
    """Issued captchas (in memory: a restart only means solving a new one)."""

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)
        self._open: dict[str, tuple[bytes, float]] = {}      # id → (answer digest, expires)
        self._asked: dict[str, list[float]] = {}             # ip → times
        self._wrong: dict[str, list[float]] = {}             # ip → times of wrong answers

    def _digest(self, answer: str) -> bytes:
        return hmac.new(self._key, answer.strip().upper().encode(), hashlib.sha256).digest()

    def _sweep(self, now: float) -> None:
        for key in [k for k, (_, until) in self._open.items() if until < now]:
            del self._open[key]
        for ip in [ip for ip, times in self._asked.items() if not times or times[-1] < now - PER_IP_WINDOW]:
            del self._asked[ip]
        for ip in [ip for ip, times in self._wrong.items() if not times or times[-1] < now - 86400]:
            del self._wrong[ip]

    def issue(self, ip: str) -> dict[str, str] | None:
        """{id, image (data: URL)}; None when this IP asked too often."""
        now = time.time()
        self._sweep(now)
        times = [t for t in self._asked.get(ip, []) if t > now - PER_IP_WINDOW]
        if len(times) >= PER_IP:
            self._asked[ip] = times
            return None
        times.append(now)
        self._asked[ip] = times
        answer = "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
        key = secrets.token_urlsafe(18)
        if len(self._open) > 20000:                           # flood: keep the newest
            for old in sorted(self._open, key=lambda k: self._open[k][1])[:5000]:
                del self._open[old]
        self._open[key] = (self._digest(answer), now + LIFETIME)
        return {"id": key, "image": "data:image/png;base64," + base64.b64encode(draw(answer)).decode()}

    def check(self, key: object, answer: object, ip: str = "") -> bool:
        """True when right; the captcha is used up either way (a wrong answer counts for the IP)."""
        entry = self._open.pop(key, None) if isinstance(key, str) else None
        right = (entry is not None and entry[1] >= time.time() and isinstance(answer, str) and len(answer) <= 20
                 and hmac.compare_digest(entry[0], self._digest(answer)))
        if not right and ip:
            self._wrong.setdefault(ip, []).append(time.time())
            del self._wrong[ip][:-200]
        return right

    def wrong(self, ip: str, since: float) -> int:
        """Wrong captcha answers from this IP since then."""
        return sum(1 for t in self._wrong.get(ip, ()) if t >= since)


VERIFY = {
    "turnstile": "https://challenges.cloudflare.com/turnstile/v0/siteverify",
    # recaptcha.net: the same service as www.google.com, reachable from mainland China
    "recaptcha": "https://www.recaptcha.net/recaptcha/api/siteverify",
}
#: what the login page loads (and the CSP allows) for each provider
SOURCES = {
    "turnstile": {"script": ["https://challenges.cloudflare.com"], "frame": ["https://challenges.cloudflare.com"]},
    "recaptcha": {"script": ["https://www.recaptcha.net", "https://www.gstatic.com", "https://www.gstatic.cn"],
                  "frame": ["https://www.recaptcha.net", "https://recaptcha.net"]},
}


async def verify_external(provider: str, secret: str, token: object, ip: str) -> bool | None:
    """Asks Turnstile / reCAPTCHA whether this token is good; None when the service cannot be reached."""
    if not isinstance(token, str) or not token or len(token) > 4096:
        return False
    import aiohttp
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
            async with client.post(VERIFY[provider], data={"secret": secret, "response": token, "remoteip": ip}) as answer:
                result = await answer.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, ValueError):
        return None
    return bool(isinstance(result, dict) and result.get("success"))


def draw(text: str) -> bytes:
    """The PNG: each letter turned and moved a little, wavy lines and dots over it."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    width, height = 200, 70
    rng = secrets.SystemRandom()
    image = Image.new("RGB", (width, height), (rng.randint(225, 250), rng.randint(225, 250), rng.randint(225, 250)))
    try:
        font = ImageFont.load_default(size=40)
    except TypeError:                                         # Pillow < 10.1
        font = ImageFont.load_default()
    step = (width - 20) / len(text)
    for i, letter in enumerate(text):
        tile = Image.new("RGBA", (60, 70), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((10, 5), letter, font=font,
                                  fill=(rng.randint(10, 110), rng.randint(10, 110), rng.randint(10, 110), 255))
        tile = tile.rotate(rng.uniform(-28, 28), resample=Image.BICUBIC, expand=False)
        image.paste(tile, (int(10 + i * step + rng.uniform(-4, 4)) - 10, int(rng.uniform(-6, 4))), tile)
    pen = ImageDraw.Draw(image)
    for _ in range(3):
        amplitude, phase, base = rng.uniform(4, 12), rng.uniform(0, 6.3), rng.uniform(15, height - 15)
        frequency = rng.uniform(0.02, 0.06)
        points = [(x, base + amplitude * math.sin(frequency * x + phase)) for x in range(0, width + 1, 4)]
        pen.line(points, fill=(rng.randint(40, 140), rng.randint(40, 140), rng.randint(40, 140)), width=2)
    for _ in range(260):
        pen.point((rng.randrange(width), rng.randrange(height)),
                  fill=(rng.randint(60, 200), rng.randint(60, 200), rng.randint(60, 200)))
    image = image.filter(ImageFilter.SMOOTH)
    out = io.BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()
