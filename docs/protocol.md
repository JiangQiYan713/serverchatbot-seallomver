# Minecraft–Matrix Bridge Protocol v2

English | [简体中文](protocol.zh-CN.md)

## 1. Terminology

- **Plugin side / frontend**: the Minecraft plugin installed in Leaf/Paper.
- **Bot backend / backend**: the Python bridge service running in Docker.
- **Bot account**: the Matrix user controlled by the backend; it is not the
  backend process itself.
- **Matrix homeserver**: the external Matrix service hosting users and rooms.
- **TLS gateway**: Caddy or Nginx in front of the bot backend.

In this protocol, `plugin` always means the plugin side and `backend` always
means the bot backend. The plugin is a WebSocket client; the bot backend is the
WebSocket server.

## 2. Transport and authentication

Each WebSocket text frame contains one UTF-8 JSON object. The plugin connects to
`/minecraft` with:

```text
Authorization: Bearer <64-hex-character per-server token>
X-Minecraft-Server-Id: <bridge.server-id>
```

The backend looks up that `server-id`, requires `enabled = true`, hashes the
presented 256-bit token with SHA-256, and compares it with `servers.token_hash`.
The authenticated connection is not allowed to send an envelope bearing another
server's ID. Remote connections must use `wss://`.

## 3. Envelope

```json
{
  "v": 2,
  "id": "b5aa8ac9-bfe5-49d0-950e-03fa62afc426",
  "type": "player_chat",
  "timestamp": "2026-09-13T08:42:31.319Z",
  "serverId": "vanilla",
  "payload": {}
}
```

`id` is globally unique. Receivers deduplicate before external side effects.
`serverId` is the authenticated source for plugin-to-backend traffic and the
specific target for backend-to-plugin traffic. Protocol v1 is intentionally
rejected by v2 peers.

## 4. Plugin to backend

`hello` contains `pluginVersion`, `minecraftVersion`, `serverSoftware`,
`serverName`, `relayGroup`, and `gamePort`. An authenticated plugin may update
its configured name and game-port metadata. Matrix administrator overrides take
precedence; the backend remains authoritative for the relay group.

Player event types remain `player_join`, `player_quit`, `player_chat`,
`player_death`, and `player_advancement`. Their payload contains:

```json
{
  "playerUuid": "8667ba71-b85a-4004-af54-457a9734eed7",
  "playerName": "Steve",
  "playerDisplayName": "Steve",
  "world": "world",
  "message": {
    "plain": "hello",
    "componentJson": "{\"text\":\"hello\"}"
  }
}
```

Only a real, non-cancelled `AsyncChatEvent` produces `player_chat`; commands are
excluded. Backend-originated broadcasts do not synthesize this event.

`bind_confirm` contains `token`, `playerId`, and `playerUuid`.
`query_list_response` contains `onlineCount`, `playerList`, and `requestId`.
Newer plugins also include `playerDetails`, an array of
`{"name": "Steve", "onlineSeconds": 3600, "pingMs": 42}` entries, plus
`tps1m` and `mspt` numeric fields. `onlineSeconds` is the current session
duration as known by the plugin; it restarts if the plugin is reloaded.
These extra fields are optional so older plugins keep working; the bot uses
the same request/response pair for `#list`, `#online`, and `#ping`.
When a request contains `includeLeaderboard: true`, a newer plugin additionally
returns `leaderboardPlayers` entries with `name`, persistent
`totalPlaySeconds`, and current `online` state. The value is derived from the
server's `PLAY_ONE_MINUTE` player statistic. `leaderboardTotal` reports the
number of known ranked players and `leaderboardLimit` reports the response cap.

## 5. Backend to plugin

`matrix_message` contains `roomId`, `eventId`, `sender`, `senderDisplayName`,
and plain-text `body`. For each target server, the backend resolves sender and
mentioned Matrix users to the appropriate game identity before sending.

`query_list_request` contains `requester`. `bind_result` contains `playerId`,
`playerUuid`, `success`, and `message`.

Before a normal Minecraft server shutdown, a newer plugin sends the
`server_stopping` control message with `reason: "server_stopping"`. The backend
uses this signal to distinguish an intentional stop/restart from an unexpected
WebSocket outage. It announces the stop once and announces successful restart
after the same authenticated server ID reconnects and sends `hello`. Abrupt
process termination, host power loss, and network failure cannot send this
signal and continue through the delayed health-alert path.

