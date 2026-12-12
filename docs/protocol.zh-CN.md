# Minecraft–Matrix 桥接协议 v2

> 本文是 [`protocol.md`](protocol.md) 的中文翻译。协议字段名、消息类型和示例值保持英文，以确保实现之间能够互操作；若译文与英文原文存在歧义，以英文原文为准。

## 1. 名词定义

- **插件端 / 前端（Plugin side / frontend）**：安装在 Leaf/Paper 服务端中的 Minecraft 插件。
- **机器人后端 / 后端（Bot backend / backend）**：在 Docker 中运行的 Python 桥接服务。
- **机器人账号（Bot account）**：由后端控制的 Matrix 用户；它并不等同于后端进程本身。
- **Matrix 主服务器（Matrix homeserver）**：承载用户和房间的外部 Matrix 服务。
- **TLS 网关（TLS gateway）**：部署在机器人后端前方的 Caddy 或 Nginx。

在本协议中，`plugin` 始终表示插件端，`backend` 始终表示机器人后端。插件是 WebSocket 客户端，机器人后端是 WebSocket 服务端。

## 2. 传输与身份认证

每个 WebSocket 文本帧都包含一个 UTF-8 编码的 JSON 对象。插件连接到 `/minecraft` 路径时携带：

```text
Authorization: Bearer <每台服务器独立的 64 位十六进制 token>
X-Minecraft-Server-Id: <bridge.server-id>
```

后端使用该 `server-id` 查询服务器记录，要求 `enabled = true`，对提交的 256 位 token 进行 SHA-256 哈希，并将结果与 `servers.token_hash` 比较。通过认证的连接不得发送带有其他服务器 ID 的信封。远程连接必须使用 `wss://`。

## 3. 消息信封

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

`id` 在全局范围内唯一。接收方必须先进行去重，再产生外部副作用。对于插件到后端的流量，`serverId` 表示已经认证的来源服务器；对于后端到插件的流量，它表示明确的目标服务器。v2 对等端会有意拒绝协议 v1。

## 4. 插件到后端

`hello` 包含 `pluginVersion`、`minecraftVersion`、`serverSoftware`、`serverName`、`relayGroup` 和 `gamePort`。通过认证的插件可以更新其配置的名称和游戏端口元数据。Matrix 管理员设置的覆盖值优先；机器人后端仍然是中继组信息的权威来源。

玩家事件类型包括 `player_join`、`player_quit`、`player_chat`、`player_death` 和 `player_advancement`。它们的 `payload` 包含：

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

只有真实且未被取消的 `AsyncChatEvent` 才会产生 `player_chat`；命令会被排除。由后端发起的广播不会模拟生成此事件。

`bind_confirm` 包含 `token`、`playerId` 和 `playerUuid`。

`query_list_response` 包含 `onlineCount`、`playerList` 和 `requestId`。较新的插件还会提供 `playerDetails`：由 `{"name": "Steve", "onlineSeconds": 3600, "pingMs": 42}` 对象组成的数组，以及数值字段 `tps1m` 和 `mspt`。`onlineSeconds` 是插件所记录的本次会话在线时长；插件重载后会重新计时。这些附加字段均为可选字段，因此旧版插件仍可继续工作；机器人通过同一组请求与响应处理 `#list`、`#online` 和 `#ping`。

当请求包含 `includeLeaderboard: true` 时，较新的插件还会返回 `leaderboardPlayers` 条目，其中包含 `name`、持久化的 `totalPlaySeconds` 和当前 `online` 状态。该数值来自服务器的 `PLAY_ONE_MINUTE` 玩家统计。`leaderboardTotal` 表示已知排行榜玩家总数，`leaderboardLimit` 表示响应条目上限。

## 5. 后端到插件

`matrix_message` 包含 `roomId`、`eventId`、`sender`、`senderDisplayName` 和纯文本 `body`。后端会针对每台目标服务器，将发送者及消息中提及的 Matrix 用户解析为相应的游戏身份，然后再发送消息。

`query_list_request` 包含 `requester`。`bind_result` 包含 `playerId`、`playerUuid`、`success` 和 `message`。

在 Minecraft 服务器正常关闭前，较新的插件会发送 `server_stopping` 控制消息，其中 `reason: "server_stopping"`。后端使用此信号区分有意停止或重启与意外 WebSocket 中断。后端只通报一次停服，并在同一已认证服务器 ID 重新连接并发送 `hello` 后通报重启成功。进程突然终止、主机断电和网络故障无法发送此信号，因此仍通过延迟健康告警流程处理。

### 结构化跨服中继

中继信封复用原始 `player_chat` 的全局 ID：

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

后端只会将此消息发送给同一路由中其他已连接且已启用的服务器。插件要求 `kind = minecraft`、`hop = 1`、路由与自身配置一致，并且来源服务器不能是自身。随后插件直接渲染消息，例如 `[原版服]<111>234`，且不会创建玩家聊天事件。

## 6. 可靠性与回环防护

