"""2.1.0-alpha.2: reverse proxies without server.public_url (Caddy / nginx on the
same machine, Cloudflare), and the visitor's IP that cannot be forged."""
# ruff: noqa: I001
import ipaddress
import unittest
from types import SimpleNamespace
from unittest import mock

import tests.support  # noqa: F401 - puts the module sources on sys.path
from aiohttp.test_utils import make_mocked_request
from module_mcwebsite.core.http import ApiError
from module_mcwebsite.core.security import WebSecurity

import tests.test_web_basics as base

CF_EDGE = "172.70.1.2"          # in 172.64.0.0/13 (Cloudflare)
VISITOR = "203.0.113.7"


class Site(WebSecurity):
    def __init__(self, trusted=(), public=""):
        self.options = SimpleNamespace(trusted_proxies=tuple(ipaddress.ip_network(n) for n in trusted),
                                       public_origin=public)


def request(remote, headers, host="mc.example.org"):
    req = make_mocked_request("POST", "/api/login", headers={"Host": host, "X-Requested-With": "mcweb", **headers})
    return mock.patch.object(type(req), "remote", new_callable=mock.PropertyMock, return_value=remote), req


class ProxyTest(unittest.TestCase):
    def check(self, site, remote, headers, host="mc.example.org"):
        patch, req = request(remote, headers, host)
        with patch:
            site._check_csrf(req)
            return site.client_ip(req)

    def refused(self, site, remote, headers, host="mc.example.org"):
        patch, req = request(remote, headers, host)
        with patch, self.assertRaises(ApiError) as caught:
            site._check_csrf(req)
        return caught.exception.message

    def test_direct_access(self) -> None:
        site = Site()
        self.assertEqual(VISITOR, self.check(site, VISITOR, {"Origin": "https://mc.example.org"}))
        message = self.refused(site, VISITOR, {"Origin": "https://evil.example"})
        self.assertIn("https://evil.example", message)
        self.assertIn("https://mc.example.org", message)
        # a visitor cannot claim another host or IP by sending the proxy headers themselves
        self.refused(site, VISITOR, {"Origin": "https://evil.example", "X-Forwarded-Host": "evil.example"})
        self.assertEqual(VISITOR, self.check(site, VISITOR, {"Origin": "https://mc.example.org",
                                                            "X-Forwarded-For": "1.2.3.4", "CF-Connecting-IP": "1.2.3.4"}))

    def test_caddy_on_this_machine_behind_cloudflare(self) -> None:
        site = Site()      # nothing configured
        headers = {"Origin": "https://mc.example.org", "X-Forwarded-Host": "mc.example.org",
                   "X-Forwarded-For": CF_EDGE, "X-Forwarded-Proto": "https", "CF-Connecting-IP": VISITOR}
        # Caddy rewrote Host to the upstream address: the forwarded host is accepted
        self.assertEqual(VISITOR, self.check(site, "127.0.0.1", headers, host="127.0.0.1:8443"))
        self.assertEqual(VISITOR, self.check(site, "::1", headers, host="127.0.0.1:8443"))
        # Caddy reached directly (not through Cloudflare): CF-Connecting-IP is ignored
        forged = {**headers, "X-Forwarded-For": "198.51.100.9", "CF-Connecting-IP": "1.1.1.1"}
        self.assertEqual("198.51.100.9", self.check(site, "127.0.0.1", forged, host="127.0.0.1:8443"))
        # nginx appends to what the visitor sent: the right-most untrusted entry counts
        nginx = {"Origin": "https://mc.example.org", "X-Forwarded-For": f"6.6.6.6, {VISITOR}"}
        self.assertEqual(VISITOR, self.check(site, "127.0.0.1", nginx))
        self.assertEqual("127.0.0.1", self.check(site, "127.0.0.1", {"Origin": "https://mc.example.org"}))
        # Forwarded: host=... (RFC 7239) and a :443 port
        self.check(site, "127.0.0.1", {"Origin": "https://mc.example.org", "Forwarded": 'for=1.2.3.4;host="mc.example.org"'},
                   host="localhost:8443")
        self.check(site, "127.0.0.1", {"Origin": "https://mc.example.org", "X-Forwarded-Host": "mc.example.org:443"},
                   host="localhost:8443")
        self.refused(site, "127.0.0.1", {"Origin": "https://evil.example", "X-Forwarded-Host": "mc.example.org"},
                     host="127.0.0.1:8443")

    def test_cloudflare_straight_to_the_site_and_remote_proxies(self) -> None:
        site = Site()
        self.assertEqual(VISITOR, self.check(site, CF_EDGE, {"Origin": "https://mc.example.org", "CF-Connecting-IP": VISITOR}))
        # a proxy on another machine is trusted only when listed
        headers = {"Origin": "https://mc.example.org", "X-Forwarded-Host": "mc.example.org", "X-Forwarded-For": VISITOR}
        self.refused(site, "10.0.0.5", headers, host="10.0.0.9:8443")
        self.assertEqual(VISITOR, self.check(Site(trusted=["10.0.0.0/24"]), "10.0.0.5", headers, host="10.0.0.9:8443"))
        # public_url still works on its own
        self.check(Site(public="https://mc.example.org"), "10.0.0.5", {"Origin": "https://mc.example.org"}, host="10.0.0.9")


class LoginThroughProxyTest(unittest.IsolatedAsyncioTestCase):
    """A real login over HTTPS as Caddy forwards it (Host rewritten, X-Forwarded-*)."""

    client = base.WebsiteTest.client
    call = base.WebsiteTest.call

    async def asyncSetUp(self) -> None:
        await base.WebsiteTest.asyncSetUp(self)

    async def asyncTearDown(self) -> None:
        await base.WebsiteTest.asyncTearDown(self)

    async def test_login_and_audit_ip(self) -> None:
        headers = {"X-Requested-With": "mcweb", "Origin": "https://mc.example.org",
                   "X-Forwarded-Host": "mc.example.org", "X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR}
        async with self.session.post(self.base + "/api/login", json={"name": "steve", "password": "pw-steve"},
                                     headers=headers) as response:
            self.assertEqual(200, response.status, await response.text())
        rows = self.web.store.sessions_of("steve")
        self.assertEqual(VISITOR, rows[0]["ip"])
        async with self.session.post(self.base + "/api/login", json={"name": "steve", "password": "pw-steve"},
                                     headers={**headers, "Origin": "https://evil.example"}) as response:
            self.assertEqual(403, response.status)
            self.assertIn("https://evil.example", (await response.json())["error"])
