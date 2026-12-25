# MatrixChatBridge

[简体中文](README.md) | English

Connects Minecraft servers with Matrix rooms: in-game chat, joins/quits, deaths and advancements are posted to Matrix, Matrix messages appear in game, and several servers can share one chat.

> Current version: shell and plugin **2.11.0** (stable), pre-release **2.12.0-beta.12**; modules are released separately, see the [module releases](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases?q=bridgemodule&expanded=true). Plugin: Paper / Purpur / Leaf / Spigot on Minecraft 1.21.1 or newer; the same jar also runs on a BungeeCord / Waterfall proxy (proxy edition). Java 21. Backend: Python 3.11+.
>
> Since 1.0 the backend is a **shell plus modules**: the shell handles the Matrix login, main room, admins, listen port, network routes and self-update; Minecraft features live in `module_MCserver`, mini-games in `module_game`. Since 1.2 the shell zip **contains no modules**: install and update them with the console commands `module install` / `module update`.

## Components

```text
 Minecraft server                 Bot backend                         Matrix
┌─────────────────────┐  WebSocket  ┌─────────────────────────┐  bot account ┌──────────┐
│ MatrixChatBridge    │ ──────────► │ shell: Matrix login,     │ ───────────► │  rooms   │
│ plugin (.jar)       │ ◄────────── │ admins, port, routes     │ ◄─────────── │          │
└─────────────────────┘             │ ├ module_MCserver.zip    │              └──────────┘
                                    │ ├ module_game.zip        │
                                    │ └ module_MCwebsite.zip   │
                                    └─────────────────────────┘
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
- **Plugin watchdog**: a silently dropped connection (router reboot) is detected after 60 s without data and reconnected quietly; after 3 failed attempts it retries every 10 minutes, logs it and tells online / joining ops once (all configurable)
- **Multi-account binding**: one Matrix account may bind several Minecraft names, a name belongs to one Matrix account; `/matrixunbind confirm`, `/matrixbridge admin bind|unbind`; built-in PlaceholderAPI `%matrixbridge_bind_id%` and `%matrixbridge_bind_id_<name>%`
- `/matrixreg`: entry point for requesting a Matrix account (PAPI condition expression, once per week, request log); issuing invites automatically comes later
- **Plugin config auto-upgrade**: an old `config.yml` is backed up and merged into the new template, keeping every setting
- **Backend modules**, released one by one: `module install` / `module update` (checked daily); command clashes are checked on load; `module_demo` documents the API
- **Network-wide plugin settings**: with `bridge.settings-source: backend` a plugin applies `plugin_settings` (global + per server) from the backend's `config_MCserver.yml` over its own config.yml (bridging sections only)
- **Unbound players** (no Matrix binding) are left out of the bridge by default, with separate switches for chat, join/quit, deaths, advancements and receiving room messages
- **Player website** (`module_MCwebsite`): AuthMe login, 3D skin library (upload, several copies, apply in game through SkinsRestorer), inventory and ender chest drawn with vanilla textures plus the server resource pack (offline players through OpenInv), OPs can view anyone's inventory
- Account binding, mentions, `#list`, `#online` PNG leaderboard, `#ping`, `#game` mini-games, reconnect-spam guard
- Automatic route selection: direct vs. local proxy/VPN ports, each measured against Matrix, GitHub and Cloudflare; routes reaching all three win, then the lowest average latency; GitHub rate limits (403/429) fall through to the next route (`vpnlist` console command)
- **Self-update**: `update check` / `update confirm` in the backend console download, verify (SHA-256), install and restart; `config.yml`, `data/` and `.venv/` are kept and replaced files are backed up in `.update/`
- Plugin version monitoring: outdated plugins on connected servers are reported in the backend console
- **Player avatars** (`#avatar on`): the skin the server actually shows (SkinsRestorer or online-mode profile) first, then the premium skin of that name, then Steve
- Room aliases (`#name:server`) or IDs (`!id:server`) wherever a room is configured
- Windows 10/11 `start.bat` (foreground, MCSManager-friendly, `stop` command), Linux `start.sh`, or Docker
- Per-server 256-bit tokens (only hashes stored), multiple admins with audit log

## Quick start