- 插件产生的玩家事件会保留在有界内存队列中，直到收到 `ack`。
- 对重复的全局 ID 仍会返回确认，但不会重复处理。
- 后端将已处理的 ID 保存 30 天。
- 中继时排除来源服务器。
- 中继消息最多一跳，且绝不会作为玩家事件重新接收。
- 后端忽略由其自身机器人账号发送的 Matrix 事件。
- `hello`、`ping`、`pong` 和 `ack` 属于控制消息，其自身不需要确认。


## 0.5.0 新增可选字段

以下字段均为可选，旧版本对端会忽略。

| 消息 | 字段 | 含义 |
|---|---|---|
| `hello` | `startup`（布尔） | 插件启用后的第一次握手，后端据此推送开服报告 |
| `hello` | `serverVersion`（字符串） | 完整服务端版本 |
| `hello` | `pluginStatus`（对象） | `placeholderApi` 状态、`pluginCount` 插件数量 |
| `hello` | `rooms`（对象） | 本服分房间设置：`chat`、`join_quit`、`death`、`advancement`、`server_status` |
| `server_stopping` | `uptimeSeconds`、`onlineCount` | 关服通知中展示 |
| `player_*` | `message.html` | 消息的 Matrix HTML 子集（后端会再次过滤） |
| `player_*` | `placeholders`（对象） | `placeholderapi.extra` 的解析结果 |
| `matrix_message` | `formattedBody` | 过滤后的 HTML 子集：`b i u del code br span[data-mx-color, data-mx-spoiler]` |
| `player_*` | `message.layout`（对象，0.5.0） | 按 `message-format` 渲染的整行：`plain`（Markdown 备用文本）和可选的 `html`；U+E000 表示 `{avatar}`、U+E001 表示 `{server}`，由后端填入。`message.plain` 仍是玩家原话 |
| `player_*` | `skinTexture`（字符串，beta.2） | 玩家档案中的皮肤地址（`textures.minecraft.net`，来自 SkinsRestorer 或正版档案），用于头像 |

## 1.0.0 新增消息

WebSocket 路径 `/minecraft` 由后端模块 `module_MCserver` 提供，信封格式不变。旧后端收到下列新消息会记录“未知消息类型”并忽略；插件在 10 秒内没有收到回复时提示后端版本过旧。

| 方向 | 类型 | 载荷 | 说明 |
|---|---|---|---|
| 插件 → 后端 | `unbind_request` | `playerId`、`playerUuid` | 玩家 `/matrixunbind confirm` 解除自己的绑定 |
| 插件 → 后端 | `admin_unbind_request` | `playerId`、可选 `playerUuid`、`actor` | `/matrixbridge admin unbind` |
| 插件 → 后端 | `admin_bind_request` | `matrixId`、`playerId`、可选 `playerUuid`、`actor` | `/matrixbridge admin bind`，会替换该游戏账号原有绑定 |
| 插件 → 后端 | `binding_query` | `players`（字符串数组，最多 64 个） | 查询绑定，供 `%matrixbridge_bind_id%` 和 `/matrixreg` 使用 |
| 后端 → 插件 | `unbind_result` / `admin_bind_result` | `requestId`（= 请求信封 `id`）、`playerId`、`success`、`message`，`admin_bind_result` 另有 `matrixId` | 回复给发起者 |
| 后端 → 插件 | `binding_info` | `bindings`：`[{playerId, matrixId}]`（未绑定为空字符串）；回复查询时带 `requestId` | 查询结果；绑定变化时后端也会主动推送给相关服务器 |

其他变化：

- 绑定规则：一个 Matrix 账号可以绑定多个游戏账号，一个游戏账号（同一作用域内）只能绑定一个 Matrix 账号。`bind_confirm` 遇到已被其他 Matrix 账号绑定的游戏账号时返回 `success: false`。
- `hello` 新增可选字段 `platform`：`Paper` 或 `Spigot`。
- 插件看门狗：插件在空闲 `ping-interval-seconds` 后发送 WebSocket ping 帧，超过 `idle-timeout-seconds` 未收到任何帧（文本、ping、pong）即断开重连。

## 1.1.0 新增

`hello` 新增可选字段：

- `features`：插件支持的功能，目前为 `["bridge_policy", "module_request"]`。后端只向声明了对应功能的插件发送下面两类消息，所以旧插件不受影响。
- `integrations`：服务器上联动插件的版本，`{"AuthMe": "5.7.0", "PlaceholderAPI": "2.11.6", ...}`；未安装的插件省略（或为 `null`）。目前报告 AuthMe、PlaceholderAPI、dynmap、SkinsRestorer、Residence、XConomy、OpenInv。

| 方向 | 类型 | 载荷 | 说明 |
|---|---|---|---|
| 后端 → 插件 | `bridge_policy` | `unboundPlayers`: `{sendChat, receiveMessages}` | 每次 `hello` 之后发送。`sendChat: false` 时插件不再发送未绑定玩家的聊天（后端也会丢弃）；`receiveMessages: false` 时 `matrix_message` 与 `relay_message` 只显示给已绑定的玩家（和控制台）。没收到时插件全部桥接 |
| 后端 → 插件 | `module_request` | `requestId`、`action`、`data` | 后端模块请求插件执行动作 |
| 插件 → 后端 | `module_response` | `requestId`、`ok`、`data` 或 `error` | 回复；只接受发往同一服务器的请求的回复，不进入去重记录 |

