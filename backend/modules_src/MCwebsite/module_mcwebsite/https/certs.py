"""HTTPS certificates: self-signed, files (+ renew command), Cloudflare Origin CA."""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.network import RouteSessions, read_limited

LOGGER = logging.getLogger("matrix_bridge.module.MCwebsite.https")
CLOUDFLARE_API = "https://api.cloudflare.com/client/v4/certificates"
CLOUDFLARE_VALIDITY = (7, 30, 90, 365, 730, 1095, 5475)
MODES = ("self_signed", "files", "cloudflare_origin")


class CertificateError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class HttpsOptions:
    mode: str
    hostnames: tuple[str, ...]
    cert_file: Path
    key_file: Path
    cloudflare_token: str
    cloudflare_validity_days: int
    renew_before_days: int
    renew_command: str
    check_interval_hours: float
    use_route_proxy: bool

    @classmethod
    def from_config(cls, raw: Any, data_dir: Path, config_base: Path) -> "HttpsOptions":
        raw = raw if isinstance(raw, dict) else {}
        mode = str(raw.get("mode", "self_signed")).strip()
        if mode not in MODES:
            raise ValueError(f"https.mode 必须是 {' / '.join(MODES)}")
        hostnames = tuple(str(h).strip() for h in raw.get("hostnames") or [] if str(h).strip())
        if mode != "files" and not hostnames:
            raise ValueError("https.hostnames 不能为空")
        files = raw.get("files") if isinstance(raw.get("files"), dict) else {}
        cloudflare = raw.get("cloudflare") if isinstance(raw.get("cloudflare"), dict) else {}
        renew = raw.get("renew") if isinstance(raw.get("renew"), dict) else {}
        token = str(cloudflare.get("api_token", "") or "").strip()
        token_file = str(cloudflare.get("api_token_file", "") or "").strip()
        if not token and token_file:
            path = Path(token_file)
            path = path if path.is_absolute() else config_base / path
            try:
                token = path.read_text(encoding="utf-8").strip()
            except OSError as error:
                raise ValueError(f"无法读取 https.cloudflare.api_token_file：{error}") from error
        validity = int(cloudflare.get("validity_days", 5475))
        if validity not in CLOUDFLARE_VALIDITY:
            raise ValueError("https.cloudflare.validity_days 只能是 7/30/90/365/730/1095/5475")
        if mode == "cloudflare_origin" and not token:
            raise ValueError("https.mode 为 cloudflare_origin 时需要 https.cloudflare.api_token")

        def resolve(value: Any, default: str) -> Path:
            path = Path(str(value or default))
            return path if path.is_absolute() else data_dir / path

        return cls(
            mode=mode,
            hostnames=hostnames,
            cert_file=resolve(files.get("cert"), "certs/fullchain.pem"),
            key_file=resolve(files.get("key"), "certs/privkey.pem"),
            cloudflare_token=token,
            cloudflare_validity_days=validity,
            renew_before_days=max(1, int(raw.get("renew_before_days", 30))),
            renew_command=str(renew.get("command", "") or "").strip(),
            check_interval_hours=max(0.1, float(renew.get("check_interval_hours", 12))),
            use_route_proxy=bool(renew.get("use_route_proxy", True)),
        )


def certificate_expiry(path: Path) -> datetime | None:
    from cryptography import x509

    try:
        data = path.read_bytes()
        return x509.load_pem_x509_certificate(data).not_valid_after_utc
    except (OSError, ValueError):
        return None


def _names(hostnames: tuple[str, ...]) -> list[Any]:
    from cryptography import x509

    names: list[Any] = []
    for host in hostnames:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            names.append(x509.DNSName(host))
    return names


def _write_private(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    try:
        os.chmod(temporary, 0o600)
    except OSError:
        pass
    os.replace(temporary, path)


def _new_key() -> Any:
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1())


def _key_pem(key: Any) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def make_self_signed(hostnames: tuple[str, ...], cert: Path, key_path: Path, days: int = 397) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID

    key = _new_key()
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0][:64])])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName(_names(hostnames)), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    _write_private(key_path, _key_pem(key))
    cert.parent.mkdir(parents=True, exist_ok=True)
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))


