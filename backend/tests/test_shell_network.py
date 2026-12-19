import asyncio
import unittest
from types import SimpleNamespace

from aiohttp import web

from app.network import RouteMonitor, RouteResult, detect_proxy, measure, parse_ports


async def _serve(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def _socks5_handler(reader, writer):
    if await reader.readexactly(3) == b"\x05\x01\x00":
        writer.write(b"\x05\x00")
        await writer.drain()
    writer.close()


async def _http_proxy_handler(reader, writer):
    line = await reader.readline()
    if line.startswith(b"CONNECT"):
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
    else:
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
    await writer.drain()
    writer.close()


async def _silent_handler(reader, writer):
    await asyncio.sleep(2)
    writer.close()


def _monitor(**overrides):
    options = dict(
        interval_seconds=120, probe_timeout_seconds=2, switch_margin_ms=50,
        include_direct=True, scan_host="127.0.0.1", ports=(), extra_proxies=(),
        log_each_scan=False,
    )
    options.update(overrides)
    return RouteMonitor("https://matrix.example.org", **options)


class NetworkTest(unittest.IsolatedAsyncioTestCase):
    async def test_detects_socks5_http_and_ignores_others(self) -> None:
        socks, socks_port = await _serve(_socks5_handler)
        http, http_port = await _serve(_http_proxy_handler)
        silent, silent_port = await _serve(_silent_handler)
        target = ("matrix.example.org", 443)
        try:
            self.assertEqual(f"socks5://127.0.0.1:{socks_port}",
                             await detect_proxy("127.0.0.1", socks_port, target, 0.3))
            self.assertEqual(f"http://127.0.0.1:{http_port}",
                             await detect_proxy("127.0.0.1", http_port, target, 0.3))
            self.assertIsNone(await detect_proxy("127.0.0.1", silent_port, target, 0.1))
        finally:
            for server in (socks, http, silent):
                server.close()
        self.assertIsNone(await detect_proxy("127.0.0.1", socks_port, target, 0.3))

    async def test_measure_direct_against_local_server(self) -> None:
        app = web.Application()
        app.router.add_get("/_matrix/client/versions", lambda r: web.json_response({"versions": []}))
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            ok = await measure(f"http://127.0.0.1:{port}/_matrix/client/versions", None, 2)
            self.assertTrue(ok.ok)
            bad = await measure("http://127.0.0.1:1/_matrix/client/versions", None, 1)
            self.assertFalse(bad.ok)
        finally:
            await runner.cleanup()

    async def test_switches_only_for_meaningful_gain(self) -> None:
        monitor = _monitor()
        client = SimpleNamespace(proxy=None, client_session=None)
        monitor.attach(client)
        await monitor._choose([RouteResult("socks5://127.0.0.1:7890", 80), RouteResult(None, 100)])
        self.assertIsNone(client.proxy)  # 20 ms gain < 50 ms margin
        await monitor._choose([RouteResult("socks5://127.0.0.1:7890", 80), RouteResult(None, 300)])
        self.assertEqual("socks5://127.0.0.1:7890", client.proxy)
        await monitor._choose([RouteResult(None, 120), RouteResult("socks5://127.0.0.1:7890", None, "超时")])
        self.assertIsNone(client.proxy)  # current route failed -> best working
        await monitor._choose([RouteResult(None, None, "超时")])
        self.assertIsNone(client.proxy)  # nothing works -> keep
        self.assertIn("直连", "\n".join(monitor.describe() if monitor.last_scan else ["直连"]))
        await monitor.close()

    async def test_old_session_closed_on_shutdown(self) -> None:
        monitor = _monitor()
        closed = []

        class Session:
            async def close(self):
                closed.append(True)

        client = SimpleNamespace(proxy=None, client_session=Session())
        monitor.attach(client)
        await monitor.apply("http://127.0.0.1:7890")
        self.assertIsNone(client.client_session)
        await monitor.close()
        self.assertEqual([True], closed)

    def test_parse_ports(self) -> None:
        self.assertEqual((7890, 10000, 10001), parse_ports([7890], ["10000-10001"]))
        with self.assertRaises(ValueError):
            parse_ports([70000], [])
        with self.assertRaises(ValueError):
            parse_ports([], ["1-65535"])


if __name__ == "__main__":
    unittest.main()