`module_request` 的动作（插件 `website.enabled: false` 时全部拒绝）：

| `action` | `data` | 返回 |
|---|---|---|
| `web.auth` | `player`、`password` | `registered`、`valid`（AuthMe `checkPassword`，在异步线程执行） |
| `web.player` | `player`、可选 `placeholders`（名称 → PAPI 文本，最多 16 个） | `found`、`name`、`op`（按 `ops.json`），找到时另有 `uuid`、`online`、`firstPlayed`、`lastPlayed`、`world`、`skinTexture`、`placeholders` |
| `web.overview` | — | `players`（`name`、`op`、`world`、`pingMs`）、`onlineCount`、`maxPlayers`、`minecraftVersion`、`tps`、`mspt` |

后端对未绑定玩家的 `player_chat`（`unbound_players.send_chat: false`）照常回复 `ack`，但不转发到 Matrix、不跨服中继、不执行游戏内 `#` 命令。

## 1.2.0 新增

没有新的消息类型；`module_request` 新增动作和字段（插件 1.2.0）：

| `action` | `data` | 返回 |
|---|---|---|
| `web.player` | 同前 | 新增 `offlineAccount`（UUID 按名字生成，版本 3）和 `placeholderSource`：`online`、`openinv`（离线玩家由 OpenInv 的 `loadPlayer` 从存档加载，不触发上线事件）或 `offline`（只有 `OfflinePlayer`）。不再返回 `skinTexture` |
| `web.overview` | — | 新增 `onlineMode`，以及 server.properties 设置了资源包时的 `resourcePack`（`url`、`sha1`） |
| `web.inventory` | `player` | `available`，不可用时有 `reason`；否则 `online`、`source`（`online` / `openinv`）、`selectedSlot`、`inventory` 和 `enderChest`：物品列表 `{slot, id, count, name?, lore?, enchantments? [{id, level}], glint?, damage?, maxDamage?, customModelData?, itemModel?, color?}`。玩家背包格位：0–8 快捷栏，9–35 背包，36–39 靴子 → 头盔，40 副手 |
| `web.skin.current` | `player` | SkinsRestorer 当前给该玩家的皮肤：`found`、`url`（textures.minecraft.net）、`variant`（`classic` / `slim`）。在异步线程执行 |
| `web.skin.apply` | `player`、`png`（base64，≤ 48 KB）、`variant` | 通过 SkinsRestorer 让 MineSkin 为 PNG 签名，保存为自定义皮肤并设为该玩家的皮肤（在线时立即刷新）：`skin`、`url`、`variant`、`appliedNow`。1.5.0 起双向带 `value` / `signature`：已有 Mojang 签名的材质不再经过 MineSkin |

后端按 `unbound_players.send_join_quit`、`send_death`、`send_advancement`（默认 false）过滤未绑定玩家的 `player_join` / `player_quit`、`player_death`、`player_advancement`，与被丢弃的聊天一样照常回复 `ack`。

## 1.3.0 新增

- `hello.settingsSource`：`plugin` 或 `backend`（插件的 `bridge.settings-source`）。
- `bridge_policy.settings`：给这台服务器的插件设置（`plugin_settings.global`，再叠加 `servers.<id>`；只含 events、inbound、relay、message-format、placeholderapi、formatting、rooms、binding 这些段）。只有 `settingsSource: backend` 的插件才会应用。

| `action` | `data` | 返回 |
|---|---|---|
| `web.register.rules`（2.3.0-alpha.1） | — | 读取 `plugins/AuthMe/config.yml` 的注册规则：`enabled`、`reason`、`secondArg`（NONE / CONFIRMATION / EMAIL_OPTIONAL / EMAIL_MANDATORY）、`minName`、`maxName`、`nameChars`、`minPassword`、`maxPassword`、`maxPerIp`。功能标记 `web_register` |
| `web.register`（2.3.0-alpha.1） | `player`、`password`、`ip`（网页访问者的 IP） | `registered`；为 false 时 `reason`（`disabled`、`name_length`、`name_chars`、`taken`、`restricted`、`ip_limit`、`country` 或 AuthMe 的密码提示键）与 `message`。检查与游戏内 `/register` 相同（名字规则、AllowedRestrictedUser、maxRegPerIp、国家保护、密码规则），用 AuthMe 的加密方式保存。在异步线程执行 |
| `web.password.change` | `player`、`newPassword`、可选 `oldPassword` | `changed`；为 false 时 `reason`：`old_password` 或 `rule`（另有 `rule`，AuthMe 的提示键，如 `PASSWORD_UNSAFE`）。在异步线程执行 |
| `web.files.list` | `player` | `uuid`、`world`、`files`：主世界的 playerdata / stats / advancements 文件 `{kind, name, path, size, modified}`（在线玩家先保存） |
| `web.files.read` | `player`、`kind`、`offset`、`length`（≤ 32768） | `size`、`offset`、`data`（base64）、`eof` |

## 1.4.0 新增

