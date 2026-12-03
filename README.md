# MatrixChatBridge

简体中文 | [English](README.en.md)

把 Minecraft 服务器和 Matrix 聊天室连起来：游戏里的聊天、上下线、死亡、进度会推送到 Matrix，Matrix 房间里的消息也会显示在游戏里；多台服务器之间还能互通聊天。

> 当前版本 **1.1.0-alpha.1**（预发布）。插件适用于 Minecraft 1.21.1 及以上的 Paper / Purpur / Leaf / Spigot，需要 Java 21；后端需要 Python 3.11+。
>
> 1.0 起后端改为“外壳 + 模块”：外壳负责 Matrix 登录、主房间、管理员、监听端口、线路检测和自动更新；Minecraft 功能在 `module_MCserver` 模块里，小游戏在 `module_game` 里。从 0.x 升级见[从 0.x 升级到 1.0](#从-0x-升级到-10)。

---

## 目录

- [它由哪几部分组成](#它由哪几部分组成)
- [功能一览](#功能一览)
- [快速开始](#快速开始)
- [从 0.x 升级到 1.0](#从-0x-升级到-10)
- [后端模块](#后端模块)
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
│ MatrixChatBridge    │ ──────────► │ 外壳：登录 Matrix、房间、 │ ───────────► │ 聊天房间 │
│ 插件（前端 .jar）    │ ◄────────── │ 管理员、端口、线路、更新  │ ◄─────────── │          │
└─────────────────────┘             │ ├ module_MCserver.zip   │              └──────────┘
                                    │ ├ module_game.zip       │
                                    │ └ module_demo.zip       │
                                    └─────────────────────────┘
        ▲                                       │
        └──────── 同组其他服务器的聊天 ◄──────────┘
```

| 部分 | 是什么 | 你需要做的 |
|---|---|---|
| **插件（前端）** | 装在 MC 服务器 `plugins/` 里的 jar | 填写后端地址和 token |
| **机器人后端（外壳）** | 一个 Python 程序，用机器人账号登录 Matrix | 填写 Matrix 地址、机器人账号、房间 |
| **后端模块** | `module/` 里的 zip，提供具体功能 | 一般无需改动；各自的配置在 `DataAndConfig/config_<模块>.yml` |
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
- **插件看门狗**：路由器重启等造成的“静默断线”，超过 60 秒没收到后台数据就自动重连；连续 3 次失败后改为每 10 分钟重试，并提示在线 / 上线的 OP（均可配置）

**玩家与社区**
- Matrix 账号与游戏账号绑定（`#bind` + `/bind 验证码`）：**一个 Matrix 账号可绑定多个游戏账号**，一个游戏账号只能绑定一个 Matrix 账号；`/matrixunbind confirm` 自助解绑，`/matrixbridge admin bind|unbind` 管理员代绑
- 内置 PlaceholderAPI 变量 `%matrixbridge_bind_id%`、`%matrixbridge_bind_id_<玩家名>%`
- `/matrixreg` 申请 Matrix 账号的入口（条件表达式 + 每周一次 + 申请记录；自动发码将在后续版本对接）
- `@玩家名` 提及；Matrix 提及进入游戏时显示为游戏 ID
- `#list` 在线列表、`#online` 在线时长榜（PNG 图片）、`#ping` 延迟 / TPS / MSPT
- `#game` 小游戏：掷骰子、抛硬币、猜数字（游戏内也能玩）
- 玩家掉线重连刷屏保护
- **玩家头像**（`#avatar on` 开启）：优先使用服务器 SkinsRestorer 皮肤，其次正版皮肤，最后 Steve

**运维**
- Windows 10/11 一键 `start.bat`，前台运行，兼容 MCSManager，控制台输入 `stop` 关闭，`reload` 不重启进程重载配置与模块
- 后端**模块化**：`module/` 目录放入功能模块 zip 即可启用；命令冲突在加载时检查；附带开发示例 `module_demo`
- **插件配置自动升级**：换新 jar 后自动备份旧 `config.yml` 并合并到新模板，原有设置全部保留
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
   - 生成 `DataAndConfig/config_console.yml` 后退出。
3. 编辑 `DataAndConfig/config_console.yml`，至少填写：

   ```yaml
   matrix:
     homeserver: "https://matrix.example.org"
     user_id: "@chatbot:example.org"
     password: "机器人密码"
     room_id: "#mc:example.org"     # 或 "!xxxxxxxx:example.org"
   ```

4. 再次运行 `start.bat`，看到“已加载模块 MCserver …”和“监听 127.0.0.1:8766，WebSocket 路径：/minecraft”即成功。
   同时会生成 `DataAndConfig/config_MCserver.yml`（房间分流、绑定、断线告警、头像等）和 `config_game.yml`。
5. 程序会保持在前台运行。在控制台输入 `stop` 正常关闭，`status` 查看状态，`help` 查看全部命令。

**MCSManager**：新建实例时启动命令填 `start.bat`，工作目录填后端解压目录，关闭命令填 `stop`。

</details>

<details>
<summary><b>Linux 直接运行</b></summary>

```bash
sudo apt install python3 python3-venv   # 需要 3.11+
./start.sh            # 首次运行生成 DataAndConfig/config_console.yml 后退出
nano DataAndConfig/config_console.yml   # 填写 Matrix 信息
./start.sh            # 前台运行，输入 stop 退出
```

</details>

<details>
<summary><b>Docker（沿用 0.4.x 部署方式）</b></summary>

Docker 部署仍使用 `.env` 与 `compose.yaml`，详见 [backend/README.md](backend/README.md)。
没有 `config.yml` 时，后端会自动读取原有的环境变量配置。

</details>

> 首次登录成功后，后端会把登录会话保存到 `DataAndConfig/data_console/bridge.db`，之后可以把配置里的密码清空。

### 第 3 步：安装插件

1. 从 Releases 下载 `matrix-chat-bridge-*.jar`，放入 MC 服务器的 `plugins/`（Paper / Purpur / Leaf / Spigot 用同一个 jar）。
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

## 从 0.x 升级到 1.0

1. **后端**：在 0.5.x 控制台输入 `update check`、`update confirm` 即可（需要允许预发布：`update_check.include_prereleases: true`）；也可以手动解压新包覆盖。
   升级后会多出 `module/` 目录（`module_MCserver.zip`、`module_game.zip`、`module_demo.zip`），原来的 `config.yml` 和 `data/` **照常使用**，功能不变。
2. **拆分配置和数据（建议）**：在后端控制台输入

   ```text
   migrate dataandconfig           # 先看会做什么
   migrate dataandconfig confirm   # 执行
   ```

   后端会停止 → 把旧 `config.yml`、`data/` 移到 `.update/migrate-<时间>/` 备份 → 拆分为：

   | 新位置 | 内容 |
   |---|---|
   | `DataAndConfig/config_console.yml` | Matrix 账号、主房间、路由组、监听地址、线路检测、更新检查 |
   | `DataAndConfig/config_MCserver.yml` | 房间分流、绑定模式、断线告警 / 豁免时段、开关服通知、头像、重连保护 |
   | `DataAndConfig/data_console/bridge.db` | 登录会话、管理员 |
   | `DataAndConfig/data_MCserver/mcid_bind.db` | 服务器登记、账号绑定、头像记录、重连保护 |
   | `DataAndConfig/data_MCserver/avatar/` | 头像缓存 |

   然后自动以新布局重启。任何一步出错都会恢复原状。迁移后 `python -m app.admin` 自动使用新位置。
3. **插件**：换上新 jar 并重启 MC 服务器。旧 `config.yml` 会被备份到 `plugins/MatrixChatBridge/config-backups/` 并自动合并到新模板（新增看门狗、绑定、申请等配置项），不用重新配置。

> 旧插件可以连接新后端，新插件也可以连接 0.5 后端；但解绑、管理员代绑、`%matrixbridge_bind_id%` 需要后端 1.0。

---

## 后端模块

后端启动时扫描 `module/` 目录，加载其中的模块 zip（或带 `module.yml` 的文件夹）：

| 模块 | 作用 | 配置 |
|---|---|---|
| `module_MCserver.zip` | Minecraft 服务器桥接：插件连接（`/minecraft`）、绑定、`#list` `#online` `#ping` `#server` `#avatar` `#reconnect`、跨服转发、头像、断线告警、插件版本检查 | `config_MCserver.yml` |
| `module_game.zip` | `#game` 掷骰、抛硬币、猜数字；装了 MCserver 时游戏内也能玩 | `config_game.yml` |
| `module_demo.zip` | 开发示例，默认不启用任何功能；`config_demo.yml` 就是模块开发说明 | `config_demo.yml` |
| `module_MCwebsite.zip`（单独下载） | 玩家网页（HTTPS）：游戏名 + AuthMe 密码或游客登录，账号信息、皮肤、OP / owner 组件、组件设置同步、自定义 CSS。会开放一个端口，所以**不随后台安装包默认安装**，需要时放进 `module/` | `config_MCwebsite.yml` |

- `module/` 为空（或只有 demo）时，后端只作为外壳运行：登录机器人、加入房间、管理员、线路检测、自动更新。
- 删除某个 zip 再 `reload` 即可停用该模块；自动更新只更新已安装的模块，不会把删掉的装回来。
- 加载时检查冲突：模块的 Matrix 命令与外壳命令（`#help` `#admin` `#module`）或其他模块重复、控制台命令与外壳命令重复、WebSocket 路径重复时，**整个模块拒绝加载**，原因显示在控制台和 `#module` 中。
- Matrix 命令分两类：外壳命令（`#help`、`#admin`、`#module`）与模块命令（其余全部），`#help` 按模块分组显示。
- 模块配置自动升级：模块自带的示例配置有 `config_version`。新版模块的版本号更高时，后台先把 `DataAndConfig/config_<模块>.yml` 备份到 `DataAndConfig/config-backups/`，再补齐缺少的字段（你已有的值不变）。缺少的是整段时，直接把示例里带注释的整段追加到文件末尾；缺少某段里的个别字段时，会整体重写文件，注释只保留在示例文件和备份里。

### 玩家网页（module_MCwebsite）

需要 `module_MCserver` 和 1.1.0 以上的插件。插件会把服务器上的插件报告给后台：

- **必选**：AuthMe（BungeeCord 群组服用 AuthMeBungee 时，指登录服上的 AuthMe）、PlaceholderAPI。缺少时网页只能游客进入。
- **可选**：dynmap（地图组件，需要在配置里填 `dynmap.url`）、SkinsRestorer（皮肤）、Residence / XConomy（账号信息里显示领地数、余额）、OpenInv（目前只显示检测结果，背包查看以后补充）。

登录与权限：

| 身份 | 怎么得到 | 能看到的组件 |
|---|---|---|
| 游客 | “以游客身份进入” | 服务器概况 |
| 玩家 | 游戏名 + 游戏内 AuthMe 密码 | + 账号信息（UUID、Matrix 绑定、在线状态、配置的 PAPI 变量）、皮肤、地图 |
| OP | 该服务器 `ops.json` 里的玩家 | + 在线玩家（延迟、TPS）、插件检测 |
| owner | 列在 `config_MCwebsite.yml` 的 `owners` 里**并且**是 OP | + 网站状态（会话、登录记录、证书） |

- 权限每 5 分钟按 `ops.json` 重新确认一次；玩家看不到、也请求不到 OP / owner 组件（服务器端拒绝）。
- 已登录玩家可以在“设置”里开关组件、调整顺序、选主题，并上传自定义 CSS（只对自己生效）；这些设置保存在账号上，换设备登录会同步。游客的设置只存在浏览器里。
- 连续输错密码会按 IP 和账号限制（默认 15 分钟内 10 次 / 5 次）。密码只用于让插件调用 AuthMe 校验，后台不保存、不写日志；但它会经过后台和 MC 服之间的 WebSocket，两者不在同一台机器时请让 `bridge.url` 走 `wss://` 或内网 / VPN。插件 `website.enabled: false` 可以拒绝全部网页请求。
- 网页文件在 `DataAndConfig/data_MCwebsite/web/`，可以直接修改；模块更新时只替换你没改过的文件。

HTTPS 证书（`https.mode`）：

| 模式 | 说明 |
|---|---|
| `self_signed`（默认） | 自动生成自签名证书，浏览器会提示不安全，适合测试或内网 |
| `files` | 使用你自己的证书文件（如 Let's Encrypt）；可以设置 `https.renew.command`，到期前由后台执行续期脚本并自动重新加载证书。`data_MCwebsite/scripts/` 里有 Cloudflare DNS 验证的示例脚本：`renew-cloudflare.ps1`（Windows，Posh-ACME）和 `renew-cloudflare.sh`（Linux，acme.sh） |
| `cloudflare_origin` | 用 Cloudflare API 令牌自动申请、续期 Cloudflare Origin CA 证书。需要域名开启 Cloudflare 代理（橙色云朵），SSL 模式设为 Full (strict) |

访问 Cloudflare（API 和续期脚本）默认走后台“线路检测”选出的代理（`https.renew.use_route_proxy`），续期脚本通过 `HTTPS_PROXY` 环境变量拿到这个代理。控制台 `website` 查看状态，`website renew` 立即续期。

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

后端设置所有服务器的默认房间，插件 `config.yml` 可以再为本服单独指定：

```yaml
# 后端 config_console.yml
matrix:
  room_id: "!main:example.org"        # 主房间：Matrix → 游戏、所有命令

# 后端 config_MCserver.yml（旧版布局写在 config.yml 的 matrix 段下）
matrix:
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

#### 断线告警与豁免时段（后端 config_MCserver.yml）

```yaml
health:
  grace_seconds: 60                 # 断开超过 60 秒才告警
  quiet_windows: ["04:00-04:15"]    # 每天该时段的断线不告警，可跨零点
  timezone: "local"                 # 本机时区；也可填 Asia/Shanghai
```

豁免时段内断线又恢复，不会发任何通知；若时段结束仍未恢复，再发送告警。开服报告和关服通知不受豁免影响。

#### 绑定与 Matrix 账号申请（插件 config.yml）

- `binding.placeholder-unbound` / `placeholder-loading`：`%matrixbridge_bind_id…%` 在未绑定 / 查询中时显示的文字。
- **未绑定玩家的桥接范围由后台决定**（`config_MCserver.yml` 的 `unbound_players`，默认都是 `false`）：`send_chat` 控制未绑定玩家的聊天（含游戏内 `#game` 等命令）是否转发到 Matrix 和其他服务器；`receive_messages` 控制他们能否在游戏里看到 Matrix 和跨服消息。后台直接按绑定数据过滤，并在握手后把设置告诉插件；插件 `binding.unbound-chat-hint` 是未绑定玩家第一次聊天时收到的提示。上线、下线、死亡、进度公告不受影响。
- PlaceholderAPI 变量逐个解析：写错、扩展没装或扩展出错的变量**原样保留**，同一行里其他变量照常替换。
- `registration`：`/matrixreg` 的开关、申请条件（PlaceholderAPI 表达式，如 `"%player_level% >= 50 and not %player_gamemode% == CREATIVE"`，支持 `and or not`、括号、`> >= < <= == !=`）、冷却天数（默认 7 天一次）与提示文字。申请记录保存在 `plugins/MatrixChatBridge/registrations.yml`。目前通过检查后只记录申请并提示联系 owner；对接 Matrix 注册管理端的设置先以注释形式放在配置的“开发区”。

#### 插件看门狗（插件 config.yml）

路由器重启时，旧的 TCP 连接会被“静默”丢弃：后台能靠心跳发现断线并告警，但插件收不到任何关闭通知。看门狗专门处理这种情况：

```yaml
bridge:
  watchdog:
    enabled: true
    idle-timeout-seconds: 60     # 超过 60 秒没收到后台任何数据 → 静默重连
    ping-interval-seconds: 20    # 空闲 20 秒插件主动发心跳
    fast-retry-attempts: 3       # 连续失败 3 次后……
    slow-retry-minutes: 10       # ……改为每 10 分钟重试一次，并在控制台输出日志
    notify-ops: true             # 进入慢速重试时提示在线 OP，之后上线的 OP 各提示一次
```

`/matrixbridge reconnect` 随时可以立即重试。网络恢复后控制台会显示“已恢复与机器人后台的连接”。

#### 自动选择线路 / 代理（后端 config_console.yml）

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
   - **不会动** `DataAndConfig/`、`config.yml`、`data/`、`.venv/`；
   - `module/` 里已安装的模块 zip 会一起更新（删掉的模块不会被装回来）；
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

完整后端配置见 [backend/config_console.example.yml](backend/config_console.example.yml) 与 [config_MCserver.example.yml](backend/modules_src/MCserver/config_MCserver.example.yml)，每一项都有注释。

---

## 命令大全

### 游戏内

| 命令 | 权限（默认） | 作用 |
|---|---|---|
| `/matrixbridge help` | 所有人 | 列出全部 `/matrixbridge`、`/matrixbind` 等命令的用法（管理员额外显示管理命令） |
| `/matrixbridge status` | `matrixbridge.admin`（OP） | 连接状态、待确认事件数、服务端接口、PlaceholderAPI 状态 |
| `/matrixbridge reconnect` | 同上 | 立即重连后端（也会结束 10 分钟一次的慢速重试） |
| `/matrixbridge reload` | 同上 | 重载配置 |
| `/matrixbridge token generate` | 同上 | 生成本服 token |
| `/matrixbridge admin bind <Matrix ID> <玩家名>` | 同上 | 替玩家绑定 Matrix 账号（会替换原绑定，并通知该 Matrix 用户） |
| `/matrixbridge admin unbind <玩家名>` | 同上 | 解除玩家的绑定 |
| `/matrixbind <验证码>`（别名 `/bind`） | `matrixbridge.bind`（所有人） | 绑定 Matrix 账号；同一 Matrix 账号可重复 `#bind` 绑定更多游戏账号 |
| `/matrixunbind [confirm]`（别名 `/unbind`） | `matrixbridge.unbind`（所有人） | 查看当前绑定；加 `confirm` 解除 |
| `/matrixreg` | `matrixbridge.register`（所有人） | 申请 Matrix 账号（需在 `registration` 段开启） |
| 聊天中发送 `#game ...` | 所有人 | 参与小游戏（需要后端 `module_game`） |

PlaceholderAPI 变量（插件内置，无需 `/papi ecloud download`）：`%matrixbridge_bind_id%`（当前玩家绑定的 Matrix 账号）、`%matrixbridge_bind_id_<玩家名>%`（如 `%matrixbridge_bind_id_Steve%`）。未绑定时显示 `binding.placeholder-unbound`。

### Matrix 房间（`#` 与 `!` 前缀等价）

| 命令 | 来自 | 作用 |
|---|---|---|
| `#help` | 外壳 | 查看帮助（按模块分组） |
| `#module` | 外壳（管理员） | 已加载模块、版本、命令和未加载原因 |
| `#admin list｜add｜remove｜help` | 外壳（管理员） | 管理员名单 |
| `#bind` | MCserver | 获取绑定验证码 |
| `#list` | MCserver | 各服在线玩家 |
| `#online` / `#在线榜` | MCserver | 累计游玩时长榜（图片） |
| `#ping` | MCserver | 延迟、玩家 ping、TPS、MSPT |
| `#reconnect status｜clear｜help` | MCserver | 自己的重连保护状态 |
| `#game help` | game | 小游戏说明 |

MCserver 管理员命令：`#server list｜info｜rename｜port｜group｜enable｜disable｜audit｜help`、`#avatar status｜on｜off`、`#reconnect list｜clear <服务器> <玩家>`。

### 后端控制台

| 输入 | 作用 |
|---|---|
| `stop`（或 `end` / `exit`） | 正常关闭 |
| `status` | 版本、配置布局、模块、已连接的服务器及其插件版本 |
| `reload` | 重新读取配置并重新加载全部模块（不重启进程、不重装依赖；配置有误时保持原状） |
| `module` | 已加载 / 未能加载的模块及原因 |
| `migrate dataandconfig [confirm]` | 把旧版 `config.yml` + `data/` 拆分到 `DataAndConfig/` |
| `vpnlist` / `vpnlist scan` | 所有线路及延迟 / 立即重新检测 |
| `update check` | 检查新版本，并列出各服务器插件版本 |
| `update confirm` | 下载并安装最新后端（含已安装模块），然后自动重启 |
| `help` | 命令列表（含模块注册的控制台命令） |
| `website` / `website renew` | （module_MCwebsite）网页状态 / 立即续期 HTTPS 证书 |

> `reload` 与 `stop` 后重新启动的区别：`reload` 在同一进程内重建机器人（Matrix 会话、模块、监听端口），不会重新安装依赖、不会替换启动脚本；更新了后端本体（`app/`）时仍需重启。

后端管理工具：`python -m app.admin <add-server｜set-token｜list-servers｜set-enabled｜add-admin｜remove-admin｜list-admins>`，加 `-h` 查看参数。

---

## 从源码构建

```bash
./gradlew clean test shadowJar          # 插件 → build/libs/matrix-chat-bridge-<版本>.jar
cd backend && python -m unittest discover -s tests   # 后端测试（模块直接从 modules_src/ 加载）
python tools/build_modules.py           # 把 modules_src/<名字>/ 打包成 module/module_<名字>.zip
```

插件的通用代码按 Spigot API 编译，Paper 专用代码在 `src/paper/` 中，运行时检测到 Paper（及其分支）才加载。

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