### Structured cross-server relay

The relay envelope reuses the original `player_chat` global ID:

```json
{
  "v": 2,
  "id": "b5aa8ac9-bfe5-49d0-950e-03fa62afc426",
  "type": "relay_message",
  "timestamp": "2026-09-13T08:42:31.400Z",
  "serverId": "survival",
  "payload": {
    "source": {
      "kind": "minecraft",
      "serverId": "vanilla",
      "displayName": "原版服"
    },
    "author": {
      "id": "8667ba71-b85a-4004-af54-457a9734eed7",
      "displayName": "111"
    },
    "body": "234",
    "route": "main",
    "hop": 1
  }
}
```

The backend sends this only to other connected, enabled servers in the same
route. The plugin requires `kind = minecraft`, `hop = 1`, a route matching its
configuration, and a source different from itself. It then renders the message
directly, for example `[原版服]<111>234`, without creating a player chat event.

## 6. Reliability and loop prevention

- Plugin player events remain queued in bounded memory until `ack`.
- Duplicate global IDs are acknowledged but not processed twice.
- The backend stores processed IDs for 30 days.
- Source servers are excluded from relays.
- Relays are one hop and are never accepted back as player events.
- The backend ignores Matrix events sent by its own bot account.
- `hello`, `ping`, `pong`, and `ack` are control messages and are not themselves
  acknowledged.


## 0.5.0 optional additions

All fields are optional and ignored by older peers.

| Message | Field | Meaning |
|---|---|---|
| `hello` | `startup` (bool) | First hello after the plugin was enabled; backend posts a startup report |
| `hello` | `serverVersion` (string) | Full server version string |
| `hello` | `pluginStatus` (object) | `placeholderApi` state, `pluginCount` |
| `hello` | `rooms` (object) | Per-event room overrides: `chat`, `join_quit`, `death`, `advancement`, `server_status` |
| `server_stopping` | `uptimeSeconds`, `onlineCount` | Shown in the shutdown notice |
| `player_*` | `message.html` | Matrix HTML subset of the message (sanitised again by the backend) |
| `player_*` | `placeholders` (object) | Values of `placeholderapi.extra` |
| `matrix_message` | `formattedBody` | Sanitised HTML subset: `b i u del code br span[data-mx-color, data-mx-spoiler]` |
| `player_*` | `message.layout` (object, 0.5.0) | Whole line for Matrix from `message-format`: `plain` (Markdown fallback) and optional `html`; U+E000 marks `{avatar}`, U+E001 marks `{server}`, filled in by the backend. `message.plain` stays the player's own text |
| `player_*` | `skinTexture` (string, beta.2) | `textures.minecraft.net` skin URL from the player's profile (SkinsRestorer or online mode); used for avatars |

## 1.0.0 additions

The `/minecraft` WebSocket path is now served by the backend module `module_MCserver`; the envelope is unchanged. Older backends log the new types as unknown and ignore them; the plugin reports an outdated backend when no reply arrives within 10 s.

| Direction | Type | Payload | Purpose |
|---|---|---|---|
| plugin → backend | `unbind_request` | `playerId`, `playerUuid` | `/matrixunbind confirm` |
| plugin → backend | `admin_unbind_request` | `playerId`, optional `playerUuid`, `actor` | `/matrixbridge admin unbind` |
| plugin → backend | `admin_bind_request` | `matrixId`, `playerId`, optional `playerUuid`, `actor` | `/matrixbridge admin bind`; replaces an existing binding of that name |
| plugin → backend | `binding_query` | `players` (array, at most 64) | Lookup for `%matrixbridge_bind_id%` and `/matrixreg` |
| backend → plugin | `unbind_result` / `admin_bind_result` | `requestId` (= request envelope `id`), `playerId`, `success`, `message`; `admin_bind_result` also `matrixId` | Reply to the requester |
| backend → plugin | `binding_info` | `bindings`: `[{playerId, matrixId}]` (empty string = unbound); `requestId` when answering a query | Also pushed whenever a binding changes |

Also: one Matrix account may bind several Minecraft names, a name belongs to one Matrix account (`bind_confirm` fails for a name bound to someone else); `hello` gains optional `platform` (`Paper` / `Spigot`); the plugin sends WebSocket pings when idle and reconnects after `idle-timeout-seconds` without any frame.

## 1.1.0 additions

`hello` gains two optional fields:

- `features`: what the plugin supports, currently `["bridge_policy", "module_request"]`. The backend sends the messages below only to plugins that list them, so older plugins are unaffected.
- `integrations`: versions of companion plugins on the server, e.g. `{"AuthMe": "5.7.0", "PlaceholderAPI": "2.11.6"}`; missing plugins are omitted (or `null`). Reported: AuthMe, PlaceholderAPI, dynmap, SkinsRestorer, Residence, XConomy, OpenInv.

| Direction | Type | Payload | Purpose |
|---|---|---|---|
| backend → plugin | `bridge_policy` | `unboundPlayers`: `{sendChat, receiveMessages}` | Sent after every `hello`. With `sendChat: false` the plugin stops sending unbound players' chat (the backend drops it as well); with `receiveMessages: false`, `matrix_message` and `relay_message` are shown only to bound players (and the console). Without it the plugin bridges everything |
| backend → plugin | `module_request` | `requestId`, `action`, `data` | A backend module asks the plugin to do something |
| plugin → backend | `module_response` | `requestId`, `ok`, `data` or `error` | The answer; accepted only from the server the request went to, never stored in the dedupe ledger |

Actions (all refused when the plugin has `website.enabled: false`):

| `action` | `data` | Result |
|---|---|---|
| `web.auth` | `player`, `password` | `registered`, `valid` (AuthMe `checkPassword`, run off the main thread) |
| `web.player` | `player`, optional `placeholders` (label → PAPI text, at most 16) | `found`, `name`, `op` (from `ops.json`); when found also `uuid`, `online`, `firstPlayed`, `lastPlayed`, `world`, `skinTexture`, `placeholders` |
| `web.overview` | — | `players` (`name`, `op`, `world`, `pingMs`), `onlineCount`, `maxPlayers`, `minecraftVersion`, `tps`, `mspt` |

With `unbound_players.send_chat: false` the backend still acknowledges an unbound player's `player_chat` but does not forward it to Matrix, relay it, or run in-game `#` commands.

## 1.2.0 additions

No new envelope types; new `module_request` actions and fields (plugin 1.2.0):