- 物品 JSON（`web.inventory`）：`enchantmentsHidden`（游戏内隐藏的附魔）、`glint` 也来自附魔光效覆盖组件、`potion`（药水类型）、`effects`（`{id, amplifier, duration}`）、所有药水的 `color`（按效果混合，与游戏相同）、`headOwner` / `headSkin`（头颅皮肤，textures.minecraft.net 地址）、`contents`（潜影盒 / 收纳袋内容，只展开一层）、`slimefun`（物品 ID）、`backpack`（Slimefun 背包：`{size, id, contents}` 或 `{error}`）。1.4.1 起：`name` 也取物品的 item_name 组件；旗帜有 `patterns`（`[{pattern: "minecraft:creeper", color: "black"}]`）；烟火之星的 `color`（各颜色的平均值）；背包的 `error` 写明具体原因。
- `hello.integrations` 增加 `Slimefun`。

| `action` | `data` | 返回 |
|---|---|---|
| `web.plugins` | — | `server`、`minecraftVersion`、`plugins`：`{name, version, enabled, description, website, main, apiVersion, authors, depend, softDepend}`，可选 `dynmap`：`{enabled, configRead, webServer, port, bind}` |
| `web.pack.list` | — | `packs`：`{id, path, source, size, modified, sha1}`（资源包插件生成的 zip 和 `website.resource-packs`） |
| `web.pack.read` | `id`、`offset`、`length`（≤ 32768） | `size`、`offset`、`data`（base64）、`eof` |
| `web.skin.of`（1.5.0） | `names`（≤ 50 个） | `skins`：`{name, found, skin, url, variant, value, signature}`，即 SkinsRestorer 为每个玩家保存的皮肤（不查询 Mojang）；用于填充网站皮肤库 |
| `web.authme.names`（1.5.0） | `offset`、`limit`（≤ 500） | `total`、`names`、`source`（`authme`：AuthMe 注册名；没有 AuthMe 时为 `players`：进过服务器的玩家） |
| `web.leaderboards`（1.5.0） | `player`（可为空：游客）、`type`（`alltime` / `hourly` / `daily` / `weekly` / `monthly` / `yearly`）、`top`（≤ 20） | `plugin`、`type`、`total`、`boards`：`{board, top: [{position, name, uuid, score, pretty, formatted, time}], me, error}`；读取 ajLeaderboards 的全部排行榜（不在主线程） |
| `web.birthday`（2.0.0-alpha.1） | `player`、`title`、`subtitle`、`message`、`announce`（`&` 颜色代码；空 = 不发送） | `online`：是否已向玩家发送祝福（标题、消息、粒子、音效；`announce` 发给全部在线玩家） |
| `web.overview`（2.0.0-alpha.1） | — | 装了跨版本插件时新增 `crossVersion`：`plugins`（名称 → 版本）、`min`、`max`、`versions`（ViaVersion 支持的客户端版本）、`error` |
| `web.skin.library.list` | — | `skins`：`{name, url, variant}`（SkinsRestorer 自定义皮肤；1.5.0 起网站不再使用） |
| `web.skin.library.add` | `name`（`[a-z0-9_-]{2,24}`）、`png`（base64）、`variant` | `name`、`url`、`variant`；名称已占用或材质与其它自定义皮肤相同时报错。`website.skin-library: false` 时拒绝 |
| `web.skin.library.remove` | `name` | `name`、`removed` |# Minecraft–Matrix 桥接协议 v2

> 本文是 [`protocol.md`](protocol.md) 的中文翻译。协议字段名、消息类型和示例值保持英文，以确保实现之间能够互操作；若译文与英文原文存在歧义，以英文原文为准。

## 1. 名词定义

- **插件端 / 前端（Plugin side / frontend）**：安装在 Leaf/Paper 服务端中的 Minecraft 插件。
- **机器人后端 / 后端（Bot backend / backend）**：在 Docker 中运行的 Python 桥接服务。
- **机器人账号（Bot account）**：由后端控制的 Matrix 用户；它并不等同于后端进程本身。
- **Matrix 主服务器（Matrix homeserver）**：承载用户和房间的外部 Matrix 服务。
- **TLS 网关（TLS gateway）**：部署在机器人后端前方的 Caddy 或 Nginx。

在本协议中，`plugin` 始终表示插件端，`backend` 始终表示机器人后端。插件是 WebSocket 客户端，机器人后端是 WebSocket 服务端。

## 2. 传输与身份认证

每个 WebSocket 文本帧都包含一个 UTF-8 编码的 JSON 对象。插件连接到 `/minecraft` 路径时携带：

```text
Authorization: Bearer <每台服务器独立的 64 位十六进制 token>
X-Minecraft-Server-Id: <bridge.server-id>
```

后端使用该 `server-id` 查询服务器记录，要求 `enabled = true`，对提交的 256 位 token 进行 SHA-256 哈希，并将结果与 `servers.token_hash` 比较。通过认证的连接不得发送带有其他服务器 ID 的信封。远程连接必须使用 `wss://`。

## 3. 消息信封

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

