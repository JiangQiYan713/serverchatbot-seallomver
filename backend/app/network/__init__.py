"""Picks the best route for the Matrix homeserver, GitHub and Cloudflare.

Every ``interval`` seconds the monitor
1. scans local ports for HTTP / SOCKS5 proxies (Clash, v2rayN, …),
2. measures the HTTP round-trip time, directly and through each proxy, to the
   homeserver and to the extra probe targets (GitHub for updates, Cloudflare
   for certificates). ICMP ping cannot travel through a proxy, so this
   measures what the bot actually experiences;
3. switches to the route that reaches the most targets (the homeserver is
   required), and among those the one with the lowest average latency.

Tree:
    base.py      logger, network error types, name of the direct route
    scan.py      local proxy port scan
    probe.py     latency probes, RouteResult (reach + ranking)
    monitor.py   RouteMonitor (periodic scan, choice, switching)
    sessions.py  RouteSessions for GitHub / Cloudflare / Mojang traffic
"""
from .base import DIRECT, LOGGER, NETWORK_ERRORS  # noqa: F401
from .monitor import RouteMonitor  # noqa: F401
from .probe import DEFAULT_PROBE_TARGETS, RouteResult, measure, validate_probe_targets  # noqa: F401
from .scan import (  # noqa: F401
    DEFAULT_PORTS,
    MAX_SCAN_PORTS,
    detect_proxy,
    parse_ports,
    validate_proxy_urls,
)
from .sessions import RetryOtherRoute, RouteSessions, read_limited  # noqa: F401