def make_csr(hostnames: tuple[str, ...]) -> tuple[Any, str]:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import NameOID

    key = _new_key()
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, hostnames[0][:64])]))
        .add_extension(x509.SubjectAlternativeName(_names(hostnames)), critical=False)
        .sign(key, hashes.SHA256())
    )
    return key, csr.public_bytes(serialization.Encoding.PEM).decode("ascii")


class CertManager:
    def __init__(self, options: HttpsOptions, data_dir: Path, http: RouteSessions):
        self.data_dir = data_dir
        self.http = http
        self.context: ssl.SSLContext | None = None
        self.last_error = ""
        self.last_renewal: datetime | None = None
        self.reconfigure(options)

    def reconfigure(self, options: HttpsOptions) -> None:
        """Switches to other settings (the website's HTTPS form); call
        reload() afterwards so new connections use the new certificate."""
        self.options = options
        certs = self.data_dir / "certs"
        if options.mode == "self_signed":
            self.cert_path, self.key_path = certs / "self-signed.pem", certs / "self-signed.key"
        elif options.mode == "cloudflare_origin":
            self.cert_path, self.key_path = certs / "cloudflare-origin.pem", certs / "cloudflare-origin.key"
        else:
            self.cert_path, self.key_path = options.cert_file, options.key_file
        self.meta_path = self.cert_path.with_suffix(".json")

    # ---------------------------------------------------------------- status

    @property
    def expires(self) -> datetime | None:
        return certificate_expiry(self.cert_path)

    def info(self) -> dict[str, Any]:
        expires = self.expires
        return {
            "mode": self.options.mode,
            "hostnames": list(self.options.hostnames),
            "expires": expires.isoformat() if expires else None,
            "daysLeft": (expires - datetime.now(timezone.utc)).days if expires else None,
            "lastError": self.last_error,
        }

    def _due(self) -> bool:
        expires = self.expires
        if expires is None:
            return True
        if self.options.mode != "files" and self._meta().get("hostnames") != list(self.options.hostnames):
            return True
        return expires - datetime.now(timezone.utc) < timedelta(days=self.options.renew_before_days)

    def _meta(self) -> dict[str, Any]:
        try:
            value = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _save_meta(self) -> None:
        self.meta_path.write_text(json.dumps({
            "hostnames": list(self.options.hostnames),
            "issued": datetime.now(timezone.utc).isoformat(),
        }, ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------------ obtaining

    async def ensure(self) -> ssl.SSLContext:
        """Makes sure a usable certificate exists and returns the SSL context."""
        if self._due():
            try:
                await self.renew()
            except CertificateError as error:
                self.last_error = str(error)
                if self.expires is None:
                    raise
                LOGGER.error("HTTPS 证书续期失败，继续使用现有证书：%s", error)
        if not self.cert_path.is_file() or not self.key_path.is_file():
            raise CertificateError(f"找不到证书 {self.cert_path} 或私钥 {self.key_path}")
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            context.load_cert_chain(self.cert_path, self.key_path)
        except (ssl.SSLError, OSError) as error:
            raise CertificateError(f"证书或私钥无法加载：{error}") from error
        self.context = context
        return context

    def reload(self) -> None:
        """New handshakes use the renewed certificate; open connections keep theirs."""
        if self.context is not None:
            self.context.load_cert_chain(self.cert_path, self.key_path)

    async def renew(self) -> None:
        mode = self.options.mode
        if mode == "self_signed":
            await asyncio.to_thread(
                make_self_signed, self.options.hostnames, self.cert_path, self.key_path
            )
            self._save_meta()
            LOGGER.warning(
                "已生成自签名 HTTPS 证书（%s）；浏览器会提示不安全。正式使用请改为 files 或 cloudflare_origin。",
                "、".join(self.options.hostnames),
            )
        elif mode == "cloudflare_origin":
            await self._cloudflare_origin()
            self._save_meta()
        elif self.options.renew_command:
            await self._run_renew_command()
        elif self.expires is None:
            raise CertificateError(
                f"https.mode 为 files，但找不到 {self.cert_path}；请放入证书或设置 https.renew.command"
            )
        else:
            return  # files without a command: nothing to do but warn in the loop
        self.last_error = ""
        self.last_renewal = datetime.now(timezone.utc)

    def route_proxy(self) -> str | None:
        if not self.options.use_route_proxy:
            return None
        candidates = self.http.candidates()
        return candidates[0] if candidates else None

    async def _cloudflare_origin(self) -> None:
        key, csr = await asyncio.to_thread(make_csr, self.options.hostnames)
        body = {
            "hostnames": list(self.options.hostnames),
            "requested_validity": self.options.cloudflare_validity_days,
            "request_type": "origin-ecc",
            "csr": csr,
        }
        headers = {"Authorization": f"Bearer {self.options.cloudflare_token}"}

        async def call(session: Any) -> tuple[int, bytes | None]:
            async with session.post(CLOUDFLARE_API, json=body, headers=headers) as response:
                return response.status, await read_limited(response, 1_000_000)

        try:
            if self.options.use_route_proxy:
                status, raw = await self.http.request(call)  # VPN-scan route, then fallbacks
            else:
                status, raw = await call(self.http.session(None))
        except Exception as error:
            raise CertificateError(f"无法连接 Cloudflare API：{type(error).__name__}: {error}") from error
        try:
            answer = json.loads(raw or b"{}")
        except ValueError:
            answer = {}
        if status != 200 or not answer.get("success"):
            errors = answer.get("errors") or []
            detail = "；".join(str(e.get("message", e)) for e in errors if isinstance(e, dict)) or f"HTTP {status}"
            raise CertificateError(f"Cloudflare 拒绝签发证书：{detail}")
        certificate = str((answer.get("result") or {}).get("certificate", ""))
        if "BEGIN CERTIFICATE" not in certificate:
            raise CertificateError("Cloudflare 返回的内容里没有证书")
        _write_private(self.key_path, _key_pem(key))
        self.cert_path.write_text(certificate, encoding="utf-8")
        LOGGER.info("已从 Cloudflare 获得 Origin CA 证书（%s）", "、".join(self.options.hostnames))

    async def _run_renew_command(self) -> None:
        env = dict(os.environ)
        proxy = self.route_proxy()
        if proxy:
            for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY"):
                env[name] = proxy
        env["MCWEB_CERT_FILE"] = str(self.cert_path)
        env["MCWEB_KEY_FILE"] = str(self.key_path)
        env["MCWEB_HOSTNAMES"] = ",".join(self.options.hostnames)
        LOGGER.info("执行证书续期命令%s：%s", f"（经代理 {proxy}）" if proxy else "", self.options.renew_command)
        try:
            process = await asyncio.create_subprocess_shell(
                self.options.renew_command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
            )
            output, _ = await asyncio.wait_for(process.communicate(), 600)
        except asyncio.TimeoutError as error:
            process.kill()
            raise CertificateError("续期命令 10 分钟内没有结束，已终止") from error
        except OSError as error:
            raise CertificateError(f"续期命令无法启动：{error}") from error
        text = output.decode("utf-8", "replace").strip()
        for line in text.splitlines()[-20:]:
            LOGGER.info("[续期] %s", line)
        if process.returncode != 0:
            raise CertificateError(f"续期命令退出码 {process.returncode}")

    async def renew_loop(self) -> None:
        while True:
            await asyncio.sleep(self.options.check_interval_hours * 3600)
            if not self._due():
                continue
            if self.options.mode == "files" and not self.options.renew_command:
                LOGGER.warning("HTTPS 证书 %s 即将到期，且没有设置 https.renew.command", self.cert_path)
                continue
            try:
                await self.renew()
                self.reload()
                LOGGER.info("HTTPS 证书已续期并重新加载，到期时间 %s", self.expires)
            except (CertificateError, ssl.SSLError, OSError) as error:
                self.last_error = str(error)
                LOGGER.error("HTTPS 证书续期失败：%s", error)