`id` 在全局范围内唯一。接收方必须先进行去重，再产生外部副作用。对于插件到后端的流量，`serverId` 表示已经认证的来源服务器；对于后端到插件的流量，它表示明确的目标服务器。v2 对等端会有意拒绝协议 v1。

## 4. 插件到后端

`hello` 包含 `pluginVersion`、`minecraftVersion`、`serverSoftware`、`serverName`、`relayGroup` 和 `gamePort`。通过认证的插件可以更新其配置的名称和游戏端口元数据。Matrix 管理员设置的覆盖值优先；机器人后端仍然是中继组信息的权威来源。

玩家事件类型包括 `player_join`、`player_quit`、`player_chat`、`player_death` 和 `player_advancement`。它们的 `payload` 包含：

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

只有真实且未被取消的 `AsyncChatEvent` 才会产生 `player_chat`；命令会被排除。由后端发起的广播不会模拟生成此事件。

`bind_confirm` 包含 `token`、`playerId` 和 `playerUuid`。

`query_list_response` 包含 `onlineCount`、`playerList` 和 `requestId`。较新的插件还会提供 `playerDetails`：由 `{"name": "Steve", "onlineSeconds": 3600, "pingMs": 42}` 对象组成的数组，以及数值字段 `tps1m` 和 `mspt`。`onlineSeconds` 是插件所记录的本次会话在线时长；插件重载后会重新计时。这些附加字段均为可选字段，因此旧版插件仍可继续工作；机器人通过同一组请求与响应处理 `#list`、`#online` 和 `#ping`。

当请求包含 `includeLeaderboard: true` 时，较新的插件还会返回 `leaderboardPlayers` 条目，其中包含 `name`、持久化的 `totalPlaySeconds` 和当前 `online` 状态。该数值来自服务器的 `PLAY_ONE_MINUTE` 玩家统计。`leaderboardTotal` 表示已知排行榜玩家总数，`leaderboardLimit` 表示响应条目上限。

## 5. 后端到插件

`matrix_message` 包含 `roomId`、`eventId`、`sender`、`senderDisplayName` 和纯文本 `body`。后端会针对每台目标服务器，将发送者及消息中提及的 Matrix 用户解析为相应的游戏身份，然后再发送消息。

`query_list_request` 包含 `requester`。`bind_result` 包含 `playerId`、`playerUuid`、`success` 和 `message`。

在 Minecraft 服务器正常关闭前，较新的插件会发送 `server_stopping` 控制消息，其中 `reason: "server_stopping"`。后端使用此信号区分有意停止或重启与意外 WebSocket 中断。后端只通报一次停服，并在同一已认证服务器 ID 重新连接并发送 `hello` 后通报重启成功。进程突然终止、主机断电和网络故障无法发送此信号，因此仍通过延迟健康告警流程处理。

### 结构化跨服中继

中继信封复用原始 `player_chat` 的全局 ID：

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

后端只会将此消息发送给同一路由中其他已连接且已启用的服务器。插件要求 `kind = minecraft`、`hop = 1`、路由与自身配置一致，并且来源服务器不能是自身。随后插件直接渲染消息，例如 `[原版服]<111>234`，且不会创建玩家聊天事件。

## 6. 可靠性与回环防护

- 插件产生的玩家事件会保留在有界内存队列中，直到收到 `ack`。
- 对重复的全局 ID 仍会返回确认，但不会重复处理。
- 后端将已处理的 ID 保存 30 天。
- 中继时排除来源服务器。
- 中继消息最多一跳，且绝不会作为玩家事件重新接收。
- 后端忽略由其自身机器人账号发送的 Matrix 事件。
- `hello`、`ping`、`pong` 和 `ack` 属于控制消息，其自身不需要确认。


## 0.5.0 新增可选字段

以下字段均为可选，旧版本对端会忽略。

| 消息 | 字段 | 含义 |
|---|---|---|
| `hello` | `startup`（布尔） | 插件启用后的第一次握手，后端据此推送开服报告 |
| `hello` | `serverVersion`（字符串） | 完整服务端版本 |
| `hello` | `pluginStatus`（对象） | `placeholderApi` 状态、`pluginCount` 插件数量 |
| `hello` | `rooms`（对象） | 本服分房间设置：`chat`、`join_quit`、`death`、`advancement`、`server_status` |
| `server_stopping` | `uptimeSeconds`、`onlineCount` | 关服通知中展示 |
| `player_*` | `message.html` | 消息的 Matrix HTML 子集（后端会再次过滤） |
| `player_*` | `placeholders`（对象） | `placeholderapi.extra` 的解析结果 |
| `matrix_message` | `formattedBody` | 过滤后的 HTML 子集：`b i u del code br span[data-mx-color, data-mx-spoiler]` |
| `player_*` | `message.layout`（对象，0.5.0） | 按 `message-format` 渲染的整行：`plain`（Markdown 备用文本）和可选的 `html`；U+E000 表示 `{avatar}`、U+E001 表示 `{server}`，由后端填入。`message.plain` 仍是玩家原话 |
| `player_*` | `skinTexture`（字符串，beta.2） | 玩家档案中的皮肤地址（`textures.minecraft.net`，来自 SkinsRestorer 或正版档案），用于头像 |