1. **Bot account** – register e.g. `@chatbot:example.org`, invite it to your room, and copy the room's internal ID (Element → Room settings → Advanced, starts with `!`).
2. **Backend** – download `matrix-chat-bridge-backend-*.zip` from [Releases](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases) and extract it.
   - **Windows**: install [Python 3.11+](https://www.python.org/downloads/) with “Add python.exe to PATH”, run `start.bat`. The first run creates an isolated `.venv`, installs dependencies, writes `DataAndConfig/config_console.yml` and exits. Fill in `matrix.homeserver`, `user_id`, `password`, `room_id`, then run `start.bat` again and type `module install MCserver` (and optionally `module install game`); the module is downloaded, verified and loaded, and `config_MCserver.yml` is created. Type `stop` to shut down, `status` to list connected servers. In **MCSManager** use `start.bat` as the start command and `stop` as the stop command.
   - **Linux**: `./start.sh` (same flow).
   - **Docker**: unchanged from 0.4.x, see [backend/README.md](backend/README.md). Without a config file the backend falls back to the old environment variables.
3. **Plugin** – put `matrix-chat-bridge-*.jar` into `plugins/`, start the server once, set `bridge.server-id` / `server-name`.
4. **Register** – run `/matrixbridge token generate` in game or console, then in the backend folder:

   ```bash
   .venv/bin/python -m app.admin add-server --id survival --name Survival --group main --prompt-token
   .venv/bin/python -m app.admin add-admin --matrix-id @you:example.org --role owner
   ```

   (Windows: `.venv\Scripts\python`.) Check with `/matrixbridge status`, then send `#list` in Matrix.

## BungeeCord / Waterfall networks

The same jar is also the proxy edition: put it in the proxy's `plugins` folder (the proxy reads `bungee.yml`, servers read `plugin.yml`). Install it **on the proxy always, and on sub-servers as needed**:

- **Proxy:** chat and joins / quits of the whole network to Matrix and the website's public channel, cross-server chat between sub-servers, Matrix / website messages to players, `#list`, SkinsRestorer skins and the server skin library (skins live in the proxy's `plugins/SkinsRestorer`), and the list of every sub-server on the website.
- **Sub-servers (Paper edition):** their own data: AuthMe login, inventories, PlaceholderAPI, jcoin tasks and commands, leaderboards, Residence, TPS, OP lists, plugin lists, death and advancement messages.

Register the proxy as its own server (backend console: `server create proxy Network main`, or `python -m app.admin add-server --id proxy --name Network --group main`) and put the id and token in the proxy's `plugins/MatrixChatBridge/config.yml` (`/matrixproxy reload`, `/matrixproxy` for the status). A sub-server whose `bridge.server-id` equals its name under `servers:` in the proxy's config (or whose registered display name does) is linked automatically. While the proxy is connected, joins / quits and the website's public channel come from the proxy, and Matrix messages and `#list` go through the proxy, so nothing is doubled. Chat: from 2.10.0 a linked sub-server's plugin still sends its own chat to Matrix (with its `message-format` / PlaceholderAPI layout and `events.player-chat`, as before the proxy) and the backend drops the proxy's copy; the proxy's copy (backend default format `[server]<player> message`) is used only when the sub-server's plugin is older than 2.10.0 or not connected. If the proxy disconnects, the sub-servers work on their own again.

Cross-server chat (BungeeCord has none) never cancels the chat. The original server shows the line as usual, and the other sub-servers of the same group get one forwarded line: `cross-server-chat.format` (default `&7{servername}-{playername}:{msg}`, optional `{prefix}` from LuckPerms on the proxy), `groups`, `default-group`, `exclude`, plus `server-names` for display names.

The proxy pings every sub-server every 30 seconds. Together with whether the sub-server's plugin is connected, the website shows one of:

- normal: reachable, plugin connected
- not installed: reachable, no plugin
- plugin not connected: reachable, registered but its plugin is offline
- not running: unreachable, no plugin
- proxy cannot reach it: unreachable, but its plugin is connected (wrong address in the proxy's config.yml, or a firewall)

Auth servers (2.7.0): every 30 seconds the proxy edition reads the listeners' `priorities` in BungeeCord's config.yml and `authServers` / `allServersAreAuthServers` in `plugins/AuthMeBungee/config.yml` (nothing else; `proxySharedSecret` is never read). Website login uses the auth servers first, in priority order, chosen again on every login. In a network the website never falls back to a server without AuthMe; it waits for an auth server and says which one. All servers should share one AuthMe database and the proxy's SkinsRestorer storage. The plugin check marks AuthMeBungee and SkinsRestorer as required on the proxy, AuthMe and PlaceholderAPI on auth servers and standalone servers, and only PlaceholderAPI on other sub-servers.

The plugin check has two columns (servers on the left, the selected server's plugins on the right). Latest versions are looked up only when you click "check latest versions" or a plugin's "check" button.

The public channel has one view per relay group (social 1.7.0 + MCserver 1.9.0): pick the group in the channel's top bar. Website messages go only to that group's servers. Elevated owners can rename a group's display name (✎, or `server group <group> <name>` in the console); the group id servers are registered with does not change.

AuthMe on MariaDB / MySQL needs no change for the website login: the plugin checks passwords through AuthMe's API, whatever its storage.

## Upgrading from 0.x

1. Backend: `update check` / `update confirm` in the 0.5 console (pre-releases must be enabled), or unpack the new zip over the old one. On the first start the backend notices that Minecraft and games were used before and installs the `MCserver` and `game` modules from GitHub; the old `config.yml` and `data/` keep working unchanged.
2. Recommended: type `migrate dataandconfig` (preview) and `migrate dataandconfig confirm`. The backend stops, moves `config.yml` and `data/` into `.update/migrate-<time>/` as a backup, splits them into `DataAndConfig/config_console.yml`, `config_MCserver.yml`, `data_console/bridge.db` (session, admins) and `data_MCserver/mcid_bind.db` + `avatar/` (servers, bindings, avatars), then restarts. Any failure restores the old layout.
3. Plugin: replace the jar and restart Minecraft; the old config is backed up to `config-backups/` and merged automatically.

Old plugins work with the new backend and vice versa; unbinding, admin binding and `%matrixbridge_bind_id%` need backend 1.0.

## Backend modules

| Module | Provides | Config |
|---|---|---|
| `MCserver` | Minecraft bridge: plugin WebSocket `/minecraft`, binding, `#list #online #ping #server #avatar #reconnect`, relay, avatars, health notices, plugin version checks | `config_MCserver.yml` |
| `MCwebsite` | HTTPS player site (see below); opens a port, configure it first | `config_MCwebsite.yml` |
| `perf` | Server performance history (needs MCwebsite 2.12.0-beta.1+; MCserver optional): TPS, MSPT, memory and player curves of the servers, proxies and the bot backend (part of the website before 2.12.0-beta.1) | `config_perf.yml` (takes over `performance` of `config_MCwebsite.yml` on its first start) |
| `plugins` | Plugin check (needs MCwebsite 2.12.0-beta.1+; MCserver optional): OPs see every plugin of their servers, what the website uses them for, missing prerequisites, newest versions | `config_plugins.yml` (takes over `plugins`) |
| `export` | Data export (needs MCwebsite 2.12.0-beta.1+; MCserver optional): players pack their own game data into an encrypted zip, or open a package on the website | `config_export.yml` (takes over `export`) |
| `birthday` | Birthdays (needs MCwebsite 2.12.0-beta.1+; MCserver, social optional): set a birthday, the page effect and greetings on the day, gifts, 生日管理 | `config_birthday.yml` (takes over `birthdays`) |
| `LANlink` | 其他功能 (needs MCwebsite 2.12.0-beta.1+): owner-set buttons for LAN panels, forwarded through `/lan/…` without showing the address | none |
| `jcoin` | In-game currency bound to Minecraft names (needs MCwebsite): balances, transfers with a tax rate, tasks that complete themselves when their conditions hold (PlaceholderAPI values, ajLeaderboards scores, Parkour finishes and best times) and pay coins (negative or hidden rewards allowed), `%jcoin_value%` / `%jcoin_top%` (admins are not ranked); widgets 代币 / 任务 / 代币管理 | `config_jcoin.yml` |
| `FAWE` | FastAsyncWorldEdit schematic library (needs MCserver and MCwebsite 2.11.0-beta.9+; the server needs FAWE and the 2.12.0-beta.9+ plugin, editing 2.12.0-beta.10+): players upload, download and delete their own schematics on the website (FAWE's per-player folders, `paths.per-player-schematics: true`), with a large 3D preview (XOZ grid, XYZ axes, origin, shortcuts for front / side / top views), and edit blocks (replace rules, optionally in a range picked in 3D, keeping states), biomes and entities, saved as a new file after the same checks as an upload. Uploads use the stricter of a website quota and FAWE's own `limits.<group>` schematic limits, are checked for compression bombs (inflating stops, the uploader and their IPs are locked out of uploading until an owner lifts it) and command blocks (1.2: for non-OPs command blocks, bedrock and the like become air and click commands are emptied, the rest is saved), and suspicious requests are recorded silently for the server's OPs and owners. 1.2 preview: hovered blocks are outlined; containers, signs and entities show their data and inventory slots; textures from the server's resource packs (with progress and cancel); biome overlay | `config_FAWE.yml` |
| `resourcepack` | Resource pack hosting (needs MCwebsite 2.11.0-beta.12+): owners upload resource pack zips (several, sorted into a folder tree, moved, renamed, deleted); each gets its sha1, a direct link (`/pub/resourcepack/<sha1>.zip`, no login, for the Minecraft client) and the escaped `resource-pack=` / `resource-pack-sha1=` lines for server.properties, each copied with one click. The client needs a valid https certificate; through Cloudflare an upload is at most 100 MB | `config_resourcepack.yml` |
| `coreprotect` | CoreProtect on the website (needs MCserver and MCwebsite 2.11.0-beta.9+; the server needs CoreProtect and the 2.12.0-beta.14+ plugin): look up every kind of CoreProtect record (blocks, clicks, kills, containers, items, inventories, chat, commands, sessions, signs, name changes; module 1.1.0-beta.1, other kinds than blocks / clicks / kills need the 2.12.0-beta.16+ plugin and CoreProtect CE 23+) by time, players, blocks / items / entities, actions, message prefix and a world or a radius around coordinates, each field marked required / optional with the equivalent /co command, player names autocompleted; roll back / restore block and kill records with the same filter (players or a radius required, limited days and radius, audit log). OPs of the server; the plugin checks the account's coreprotect.lookup / rollback / restore there, elevated owners may do everything | `config_coreprotect.yml` |
| `social` | Social features (needs MCwebsite 2.1.0+): profiles (a Markdown popup — headings, bold / italic / underline / strike / spoiler, text colour and highlight, lists, checklists, quotes, tables, code blocks, collapsible `<details>` sections and `=== 分页 ===` page breaks with page buttons, written with a toolbar like the chat input's — with variables such as `{{jcoin}}`, `{{papi %x%}}`, `{{skin}}`, `{{skin_3D}}` (a 3D skin with the owner's viewer settings), `{{inventory}}`, `{{image file}}`; a profile look: by default the CSS the owner's own website uses, or one of their three slots, or the visitor's own look; the whole popup is drawn with it (without CSS, the visitor's look is used), inside the popup only (external images and `@import` removed); attachments compressed into a visible 15 MB quota), a public channel linked with every server's chat (moderators at power 50 choose the servers; mute, ban, hide; red packets with jcoin), follows / friends and private messages linked with in-game whispers, teams (create for 5000 coins, a list of every team with avatars, notices and members, join requests with approval, a team blacklist, a member history (团队-成员管理), time limits — 2 h before leaving, 24 h before another team, 7 days before coming back —, join conditions, roles, contribution pool with tax, upgrades, subsidies, inactive leaders replaced), privacy settings (default: only yourself), block list, HTML / TXT exports; 30-day history 1.1: bubbles fit their text, active format buttons, colour toolbox with gradients, spoilers (&k in game), the 44 emoji of the Minecraft font, 100 messages at a time with scroll-to-load, a filter (sender, keyword / emoji, red packets, date) that jumps to the message, red packets taxed like transfers, “发消息” for friends, a hover-to-unfold block button, `channel.game_format` (default `&8[web]{player_name}: &r{msg}`). | `config_social.yml` |
| `game` | `#game` (also in game when MCserver is installed) | `config_game.yml` |
| `demo` | Example module that does nothing by default; `config_demo.yml` is the developer guide | `config_demo.yml` |
| `--fake` | **For debugging** (`backend/modules_src/--fake` in the repository, not released): fake game servers, players and plugin answers instead of MCserver, to try the website. A module whose file or folder name starts with `--` is not loaded (shell 2.9.0+): the console warns and `module` lists it under “未启用列表”; rename it to `fake` to use it (not together with MCserver). Console: `fake join\|quit <server> <player>`, `fake up\|down <server>` | `config_fake.yml` |

> **Split in 2.12.0-beta.1**: module_MCwebsite 2.12.0-beta.1 moved performance history, plugin check, data export, birthdays and 其他功能 into `perf`, `plugins`, `export`, `birthday` and `LANlink`. `module update MCwebsite` from an earlier version installs them (shell 2.12.0-beta.14+); on their first start they copy the old data from `data_MCwebsite/website.db` (samples, export jobs, birthdays and gifts, buttons with the same links; packages not yet expired move to `data_export/`) and leave the old tables alone. URLs, widgets and saved layouts stay the same; the old sections of `config_MCwebsite.yml` (`performance`, `plugins`, `export`, `birthdays`) are written into each module's `config_<name>.yml` on its first start (once, comments kept; edit those files afterwards). When a module is missing but its data is still in `website.db`, the log says `module install <name>`.

Every module is released on its own (tag `module-<Name>-v<version>`, asset `module_<Name>.zip`; unchanged modules are not released again). All of them are on the [module releases](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases?q=bridgemodule&expanded=true) page, each stating the **earliest shell version it was tested with**. Console: `module check` (updates and installable modules), `module update <name>|all`, `module install <name>`; both reload the modules when done. Downloads are verified against GitHub's SHA-256; replaced zips go to `module/.backup/`; a module needing a newer shell (`min_shell`) is refused. The shell checks for module updates daily (`module_updates.auto_check` / `interval` in `config_console.yml`) and only reports them. **`update confirm` (shell update) never touches `module/`.**

Configs (shell and modules) carry a `config_version`; when a newer version ships a higher one, the backend backs the file up to `DataAndConfig/config-backups/` and copies the missing keys, with their comments, from the example into the matching place of your file. Your values and comments stay.

**module_MCwebsite** needs module_MCserver and plugin 1.3.0+ on the authentication server and every sub-server. On a BungeeCord-style network, login and OP checks use one **authentication server** (`minecraft.server_id`, usually the AuthMe lobby) while placeholders, inventories and exports come from the **data servers** (`minecraft.data_servers`, empty = all connected); the page shows one section per server or a server switch. New in 1.3: **data export** (pick contents and formats; a background queue builds an AES-256 zip encrypted with the player's AuthMe password or a one-time generated password; one task per player, 10-minute cooldown, packages kept 6 h; `说明.txt` / `MANIFEST.json` name the source of every file), **file sharing** (OP / owner upload with a required description, optional version and a unique hierarchical tag such as `客户端/电脑/java/PCL`, stored under `web/share/<tag path>/`; players search, filter by tag / uploader / extension, sort by time / size, list or grid view), **AuthMe password changes** (players with their old password; since 2.5.0 only elevated owners set anyone's password without the old one, in the owner widget 管理员), and the **sensitive-operation log** (players see entries about themselves, OP / owner see all, only owners delete). AuthMe and PlaceholderAPI are required for password login (guests only otherwise). Optional: **SkinsRestorer** 15.9+ (skin widget; on offline-mode servers it is the only source of a player's skin), **OpenInv** (offline players' inventories, and offline PlaceholderAPI values by loading the player file), dynmap (map widget), Residence / XConomy (account info). Roles (2.1.0): guest → player (AuthMe password) → OP — **per server**: an OP manages only the data of servers whose `ops.json` lists them (inventories, online players, plugins, claims, leaderboard names, gift commands) → owner: an owner ID (console `owner id list|add|remove`; `owners` in the config is imported once) that entered a one-time elevation token from the console (`owner token get`: valid 10 minutes, activates one session once, then deleted) in the 会话管理 widget. Website-wide functions follow `management.<area>` (`owner` by default, or `op` = OPs of any server): css, skins, share, birthdays, feedback, audit, jcoin, social.

New in 2.3 (plugin 2.3.0 for the server-side parts):

- **Registration on the website** (`login.allow_register`, on by default): after reading how /reg, /login and /changepassword work and passing a three-question quiz, a visitor picks a game name and types the password twice. The plugin on the auth server applies the same rules as `/register` from `plugins/AuthMe/config.yml` (registration enabled, name length and characters, AllowedRestrictedUser, `maxRegPerIp` by the visitor's real IP, country protection, password rules) and saves the account in AuthMe's own database with AuthMe's hash. At most 10 attempts per IP per hour; audited.
- **Tasks (jcoin 1.3.0)**: choose the servers each task is checked on; reward commands run by the console on a chosen server with `{player}` `{task}` `{server}` `{date}` and the player's PlaceholderAPI values (e.g. `scoreboard players add {player} points 1`), optionally only once the player is online there (queued otherwise, dropped after 30 days); limited-time tasks open only on given dates (`12-24~12-26` every year, `2027-01-01`, ranges may cross the new year), with a festival example.
- **Birthdays**: the widget also lists the last `birthdays.past_days` days (default 5); with module_social, who sees your birthday is a privacy setting. The birthday admin widget shows those days as "N days ago" too.
- **module_social 1.2.0**: a conversation with yourself (notes; nothing goes into the game; red packets there are never claimed and are refunded); conversations ordered by the newest message, with pins; clearer privacy choices (follow: everyone / people I follow / nobody; DMs: friends / only me and owners; birthday).
- **File sharing**: SHA-256 for every file, checked in the browser or with certutil / Get-FileHash / shasum / sha256sum, and a note encouraging players to pass files on; with jcoin, downloads cost coins per MB (re-downloads free for 24 hours) and the part past a size threshold is limited to X MB/s.
- More English, Japanese and German texts.

New in 1.5 (plugin 1.5.0 for the server-side parts):

- **HTTPS from the website** (owner, site widget → 修改证书设置): self-signed, certificate files or Cloudflare Origin CA, with step-by-step instructions; the new certificate is obtained and checked first, then the `https` keys of config_MCwebsite.yml are rewritten in place (comments kept, backup in config-backups) and the running site switches without a restart. `https.renew.command` stays config-only.
- **Languages** (2.2.0): 🌐 in the top bar (also for guests and on the login page) switches between 简体中文, English, 繁體中文（台灣）, 日本語 and Deutsch. The website is written in Chinese; `lang/<code>.json` in the backend maps those texts (`{0}` for values) to another language, falling back along `_meta.fallback` (ja / de → en) and then to Chinese. Put your own changes or new languages in `DataAndConfig/lang/<code>.json` (only the texts to change; survives shell updates). Text players wrote is never translated.
- **Long logs** show the 10 newest; “查看更多” opens pages (10–100 per page, jump to a page). **Leaderboards** show only the boards you follow (“设置排行榜查看”: every board with its counted variable, follow and order; synced with the account). **Custom CSS**: the public library opens in a dialog (list / grid) with each preview button drawn in that CSS; an `@mcweb-css { key: value; … }` block records versions (traceability; browsers skip it, the old `/* @mcweb-css … */` comment is still read); **检查** (in the slot editor and the library's **信息**) compares a CSS with this website: unknown or misspelt variables, var() of missing variables, class names / ids the site does not use, properties and values the browser rejects, and the variables it does not set (those added after its declared `web` version marked new); **信息** also lets the author and OPs / owners download it and upload a new version from a slot or a file (players' new versions are reviewed); the grid view clamps long descriptions and always shows the buttons, and slots loaded from the library offer newer revisions (update / ignore once / no more notices).
- **Reverse proxies** (Caddy, nginx, Cloudflare): no settings needed. Requests from this machine or from Cloudflare may forward the visitor's host (Host / X-Forwarded-Host), so `server.public_url` is not required; the visitor's IP is read from X-Forwarded-For right to left past trusted proxies, and from `CF-Connecting-IP` only when the request really came through Cloudflare. A proxy on another machine or in Docker goes into `server.trusted_proxies`.
- **Skin library stored by the website**: upload PNGs or copies, download, save to your copies; uploaders request deletion, OP / owner decide. The first start imports every AuthMe-registered player's skin stored in SkinsRestorer (no Mojang lookups). Copies are applied to the servers you choose; the Mojang signature is kept so later applies skip MineSkin.
- **Data package viewer**: upload your own export with its password to browse every file as a tree (NBT .dat decoded, JSON, CSV, text, images); nothing is kept.

New in 1.4 (plugin 1.4.0 for the server-side parts):

- **组件箱 (widget box, formerly page design)** (top-right button; click to edit, click "保存并使用" to save): your own tabs (create, rename, reorder, hide; "文件分享" is always last and can be hidden), each widget in at most one tab, placed on a 10-column grid of square cells (drag the title bar to move, the bottom-right corner to resize; while editing every widget shows its real content under a grey shade, so you judge sizes with what it really shows; per-widget minimum sizes, max 10 wide, no overlaps — others move down). Optional gap between cards and grid lines per widget (the global switch is in the Custom CSS widget). OPs / owners see, from a widget's "依赖" button, which backend modules it needs and which plugins at least one MC server must have (or that it only needs the website). One column on phones. Synced per account, never shared. Default: one tab "首页" with the server overview. Only widgets of the visible tab load, each with a progress bar. Logging out, other devices and owner elevation moved to the new **会话管理** widget (placed on the first tab once); looks are in the Custom CSS widget.
- **Custom CSS widget**: three private slots (edit in a dialog, download, enable, request upload, clear; the slot in use shows a grey "启用中"; an empty slot in use means the default look). The editor works like Notepad++ (line numbers, CSS highlighting coloured by `--code-*` variables, word wrap). The example CSS (every variable of the site with a note, light and dark, and every element) is a download; the built-in looks set every variable too and offer updates to slots loaded from them. The variables live in `VARIABLES` of `css/builtin.py`; `python tools/theme_css.py` regenerates the variable blocks of `style.css` and `social.css` (`--check` only checks). In the chat, messages from game servers have grey names and dashed bubbles, web messages blue names; your own messages (game ones included) are on the right. The **public CSS library** (unique names, light / dark / other, plus the built-in 跟随系统 / 浅色 / 深色 looks that replace the old theme option) cannot be used or edited directly: preview an entry, then load it into a slot. Uploads are unlimited, but at most `customization.max_pending_per_player` (default 5) may wait for an OP's approval (`customization.review`) at a time. Old settings move into the slots on first use.
- **Birthdays** widget: each player sets their own birthday once (month and day, bound to the game name; public or not); OPs change anyone's in the 生日管理 widget and define **birthday gifts**: mcfunction-like command lists (`#` comments, `wait <seconds>`, `{player}`) the console runs on chosen servers when the player is online on their birthday.
- File sharing: OPs pin files (first in every tag) and rename tags (the folder is renamed too). The audit log is its own widget (敏感操作记录). On the day the page shows a banner with confetti and fireworks, and on every server the player joins they get a title, a chat greeting, particles and a sound, announced to everyone online (`birthdays.*`).
- Server overview: with ViaVersion (and ViaBackwards / ViaRewind) the version column also shows the client versions that can join.
- Dialogs keep their title and filters on top and their buttons at the bottom; only the middle scrolls.
- **Feedback widget**: shell, module and plugin versions for everyone; "前往反馈" opens the repository's issue form (`.github/ISSUE_TEMPLATE/feedback.yml`); OP / owner see new issues.
- **Map widget**: dynmap's own page embedded and proxied through the site (works in the HTTPS page, dynmap's port need not be public), sandboxed; lists dynmap add-ons. A server bar above the map switches servers; with Residence, a pinned list below shows the claims you own or belong to (OPs: all) with owner, members (first two, all on hover) and your flags, and "传送" moves the map to the claim's world and position at a fitting zoom (plugin 2.0.0-alpha.3+; tested with Residence 5.1.7.7 and 6.0.4.2).
- **Plugin check** (OP / owner): every plugin on every server, version, enabled, required / optional / unrelated to the website, newest version from SpigotMC / Modrinth / Hangar / GitHub.
- **Skins**: poses (stand, idle, walk, run, sneak, sit, lie, wave, elytra) and rotation direction / speed; copies and the new **server skin library** (custom skins in each server's SkinsRestorer: query, filter, sort, save to your copies, upload your copy under a new name with name / content duplicate checks; players can only request deletion of their own uploads, OP / owner delete).
- **Inventory**: player heads with their own skin, hidden enchantments, glint override, potion colours and effects; click shulker boxes, bundles and **Slimefun backpacks** (upstream and the Chinese fork) to see their contents; resource packs generated by ItemsAdder / Oraxen / Nexo / CraftEngine / ModelEngine (or listed in the plugin's `website.resource-packs`) are layered over the server.properties pack. Packs that change only some items (furniture packs such as Nyaawork) work: every model / texture folder of a pack is read, pack overlays are applied by the server's pack format (1.21.4+ item definitions vs. CustomModelData overrides), 3D models are drawn as the game shows them in a slot, and unchanged items keep vanilla textures. More pack URLs: `inventory.extra_resource_packs`. Animated textures give animated icons (e.g. a ceiling fan), banners show their patterns and open a recipe view, heads are drawn as cubes, and the glint follows the item outline (enchanted books and potions with effects shimmer too). Hovering works inside the container windows too, and the inventory has GUI-scale sizes 1–4 like the game.
- **Tasks (jcoin 1.5.0)**: no ticked server now means the task is checked nowhere (use 全选 for every server; tasks saved earlier were ticked once with the servers of their `server` line, or every registered server). A plugin dependency table (PlaceholderAPI / ajLeaderboards / Parkour per ticked server, module_social for `team contribute`) is shown in the editor and checked before saving; problems are grouped as 代币模组 (backend), 任务设置 (the task) and 任务所需插件 (server plugins). A task is checked only where it is ticked, connected and has every plugin it needs, otherwise it is paused (暂停检测). The 任务 widget has server tabs: 全服共通 (worked out from the servers connected now) and one per server; tasks that cannot be checked are greyed, with the reasons for coin managers only.
- **Server overview (MCwebsite 2.9.0)**: OPs see 历史注册服务器, servers registered with the backend that are not connected, with their last connection.
- **Leaderboards**: tabs for web rankings (from modules: jcoin's coin ranking, admins listed as a grey “不参与”) and each server: its ajLeaderboards boards per period (all time / hour / day / week / month / year) and Parkour (A5H73Y) best times per course (no ajLeaderboards needed); the top 10, your own rank and value, and “详细” pages through the whole board 10 at a time (plugin 2.8.0+). Guests may view them (`leaderboards.guests`); boards can be renamed by OPs on the page or in the config (`leaderboards.names`) or hidden (`leaderboards.hidden`). Since 2.8.0 the map and leaderboard widgets stay on the page without dynmap / ajLeaderboards; hints about missing plugins are shown only to that server's OPs. Server tabs (map, inventories, leaderboards), the public channel's relay group and the unread marker switch are remembered per account.
- **Cross-server leaderboards (MCwebsite 2.10.0)**, tab 多服运算: a formula over several servers' ajLeaderboards boards, e.g. `total = [survival:statistic_time_played] + [skyblock:statistic_time_played]` then `2 ^ level / time`. One expression per line (`name = …` to reuse it), the last line is the result; `[server:board]` is the player's score there (0 when not on it); `+ - * / ^`, `n!`, parentheses, `sqrt abs min max floor ceil round log ln exp`, `pi e`; negative results allowed, 0–6 decimals, or (MCwebsite 2.11.0-beta.2) shown the way one source server shows its scores, e.g. play time as `3天 2小时` / `3d 2h` (picked after 检查并预运算, which works the formula out over the top 100 of each board first; weeks … seconds in Chinese / English / German / Japanese, `h:mm:ss`, scores in seconds, ticks or ms). Each server's plugin reads its whole board (offline players included; 100 rows per request since MCwebsite 2.11.0-beta.2), the website merges players by name, works out and sorts the results itself (never one server's top list) and writes nothing. Every server used needs ajLeaderboards with that board and the same reset times. Results older than `leaderboards.combo_refresh_seconds` (300) are worked out again in the background, with a progress bar; an unreadable server lends its last rows. Owners, or OPs of **every** server a formula uses, create / change / delete them; the formula is shown to players only when made public, and `[server:board]` names only to that server's OPs. jcoin 1.6.0 task condition: `combo <id-or-name> [period] <op> <value>`.
- **More / 其他功能 (MCwebsite 2.11.0)**: elevated owners add buttons (name, LAN IP, port, http / https, path, who may use it); players open the LAN panel (a UPS panel …) in a new tab through the website. The URL holds only a random name and a per-session key, never the address; only LAN addresses are accepted; self-signed https certificates are not checked. Panels run isolated (sandboxed) by default; isolation can be turned off per button for trusted panels that need their own login. See docs/lan-panels.md.
- **Server performance history (MCwebsite 2.10.0, OP widget)**: server tabs (servers where you are not OP are greyed out), a metric list (TPS, MSPT, CPU process / machine, memory, entities, loaded chunks, players, latency, storage: disk used / size and world folders) and a chart (1 h – 30 days, values on hover). Sampled every `performance.interval_seconds` (60), kept `performance.keep_days` (30). Latency needs no address: the players' own ping as the server sees it (average / highest), the backend ↔ plugin round trip, and the proxy's ping to a sub-server. Needs plugin 2.11.0+. Chart colours: `--chart-1`…`--chart-4`, `--chart-grid`, `--chart-bg`.
- **Skin library** as tiles with a full-body front view; entries already among your copies show a greyed "已在副本库" button.
- **Skins**: 3D viewer with a progress bar; the ⚙ button sets background colour and brightness, light direction / angle / intensity, outer layer, arm model, rotation (synced per account). The first visit stores the current SkinsRestorer skin as copy one; players upload 64×64 PNGs as further copies and “enable” one: the plugin has MineSkin sign it through SkinsRestorer and makes it the player's skin (immediately when online).
- **Inventories**: inventory, armour, off-hand, hotbar and ender chest with tooltips. Icons use the vanilla client of the server's version (downloaded from Mojang on first use, only item/block textures, models and names kept) overlaid by the server resource pack (`resource-pack` in server.properties or `inventory.resource_pack_url`), including CustomModelData / item_model.
- Players are looked up exactly like `/papi parse <name>` and the ParseOther expansion (online player, else `Bukkit.getOfflinePlayer(name)`), so the UUID shown equals `/papi parse <name> %player_uuid%` even when playerdata holds several UUIDs for one name. Offline placeholder values are what PAPI answers for the offline player (OpenInv is tried for expansions that need an online player); nothing is stored between visits. The skin widget shows the SkinsRestorer skin name from `skins.name_placeholder` (default `%skinsrestorer_skin_name%`).
- Failed logins are limited per IP and per account. HTTPS: `self_signed` (default), `files` (your certificate, optionally renewed by `https.renew.command`; sample Cloudflare DNS scripts for Posh-ACME and acme.sh are copied to `data_MCwebsite/scripts/`), or `cloudflare_origin` (Cloudflare Origin CA via API token). Cloudflare is reached through the chosen route. Passwords cross the backend ↔ plugin WebSocket, so use `wss://` or a private network when the two are on different machines.

With an empty `module/` the backend runs as a bare shell. A module whose Matrix commands, console commands, WebSocket paths or shared services clash with the shell (`#help #admin #module`) or another module is refused as a whole; `#module` and the console `module` command show why.

## Configuration highlights

**Plugin `config.yml`**

```yaml
bridge:
  watchdog: {enabled: true, idle-timeout-seconds: 60, fast-retry-attempts: 3, slow-retry-minutes: 10, notify-ops: true}
registration:
  enabled: false
  condition: "%player_level% >= 50 and not %player_gamemode% == CREATIVE"
  cooldown-days: 7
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

**Unbound players** (backend `config_MCserver.yml`, both `false` by default): `unbound_players.send_chat` decides whether chat from players without a Matrix binding reaches Matrix and other servers; `unbound_players.receive_messages` whether they see Matrix / relay messages in game; `send_join_quit`, `send_death` and `send_advancement` do the same for their join/quit, death and advancement messages. The backend filters by its binding data and tells the plugin after the handshake. PlaceholderAPI placeholders are resolved one by one; an unknown or failing one is kept as written.

**Backend** `DataAndConfig/config_console.yml` ([example](backend/config_console.example.yml)) and `config_MCserver.yml` ([example](backend/modules_src/MCserver/config_MCserver.example.yml))

```yaml
# config_console.yml
matrix:
  room_id: "!main:example.org"     # inbound messages and all commands
# config_MCserver.yml
matrix:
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
| `/matrixbridge help` | everyone | Usage of every command |
| `/matrixbridge status｜reconnect｜reload` | `matrixbridge.admin` (op) | Status, reconnect, reload |
| `/matrixbridge token generate` | same | Generate this server's token |
| `/matrixbridge admin bind <Matrix ID> <player>` / `admin unbind <player>` | same | Bind / unbind on a player's behalf |
| `/matrixbind <code>` (`/bind`) | `matrixbridge.bind` (everyone) | Link a Matrix account (repeat for more names) |
| `/matrixunbind [confirm]` (`/unbind`) | `matrixbridge.unbind` (everyone) | Show / remove your binding |
| `/matrixreg` | `matrixbridge.register` (everyone) | Request a Matrix account |

Matrix (`#` = `!`): shell `#help`, `#module`, `#admin …`; MCserver `#bind`, `#list`, `#online`, `#ping`, `#game help`, `#reconnect status|clear|help`; admins: `#server …`, `#avatar …`, `#reconnect list|clear`; game `#game help`.

Backend console: `stop` / `status` / `reload` (re-read config and reload modules in-process) / `module` / `module check` / `module update <name>|all` / `module install <name>` / `migrate dataandconfig [confirm]` / `vpnlist` / `vpnlist scan` / `update check` / `update confirm` (shell only) / `help`. Automatic restart after an update needs `start.bat` / `start.sh`; Docker users pull a new image. Admin CLI: `python -m app.admin -h`.

## Build

Since 1.3 every part is organised by feature (each package's `__init__.py` / class comment lists its files): `backend/app/{config,console,core,database,matrix,modules,network,updates,util}`, MCserver `core/ connection/ bridge/ binding/ guard/ commands/ avatars/`, MCwebsite `core/ auth/ servers/ widgets/ settings/ css/ skins/ inventory/ plugins/ map/ feedback/ export/ share/ audit/ …`, plugin `command/ event/ bridge/ … web/{auth,player,inventory,skin,files,plugins,pack}/`. Rarely changed large files are shipped compressed: the 3D viewer as `skinview3d.bundle.js.gz` (sent gzip-encoded) and texture caches as a few segment zips instead of thousands of files.


```bash
./gradlew clean test shadowJar
cd backend && python -m unittest discover -s tests
python tools/build_modules.py     # modules_src/<name>/ -> module/module_<name>.zip (fixed timestamps)
python tools/module_release_plan.py   # which modules changed since their last release
```

## Documentation

[Administrator manual](docs/administrator-manual-0.4.9.en.md) · [Multi-server deployment](docs/deployment-multi-server.en.md) · [Roadmap](docs/multi-platform-roadmap.en.md) · [Protocol v2](docs/protocol.md) · [Changelog](CHANGELOG.md)