| `action` | `data` | Result |
|---|---|---|
| `web.player` | as before | adds `offlineAccount` (UUID is name-based, version 3) and `placeholderSource`: `online`, `openinv` (offline player loaded from the player file through OpenInv's `loadPlayer`, no join event) or `offline` (`OfflinePlayer` only). `skinTexture` is no longer sent |
| `web.overview` | — | adds `onlineMode` and, when server.properties has one, `resourcePack` (`url`, `sha1`) |
| `web.inventory` | `player` | `available`, `reason` when not; otherwise `online`, `source` (`online` / `openinv`), `selectedSlot`, `inventory` and `enderChest`: lists of items `{slot, id, count, name?, lore?, enchantments? [{id, level}], glint?, damage?, maxDamage?, customModelData?, itemModel?, color?}`. Player inventory slots: 0–8 hotbar, 9–35 main, 36–39 boots → helmet, 40 off-hand |
| `web.skin.current` | `player` | SkinsRestorer's skin for the player: `found`, `url` (textures.minecraft.net), `variant` (`classic` / `slim`). Runs off the main thread |
| `web.skin.apply` | `player`, `png` (base64, ≤ 48 KB), `variant` | MineSkin signs the PNG through SkinsRestorer, which stores it as a custom skin and sets it for the player (re-applied at once when online): `skin`, `url`, `variant`, `appliedNow`. Since 1.5.0 also `value` / `signature` both ways: with a texture Mojang already signed MineSkin is skipped |

The backend filters `player_join` / `player_quit`, `player_death` and `player_advancement` of unbound players with `unbound_players.send_join_quit`, `send_death` and `send_advancement` (default false), acknowledging them like dropped chat.

## 1.3.0 additions

- `hello.settingsSource`: `plugin` or `backend` (the plugin's `bridge.settings-source`).
- `bridge_policy.settings`: the plugin settings for this server (`plugin_settings.global` with `servers.<id>` on top, only the sections events, inbound, relay, message-format, placeholderapi, formatting, rooms, binding). Applied only by plugins with `settingsSource: backend`.

| `action` | `data` | Result |
|---|---|---|
| `web.register.rules` (2.3.0-alpha.1) | — | AuthMe's registration rules from `plugins/AuthMe/config.yml`: `enabled`, `reason`, `secondArg` (NONE / CONFIRMATION / EMAIL_OPTIONAL / EMAIL_MANDATORY), `minName`, `maxName`, `nameChars`, `minPassword`, `maxPassword`, `maxPerIp`. Feature `web_register` |
| `web.register` (2.3.0-alpha.1) | `player`, `password`, `ip` (the website visitor) | `registered`; when false `reason` (`disabled`, `name_length`, `name_chars`, `taken`, `restricted`, `ip_limit`, `country`, or an AuthMe password key) and `message`. Applies the same checks as `/register` (name rules, AllowedRestrictedUser, maxRegPerIp, country protection, password rules) and saves with AuthMe's hash. Off the main thread |
| `web.password.change` | `player`, `newPassword`, optional `oldPassword` | `changed`; when false `reason`: `old_password` or `rule` (+ `rule`, AuthMe's message key such as `PASSWORD_UNSAFE`). Off the main thread |
| `web.files.list` | `player` | `uuid`, `world`, `files`: `{kind, name, path, size, modified}` for playerdata / stats / advancements of the main world (an online player is saved first) |
| `web.files.read` | `player`, `kind`, `offset`, `length` (≤ 32768) | `size`, `offset`, `data` (base64), `eof` |

## 1.4.0 additions

- Item JSON (`web.inventory`): `enchantmentsHidden`, `glint` also from the glint override component, `potion` (type key), `effects` (`{id, amplifier, duration}`), `color` for every potion (mixed from the effects like the game), `headOwner` / `headSkin` (textures.minecraft.net URL), `contents` (shulker box / bundle, one level), `slimefun` (item id), `backpack` (`{size, id, contents}` or `{error}`, Slimefun backpacks). Since 1.4.1: `name` also from the item_name component, `patterns` for banners (`[{pattern: "minecraft:creeper", color: "black"}]`), `color` for firework stars (average of their colours); a backpack `error` names the real cause.
- `hello.integrations` also reports `Slimefun`.

| `action` | `data` | Result |
|---|---|---|
| `web.plugins` | — | `server`, `minecraftVersion`, `plugins`: `{name, version, enabled, description, website, main, apiVersion, authors, depend, softDepend}`, optional `dynmap`: `{enabled, configRead, webServer, port, bind}` |
| `web.pack.list` | — | `packs`: `{id, path, source, size, modified, sha1}` (zips generated by resource pack plugins and `website.resource-packs`) |
| `web.pack.read` | `id`, `offset`, `length` (≤ 32768) | `size`, `offset`, `data` (base64), `eof` |
| `web.skin.of` (1.5.0) | `names` (≤ 50) | `skins`: `{name, found, skin, url, variant, value, signature}`: what SkinsRestorer has stored for each player (no Mojang lookups); used to fill the website's skin library |
| `web.authme.names` (1.5.0) | `offset`, `limit` (≤ 500) | `total`, `names`, `source` (`authme`: AuthMe registered names; `players`: players who joined, when AuthMe is missing) |
| `web.leaderboards` (1.5.0) | `player` (empty for guests), `type` (`alltime` / `hourly` / `daily` / `weekly` / `monthly` / `yearly`), `top` (≤ 20) | `plugin`, `type`, `total`, `boards`: `{board, top: [{position, name, uuid, score, pretty, formatted, time}], me, error}`: every ajLeaderboards board (read off the server thread) |
| `web.birthday` (2.0.0-alpha.1) | `player`, `title`, `subtitle`, `message`, `announce` (`&` colours; empty = not sent) | `online`: whether the player was greeted (title, message, particles, sound; `announce` goes to everyone online) |
| `web.overview` (2.0.0-alpha.1) | — | adds `crossVersion` when a cross-version plugin is installed: `plugins` (name → version), `min`, `max`, `versions` (ViaVersion's supported client versions), `error` |
| ~~`web.skin.library.list` / `add` / `remove`~~ | — | no longer handled since plugin 2.12.0 (unused by the website since 1.5.0, which keeps its own skin library) |

## 2.0.0-alpha.2 additions

| `action` | `data` | Result |
|---|---|---|
| `web.residences` (2.0.0-alpha.2) | `player`, `all` | `residences`: `{name, owner, members, flags (the player's allowed flags), mine, member, world, dimension, min {x,y,z}, max {x,y,z}}` the player owns or belongs to (`all`: every claim), `total`, `plugin` (Residence 5.x / 6.x, read by reflection through `ResidenceApi`; fixed in 2.0.0-alpha.3) |
| `jcoin.sync` (2.0.0-alpha.2) | `coin`, `players` (`name_key → [name, balance, rank]`, rank 0 = not ranked), `top` (`[[name, balance]]`) | `operators`, `players`: fills the cache behind `%jcoin_value%`, `%jcoin_top%`, `%jcoin_name%`, `%jcoin_top_N_name|value%` (the expansion is registered on the first sync) |
| `jcoin.check` (2.0.0-alpha.2) | `placeholders`, `boards` (`{board, type}`) | `players`: `{name, placeholders, boards ("board|type" → score)}` for every online player, `events`: Parkour finishes since the last check `{player, course, timeMs, at}`, `operators`, `papi`, `parkour` |
| `jcoin.notify` (2.0.0-alpha.2) | `player`, `message` (`&` colours) | `online` |
| `jcoin.commands` (2.3.0-alpha.1) | `player`, `online` (only run when the player is online), `commands` (`[{delay (s), command}]`, ≤ 50, total delay ≤ 600 s) | `online`, `ran`. PlaceholderAPI is resolved for the player (offline players too), then the console runs each command after its delay. Feature `jcoin_commands` |

Plugins that answer the `jcoin.*` actions add `jcoin` to `hello.features`.

## 2.1.0-alpha.1 additions

| `action` | `data` | Result |
|---|---|---|
| `social.enable` | `chat`, `whisper`, `join` (booleans) | `online` (names). Until the connection drops, the plugin sends the events below (best effort, not acknowledged, independent of the Matrix bridge settings) |
| `social.say` | `format` (2.2.0: `&8[web]{player_name}: &r{msg}`, `&`/`§` colours), `prefix` (older plugins), `name`, `html` (the allow-listed subset) or `text` | `players`: a public-channel line `prefix name: message` for everyone on the server (and the console) |
| `social.tell` | `to`, `from`, `prefix`, `html` or `text` | `delivered`: a private message `prefix from → 你: message` if `to` is online |
| `web.player` (changed) | — | also `skinTexture` of an online player (website heads) |

Events from the plugin (envelope types, sent with `sendControl`, no `ack`):

| `type` | `payload` |
|---|---|
| `social_chat` | `player`, `uuid`, `skinTexture`?, `text` (the message), `line` (the whole chat line with the bridge's chat format), `html`? (that line as Matrix HTML) |
| `social_whisper` | `player`, `uuid`, `skinTexture`?, `to`, `text` — from `/msg /tell /w /whisper /m /t /pm /dm` and the EssentialsX / CMI variants, only when the target is online |
| `social_join` | `player`, `uuid`, `skinTexture`? |

module_MCserver 1.5.0 passes message types with a registered prefix to other modules: `minecraft.add_event_listener("social_", callback)` → `await callback(server_id, type, payload)`. Plugins that answer `social.*` add `social` to `hello.features`.

## Added 2.2.0 – 2.11.0

| `action` | `data` | Result |
|---|---|---|
| `web.groups` (2.7.2; proxy too) | `player` | `installed`, `found`, `primary`, `prefix`?, `groups`: `{name, displayName}` (LuckPerms) |
| `web.leaderboard.page` (2.8.0) | `board`, `type` (`alltime` / `hourly` / `daily` / `weekly` / `monthly` / `yearly`), `offset`, `limit` (≤ 500 since 2.11.0, ≤ 50 before) | `rows`: `{position, name, score, pretty}`, `hasMore` (ajLeaderboards, offline players included) |
| `web.parkour` (2.8.0) | `player`, `top`; or `course`, `offset`, `limit` | `boards`: `{board, top, me?}` per course; with `course`: `rows`, `hasMore` (Parkour by A5H73Y, best times) |
| `web.perf` (2.11.0) | — | `tps`, `mspt`, `cpuProcess`, `cpuSystem`, `cores`, `memUsedMb`, `memMaxMb`, `entities`, `chunks`, `players`, `pingAvg`, `pingMax`, `diskUsedGb`, `diskTotalGb`, `worldsGb` |

Newer `hello.features`: `web_register` (web registration), `bridge_policy` (backend chat settings), `proxied` / `proxied_chat` (a sub-server behind a proxy that sends its own chat, 2.10.0), `web_perf` (2.11.0).

Removed in 2.12.0: `web.skin.library.*` (see above) and the proxy's `proxy.servers` (the backend reads `subServers` from the proxy's `hello` / status messages).