## 1.0.0 新增消息

WebSocket 路径 `/minecraft` 由后端模块 `module_MCserver` 提供，信封格式不变。旧后端收到下列新消息会记录“未知消息类型”并忽略；插件在 10 秒内没有收到回复时提示后端版本过旧。

| 方向 | 类型 | 载荷 | 说明 |
|---|---|---|---|
| 插件 → 后端 | `unbind_request` | `playerId`、`playerUuid` | 玩家 `/matrixunbind confirm` 解除自己的绑定 |
| 插件 → 后端 | `admin_unbind_request` | `playerId`、可选 `playerUuid`、`actor` | `/matrixbridge admin unbind` |
| 插件 → 后端 | `admin_bind_request` | `matrixId`、`playerId`、可选 `playerUuid`、`actor` | `/matrixbridge admin bind`，会替换该游戏账号原有绑定 |
| 插件 → 后端 | `binding_query` | `players`（字符串数组，最多 64 个） | 查询绑定，供 `%matrixbridge_bind_id%` 和 `/matrixreg` 使用 |
| 后端 → 插件 | `unbind_result` / `admin_bind_result` | `requestId`（= 请求信封 `id`）、`playerId`、`success`、`message`，`admin_bind_result` 另有 `matrixId` | 回复给发起者 |
| 后端 → 插件 | `binding_info` | `bindings`：`[{playerId, matrixId}]`（未绑定为空字符串）；回复查询时带 `requestId` | 查询结果；绑定变化时后端也会主动推送给相关服务器 |

其他变化：

- 绑定规则：一个 Matrix 账号可以绑定多个游戏账号，一个游戏账号（同一作用域内）只能绑定一个 Matrix 账号。`bind_confirm` 遇到已被其他 Matrix 账号绑定的游戏账号时返回 `success: false`。
- `hello` 新增可选字段 `platform`：`Paper` 或 `Spigot`。
- 插件看门狗：插件在空闲 `ping-interval-seconds` 后发送 WebSocket ping 帧，超过 `idle-timeout-seconds` 未收到任何帧（文本、ping、pong）即断开重连。

## 1.1.0 新增

`hello` 新增可选字段：

- `features`：插件支持的功能，目前为 `["bridge_policy", "module_request"]`。后端只向声明了对应功能的插件发送下面两类消息，所以旧插件不受影响。
- `integrations`：服务器上联动插件的版本，`{"AuthMe": "5.7.0", "PlaceholderAPI": "2.11.6", ...}`；未安装的插件省略（或为 `null`）。目前报告 AuthMe、PlaceholderAPI、dynmap、SkinsRestorer、Residence、XConomy、OpenInv。

| 方向 | 类型 | 载荷 | 说明 |
|---|---|---|---|
| 后端 → 插件 | `bridge_policy` | `unboundPlayers`: `{sendChat, receiveMessages}` | 每次 `hello` 之后发送。`sendChat: false` 时插件不再发送未绑定玩家的聊天（后端也会丢弃）；`receiveMessages: false` 时 `matrix_message` 与 `relay_message` 只显示给已绑定的玩家（和控制台）。没收到时插件全部桥接 |
| 后端 → 插件 | `module_request` | `requestId`、`action`、`data` | 后端模块请求插件执行动作 |
| 插件 → 后端 | `module_response` | `requestId`、`ok`、`data` 或 `error` | 回复；只接受发往同一服务器的请求的回复，不进入去重记录 |

`module_request` 的动作（插件 `website.enabled: false` 时全部拒绝）：

| `action` | `data` | 返回 |
|---|---|---|
| `web.auth` | `player`、`password` | `registered`、`valid`（AuthMe `checkPassword`，在异步线程执行） |
| `web.player` | `player`、可选 `placeholders`（名称 → PAPI 文本，最多 16 个） | `found`、`name`、`op`（按 `ops.json`），找到时另有 `uuid`、`online`、`firstPlayed`、`lastPlayed`、`world`、`skinTexture`、`placeholders` |
| `web.overview` | — | `players`（`name`、`op`、`world`、`pingMs`）、`onlineCount`、`maxPlayers`、`minecraftVersion`、`tps`、`mspt` |

后端对未绑定玩家的 `player_chat`（`unbound_players.send_chat: false`）照常回复 `ack`，但不转发到 Matrix、不跨服中继、不执行游戏内 `#` 命令。

## 1.2.0 新增

没有新的消息类型；`module_request` 新增动作和字段（插件 1.2.0）：

