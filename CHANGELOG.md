# Changelog

## 0.5.0-beta.1 - 2026-12-01

- Room aliases (`#name:server`) are accepted everywhere a room is configured:
  backend `matrix.room_id` / `matrix.rooms` and plugin `rooms`. The backend
  resolves them to room IDs and joins them. Previously only `!` IDs passed
  validation, so an alias could not be used at all.
- Automatic Matrix route selection (`network.route_selection`): every 120 s
  (configurable) the backend scans local ports for HTTP/SOCKS5 proxies,
  measures the HTTP round-trip to the homeserver directly and through each
  proxy, and switches the Matrix connection to the fastest working route.
  Manual proxies (`extra_proxies`) and port ranges are supported.
- Console commands `vpnlist` (show all routes and latencies) and
  `vpnlist scan` (re-check now).

## 0.5.0-alpha.2 - 2026-12-01

Plugin
- Rich text both ways: Minecraft colors (incl. hex), bold, italic, underline,
  strikethrough and obfuscated (as spoiler) are sent to Matrix as HTML; Matrix
  bold/italic/underline/strikethrough/color/inline code are shown in game.
  PlaceholderAPI color codes are converted instead of stripped
  (`placeholderapi.strip-colors` removed). New `formatting` section.
- Per-server room overrides via the new `rooms` section.
- `hello` now carries `startup`, `serverVersion`, `pluginStatus` and `rooms`;
  `server_stopping` carries `uptimeSeconds` and `onlineCount`.

Backend
- Configuration moved to `config.yml` (see `config.example.yml`); legacy
  environment variables still work when no `config.yml` exists (Docker).
- Windows 10/11 support: `start.bat` creates an isolated `.venv`, installs
  dependencies and runs in the foreground; `start.sh` does the same on Linux.
  Console commands `stop`, `status`, `help` (MCSManager compatible).
- Startup report (server software/version, plugin status, update check against
  GitHub Releases) and richer shutdown notice; both can be toggled.
- Per-event Matrix rooms (`matrix.rooms`), with plugin overrides.
- Connection-loss alert delay default raised from 30 s to 60 s; new daily
  `health.quiet_windows` with configurable `health.timezone` (default: local).
- New dependencies: PyYAML, tzdata.

Protocol remains version 2; all new fields are optional. Upgrade plugin and
backend together to use the new features.

## 0.5.0-alpha.1 - 2026-12-01

- Added optional PlaceholderAPI integration (soft dependency): chat, death and
  advancement messages forwarded to Matrix can be wrapped in
  `placeholderapi.*-format` templates containing `%placeholders%`.
- Player-typed text is never parsed for placeholders; `#`/`!` bot commands are
  forwarded unchanged; legacy/hex color codes are stripped by default.
- `placeholderapi.extra` resolves additional values into `payload.placeholders`
  for future backend use.
- `/matrixbridge status` now shows the PlaceholderAPI integration state.

Protocol remains version 2. The backend does not need to be upgraded.

## 0.4.9 - 2026-09-23

- Added Matrix and Minecraft shared mini-games: dice, coin toss, and a
  relay-group-scoped number guessing game.
- Added a light PNG cumulative playtime leaderboard with cached player heads,
  per-server ranking, and online/offline state.
- Expanded `#ping` with live backend-to-plugin round-trip time, player ping,
  one-minute TPS, and MSPT.
- Added graceful Minecraft shutdown/restart announcements and authenticated
  restart recovery notices, while retaining debounced alerts for abrupt outages.
- Persisted reconnect-loop suppression and added player/admin recovery commands.
- Added portable Matrix command threads, client-compatible avatar modes,
  media labels, detailed command help, and server/admin audit improvements.
- Changed the default bridge listener from port 8765 to 8766 to avoid conflicts
  with unrelated services.
- Added systemd/Compose persistence guidance and updated multi-server,
  cross-host, and protocol documentation.

Protocol remains version 2. Upgrade the backend and every Minecraft plugin
together to obtain cumulative statistics, telemetry, and graceful restart
notifications.
