# MatrixChatBridge

简体中文 | [English](README.en.md)

把 Minecraft 服务器和 Matrix 聊天室连起来：游戏里的聊天、上下线、死亡、进度会推送到 Matrix，Matrix 房间里的消息也会显示在游戏里；多台服务器之间还能互通聊天。

> 当前版本 **0.5.0**。适用于 Minecraft 1.21.x 的 Paper / Leaf 服务端，需要 Java 21。

---

## 目录

- [它由哪几部分组成](#它由哪几部分组成)
- [功能一览](#功能一览)
- [快速开始](#快速开始)
- [配置说明](#配置说明)
- [命令大全](#命令大全)
- [从源码构建](#从源码构建)
- [安全与可靠性](#安全与可靠性)
- [更多文档](#更多文档)

---

## 它由哪几部分组成

```text
 Minecraft 服务器                  机器人后端                         Matrix
┌─────────────────────┐  WebSocket  ┌─────────────────────────┐  机器人账号  ┌──────────┐
│ MatrixChatBridge    │ ──────────► │ Python 程序              │ ───────────► │ 聊天房间 │
│ 插件（前端 .jar）    │ ◄────────── │ 登录 Matrix、转发、存数据 │ ◄─────────── │          │
└─────────────────────┘             └─────────────────────────┘              └──────────┘
        ▲                                       │
        └──────── 同组其他服务器的聊天 ◄──────────┘
```

| 部分 | 是什么 | 你需要做的 |
|---|---|---|
| **插件（前端）** | 装在 MC 服务器 `plugins/` 里的 jar | 填写后端地址和 token |
| **机器人后端** | 一个 Python 程序，用机器人账号登录 Matrix | 填写 Matrix 地址、机器人账号、房间 |
| **Matrix 机器人账号** | 你在 Matrix 上注册的普通账号 | 注册并邀请进房间 |

插件**不保存任何 Matrix 账号信息**，只通过 WebSocket 连接后端；Matrix 登录完全由后端负责。一个后端可以同时服务多台 MC 服务器。

---

## 功能一览

**消息互通**
- 玩家聊天、上线 / 下线、死亡、进度公告 → Matrix
- Matrix 文字消息、图片 / 视频 / 文件提示 → 游戏内
- 同一 `relay-group` 的多台服务器之间互通聊天（来源排除、去重、最多一跳）
- **富文本互转**：游戏颜色、加粗、斜体、下划线、删除线 ⇄ Matrix 格式
- **分房间推送**：聊天、上下线、死亡、进度、服务器状态可发到不同房间
- **PlaceholderAPI**：发往 Matrix 的消息可带 `%占位符%`（如称号、等级）

**服务器状态**
- **开服报告**：服务端版本、插件版本、PlaceholderAPI 状态、是否有新版本
- **关服通知**：正常停服 / 重启时推送，附运行时长与在线人数
- 意外断线超过 60 秒才告警，恢复后再通知；可设置**每日豁免时段**（如路由器定时重启）

**玩家与社区**
- Matrix 账号与游戏账号绑定（`#bind` + `/bind 验证码`）
- `@玩家名` 提及；Matrix 提及进入游戏时显示为游戏 ID
- `#list` 在线列表、`#online` 在线时长榜（PNG 图片）、`#ping` 延迟 / TPS / MSPT
- `#game` 小游戏：掷骰子、抛硬币、猜数字（游戏内也能玩）
- 玩家掉线重连刷屏保护
- **玩家头像**（`#avatar on` 开启）：优先使用服务器 SkinsRestorer 皮肤，其次正版皮肤，最后 Steve

**运维**
- Windows 10/11 一键 `start.bat`，前台运行，兼容 MCSManager，控制台输入 `stop` 关闭
- 也支持 Linux 直接运行（`start.sh`）或 Docker
- Matrix 服务器不稳定时，自动在直连与本机代理 / VPN 端口之间选择延迟最低的线路
- **一键自动更新**：控制台 `update check` / `update confirm`，下载、校验、安装并自动重启
- 监控已连接服务器的插件版本，过旧时在后台控制台提示
- 每台服务器独立 256 位 token，后端只保存哈希
- 多管理员、操作审计

---

## 快速开始

### 第 1 步：准备 Matrix 机器人账号

1. 在你的 Matrix 服务器上注册一个账号作为机器人，例如 `@chatbot:example.org`。
2. 用你自己的账号创建（或打开）聊天房间，**邀请机器人进房间**。
3. 记下房间地址，两种写法都可以：
   - **房间别名**：`#` 开头，例如 `#mc:example.org`（房间设置 → 常规 → 发布的地址）；
   - **内部房间 ID**：`!` 开头的一串随机字符（房间设置 → 高级 → 内部房间 ID）。

   注意：`!` 后面要跟真正的随机 ID，不能把别名的 `#` 改成 `!`。

### 第 2 步：部署机器人后端

从 [Releases](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases) 下载 `matrix-chat-bridge-backend-*.zip` 并解压。

<details open>
<summary><b>Windows 10 / 11（含 MCSManager）</b></summary>

1. 安装 [Python 3.11 或更高版本](https://www.python.org/downloads/)，安装时勾选 **Add python.exe to PATH**。
2. 双击或在命令行运行 `start.bat`。首次运行会：
   - 在当前目录创建独立虚拟环境 `.venv`（不影响系统里的其他 Python 环境）；
   - 安装依赖；
   - 生成 `config.yml` 后退出。
3. 编辑 `config.yml`，至少填写：

   ```yaml
   matrix:
     homeserver: "https://matrix.example.org"
     user_id: "@chatbot:example.org"
     password: "机器人密码"
     room_id: "#mc:example.org"     # 或 "!xxxxxxxx:example.org"
   ```

4. 再次运行 `start.bat`，看到“启动 WebSocket 服务端 127.0.0.1:8766/minecraft”即成功。
5. 程序会保持在前台运行。在控制台输入 `stop` 正常关闭，`status` 查看已连接的服务器。

**MCSManager**：新建实例时启动命令填 `start.bat`，工作目录填后端解压目录，关闭命令填 `stop`。

</details>

<details>
<summary><b>Linux 直接运行</b></summary>

```bash
sudo apt install python3 python3-venv   # 需要 3.11+
./start.sh            # 首次运行生成 config.yml 后退出
nano config.yml       # 填写 Matrix 信息
./start.sh            # 前台运行，输入 stop 退出
```

</details>

<details>
<summary><b>Docker（沿用 0.4.x 部署方式）</b></summary>

Docker 部署仍使用 `.env` 与 `compose.yaml`，详见 [backend/README.md](backend/README.md)。
没有 `config.yml` 时，后端会自动读取原有的环境变量配置。

</details>

> 首次登录成功后，后端会把登录会话保存到 `data/bridge.db`，之后可以把 `config.yml` 里的密码清空。

### 第 3 步：安装插件

1. 从 Releases 下载 `matrix-chat-bridge-*.jar`，放入 MC 服务器的 `plugins/`。
2. 启动一次服务器，生成 `plugins/MatrixChatBridge/config.yml`。
3. 按需修改 `bridge` 段（见[配置说明](#插件-configyml)），通常只需改 `server-id` 和 `server-name`。

### 第 4 步：把服务器登记到后端

1. 在游戏内（OP）或服务器控制台执行：

   ```text
   /matrixbridge token generate
   ```

   插件会生成本服专用 token 并自动写入配置，点击聊天中的 token 即可复制。

2. 在后端目录执行登记命令，出现提示后粘贴 token（输入不会显示）：

   ```bat
   rem Windows
   .venv\Scripts\python -m app.admin add-server --id survival --name 生存服 --group main --prompt-token
   ```

   ```bash
   # Linux
   .venv/bin/python -m app.admin add-server --id survival --name 生存服 --group main --prompt-token
   ```

   `--id` 必须与插件的 `bridge.server-id` 相同。

3. 登记第一位 Matrix 管理员（用于 `#server` 等管理命令）：

   ```bash
   # Windows 把 .venv/bin/python 换成 .venv\Scripts\python
   .venv/bin/python -m app.admin add-admin --matrix-id @你的账号:example.org --role owner
   ```

4. 游戏内执行 `/matrixbridge status`，显示“已连接”即完成。在 Matrix 房间发送 `#list` 试试。

---

## 配置说明

### 插件 config.yml

| 配置项 | 说明 |
|---|---|
| `bridge.url` | 后端地址。同一台机器保持 `ws://127.0.0.1:8766/minecraft`；跨公网必须用 `wss://` + 反向代理 |
| `bridge.server-id` | 本服唯一 ID，须与后端登记一致 |
| `bridge.server-name` | 在 Matrix 中显示的名称 |
| `bridge.relay-group` | 跨服聊天分组；与后端 `matrix.relay_group` 相同的组才会推送到 Matrix |
| `bridge.token` | 用 `/matrixbridge token generate` 生成，不要手写 |
| `events.*` | 分别开关上线、下线、聊天、死亡、进度的转发 |
| `inbound.format` | Matrix 消息在游戏里的样式（MiniMessage），可用 `<sender>` `<message>` `<room>` |
| `relay.format` | 跨服消息样式，可用 `<server>` `<author>` `<message>` 等 |
| `message-format.*` | 发往 Matrix 的每类消息的整行格式，见下文 |
| `placeholderapi.*` | PlaceholderAPI 开关和旧版模板，见下文 |
| `formatting.*` | 富文本互转开关，见下文 |
| `rooms.*` | 本服各类消息发往的房间，见下文 |

#### 消息格式（message-format）

每类消息（聊天、上线、下线、死亡、进度）一行模板，决定它在 Matrix 里**整行**显示成什么样：

```yaml
message-format:
  enabled: true
  chat: "{avatar}&6[{server}]&r %luckperms_prefix%**{displayname}**&7: &r{message}"
  join: "{avatar}&a+&r **{player}** 进入了 {server}（在线 {online}/{max_players}）"
  quit: "{avatar}[{server}]{player}下线了"
  death: "{avatar}&c☠&r {message} &7（{world}）"
  advancement: "{avatar}[{server}]{message}"
```

| 写法 | 含义 |
|---|---|
| `{avatar}` `{server}` | 玩家头像（`#avatar on` 后显示）、服务器显示名，由后台填入 |
| `{player}` `{displayname}` `{uuid}` `{world}` `{online}` `{max_players}` | 玩家 ID、显示名、UUID、世界、在线人数、最大人数 |
| `{message}` | 消息本身：聊天内容，或原版上线 / 死亡 / 进度提示 |
| `%xxx%` | PlaceholderAPI 变量（需安装 PAPI） |
| `&0`–`&f` `&#RRGGBB` `&x&R&R&G&G&B&B`（`§` 同） | 颜色，在 Matrix 显示为真实颜色 |
| `&l` `&o` `&n` `&m` `&k` `&r` | 加粗、斜体、下划线、删除线、剧透、清除格式。没有 `&r` 时持续到行尾 |
| `**粗**` `*斜*` `__下划线__` `~~删除~~` `\|\|剧透\|\|` `` `代码` `` | Markdown，可以包住变量；`\` 转义 |

- 变量自带的颜色只作用于变量自己（相当于结尾自动 `&r`）；变量里的 `*` 等符号不会变成格式。
- Matrix 消息正文的纯文本备用内容使用 Markdown（`**粗体**`），供不显示格式的客户端和通知使用。
- 只影响 Matrix 里的显示；跨服转发到其他 MC 服务器的仍是玩家原话。
- 需要后台 0.5.0 及以上；旧后台会忽略，继续使用默认格式。
- 从旧版升级、`config.yml` 里没有这一段时，自动沿用原来的 `placeholderapi.*-format`，显示效果不变。
- 每个变量、颜色和例子在插件 `config.yml` 的注释里都有详细说明。

#### PlaceholderAPI

PlaceholderAPI 是可选依赖，没装时自动跳过，`%xxx%` 原样显示。

```yaml
placeholderapi:
  enabled: true
  chat-format: "{message}"      # 旧版模板：仅在 message-format 关闭或旧后台时使用，
  death-format: "{message}"     # 以及跨服转发给其他 MC 服务器的聊天内容
  advancement-format: "{message}"
```

- `%xxx%` 按触发事件的玩家解析。
- 只解析管理员写的模板，**玩家自己输入的 `%xxx%` 不会被解析**，防止泄露服务器信息。
- `#` 或 `!` 开头的消息（机器人命令）始终原样发送。
- 占位符结果里的 `&c`、`&#RRGGBB` 等颜色会转换为 Matrix 颜色。

#### 富文本互转

```yaml
formatting:
  minecraft-to-matrix: true     # 游戏颜色/格式 → Matrix
  matrix-to-minecraft: true     # Matrix 加粗/斜体/颜色/代码 → 游戏
  ignored-colors: ["#FFFFFF"]   # 不转换的颜色（白字在浅色主题看不清）
```

| 游戏 | Matrix |
|---|---|
| 颜色（含十六进制） | 文字颜色 |
| `&l` 加粗 / `&o` 斜体 / `&n` 下划线 / `&m` 删除线 | 对应格式 |
| `&k` 乱码 | 剧透（点击显示） |
| 灰色文字 | ← 行内代码（仅 Matrix → 游戏） |

Matrix 到游戏只转换上述安全格式，不会产生可点击的命令或链接。需要后端 `formatting.enabled: true`（默认开启）。

#### 分房间推送

后端 `config.yml` 设置所有服务器的默认房间，插件 `config.yml` 可以再为本服单独指定：

```yaml
# 后端 config.yml
matrix:
  room_id: "!main:example.org"        # 主房间：Matrix → 游戏、所有命令
  rooms:
    death: "!deaths:example.org"
    server_status: "!ops:example.org"

# 插件 config.yml（可选，覆盖本服）
rooms:
  chat: "!survival-chat:example.org"
```

- 可选类别：聊天 `chat`、上下线 `join_quit`（插件写 `join-quit`）、死亡 `death`、进度 `advancement`、服务器状态 `server_status`（插件写 `server-status`）。
- 房间可以写别名（`#name:server`）或内部 ID（`!id:server`），后端会自动解析别名。
- 留空表示使用主房间。机器人需要先被邀请进这些房间（公开房间可直接加入）；加入失败时自动退回主房间，后端日志会提示原因。
- Matrix → 游戏的消息和所有 `#` 命令仍只在主房间生效。

#### 断线告警与豁免时段（后端）

```yaml
health:
  grace_seconds: 60                 # 断开超过 60 秒才告警
  quiet_windows: ["04:00-04:15"]    # 每天该时段的断线不告警，可跨零点
  timezone: "local"                 # 本机时区；也可填 Asia/Shanghai
```

豁免时段内断线又恢复，不会发任何通知；若时段结束仍未恢复，再发送告警。开服报告和关服通知不受豁免影响。

#### 自动选择线路 / 代理（后端）

Matrix 服务器有时直连不上、需要走代理时，后端可以自动选择线路：

```yaml
network:
  route_selection:
    enabled: true
    interval_seconds: 120          # 每 2 分钟检测一次
    ports: [7890, 10808, 10809]    # 要扫描的本机代理端口（默认已含常见端口）
    port_ranges: []                # 如 "7000-7999"
    extra_proxies: []              # 如 "socks5://192.168.1.5:7890"
```

- 自动识别本机端口上的 HTTP / SOCKS5 代理（Clash、v2rayN、v2rayA、sing-box 等）。
- 分别测量“直连”和每个代理到 Matrix 服务器的 **HTTP 往返延迟**，选最快且可用的线路。ICMP ping 无法经过代理，所以测的是机器人实际访问 Matrix 的耗时。
- 新线路要比当前线路快 50 毫秒以上才切换（`switch_margin_ms`），避免来回跳。当前线路不可用时立即换。
- 控制台每次检测输出一行结果；输入 `vpnlist` 查看完整列表，`vpnlist scan` 立即重新检测。
- 如果 VPN 是 TUN / 全局模式，“直连”本身就已经走 VPN，无需代理端口。

#### 开服报告与更新检查（后端）

```yaml
notifications:
  server_start: true
  server_stop: true
update_check:
  enabled: true
  include_prereleases: true   # 是否把 alpha/beta 视为可用更新
```

后端每 `interval_hours` 小时检查一次 GitHub：
- 后端有新版本时，控制台提示一次；输入 `update check` 查看，`update confirm` 自动更新。
- 每台服务器连接时、以及发现新版本时，检查它的插件版本，过旧就在控制台提示下载地址（插件需要手动替换 jar 并重启 MC 服务器）。
- 访问 GitHub 和下面的 Mojang 皮肤接口都走“自动选择线路”选中的线路，失败时依次尝试其他可用线路。

#### 自动更新（后端）

1. 控制台输入 `update check`：显示最新版本、更新包大小和发布说明链接，以及各服务器的插件版本。
2. 输入 `update confirm`：
   - 从 GitHub 下载后端 zip，按 GitHub 提供的 SHA-256 校验，并核对包内版本号；
   - 被替换的旧文件备份到 `.update/backup-<旧版本>-<时间>/`；
   - **不会动** `config.yml`、`data/`、`.venv/`；
   - 完成后机器人自动重启（MCSManager 中实例保持运行），依赖有变化会自动安装。
3. 只有通过 `start.bat` / `start.sh` 启动时才会自动重启；直接运行 `python -m app` 时需要手动重启。Docker 部署请更新镜像。
4. 出问题时，把备份目录里的文件复制回来即可回退。

#### 玩家头像（后端 + 插件）

在 Matrix 发 `#avatar on` 开启（或把 `avatar.display_mode` 设为 `emote`）后，消息前会显示玩家头像。头像来源按顺序：

1. **本服务器上玩家实际显示的皮肤**：插件读取玩家档案中的皮肤材质，SkinsRestorer 设置的皮肤和正版服务器的皮肤都能读到，无需额外配置。
2. **同名正版皮肤**：没有安装或没有运行 SkinsRestorer、玩家也没设置皮肤时，后端按名字查询 Mojang。
3. **默认 Steve**：以上都没有时使用。查询失败的名字 6 小时内不再重复查询。

玩家第一次出现或换皮肤后，第一条消息可能仍是旧头像，之后的消息会更新。

开服报告示例：

```text
✅ Minecraft 服务器已启动
服务器：生存服 (survival)
服务端：Paper 1.21.1
核心版本：git-Paper-133 (MC: 1.21.1)
桥接插件：0.5.0（已是最新）
PlaceholderAPI：已启用
已加载插件：23 个
机器人后台：0.5.0（已是最新）
```

完整后端配置见 [backend/config.example.yml](backend/config.example.yml)，每一项都有注释。

---

## 命令大全

### 游戏内

| 命令 | 权限（默认） | 作用 |
|---|---|---|
| `/matrixbridge status` | `matrixbridge.admin`（OP） | 连接状态、待确认事件数、PlaceholderAPI 状态 |
| `/matrixbridge reconnect` | 同上 | 立即重连后端 |
| `/matrixbridge reload` | 同上 | 重载配置 |
| `/matrixbridge token generate` | 同上 | 生成本服 token |
| `/matrixbind <验证码>`（别名 `/bind`） | `matrixbridge.bind`（所有人） | 绑定 Matrix 账号 |
| 聊天中发送 `#game ...` | 所有人 | 参与小游戏 |

### Matrix 房间（`#` 与 `!` 前缀等价）

| 命令 | 作用 |
|---|---|
| `#help` | 查看帮助 |
| `#bind` | 获取绑定验证码 |
| `#list` | 各服在线玩家 |
| `#online` / `#在线榜` | 累计游玩时长榜（图片） |
| `#ping` | 延迟、玩家 ping、TPS、MSPT |
| `#game help` | 小游戏说明 |
| `#reconnect status｜clear｜help` | 自己的重连保护状态 |

管理员命令：`#server list｜info｜rename｜port｜group｜enable｜disable｜audit｜help`、`#avatar status｜on｜off`、`#reconnect list｜clear <服务器> <玩家>`、`#admin list｜add｜remove｜help`。

### 后端控制台

| 输入 | 作用 |
|---|---|
| `stop`（或 `end` / `exit`） | 正常关闭 |
| `status` | 版本、已连接的服务器及其插件版本 |
| `vpnlist` | 所有线路（直连 / 代理端口）及延迟，标出当前线路 |
| `vpnlist scan` | 立即重新检测线路 |
| `update check` | 检查新版本，并列出各服务器插件版本 |
| `update confirm` | 下载并安装最新后端，然后自动重启 |
| `help` | 命令列表 |

后端管理工具：`python -m app.admin <add-server｜set-token｜list-servers｜set-enabled｜add-admin｜remove-admin｜list-admins>`，加 `-h` 查看参数。

---

## 从源码构建

```bash
./gradlew clean test shadowJar          # 插件 → build/libs/matrix-chat-bridge-<版本>.jar
cd backend && python -m unittest discover -s tests   # 后端测试
```

---

## 安全与可靠性

- 后端默认只监听 `127.0.0.1`。跨机器部署时使用 `wss://` 反向代理，详见[跨 VPS 部署指南](docs/跨VPS与多服务端部署指南.md)。
- 每台服务器独立 token，后端只保存 SHA-256 哈希；token 只在游戏控制台与后端隐藏输入之间传递。
- 管理命令需同时满足：已登记为管理员，且房间权限等级 ≥ `admin_power_level`。
- 消息至少送达一次，双方按消息 ID 去重。插件未确认的消息只保存在内存中，MC 进程崩溃会丢失尚未确认的事件。
- 双向富文本都只允许一小组安全标签，Matrix 用户无法向游戏注入点击命令或链接。

---

## 更多文档

- [管理员操作手册](docs/管理员操作手册-0.4.9.md)
- [跨 VPS 与多服务端部署指南](docs/跨VPS与多服务端部署指南.md)
- [多平台与多版本适配规划](docs/多平台与多版本适配规划.md)
- [WebSocket 协议 v2](docs/protocol.zh-CN.md)
- [后端 Docker 部署](backend/README.md)
- [更新日志](CHANGELOG.md)