| `action` | `data` | 返回 |
|---|---|---|
| `web.player` | 同前 | 新增 `offlineAccount`（UUID 按名字生成，版本 3）和 `placeholderSource`：`online`、`openinv`（离线玩家由 OpenInv 的 `loadPlayer` 从存档加载，不触发上线事件）或 `offline`（只有 `OfflinePlayer`）。不再返回 `skinTexture` |
| `web.overview` | — | 新增 `onlineMode`，以及 server.properties 设置了资源包时的 `resourcePack`（`url`、`sha1`） |
| `web.inventory` | `player` | `available`，不可用时有 `reason`；否则 `online`、`source`（`online` / `openinv`）、`selectedSlot`、`inventory` 和 `enderChest`：物品列表 `{slot, id, count, name?, lore?, enchantments? [{id, level}], glint?, damage?, maxDamage?, customModelData?, itemModel?, color?}`。玩家背包格位：0–8 快捷栏，9–35 背包，36–39 靴子 → 头盔，40 副手 |
| `web.skin.current` | `player` | SkinsRestorer 当前给该玩家的皮肤：`found`、`url`（textures.minecraft.net）、`variant`（`classic` / `slim`）。在异步线程执行 |
| `web.skin.apply` | `player`、`png`（base64，≤ 48 KB）、`variant` | 通过 SkinsRestorer 让 MineSkin 为 PNG 签名，保存为自定义皮肤并设为该玩家的皮肤（在线时立即刷新）：`skin`、`url`、`variant`、`appliedNow`。1.5.0 起双向带 `value` / `signature`：已有 Mojang 签名的材质不再经过 MineSkin |

后端按 `unbound_players.send_join_quit`、`send_death`、`send_advancement`（默认 false）过滤未绑定玩家的 `player_join` / `player_quit`、`player_death`、`player_advancement`，与被丢弃的聊天一样照常回复 `ack`。

## 1.3.0 新增

- `hello.settingsSource`：`plugin` 或 `backend`（插件的 `bridge.settings-source`）。
- `bridge_policy.settings`：给这台服务器的插件设置（`plugin_settings.global`，再叠加 `servers.<id>`；只含 events、inbound、relay、message-format、placeholderapi、formatting、rooms、binding 这些段）。只有 `settingsSource: backend` 的插件才会应用。

| `action` | `data` | 返回 |
|---|---|---|
| `web.register.rules`（2.3.0-alpha.1） | — | 读取 `plugins/AuthMe/config.yml` 的注册规则：`enabled`、`reason`、`secondArg`（NONE / CONFIRMATION / EMAIL_OPTIONAL / EMAIL_MANDATORY）、`minName`、`maxName`、`nameChars`、`minPassword`、`maxPassword`、`maxPerIp`。功能标记 `web_register` |
| `web.register`（2.3.0-alpha.1） | `player`、`password`、`ip`（网页访问者的 IP） | `registered`；为 false 时 `reason`（`disabled`、`name_length`、`name_chars`、`taken`、`restricted`、`ip_limit`、`country` 或 AuthMe 的密码提示键）与 `message`。检查与游戏内 `/register` 相同（名字规则、AllowedRestrictedUser、maxRegPerIp、国家保护、密码规则），用 AuthMe 的加密方式保存。在异步线程执行 |
| `web.password.change` | `player`、`newPassword`、可选 `oldPassword` | `changed`；为 false 时 `reason`：`old_password` 或 `rule`（另有 `rule`，AuthMe 的提示键，如 `PASSWORD_UNSAFE`）。在异步线程执行 |
| `web.files.list` | `player` | `uuid`、`world`、`files`：主世界的 playerdata / stats / advancements 文件 `{kind, name, path, size, modified}`（在线玩家先保存） |
| `web.files.read` | `player`、`kind`、`offset`、`length`（≤ 32768） | `size`、`offset`、`data`（base64）、`eof` |

## 1.4.0 新增

- 物品 JSON（`web.inventory`）：`enchantmentsHidden`（游戏内隐藏的附魔）、`glint` 也来自附魔光效覆盖组件、`potion`（药水类型）、`effects`（`{id, amplifier, duration}`）、所有药水的 `color`（按效果混合，与游戏相同）、`headOwner` / `headSkin`（头颅皮肤，textures.minecraft.net 地址）、`contents`（潜影盒 / 收纳袋内容，只展开一层）、`slimefun`（物品 ID）、`backpack`（Slimefun 背包：`{size, id, contents}` 或 `{error}`）。1.4.1 起：`name` 也取物品的 item_name 组件；旗帜有 `patterns`（`[{pattern: "minecraft:creeper", color: "black"}]`）；烟火之星的 `color`（各颜色的平均值）；背包的 `error` 写明具体原因。
- `hello.integrations` 增加 `Slimefun`。

