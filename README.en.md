# MatrixChatBridge

[简体中文](README.md) | English

Connects Minecraft servers with Matrix rooms: in-game chat, joins/quits, deaths and advancements are posted to Matrix, Matrix messages appear in game, and several servers can share one chat.

> Current version **0.5.0**. For Paper / Leaf on Minecraft 1.21.x, Java 21.

## Components

```text
 Minecraft server                 Bot backend                         Matrix
┌─────────────────────┐  WebSocket  ┌─────────────────────────┐  bot account ┌──────────┐
│ MatrixChatBridge    │ ──────────► │ Python program           │ ───────────► │  rooms   │
│ plugin (.jar)       │ ◄────────── │ Matrix login, routing, DB│ ◄─────────── │          │
└─────────────────────┘             └─────────────────────────┘              └──────────┘
```

| Part | What it is | What you configure |
|---|---|---|
| **Plugin** | The jar in the server's `plugins/` | Backend URL and token |
| **Bot backend** | Python program that logs in to Matrix as the bot | Homeserver, bot account, rooms |
| **Matrix bot account** | An ordinary Matrix account | Register it and invite it to rooms |

The plugin never stores Matrix credentials; one backend can serve many Minecraft servers.

## Features

- Chat, join/quit, death and advancement messages → Matrix; Matrix text/media notices → game
- Cross-server chat inside a `relay-group` (source excluded, deduplicated, one hop)
- **Rich text both ways**: Minecraft colors/bold/italic/underline/strikethrough ⇄ Matrix formatting
- **Per-event rooms**: chat, join/quit, death, advancement and server status can go to different rooms
- **Message format** (`message-format`): one template per event type controls the whole line in Matrix: `{avatar}`, `{server}`, `{player}`, `{displayname}`, `{message}`, `{world}`, `{online}`…, PlaceholderAPI `%xxx%`, legacy colors `&6` / `&#RRGGBB` / `&l` (shown as real Matrix colors and bold) and Markdown `**bold**`. Every option is documented in the plugin `config.yml`
- **PlaceholderAPI** placeholders in those templates
- **Startup report** (server software/version, plugin status, update availability) and **shutdown notice**
- Connection-loss alerts after 60 s, with **daily quiet windows** (e.g. a scheduled router reboot)
- Account binding, mentions, `#list`, `#online` PNG leaderboard, `#ping`, `#game` mini-games, reconnect-spam guard
- Automatic route selection: direct vs. local proxy/VPN ports, lowest latency wins (`vpnlist` console command)
- **Self-update**: `update check` / `update confirm` in the backend console download, verify (SHA-256), install and restart; `config.yml`, `data/` and `.venv/` are kept and replaced files are backed up in `.update/`
- Plugin version monitoring: outdated plugins on connected servers are reported in the backend console
- **Player avatars** (`#avatar on`): the skin the server actually shows (SkinsRestorer or online-mode profile) first, then the premium skin of that name, then Steve
- Room aliases (`#name:server`) or IDs (`!id:server`) wherever a room is configured
- Windows 10/11 `start.bat` (foreground, MCSManager-friendly, `stop` command), Linux `start.sh`, or Docker
- Per-server 256-bit tokens (only hashes stored), multiple admins with audit log

## Quick start

1. **Bot account** – register e.g. `@chatbot:example.org`, invite it to your room, and copy the room's internal ID (Element → Room settings → Advanced, starts with `!`).
2. **Backend** – download `matrix-chat-bridge-backend-*.zip` from [Releases](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases) and extract it.
   - **Windows**: install [Python 3.11+](https://www.python.org/downloads/) with “Add python.exe to PATH”, run `start.bat`. The first run creates an isolated `.venv`, installs dependencies, writes `config.yml` and exits. Fill in `matrix.homeserver`, `user_id`, `password`, `room_id`, then run `start.bat` again. Type `stop` to shut down, `status` to list connected servers. In **MCSManager** use `start.bat` as the start command and `stop` as the stop command.
   - **Linux**: `./start.sh` (same flow).
   - **Docker**: unchanged from 0.4.x, see [backend/README.md](backend/README.md). Without `config.yml` the backend falls back to the old environment variables.
3. **Plugin** – put `matrix-chat-bridge-*.jar` into `plugins/`, start the server once, set `bridge.server-id` / `server-name`.
4. **Register** – run `/matrixbridge token generate` in game or console, then in the backend folder:

   ```bash
   .venv/bin/python -m app.admin add-server --id survival --name Survival --group main --prompt-token
   .venv/bin/python -m app.admin add-admin --matrix-id @you:example.org --role owner
   ```

   (Windows: `.venv\Scripts\python`.) Check with `/matrixbridge status`, then send `#list` in Matrix.

## Configuration highlights

**Plugin `config.yml`**

```yaml
message-format:
  chat: "{avatar}&6[{server}]&r %luckperms_prefix%**{displayname}**&7: &r{message}"
  death: "{avatar}&c☠&r {message} &7({world})"
placeholderapi:
  enabled: true                 # only templates are parsed, never player text
formatting:
  minecraft-to-matrix: true
  matrix-to-minecraft: true
  ignored-colors: ["#FFFFFF"]
rooms:                       # optional per-server overrides (internal room IDs)
  chat: ""
  join-quit: ""
  death: ""
  advancement: ""
  server-status: ""
```

**Backend `config.yml`** (fully commented in [backend/config.example.yml](backend/config.example.yml))

```yaml
matrix:
  room_id: "!main:example.org"     # inbound messages and all commands
  rooms: {death: "!deaths:example.org", server_status: "!ops:example.org"}
health:
  grace_seconds: 60
  quiet_windows: ["04:00-04:15"]   # may cross midnight
  timezone: "local"                # or an IANA name such as Asia/Shanghai
notifications: {server_start: true, server_stop: true}
update_check: {enabled: true, include_prereleases: true}
```

Rooms the bot cannot join fall back to `room_id`. Rich text in both directions is limited to a small safe tag set; Matrix users cannot inject click actions or links into the game.

## Commands

| In game | Permission | Purpose |
|---|---|---|
| `/matrixbridge status｜reconnect｜reload` | `matrixbridge.admin` (op) | Status, reconnect, reload |
| `/matrixbridge token generate` | same | Generate this server's token |
| `/matrixbind <code>` (`/bind`) | `matrixbridge.bind` (everyone) | Link a Matrix account |

Matrix (`#` = `!`): `#help`, `#bind`, `#list`, `#online`, `#ping`, `#game help`, `#reconnect status|clear|help`; admins: `#server …`, `#avatar …`, `#reconnect list|clear`, `#admin …`.

Backend console: `stop` / `status` / `vpnlist` / `vpnlist scan` / `update check` / `update confirm` / `help`. Automatic restart after an update needs `start.bat` / `start.sh`; Docker users pull a new image. Admin CLI: `python -m app.admin -h`.

## Build

```bash
./gradlew clean test shadowJar
cd backend && python -m unittest discover -s tests
```

## Documentation

[Administrator manual](docs/administrator-manual-0.4.9.en.md) · [Multi-server deployment](docs/deployment-multi-server.en.md) · [Roadmap](docs/multi-platform-roadmap.en.md) · [Protocol v2](docs/protocol.md) · [Changelog](CHANGELOG.md)