| `action` | `data` | 返回 |
|---|---|---|
| `web.plugins` | — | `server`、`minecraftVersion`、`plugins`：`{name, version, enabled, description, website, main, apiVersion, authors, depend, softDepend}`，可选 `dynmap`：`{enabled, configRead, webServer, port, bind}` |
| `web.pack.list` | — | `packs`：`{id, path, source, size, modified, sha1}`（资源包插件生成的 zip 和 `website.resource-packs`） |
| `web.pack.read` | `id`、`offset`、`length`（≤ 32768） | `size`、`offset`、`data`（base64）、`eof` |
| `web.skin.of`（1.5.0） | `names`（≤ 50 个） | `skins`：`{name, found, skin, url, variant, value, signature}`，即 SkinsRestorer 为每个玩家保存的皮肤（不查询 Mojang）；用于填充网站皮肤库 |
| `web.authme.names`（1.5.0） | `offset`、`limit`（≤ 500） | `total`、`names`、`source`（`authme`：AuthMe 注册名；没有 AuthMe 时为 `players`：进过服务器的玩家） |
| `web.leaderboards`（1.5.0） | `player`（可为空：游客）、`type`（`alltime` / `hourly` / `daily` / `weekly` / `monthly` / `yearly`）、`top`（≤ 20） | `plugin`、`type`、`total`、`boards`：`{board, top: [{position, name, uuid, score, pretty, formatted, time}], me, error}`；读取 ajLeaderboards 的全部排行榜（不在主线程） |
| `web.birthday`（2.0.0-alpha.1） | `player`、`title`、`subtitle`、`message`、`announce`（`&` 颜色代码；空 = 不发送） | `online`：是否已向玩家发送祝福（标题、消息、粒子、音效；`announce` 发给全部在线玩家） |
| `web.overview`（2.0.0-alpha.1） | — | 装了跨版本插件时新增 `crossVersion`：`plugins`（名称 → 版本）、`min`、`max`、`versions`（ViaVersion 支持的客户端版本）、`error` |
| `web.skin.library.list` | — | `skins`：`{name, url, variant}`（SkinsRestorer 自定义皮肤；1.5.0 起网站不再使用） |
| `web.skin.library.add` | `name`（`[a-z0-9_-]{2,24}`）、`png`（base64）、`variant` | `name`、`url`、`variant`；名称已占用或材质与其它自定义皮肤相同时报错。`website.skin-library: false` 时拒绝 |
| `web.skin.library.remove` | `name` | `name`、`removed` |

## 2.0.0-alpha.2 新增

| `action` | `data` | 结果 |
|---|---|---|
| `web.residences`（2.0.0-alpha.2） | `player`、`all` | `residences`：玩家拥有或是成员的 Residence 领地（`all`：全部）`{name, owner, members, flags（玩家被允许的权限）, mine, member, world, dimension, min, max}`，`total`，`plugin`（支持 Residence 5.x / 6.x，经 `ResidenceApi` 反射读取；2.0.0-alpha.3 修复） |
| `jcoin.sync`（2.0.0-alpha.2） | `coin`、`players`（`name_key → [名称, 余额, 排名]`，排名 0 = 不参与）、`top` | `operators`、`players`：更新 `%jcoin_value%` `%jcoin_top%` `%jcoin_name%` `%jcoin_top_N_name|value%` 的缓存（第一次同步时注册变量） |
| `jcoin.check`（2.0.0-alpha.2） | `placeholders`、`boards`（`{board, type}`） | `players`：每个在线玩家的 `{name, placeholders, boards}`；`events`：上次检测以来完成的跑酷 `{player, course, timeMs, at}`；`operators`、`papi`、`parkour` |
| `jcoin.notify`（2.0.0-alpha.2） | `player`、`message`（`&` 颜色代码） | `online` |
| `jcoin.commands`（2.3.0-alpha.1） | `player`、`online`（只在玩家在线时执行）、`commands`（`[{delay（秒）, command}]`，最多 50 条，总延迟 ≤ 600 秒） | `online`、`ran`。先按该玩家解析 PlaceholderAPI 变量（离线玩家也可以），再由控制台按延迟依次执行。功能标记 `jcoin_commands` |

支持 `jcoin.*` 的插件在 `hello.features` 里带 `jcoin`。

## 2.1.0-alpha.1 新增

| `action` | `data` | 结果 |
|---|---|---|
| `social.enable` | `chat`、`whisper`、`join`（布尔） | `online`（在线玩家名）。之后直到连接断开，插件发送下面的事件（尽力发送、不需要 `ack`，不受 Matrix 桥接设置影响） |
| `social.say` | `format`（2.2.0：如 `&8[web]{player_name}: &r{msg}`，`&` / `§` 颜色）、`prefix`（旧插件用）、`name`、`html`（允许的 HTML 子集）或 `text` | `players`：向本服所有玩家（和控制台）显示 `prefix 名字: 消息`（公共频道） |
| `social.tell` | `to`、`from`、`prefix`、`html` 或 `text` | `delivered`：`to` 在线时向 TA 显示 `prefix 发送者 → 你: 消息`（私信） |
| `web.player`（变化） | — | 在线玩家多返回 `skinTexture`（网页头像） |

插件发出的事件（信封类型，用 `sendControl` 发送，不需要 `ack`）：

| `type` | `payload` |
|---|---|
| `social_chat` | `player`、`uuid`、`skinTexture`?、`text`（消息）、`line`（按桥接 chat 格式渲染的整行）、`html`?（这一行的 Matrix HTML） |
| `social_whisper` | `player`、`uuid`、`skinTexture`?、`to`、`text`：来自 `/msg /tell /w /whisper /m /t /pm /dm` 及 EssentialsX / CMI 的同类命令，只在目标在线时发送 |
| `social_join` | `player`、`uuid`、`skinTexture`? |

module_MCserver 1.5.0 把类型带有已注册前缀的消息交给其它模块：`minecraft.add_event_listener("social_", callback)` → `await callback(server_id, type, payload)`。能回答 `social.*` 的插件在 `hello.features` 里带 `social`。
