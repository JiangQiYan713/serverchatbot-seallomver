# MatrixChatBridge

简体中文 | [English](README.en.md)

把 Minecraft 服务器和 Matrix 聊天室连起来：游戏里的聊天、上下线、死亡、进度会推送到 Matrix，Matrix 房间里的消息也会显示在游戏里；多台服务器之间还能互通聊天。

> 当前版本：后台外壳与插件 **2.11.0**（正式版），预发布 **2.12.0-beta.12**；各模块单独发布，版本见[模块发布页](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases?q=bridgemodule&expanded=true)。插件适用于 Minecraft 1.21.1 及以上的 Paper / Purpur / Leaf / Spigot，同一个 jar 也可以装在 BungeeCord / Waterfall 代理上（代理版），需要 Java 21；后端需要 Python 3.11+。
>
> 1.0 起后端改为“外壳 + 模块”：外壳负责 Matrix 登录、主房间、管理员、监听端口、线路检测和自动更新；Minecraft 功能在 `module_MCserver` 模块里，小游戏在 `module_game` 里。1.2 起外壳安装包**不再自带模块**，模块各自发布、用控制台 `module install` / `module update` 安装和更新，见[后端模块](#后端模块)。从 0.x 升级见[从 0.x 升级到 1.0](#从-0x-升级到-10)。

---

## 目录

- [它由哪几部分组成](#它由哪几部分组成)
- [功能一览](#功能一览)
- [快速开始](#快速开始)
- [群组服（BungeeCord / Waterfall）](#群组服bungeecord--waterfall)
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
                                    │ └ module_MCwebsite.zip  │
                                    └─────────────────────────┘
        ▲                                       │
        └──────── 同组其他服务器的聊天 ◄──────────┘
```

| 部分 | 是什么 | 你需要做的 |
|---|---|---|
| **插件（前端）** | 装在 MC 服务器 `plugins/` 里的 jar | 填写后端地址和 token |
| **机器人后端（外壳）** | 一个 Python 程序，用机器人账号登录 Matrix | 填写 Matrix 地址、机器人账号、房间 |
| **后端模块** | `module/` 里的 zip，提供具体功能，单独发布 | 控制台 `module install MCserver` 安装；各自的配置在 `DataAndConfig/config_<模块>.yml` |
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
- **未绑定玩家的桥接范围**：没有绑定 Matrix 的玩家默认不参与桥接（聊天、上下线、死亡、进度、接收房间消息各有开关）
- **玩家网页**（`module_MCwebsite`）：AuthMe 密码登录（群组服用登录服认证，数据来自每台子服），3D 皮肤库（上传 / 多副本 / 一键启用到游戏，经 SkinsRestorer），背包与末影箱（原版材质 + 服务器资源包，离线玩家经 OpenInv），**数据导出**（加密 zip，后台排队），**文件分享**（标签树、搜索、筛选），在网页修改 AuthMe 密码，**敏感操作记录**
- **群组服统一配置**：各服插件可以改为服从后台 `config_MCserver.yml` 的 `plugin_settings`（全局 + 按服务器），也可以继续只用自己的 config.yml

**运维**
- Windows 10/11 一键 `start.bat`，前台运行，兼容 MCSManager，控制台输入 `stop` 关闭，`reload` 不重启进程重载配置与模块
- 后端**模块化**：模块单独发布，`module install` / `module update` 一键安装、更新（默认每天自动检查）；命令冲突在加载时检查；有开发示例 `module_demo`
- **插件配置自动升级**：换新 jar 后自动备份旧 `config.yml` 并合并到新模板，原有设置全部保留
- 也支持 Linux 直接运行（`start.sh`）或 Docker
- 网络不稳定时自动在直连与本机代理 / VPN 端口之间选择线路：同时测 Matrix、GitHub、Cloudflare，优先三者都通的线路，其次延迟最低；GitHub 限流（403）时自动换线路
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

4. 再次运行 `start.bat`。安装包里没有模块，后台先只作为外壳运行；在控制台输入

   ```text
   module check              # 查看 GitHub 上有哪些模块
   module install MCserver   # 安装 Minecraft 桥接模块（完成后自动 reload）
   module install game       # 可选：小游戏
   ```

   看到“已加载模块 MCserver …”和“监听 127.0.0.1:8766，WebSocket 路径：/minecraft”即成功。
   同时会生成 `DataAndConfig/config_MCserver.yml`（房间分流、绑定、断线告警、头像等）。
   也可以从[模块发布页](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases?q=bridgemodule&expanded=true)手动下载 `module_*.zip` 放进 `module/` 再输入 `reload`。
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

1. 从 Releases 下载 `matrix-chat-bridge-*.jar`（在后台外壳的发布里），放入 MC 服务器的 `plugins/`（Paper / Purpur / Leaf / Spigot 用同一个 jar）。
2. 启动一次服务器，生成 `plugins/MatrixChatBridge/config.yml`。
3. 按需修改 `bridge` 段（见[配置说明](#插件-configyml)），通常只需改 `server-id` 和 `server-name`。

### 第 4 步：把服务器登记到后端

1. 在游戏内（OP）或服务器控制台执行：

   ```text
   /matrixbridge token generate
   ```

   插件会生成本服专用 token 并自动写入配置，点击聊天中的 token 即可复制。

2. 在后台控制台输入（后台正在运行时最方便；token 也可以不填，由后台随机生成）：

   ```text
   server create survival 生存服 main <粘贴的token>
   ```

   或者在后端目录执行登记命令，出现提示后粘贴 token（输入不会显示，后台不运行时也能用）：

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

## 群组服（BungeeCord / Waterfall）

同一个 `MatrixChatBridge-*.jar` 也是代理版：放进 BungeeCord / Waterfall 的 `plugins` 文件夹即可（代理读 `bungee.yml`，子服读 `plugin.yml`）。推荐做法是**代理必装、子服按需装**：

| 装在哪里 | 负责什么 |
| --- | --- |
| 代理（必装） | 整个网络的聊天、上下线 → Matrix / 网页公共频道；子服之间的跨服聊天；Matrix 和网页消息发给玩家；`#list`；SkinsRestorer 皮肤和服务器皮肤库（皮肤文件在代理的 `plugins/SkinsRestorer`）；网页上列出全部子服 |
| 子服（按需） | 子服自己的数据：AuthMe 登录（登录服）、背包 / OpenInv、PlaceholderAPI 变量、代币任务检测和指令、排行榜、领地、TPS、OP 名单、插件列表、死亡和成就消息 |

**安装步骤**

1. 在后端为代理单独登记一个服务器，记下显示的 token：
   `.venv/bin/python -m app.admin add-server --id proxy --name 群组服 --group main`
2. 把 jar 放进代理的 `plugins`，启动一次生成 `plugins/MatrixChatBridge/config.yml`，填 `bridge.url`、`bridge.server-id`（与上一步的 `--id` 相同）和 `bridge.token`，执行 `/matrixproxy reload`（`/matrixproxy` 查看状态）。
3. 需要子服数据的子服照常安装 Paper 版插件，**`bridge.server-id` 写成该子服在代理 `config.yml` 里 `servers:` 下的名字**（或者后台登记的显示名称与它相同），后台就会把它与代理的子服关联起来。

**代理在线时**，关联的子服收到后台的通知（日志：“本服在 BungeeCord 代理 … 之后”），上下线和网页公共频道改由代理发送，Matrix / 网页消息、`#list` 也只走代理，所以不会重复。聊天：2.10.0 起子服插件仍自己把聊天发到 Matrix（按本服的 `message-format` / PAPI 排版，和接代理前一样，`events.player-chat` 也照常生效），后台丢弃代理那一份；子服插件旧于 2.10.0 或没有连接时，才用代理那一份（后台默认格式 `[子服]<玩家> 消息`）。死亡、成就和网页请求仍由子服处理。代理断开后，子服自动恢复独立工作。

**跨服聊天**：BungeeCord 本身不转发不同子服之间的聊天。代理版不拦截聊天（原服照常按自己的格式显示），只给同组其他子服的玩家发一行转发，格式在代理的 `config.yml`：

```yaml
cross-server-chat:
  format: "&7{servername}-{playername}:{msg}"   # 可加 {prefix}：代理上 LuckPerms 的称号前缀
  groups:                     # 按组互通，一个子服可以在多个组里
    survival: [survival, creative]
    minigames: [bedwars, skywars]
  default-group: true         # 没写进任何组的子服组成一个默认组
  exclude: [login]            # 不参与跨服聊天（例如登录服）
server-names:                 # 消息里显示的子服名
  survival: 生存服
```

**子服状态**：代理每 30 秒像服务器列表那样 ping 一次每个子服，后台再看这台子服的插件有没有连着后台：

| 代理能连上 | 插件连着后台 | 网页显示 |
| --- | --- | --- |
| 能 | 是 | 正常（子服自己的人数、版本） |
| 能 | 否（后台没有对应的服务器） | 未装插件 |
| 能 | 否（已登记，但插件没连上） | 插件未连接后台：检查插件的 `bridge.url` / token |
| 不能 | 否 | 未运行 |
| 不能 | 是 | 代理连不上：多半是代理 `config.yml` 里这台子服的地址写错了，或者防火墙挡住了代理 |

鼠标悬停在状态上会显示原因、代理的错误信息或延迟。

**网页**：服务器概况（2.9.0 起 OP 还能展开“历史注册服务器”：后台注册过、现在没有连接的服务器和最后连接时间）按群组服分组列出每个子服的在线人数和上面的状态；插件检测左栏按群组服列出代理和每个子服（标出认证子服和 priorities 里的顺序），右栏是选中服务器的插件明细。账号、皮肤、聊天、在线人数、代币在整个网络互通；背包、PAPI 变量、任务、排行榜、OP 来自各子服自己。皮肤请求在代理装了 SkinsRestorer 时只发给代理（子服上的 SkinsRestorer 处于代理模式，无法直接修改皮肤）。

**AuthMe 改用 MariaDB / MySQL 后**，网页登录不需要任何改动：插件通过 AuthMe 的 API 校验密码，与 AuthMe 的存储方式无关；只要登录服装有 Paper 版插件即可（多个子服共用同一个 AuthMe 数据库时，任意一台都能校验）。

**认证子服**（2.7.0）：代理版插件每 30 秒读取代理上的两份配置，改了不用重启：
- BungeeCord `config.yml` 里 `listeners` 的 `priorities`：玩家进入代理后依次尝试的子服顺序；
- `plugins/AuthMeBungee/config.yml` 的 `authServers` / `allServersAreAuthServers`：哪些子服是认证子服（只读这两项，`proxySharedSecret` 不读也不上传）。

网页登录按这个顺序选认证子服：先是 `authServers` 里的子服（按 priorities 的顺序），再是其他装了 AuthMe 的服务器。每次登录都重新选，重启后各服陆续连上时会自动换到排在最前的那台，后台日志会记一行“网页登录使用认证服务器 …”。群组服里没有装 AuthMe 的服务器在线时，网页暂时只能游客进入，登录页会写明在等哪台认证子服，不会改用没装 AuthMe 的子服。所有服务器应共用同一个 AuthMe 数据库（MariaDB / MySQL）和代理上的 SkinsRestorer 存储。插件检测按角色判断“网页必选”：
- 代理：AuthMeBungee、SkinsRestorer；
- 认证子服和独立服务器：AuthMe、PlaceholderAPI；
- 其他子服：PlaceholderAPI（AuthMe 可以不装；SkinsRestorer 可选，装上后切服时刷新皮肤）。

---

## 从 0.x 升级到 1.0

1. **后端**：在 0.5.x 控制台输入 `update check`、`update confirm` 即可（需要允许预发布：`update_check.include_prereleases: true`）；也可以手动解压新包覆盖。
   原来的 `config.yml` 和 `data/` **照常使用**。1.2 起外壳安装包不带模块：升级后第一次启动时，后台发现以前用过 Minecraft 桥接和小游戏而 `module/` 是空的，会自动从 GitHub 安装 `MCserver` 和 `game` 模块（失败时控制台会提示，可手动 `module install MCserver`）。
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

后端启动时扫描 `module/` 目录，加载其中的模块 zip（或带 `module.yml` 的文件夹）。外壳安装包**不带任何模块**；每个模块在 GitHub 上单独发布（标签 `module-<模块名>-v<版本>`），没有变化的模块不会重复发布。所有模块的发布都在[模块发布页](https://github.com/JiangQiYan713/serverchatbot-seallomver/releases?q=bridgemodule&expanded=true)，每个发布写明了**通过测试的最早外壳版本**。

| 模块 | 作用 | 配置 |
|---|---|---|
| `MCserver` | Minecraft 服务器桥接：插件连接（`/minecraft`）、绑定、`#list` `#online` `#ping` `#server` `#avatar` `#reconnect`、跨服转发、头像、断线告警、插件版本检查 | `config_MCserver.yml` |
| `MCwebsite` | 玩家网页（HTTPS）：AuthMe 密码或游客登录，账号信息、3D 皮肤库、背包、OP / owner 组件、设置同步、自定义 CSS。会开放一个端口，需要先配置 | `config_MCwebsite.yml` |
| `perf` | 服务器性能历史（前置模组：MCwebsite 2.12.0-beta.1+；可选 MCserver）：各服务器、代理和机器人后台的 TPS、MSPT、内存、在线人数曲线（2.12.0-beta.1 前是网页的一部分） | `config_perf.yml`（第一次启动时接过 `config_MCwebsite.yml` 的 `performance`） |
| `plugins` | 插件检测（前置模组：MCwebsite 2.12.0-beta.1+；可选 MCserver）：OP 查看自己服务器的全部插件、与网页的关系、缺少的前置，查询最新版本 | `config_plugins.yml`（接过 `plugins`） |
| `export` | 数据导出（前置模组：MCwebsite 2.12.0-beta.1+；可选 MCserver）：玩家把自己的游戏数据打包成加密 zip 下载，或上传数据包在网页上查看 | `config_export.yml`（接过 `export`） |
| `birthday` | 生日（前置模组：MCwebsite 2.12.0-beta.1+；可选 MCserver、social）：设置生日、当天网页特效和游戏内祝福、生日礼物、“生日管理” | `config_birthday.yml`（接过 `birthdays`） |
| `LANlink` | 其他功能（前置模组：MCwebsite 2.12.0-beta.1+）：owner 设置的局域网面板按钮，经网页 `/lan/…` 转发打开，地址不暴露 | 无 |
| `jcoin` | 游戏代币与任务（前置模组：MCwebsite）：余额与游戏名绑定，转账（可设税率），任务满足条件自动完成并发放代币，游戏内变量 `%jcoin_value%` `%jcoin_top%`；见下面的“游戏代币” | `config_jcoin.yml` |
| `social` | 社交（前置模组：MCwebsite 2.1.0+）：个人主页、公共频道（与游戏聊天互通、代币红包）、关注 / 好友与私信（与游戏悄悄话互通）、团队、隐私设置、黑名单；见下面的“社交” | `config_social.yml` |
| `FAWE` | FastAsyncWorldEdit 结构文件库（前置模组：MCserver、MCwebsite 2.11.0-beta.9+；服务器装 FAWE 和 2.12.0-beta.9+ 插件，编辑需要 2.12.0-beta.10+）：玩家在网页上传、下载、删除自己的 schem，大弹窗 3D 预览，按方块 / 生物群系 / 实体编辑后另存；见下面的“结构文件库” | `config_FAWE.yml` |
| `resourcepack` | 材质包托管（前置模组：MCwebsite 2.11.0-beta.12+）：owner 上传资源包 zip，自动算 sha1，给出下载直链和 server.properties 的写法，一键复制，按文件夹分类；见下面的“材质包托管” | `config_resourcepack.yml` |
| `coreprotect` | CoreProtect 网页查询（前置模组：MCserver、MCwebsite 2.11.0-beta.9+；服务器装 CoreProtect 和 2.12.0-beta.14+ 插件）：按时间、玩家、方块、操作、坐标半径查方块记录，按同样的条件回滚 / 恢复；见下面的“CoreProtect 记录” | `config_coreprotect.yml` |
| `game` | `#game` 掷骰、抛硬币、猜数字；装了 MCserver 时游戏内也能玩 | `config_game.yml` |
| `demo` | 开发示例，默认不启用任何功能；`config_demo.yml` 就是模块开发说明 | `config_demo.yml` |
| `--fake` | **调试用**（仓库 `backend/modules_src/--fake`，不发布）：假的游戏服务器、玩家和插件回答，代替 MCserver 测试网页；见下面的“未启用的模块” | `config_fake.yml` |

> **2.12.0-beta.1 起的拆分**：module_MCwebsite 2.12.0-beta.1 把服务器性能历史、插件检测、数据导出、生日、其他功能拆成了上面的 `perf` `plugins` `export` `birthday` `LANlink`。从更早的网页版本 `module update MCwebsite` 时会自动安装它们（外壳 2.12.0-beta.14+）；它们第一次启动时从 `data_MCwebsite/website.db` 复制原来的数据（性能记录、导出任务、生日和礼物、按钮，按钮的链接不变；还没过期的数据包移到 `data_export/`），原来的表留着不动。网址、组件和已保存的页面布局都不变；`config_MCwebsite.yml` 里原来的小节（`performance` `plugins` `export` `birthdays`）在它们第一次启动时写进各自的 `config_<名称>.yml`（只一次，注释保留；之后改各自的文件）。只装网页不装某个模块时，那个功能不出现；`website.db` 里还有它的数据时，后台日志会提示 `module install <名称>`。

控制台命令：

| 输入 | 作用 |
|---|---|
| `module` | 已加载 / 未能加载的模块及原因 |
| `module check` | 对比 GitHub 上的模块发布：可更新的、已是最新的、还没安装的 |
| `module update <模块名>` / `module update all` | 更新一个 / 全部可更新的模块，完成后自动 `reload` |
| `module install <模块名>` | 安装新模块，完成后自动 `reload` |

- 默认每天检查一次模块新版本，只在控制台提示，不会自动安装（`config_console.yml` 的 `module_updates`：`auto_check`、`interval`，如 `6h`、`1d`）。
- 下载按 GitHub 提供的 SHA-256 校验，并核对 zip 里的模块名和版本；被替换的旧 zip 移到 `module/.backup/`。需要更新外壳的模块版本会被拒绝并提示先 `update confirm`。以文件夹形式放在 `module/` 里的模块（开发用）不会被自动覆盖。
- **外壳更新（`update confirm`）不会改动 `module/`**：已安装的模块保持原样，删掉的模块也不会被装回来。
- `module/` 为空时，后端只作为外壳运行：登录机器人、加入房间、管理员、线路检测、自动更新。删除某个 zip 再 `reload` 即可停用该模块。
- **未启用的模块（2.9.0）**：`module/` 里文件名或文件夹名以 `--` 开头的模块（如 `module/--fake/`）不加载，控制台启动时提示，`module` / `#module` 在“未启用列表”里列出；`module update` 不会更新它。去掉 `--` 后 `reload` 即可启用。调试模块 `--fake` 就是这样放的：复制到 `module/` 并改名为 `fake`（不能和 MCserver 同时启用），控制台 `fake join|quit <服务器> <玩家>`、`fake up|down <服务器>` 模拟上下线。
- 加载时检查冲突：模块的 Matrix 命令与外壳命令（`#help` `#admin` `#module`）或其他模块重复、控制台命令与外壳命令重复、WebSocket 路径重复时，**整个模块拒绝加载**，原因显示在控制台和 `#module` 中。模块 `module.yml` 的 `min_shell` 高于当前外壳版本时也会拒绝加载。
- Matrix 命令分两类：外壳命令（`#help`、`#admin`、`#module`）与模块命令（其余全部），`#help` 按模块分组显示。
- 配置自动升级：外壳和模块的示例配置都有 `config_version`。新版本号更高时，后台先把 `DataAndConfig/` 里对应的配置备份到 `DataAndConfig/config-backups/`，再把缺少的字段连同注释从示例里补到原文件对应的位置（整段缺少就追加整段，段里缺个别字段就插到该段末尾），你已有的值和注释都不变。

### 游戏代币（module_jcoin）

安装：`module install jcoin`（需要先装 MCwebsite；任务检测和游戏内变量还需要 MCserver 和 2.0.0-alpha.2+ 插件）。“代币管理”由 `config_MCwebsite.yml` 的 `management.jcoin` 决定谁能用（默认只有已提权的 owner）。任务条件还可以写 `team contribute >= 数`（本周期内给自己团队贡献的代币，需要 module_social）。数据保存在后台的 `DataAndConfig/data_jcoin/jcoin.db`。

- **代币** 组件（玩家）：余额、排名、转账给其他玩家（对方要在服务器里玩过；税从转账金额里扣，向下取整）、收支记录；完整的代币排行在排行榜组件的“网页排行”里（1.4.0 起，管理员显示为“不参与”）。余额是 [-2147483646, 2147483647] 的整数，与游戏名绑定。“账号信息”组件里多一行“代币余额”。
- **任务** 组件（玩家）：按标签筛选的任务列表、进度条（例如目标 `%player_level% >= 15`、起始值 0、当前 2 → 2/15）、完成历史。玩家在线时每 `tasks.check_seconds` 秒（默认 60）检测一次，满足条件就自动完成、发放奖励并在游戏里提示。OP / owner 可以查看他人的完成历史。
- **代币管理** 组件（OP / owner）：代币名称、转账税率；修改任何玩家的代币（设为 / 增减，记在敏感操作记录里）；标签（树形，新建、重命名，空标签可以删除）；任务：所属标签、刷新周期（一次性 / 每天 / 每周 / 每月 / 每 N 小时）、奖励（可以是负数，可以对玩家隐藏）、说明、只有管理员能看到的完成条件；“检查写法”“立即检测”。自带 6 个示例任务，默认不启用。
- 完成条件每行一个，全部满足才完成：
  - `papi %变量% >= 15`（比较符 `>= > <= < == != between contains`）：PlaceholderAPI 变量；
  - `ajlb statistic_time_played daily >= 36000`：ajLeaderboards 里这个玩家的分数（周期 alltime / hourly / daily / weekly / monthly / yearly）；
  - `parkour finish any 1` / `parkour finish course1 3`：本周期内完成跑酷的次数（Parkour 插件）；
  - `parkour best course1 <= 1:30`：Parkour 的个人最好成绩；
  - `server 服务器ID`（只在这些服务器检查）、`start 0`（进度起始值）、`start period`（只算本周期增加的部分）、`progress hidden`（进度显示 0/1 或 1/1）、`progress 2`（进度跟随第 2 个条件）。
- **启用的服务器**（1.3.0；1.5.0 起不勾选 = 不检测）：每个任务勾选在哪些服务器上检测，要全部服务器就点“全选”；一台都不勾选时任务不会被检测，列表里标出“未勾选服务器”。条件里的 `server` 行仍然有效，两者取交集。1.5.0 之前保存、没有勾选的任务，升级时一次性勾上 `server` 行里的服务器，没写就是当时注册过的全部服务器。没有连接的服务器也可以勾选，连上后开始检测。
- **插件依赖表**（1.5.0）：按条件列出每台勾选的服务器需要的插件（`papi` → PlaceholderAPI，`ajlb` → ajLeaderboards，`parkour` → Parkour，`parkour best` 还要 PlaceholderAPI，`team` → 后台的 module_social）。编辑任务时显示，保存前再检查一次：有问题先列出来，确认后再点“仍然保存”。问题按来源分为**代币模组**（后台：没有 MCserver / social、插件版本过旧）、**任务设置**（条件写错、没有勾选服务器、勾选的服务器没连接或已删除）和**任务所需插件**（服务器上缺的插件）。
- **暂停检测**（1.5.0）：任务只在“勾选了、已连接、装齐了所需插件”的服务器上检测；一台都没有时显示“暂停检测”而不是悄悄失效。代币管理的任务列表标出状态（部分服务器可检测 / 等服务器上线 / 未勾选服务器 / 暂停检测），展开可看依赖表。
- **任务组件的服务器标签**（1.5.0）：“全服共通”和每台服务器各一个标签（记住上次的选择）。“全服共通”按现在连接的服务器实时判断：所有检测任务的服务器都能完成的任务放在这里，只能在部分服务器完成的放在那台服务器的标签里。暂时不能检测的任务变灰放在“全服共通”最后（暂未开放 / 服务器未连接 / 暂停检测），原因只有代币管理员能看到。
- **奖励命令**（1.3.0，插件 2.3.0+）：完成后由控制台在选定的服务器（默认是完成任务的那台）执行一组命令，写法同生日礼物（每行一条、`#` 注释、`wait 秒数`），可以用 `{player}` `{task}` `{server}` `{date}` 和该玩家的 PlaceholderAPI 变量，例如 `scoreboard players add {player} points 1`。可以设置“等玩家在那台服务器上线时才执行”；暂时执行不了的命令放进“等待执行的奖励命令”，下次检测时再发，30 天后丢弃。
- **限时任务**（1.3.0）：填写开放日期（`12-24~12-26` 每年、`2027-01-01`、`2027-02-16~2027-02-20`，可以跨年，逗号或换行隔开），只在这些日子检测，玩家在开放期间和开始前 7 天（预告）看到它，带“限时”标记；“一次性”的限时任务每次开放都能再完成一次。新增示例标签“节日”和示例任务“圣诞节在线 10 分钟”（默认不启用）。
- 游戏内变量（需要 PlaceholderAPI）：`%jcoin_value%` 余额、`%jcoin_top%` 排名（管理员不参与排名：服务器 OP 和网页 owner）、`%jcoin_name%` 代币名称、`%jcoin_top_<1-10>_name%` / `%jcoin_top_<1-10>_value%`。数值由后台推送给插件缓存，有变化时立即更新。

### 结构文件库（module_FAWE）

安装：`module install FAWE`（需要 MCserver 和 MCwebsite 2.11.0-beta.9+；服务器装 FastAsyncWorldEdit（以 2.16.3 测试）和 2.12.0-beta.9+ 插件）。玩家各自的文件库是 FAWE 的 `schematics/<UUID>/`，需要在 FAWE 的 `config.yml` 打开 `paths.per-player-schematics: true`；游戏里 `//schem save` / `//schem load` 用的就是同一个文件夹。

- **结构文件库**（玩家）：按服务器列出自己的文件（大小、修改时间），上传（可拖放，`.schem` / `.schematic`）、下载、删除、3D 预览。能做什么按玩家在这台服务器上的 FAWE 权限：`worldedit.schematic.save`（上传）、`.load` / `.list`（查看）、`.delete`（删除）；玩家不在线时用上次在线时的权限，从没进过服务器的不能用。owner 和这台服务器的 OP 可以看所有玩家的文件库和公共文件夹（`schematics/` 本身），也能替玩家上传。
- **限额**：每次上传取“网页限额”（结构文件管理里设置，默认 20 MB、50 个，可以按玩家单独设）和 FAWE 自己的限额（`limits.<组>.schem-file-size-limit` / `schem-file-num-limit`，玩家有 `fawe.limit.<组>` 时取最大的组，`fawe.limit.unlimited` 不限）里更严的一个；后台和插件各检查一次，不能通过改插件设置绕过。FAWE 自己只在 `//schem save` 时检查限额，默认不限。
- **上传检查**（`config_FAWE.yml` 的 `upload`）：只收 gzip 的 NBT 结构文件；解压时边解边数，超过 `max_raw_mb`（默认 256 MB）就停（FAWE 本身没有压缩炸弹防护）；NBT 嵌套和标签数有上限；尺寸不超过 `max_volume` 格；方块数据长度要和尺寸对得上。非 OP 上传（或编辑后保存）含命令方块、基岩等生存拿不到的方块、命令方块矿车、点击执行命令的文字的结构时（module_FAWE 1.2.0+，`command_policy: strip`，默认）：只保存合法的部分——`strip_blocks` 里的方块换成空气（连同它们的方块实体），命令方块矿车删掉，告示牌 / 书 / 物品名里点击执行的命令和 `Command` 写成空值；上传照常成功，静默提醒这台服务器的 OP 和 owner。`refuse` 整个文件拒绝，`allow` 不检查。每人每小时最多 `uploads_per_hour` 次。上传后在后台检查，页面显示解压进度条。
- **压缩炸弹**（module_FAWE 1.2.0+）：解压超过 `max_raw_mb` 时后台立刻停止解压，静默提醒 OP / owner，并**锁定这位玩家和他用过的所有 IP**（网页登录、会话和结构文件库记下的 IP）的上传和编辑保存；上传者的页面继续显示一个不断增长的解压数字，之后再上传（刷新、换账号从同一 IP）只会看到“服务器文件处理队列正忙，请稍后再试”。锁定列在“结构文件管理 → 上传锁定”，只有 owner 可以解除（记进敏感操作记录）。
- **安全提醒**（OP / owner 的“结构文件管理”）：可疑上传（压缩炸弹、含命令、被去掉越权内容的上传）、越权请求（看别人的文件库、伪造参数）、短时间内多次被拒，静默记下来给这台服务器的 OP 和 owner 看（也写进敏感操作记录）；玩家只看到被拒的原因。OP 可以标为已读，owner 可以删除。
- **3D 预览**：几乎全屏的弹窗，方块按材质图标的平均颜色画成立方体（只画露在外面的面，很大的结构按比例抽样），实时显示 XOZ 面网格、XYZ 坐标轴（X+ 东、Y+ 上、Z+ 南）、外框、东南西北、实体和**基准点**（复制时你站的位置，`//paste` 时对齐到脚下）。快捷键：R / 0 / Home 回到初始视角，1 正视（从南看）、3 侧视（从东看）、7 俯视（加 Ctrl 看反面），F 填满画面，P 透视 / 正交，G / X / B / O / E 开关网格、坐标轴、外框、基准点、实体，方向键转 15°，+ / − 缩放；左键拖动转动，右键或 Shift 拖动平移，滚轮或双指缩放。鼠标指着的方块显示坐标（以及相对基准点的坐标）、方块名和生物群系，并描出方块的边框。1.2.0+：指着容器、告示牌、实体（盔甲架、展示框、运输矿车…）时弹出它的数据（JSON），有物品栏的画成格子（箱子、木桶、潜影盒、漏斗、发射器、熔炉、酿造台、装备栏…，鼠标停在格子上显示物品名和附魔），告示牌显示正反面文字；单击固定弹窗查看完整数据（Esc 关掉）。**材质包渲染 T**：用这台服务器的版本和材质包（服务器资源包、插件生成的资源包，叠在原版材质上，需要 module_MCwebsite 2.11.0-beta.10+）给方块贴图，后台读材质时显示进度条，可以随时取消；找不到材质的方块仍用颜色。**生物群系 M**（默认关）：把每格的生物群系颜色混进方块颜色，右边列出图例。右边列出尺寸、格式、游戏版本、作者、复制时的世界坐标、检查结果和用料清单。
- **编辑**（module_FAWE 1.1.0+，插件 2.12.0-beta.10+）：预览弹窗右侧的“编辑”页，改完另存为新文件（或覆盖），存回同一个文件库（公共文件夹的文件存到自己的文件库）；需要上传权限（`worldedit.schematic.save`）。
  - **方块**：“把 A 换成 B”，可以加很多条，按顺序生效。A 可以是方块（所有状态）、某一个完整状态（`minecraft:oak_stairs[facing=east,…]`）或 `*`（所有方块，含空气，用来清空 / 填充）；“保留方块状态”会把朝向、半砖上下等带到新方块上（只保留新方块也有的状态，例如橡木楼梯换云杉楼梯保留朝向，换成石头就不带）。可以只改一个范围：填两个角的坐标，或在 3D 里点两个方块；单击 3D 里的方块会把它填到“要替换的方块”。每条规则显示改了多少格，3D 预览和右边的用料清单实时更新。被换成别的方块的位置上的方块实体（箱子内容、告示牌文字等）会一起去掉。
  - **生物群系**：列出文件里的每种生物群系和格数，逐个换或全部换成一种（文件要用 `//copy -b` 复制才有生物群系；粘贴时用 `//paste -b`）。
  - **实体**：按类型列出，可以整类删除或逐个勾选删除，删除的实体从预览里消失。
  - 输入时提示这台服务器的全部方块和生物群系；保存时后台按同样的规则改文件（保持原来的 Sponge v1 / v2 / v3 格式和其它内容），新出现的方块状态和生物群系由插件确认服务器认识（`Bukkit.createBlockData`），再和上传一样检查大小、命令方块（非 OP 加进命令方块会被拒绝并提醒 OP / owner）和限额，记进敏感操作记录（“编辑自 …”）。调色板超过 127 种、又超过 1600 万格的结构不能在网页上编辑。
- 预览里的基准点（module_FAWE 1.3.0+）：粘贴时双脚所在的那个方块用黄色边框标出，被结构挡住时也会淡淡地透出来——站在那个方块上 `//paste`，结构就不会偏。
- 结构文件管理还显示每台服务器 FAWE 自己的设置：是否每人独立文件夹、默认限额、领地限制（`region-restrictions`：玩家只能在自己有权限的领地里用 FAWE，领地外 / 他人领地需要绕过权限）、限额组和 default 组的背包模式（`inventory-mode` 0 / 1 / 2）。网页只管理文件，不在世界里粘贴。

### 材质包托管（module_resourcepack）

安装：`module install resourcepack`（需要 MCwebsite 2.11.0-beta.12+）。“材质包托管”组件只有已提权的 owner 能用。

- **上传**：可以一次选多个 zip（每个最多 `max_file_mb`，默认 250 MB，和 1.18+ 客户端的上限相同）。上传时边收边写到磁盘，保存为 `DataAndConfig/data_resourcepack/packs/<sha1>.zip`，内容相同的 zip 只存一份。会读 `pack.mcmeta`（pack_format、描述，不解压），`pack.mcmeta` 不在最外层、没有 `assets/`、有加密文件时给出提示。
- **三样可以一键复制**：sha1；下载直链 `https://<网站>/pub/resourcepack/<sha1>.zip`（不用登录，Minecraft 客户端直接下载；点“测试下载”可以先在浏览器试）；server.properties 的两行 `resource-pack=…`（`:`、`/`、`=`、`#`、`!`、空格前面加了 `\`）和 `resource-pack-sha1=…`，粘贴进 server.properties 后重启服务器。
- **文件夹**：树状分类，可以新建、重命名、移动、删除文件夹（删除时里面的东西移到上一层）；材质包可以拖到文件夹上，或用下拉框移动；重命名、删除材质包（删除最后一个引用时文件一起删）。上传、修改、删除记进敏感操作记录。
- **注意**：客户端只接受证书有效的 https 地址（自签名证书不行），网页在 IP 或非 https 地址上打开时组件会提醒；可以在 `config_resourcepack.yml` 填 `public_url` 固定直链用的域名。网站经过 Cloudflare 时，免费 / Pro 套餐单次上传最多 100 MB；直链内容永远不变，Cloudflare 可以缓存（下载次数只统计到达服务器的请求）。

### CoreProtect 记录（module_coreprotect）

安装：`module install coreprotect`（需要 MCserver、MCwebsite 2.11.0-beta.9+；服务器装 CoreProtect（以 25.0 测试，旧版用同样的 API 也能用）和 2.12.0-beta.14+ 插件）。插件通过 CoreProtect 自己的 API 查询，数据库还是 CoreProtect 的（SQLite / MySQL / DuckDB 都行），后台不直接读它。

- **谁能用**：这台服务器的 OP 才能看到；插件再按网页账号在这台服务器上的 `coreprotect.lookup` / `coreprotect.rollback` / `coreprotect.restore` 检查（玩家在线时按实际权限，不在线时按是否 OP——CoreProtect 默认把这些权限给 OP）。已提权的 owner 不受限。
- **查询**：时间（10 分钟到 365 天）、玩家（`#tnt`、`#fire` 等特殊来源也行）、方块、排除的方块、操作（破坏 / 放置 / 交互 / 击杀）、世界 + 坐标 + 半径（可以一键用自己在游戏里的位置），每页 50 条，已回滚的划线显示。
- **回滚 / 恢复**：用同样的条件，必须填玩家或半径（不能对整个服务器），最多 `max_change_days`（默认 30）天、`max_radius`（默认 200）格；同一台服务器同时只做一个；确认框写明范围，结果记进敏感操作记录和后台日志。

### 社交（module_social）

安装：`module install social`（需要先装 MCwebsite 2.1.0+；与游戏聊天 / 悄悄话互通需要 MCserver 1.5.0+ 和 2.1.0+ 插件；红包、团队代币需要 jcoin）。数据保存在后台的 `DataAndConfig/data_social/social.db`，网页只保留最近 `history.keep_days` 天（默认 30）的消息。组件都比较小，功能多的拆成几个（团队-主页、团队-频道、团队-贡献榜、团队-成员管理、团队-管理），可以自由安排布局。

- **个人主页**：本质是一个弹窗（点任何地方的玩家名或头像打开）。屏幕够宽时分左右两栏：左边是头像、名字、状态、关注 / 私信 / 拉黑按钮、可以转动的 3D 皮肤（编辑时可以关闭；背景、动作、光照用**主页主人**在“皮肤”组件 ⚙ 里的设置）、在线 / 团队 / 关注数和页面列表，右边是正文（单独滚动）；手机竖屏时变成一栏。正文是自己写的 Markdown，可以用变量：
  - `{{name}}` `{{status}}`（状态 / 个性签名）`{{gender}}`（不愿透露 / 男 / 女 / 非二元）`{{birthday}}` `{{online}}`
  - `{{jcoin}}` `{{jcoin.top}}` `{{jcoin.name}}`、`{{team}}` `{{team.level}}`、`{{followers}}` `{{following}}` `{{friends}}`
  - `{{papi %player_level% server=服务器ID}}`：主页主人自己的 PlaceholderAPI 变量
  - `{{head}}` 头像、`{{skin}}` 整个皮肤（正面）、`{{skin_3D}}` 正文里的 3D 皮肤（旧写法，仍然有效；现在左侧栏已经有 3D 皮肤）、`{{inventory server=服务器ID}}` 主页主人的背包（可以点开潜影盒等，和“我的背包”一样）
  - `{{image 文件名}}` `{{gif 文件名}}` `{{file 文件名}}`：自己上传的附件。附件压缩后（图片重新编码、所有文件再试 LZMA，取更小的）总共不超过 `profiles.attachment_quota_mb`（默认 15 MB），额度在附件窗口里可见。
  - **格式**（示例模板第二页“格式示例”列出了全部写法）：`# 标题`（# 到 ######）、`**粗体**` `*斜体*` `__下划线__` `~~删除线~~` `||剧透||` `` `代码` `` `[链接](https://…)`、`\` 转义；文字颜色 `<span data-mx-color="#RRGGBB">`、文字底纹 `<span data-mx-bg-color="#RRGGBB">`、`<sub>` `<sup>` 等少数标签（和 Matrix 消息相同的写法，其它 HTML 原样显示）；`>` 引用（可以嵌套）、`-` / `1.` 列表（行首多两个空格是下一级）、`- [ ]` / `- [x]` 待办、GFM 表格（`| :---: |` 设置对齐）、```` ``` ```` 代码块（可写语言名）、`<details><summary>标题</summary> … </details>` 可折叠区块、`---` 分隔线。
  - **分页**：单独一行 `=== 分页 ===` 或 `=== 分页：页面标题 ===` 把主页分成多页，查看时上方有页面按钮（标题取这一行或这一页的第一个标题），下方有“上一页 / 下一页”。编辑时预览跟随光标所在的页。
  - 编辑区上方有和聊天输入框一样的**工具栏**：粗体、斜体、下划线、删除线、剧透、代码、🎨 颜色（16 色色板、自定义 #RRGGBB、渐变）、🖍 底纹、☺ 表情、清除格式，以及标题、引用、列表、待办、链接、表格、代码块、折叠、分隔线、分页符。团队公告的编辑区也有。
  - 编辑时可以插入示例模板，或调用别人的 Markdown（对方隐私设置允许时）。性别、状态、生日也在这里设置。
  - **主页外观**：默认“和我自己网页正在用的外观一样”；也可以选自己的 CSS 槽位 1–3 中的任意一个（可以和自己网页正在用的不同），或“跟随查看者自己的网页外观”。别人打开你的主页时，**整个主页弹窗**（标题、按钮、内容）都用这份 CSS 显示，只作用在弹窗里面（Shadow DOM，不会影响网页的其它部分）；选的外观没有 CSS（网页默认外观或空槽位）时用查看者自己的外观；外部图片链接、`@import`、`expression` 等会被去掉，背景图请先上传为附件，再用 `url("/api/ext/social/file/编号")`。
- **公共频道**：置顶的消息列，可以发文字或富文本（粗体、斜体、下划线、删除线、颜色）。权限：所有人 20，owner 100，游客 0（看不到）；owner 可以把人设为协管（50）。协管和 owner 可以给权限更低的人禁言（0 = 永久，禁言后仍能看）或拉黑（权限变 0，看不到之后的消息也不能发言），可以把别人的消息设为“仅协管和发送者可见”，并设置**与游戏聊天互通**覆盖哪些服务器（每台服务器分“网页 → 游戏”“游戏 → 网页”）。各服务器的聊天会带格式显示在频道里并标注服务器；网页消息在游戏里显示为 `[网页] 名字: 消息`。自己的消息可以随时编辑 / 删除（都留下记录）。消息是左右气泡（自己的在右边，包括自己在游戏里发的）；从游戏服务器来的消息名字是灰色、气泡是虚线框，网页上发的名字是蓝色，可以用自定义 CSS 改样式（`.social-msg.mine .social-bubble` 等，见 `social.css` 开头的注释）。只有 owner 可以不加入频道直接读取历史消息。

  **按互通组分开**（social 1.7.0 + MCserver 1.9.0）：有多个互通组时，频道顶栏可以选择互通组，只看这个组的跨服消息；在网页上发的消息和红包也只属于这个组，只发到这个组的服务器。默认是后台自己的互通组（与 Matrix 房间相同），1.7.0 之前的消息都在这里。每个互通组的已读位置分开记录。频道“管理”弹窗按互通组列出各服务器的互通开关，owner 可以在那里改名。已提权的 owner 也可以点 ✎ 修改互通组的**显示名称**；互通组本身（服务器登记时写的 relay group）不变，所以不用改插件配置。后台控制台也可以用 `server group`。
- **代币红包**（需要 jcoin）：设置个数、总金额、平均或拼手气（随机时可以设标准差，默认是平均值的 50%）；和转账一样按税率扣税（向下取整），实际发出的是扣税后的金额；点红包看领取情况和手气最佳；`red_packets.refund_hours`（默认 24）小时内没领完的退还（税不退）。
- **聊天输入**：格式按钮（粗体、斜体、下划线、删除线、剧透）在光标处生效时高亮；🎨 颜色工具箱：Minecraft 16 色、任意 #RRGGBB、选中文字的渐变；☺ 表情：Minecraft 字体支持的 44 个表情（1.20.2+，游戏里也能显示，网页上按网页字体显示）。剧透在网页上点一下才显示，在游戏里是 &k 乱码（输入框里会提示）。网页消息在游戏里的格式是 `channel.game_format`（默认 `&8[web]{player_name}: &r{msg}`），颜色、渐变、粗体等会转换成游戏格式。
- **聊天记录**：每个聊天窗口先加载最近 100 条，滚动到顶部时自动加载更早的 100 条，直到网页保留的最早消息。🔍 筛选：按发言人（被拉黑或踢出的人也行）、关键字 / 表情、红包记录、游戏聊天、日期范围查找，“定位到原文”跳到那条消息；被隐藏的消息只有发送者和协管能找到，被删除的只显示“已删除”。
- **关注与好友**：互相关注就是好友，不需要同意；可以回关、拒绝被关注（移除粉丝）、单向拉黑。好友一栏的按钮是“发消息”（打开“私信”组件并定位到这个好友，组件在别的标签页时自动切过去，没放进页面时会提示）；拉黑是红色描边的感叹号，鼠标移上去展开成“拉黑”，点了还要确认，拉黑会同时取消双方的关注。好友的个人主页里也有“发消息”。
- **发给自己**（1.2.0）：私信列表里总有“我自己”，像文件传输助手一样用来记备忘、存草稿；没有回复，不会发到游戏里，发出的红包没有人领，到期自动退还。
- **会话排序与置顶**（1.2.0）：私信按最新消息排序；点 📌 置顶，置顶的排在前面，置顶的之间也按最新消息排序。
- **隐私设置**（1.2.0）：谁可以关注我（所有人 / 只有我关注的人（回关）/ 不允许）；谁可以给我发私信（仅好友 / 仅自己和 owner）；谁可以看到我的生日。旧设置自动换成最接近的新选项（原来的“所有人，粉丝除外”变为“所有人”）。
- **私信**：好友之间的私有消息列。对方在线时网页私信会以悄悄话发到游戏里（`[网页私信] 发送者 → 你: …`），两个好友在游戏里互相 `/msg`（`/tell` `/w` 及 EssentialsX / CMI 的私聊命令）的悄悄话也会实时出现在网页上并标注服务器；未读和历史只在网页上看。
- **团队**：任何人都可以创建团队并成为队长（消耗 `teams.create_cost`，默认 5000 代币），每人只能加入一个团队。队长和副队长可以改名称、头像（裁成正方形，原图最大 1000×1000，自动生成 100×100 缩略图）、加入方式（所有人 / 不允许 / 满足条件，条件如 `papi %player_level% >= 10`、`jcoin >= 1000`）、公告（Markdown，有示例）、移出队员；队长可以转让。任何队员都可以向贡献库贡献不超过自己余额的代币（进入贡献库的部分要交转账税），形成贡献榜，也能作为代币任务的条件。队长和副队长用贡献库升级（i 级最多 floor(2 + 0.2i) 个副队长、floor(10 + 5i) 人，升一级花 `teams.upgrade_cost` × 当前等级）或补助队员（同样收税）。贡献库记录最多保留 30 天，只有 owner 能删除。队长 `teams.inactive_days`（默认 90）天没有任何活动（网页访问、进服）会被移出团队，由贡献最多的副队长（没有就是贡献最多的队员）接任。退出或被移出后贡献记录不清空。
  - **团队-主页**：自己的团队（公告、成员、退出）和**所有团队的列表**（没加入团队也能看）。每个团队可以点缩略图看头像大图，点“查看”看公告和成员；自己的团队标为“已加入”，已经在一个团队里时点别的团队的“加入”会提示先退出；被某个团队拉黑时那个团队的“加入”是灰色的（直接发请求也会被拒绝，返回“你已被这个团队拉黑”）。
  - **时间限制**：加入团队后 `teams.leave_after_hours`（默认 2）小时内不能退出；退出后 `teams.join_again_hours`（默认 24）小时内不能加入其他团队（创建新团队不受限制），`teams.return_days`（默认 7）天内不能回到这个团队。被移出不算退出，不受限制。退出、移出、设为副队长 / 设回队员、拉黑、转让队长都要在弹窗里确认。
  - **团队-成员管理**（队长 / 副队长）：设为副队长 / 设回队员、转让队长（队长）、移出、拉黑；**加入申请**（团队-管理里开启“加入需要审批”后，加入变成申请，队长或副队长同意、拒绝或拉黑）；**黑名单**（按名字搜索添加、移除；拉黑成员会同时移出，副队长只能拉黑队员）；**成员变更记录**（创建、申请、同意 / 拒绝、加入、退出、移出、设为副队长 / 设回队员、转让、拉黑 / 移出黑名单、队长长期无活动，可按事件筛选，保留 `teams.member_log_days`（默认 180）天）。owner 可以选择任何团队查看（只读）。普通队员只能看到成员列表。
  - **团队-管理**（队长 / 副队长）：团队本身的设置（名称、加入方式、加入需要审批、加入条件、公告、头像）和**贡献库管理**（升级、补助分两行，贡献库记录）。
- **隐私设置**：个人主页谁可以看、谁可以调用我的主页 Markdown、谁可以关注我、谁可以给我发私信，个人主页和生日可选“仅自己（和 owner）/ 仅好友 / 我关注的人 / 所有人”，**默认全部仅自己**（关注和私信的选项见下面 1.2.0 的说明）。
- **静默防护**（module_social 1.9.0+，需要 module_MCwebsite 2.11.0-beta.11+）：消息、私信、个人主页里试图在别人浏览器里运行代码的内容（`<script>`、`onerror=`、`javascript:` 等）照常“发送成功”，但脚本部分早已被白名单清掉，别人收到的是无害的剩余文字，同时静默提醒管理组。个人主页里可能危害他人账号的链接（`@` 伪装的网址、仿冒本站的域名、`xn--` 域名、直接用 IP 的网址、`.exe` / `.jar` 等程序下载、指向本站 `/api/` 的链接）**只有作者自己能点**，别人看到的只是文字，同时静默提醒。主页 CSS 的 `position: fixed / sticky` 和 `contain` 被去掉，不能盖住整个网页伪造登录框。提醒在“敏感操作记录”组件（筛选“安全提醒”），被提醒的玩家自己看不到。
- **黑名单**：我单向拉黑的人，点“原谅”取消。
- **聊天记录导出**：公共频道、加入过的团队频道、私信都可以导出为 HTML 或 TXT（即使已被拉黑或退出，也能导出当时能看到的部分）。

### 玩家网页（module_MCwebsite）

需要 `module_MCserver` 和 1.3.0 以上的插件（1.4 的新功能需要 1.4.0 插件），**认证服和每台子服都要装插件**。安装：`module install MCwebsite`，然后修改生成的 `DataAndConfig/config_MCwebsite.yml`（至少端口、`owners`（第一次启动 2.1.0 时导入 owner 列表）、`https`），再 `reload`。插件会把服务器上的插件报告给后台：

- **必选**：AuthMe（BungeeCord 群组服用 AuthMeBungee 时，指登录服上的 AuthMe）、PlaceholderAPI。缺少时网页只能游客进入。
- **可选**：
  - SkinsRestorer（15.9 或更新）：皮肤组件。离线服的皮肤只能靠它读取，没装时不显示皮肤组件；
  - OpenInv：查看**离线**玩家的背包，并让离线玩家的 PAPI 变量通过读取存档来解析；
  - Slimefun（官方版或汉化版）：背包里 Slimefun 背包的内容；
  - ItemsAdder / Oraxen / Nexo / CraftEngine 等：网页读取它们生成的资源包来画物品图标；
  - dynmap（地图组件）、Residence / XConomy（账号信息里显示领地数、余额）；
  - ajLeaderboards（排行榜组件）；
  - ViaVersion / ViaBackwards / ViaRewind（服务器概况里列出可以进入的客户端版本范围），ProtocolSupport、Geyser / floodgate（只列出名称）。
- “插件检测”组件（只有 OP / owner 可见）分两栏：左栏是服务器列表，右栏是选中服务器的**全部**插件：版本、是否启用、与网页的关系（网页必选 / 网页可选 / 与网页无关，按服务器在群组服里的角色判断），顶栏按关系筛选。右栏下方的“可选插件分析”按服务器的角色（代理 / 子服 / 独立服务器）列出这台服务器没装的可选插件和这台服务器上不可用的网页功能（只说它自己；组件不再因为某个插件没装而整个消失）。检查最新版本后组件自己刷新时保持原来的滚动位置。不是 OP 的子服显示“非 OP”，看不到插件。最新版本只在点“检查最新版本”（全部插件）或某个插件后面的“检查”时才查询；本项目的插件如果新版本只是跟着后台升了版本号、代码没变，显示“仅版本跟进”，不换也不缺功能。按 plugin.yml 的网址或名称到 SpigotMC / Modrinth / Hangar / GitHub 查（`plugins.check_latest`），结果会缓存。

登录与权限：

| 身份 | 怎么得到 | 能看到的组件 |
|---|---|---|
| 游客 | “以游客身份进入” | 服务器概况、排行榜（`leaderboards.guests`） |
| 玩家 | 游戏名 + 游戏内 AuthMe 密码 | + 账号信息（UUID、Matrix 绑定、在线状态、配置的 PAPI 变量）、皮肤、我的背包、数据导出、账号安全、自定义 CSS、用户反馈、地图、生日；“文件分享”标签页 |
| OP | 至少一台服务器 `ops.json` 里的玩家 | + 在线玩家、玩家背包、插件检测（**只有自己是 OP 的那几台服务器**）；排行榜改名、领地全部列表也只限自己是 OP 的服务器 |
| owner | owner 列表里的玩家，登录后在“会话管理”里**输入提权 token** | 所有服务器 + 全站管理 + 网站状态（会话、登录记录、证书）、管理员（不需要旧密码修改任何人的 AuthMe 密码）；没提权时和普通玩家 / OP 一样 |

- **OP 按服务器隔离（2.1.0）**：每台服务器的 OP 列表各自独立，OP 只能管理自己在其 OP 列表里的服务器的数据（背包、在线玩家、插件、领地、排行榜名称、生日礼物要执行命令的服务器）。权限每 5 分钟向每台服务器重新确认一次；请求不到的数据服务器端直接拒绝。OP 查看别人背包会记在敏感操作记录里。
- **owner 提权**：游戏名在 owner 列表里还不够，每次登录后要在“会话管理”组件里输入一次性 token 才有 owner 权限（放弃提权或退出登录后恢复）。token 只能在后台控制台获取：`owner token get`（10 分钟内有效，只能激活一个会话一次，到期自动从数据库删除）；`owner token list` 列出有效的 token。owner 列表用 `owner id list` / `owner id add <游戏名>` / `owner id remove <游戏名>` 管理（移除后该玩家已提权的会话立刻失去 owner 权限）。`config_MCwebsite.yml` 的 `owners` 只在第一次启动 2.1.0 时导入一次。
- **全站管理**（不属于某一台服务器的功能）由 `management` 决定谁可以管理，每项可以是 `owner`（只有已提权的 owner，默认）或 `op`（任一服务器的 OP 也可以）：`css` CSS 公共库审核、`skins` 服务器皮肤库、`share` 文件分享管理、`birthdays` 生日管理、`feedback` 用户反馈、`audit` 全部敏感操作记录、`jcoin` 代币管理、`social` 社交管理（频道协管、团队贡献库记录）。
- **会话管理** 组件（2.1.0，所有人默认放在首页，可以移走）：退出当前账号、这个账号在其它设备上的登录（逐个或全部退出）、owner 提权 / 放弃提权。
- **组件箱**（原“组件箱”，顶栏右上角按钮，点一下进入编辑，再点“保存并使用”）：
  - 顶栏的**标签页**（大类）由每个人自己新建、命名、排序、隐藏，例如 首页 / 仪表盘 / 个人游戏信息 / 账号安全 / 管理运维；“文件分享”固定在最后，也可以隐藏。
  - 把组件放进当前标签页：每个组件只能放在一个标签页里，放好后它就不在“未分配”列表里了，移除后才回来。
  - 页面是一行 10 格的正方形网格，只在拖动或改大小时显示网格线。拖动标题栏移动，拖动右下角改大小；编辑时组件照常显示真实内容，上面盖一层灰色蒙版（点不到组件），方便按实际内容判断尺寸；每个组件有自己的最小格数，宽度最多 10 格，高度不限。组件不会重叠，挤到的组件自动往下让。每个组件可以单独设置“组件与网格线之间留间隙”（全局开关在“自定义 CSS”组件里）。
  - 手机上组件按位置顺序排成一列。布局随账号同步，只属于自己，不会分享给别人；游客的只存在浏览器里。
  - 默认只有“首页”标签页，里面只有“服务器概况”。只有放进标签页、并且正在显示该标签页的组件才会加载，每个组件加载时都有进度条。
  - OP / owner 点组件标题栏的“依赖”，可以看到这个组件依赖哪些后台模块、需要至少一台 MC 服务器装有哪些插件（或者只依赖网页），以及可选的联动插件。
  - 外观（主题、全局间隙）在“自定义 CSS”组件里，退出登录和其它设备在“会话管理”组件里。
- **自定义 CSS** 组件：CSS 只对自己生效。
  - **我的 CSS 是 3 个槽位**：每个槽位可以编辑（弹窗里的编辑器）、下载、启用、请求上传、清空。启用中的槽位按钮变灰并显示“启用中”；启用空槽位就是网页默认外观。
  - **公共 CSS 库** 点按钮才在弹窗里打开（列表或平铺；平铺时简介过长会截断，按钮始终显示），每个“预览”按钮用那份 CSS 自己的样子显示，方便一眼找到喜欢的。
  - **可追溯信息**：CSS 开头的 `@mcweb-css { 名称: …; css-version: …; web: …; }` 一段（名称、css-version、web、modules、作者、日期等“键: 值;”）显示在槽位和公共库里；“下载示例 CSS”开头就有一份，填好了本站的版本。它看起来像代码（不会被当成可以随手删的注释），但 `@mcweb-css` 不是 CSS 规则，浏览器会整段跳过，不影响外观；值里不要写 `{ } ;`。旧的 `/* @mcweb-css … */` 注释写法仍然能读。
  - **检查**：编辑槽位时点“检查”，或在公共库点“信息”，按 CSS 里写的 `web` 版本和本站最新的网页比较：网页不认识的变量（写错或已删除，附“也许是 --accent”之类的提示）、引用了不存在的变量、网页上没有的类名 / id、浏览器不认识的属性或值、写法错误（括号不配对等），以及没有设置的变量（主题类 CSS；声明的版本之后新增的标为“新增”）。没写版本时按本站版本检查。从公共库加载的槽位在作者更新（审核通过）后会提示：更新（覆盖槽位）、忽略这次、不再提醒（每个槽位分别设置）。
  - 社交组件的气泡、警告色（拉黑按钮等）、红包颜色都有 CSS 变量（`--social-danger` 等），见示例 CSS 最后一段。
  - 编辑器类似记事本 / Notepad++：行号、CSS 语法着色、自动换行（不用左右滚动），底部显示行列号；配色来自 `--code-*` 变量。
  - “下载示例 CSS”：网页所有可以改的变量（基础颜色、输入框、阴影、背包、排行榜、生日、编辑区、社交……每个都有说明，浅色和深色两组）和元素（顶栏、按钮、弹窗、登录、各组件、社交组件），带说明。内置的跟随系统 / 浅色 / 深色三种外观也设置了全部变量；以后内置外观更新时，从它们加载的槽位同样会提示更新。
  - 变量的名称、浅色 / 深色值和说明都写在 `css/builtin.py` 的 `VARIABLES` 里；改了以后运行 `python tools/theme_css.py` 重新生成 `style.css` 和 `social.css` 开头的变量段（`--check` 只检查）。
  - **公共 CSS 库**不能直接编辑或使用：先“预览”，再“加载”到自己的某个槽位（覆盖原内容），在槽位里随意修改。库里内置 **跟随系统 / 浅色 / 深色** 三种外观（原来组件箱里的主题选项移到了这里）。
  - **请求上传**：把槽位里的 CSS 以不重复的名称、浅色 / 深色 / 其它分类上传；从自己上传的那一份加载来的槽位可以选择“更新”它。上传数量不限，但每人同时等待审核的最多 `customization.max_pending_per_player` 份（默认 5，OP / owner 不限）。**信息**：所有人都能看版本和检查结果；作者和 OP / owner 还能在这里修改名称、分类、简介，**下载** CSS（以及等待审核的新版本），并**上传新版本**（从自己的槽位或电脑上的 .css 文件；玩家的新版本要审核，通过前大家用的仍是原来的内容，通过后从它加载的槽位会收到更新提示）。作者和 OP / owner 可以删除；删除后已经加载到槽位里的副本不受影响。
  - **审核**（`customization.review`，默认开启）：玩家上传的 CSS 要 OP / owner 点“通过”才进入公共库，审核前只有作者和 OP 能看到、加载；更新已上架的 CSS 也要审核，通过前大家看到的仍是原来的内容（可以“预览更新”）。
  - “组件与网格线之间留出间隙”的全局开关也在这个组件里。
  - 从旧版升级时，原来的“我自己的 CSS”放进槽位 1，正在用的公共 CSS 复制到下一个槽位，原来选的浅色 / 深色主题也一起放进去，网页外观不变。
- 所有弹窗的标题栏和筛选固定在上方，上传、保存等按钮固定在下方，只有中间内容滚动（例如皮肤库）。
- **服务器概况**：装了 ViaVersion（以及 ViaBackwards / ViaRewind）的服务器，版本一栏同时显示原始版本和可以进入的客户端版本范围（例如 `1.21.1`，`兼容 1.7.2-1.7.5 – 26.3`），鼠标悬停显示跨版本插件和版本。
- **生日** 组件（`birthdays.enabled`）：玩家设置自己的生日（月、日，绑定游戏名），**每人只能设置一次**，要修改请联系 OP / owner；可以选择是否公开；组件里列出未来 `birthdays.upcoming_days` 天内（默认 30）过生日的公开玩家。生日当天：打开网页时顶部出现祝福横幅和彩纸、烟花特效（每天一次，组件里可以“再放一次”）；进入任意一台服务器时收到标题和聊天祝福、粒子和音效（每台服务器每天一次，`birthdays.greet_in_game`），并向这台服务器的所有在线玩家广播（`birthdays.announce`）。文字可以在 `birthdays` 里修改（`{player}`、`&` 颜色代码）。2 月 29 日的生日在平年 2 月 28 日庆祝。需要 2.0.0-alpha.1 或更新的插件。
- 装了 module_social 时，生日在“个人主页”的编辑里设置，谁能看到在“隐私设置”里选（所有人 / 我关注的人 / 好友 / 仅自己）；“生日”组件列出最近过生日的人。
- “生日”组件同时列出过去 `birthdays.past_days` 天（默认 5，显示“昨天”“N 天前”）和未来 `birthdays.upcoming_days` 天的生日。
- **生日管理** 组件（`management.birthdays`）：列出所有人的生日（“距离生日”一栏和“生日”组件一样，过去 `birthdays.past_days` 天内的显示“N 天前”），修改、清除（清除后玩家可以重新设置一次）或替玩家设置。
  - **生日礼物**：玩家生日当天在选定的服务器上线时，由控制台依次执行一组命令（每台服务器每天一次；不选服务器 = 全部）。写法和 mcfunction 相似但有区别：每行一条命令（开头的 / 可写可不写），`#` 开头是注释，`wait 秒数` 表示等几秒再执行后面的命令（合计最多 600 秒），`{player}` `{server}` `{date}` 会被替换。“放入示例”提供原版标题、聊天栏全服公告、粒子、烟花、PlayerParticles 联动和送蛋糕的写法；“试发”立即为一名在线玩家执行一次。
  - 礼物以控制台身份执行命令，`birthdays.gift_role` 决定谁可以编辑（`op` 或只有 `owner`），每次修改和试发都记在敏感操作记录里。
- **用户反馈** 组件：显示后台外壳、各模块和各服务器插件的版本（“复制版本信息”），“前往反馈”打开本仓库的 issue 模板（反馈类型 / 版本 / 问题描述 / 期望效果）。OP / owner 打开网页时会显示新的 issue（`feedback.check_minutes`），有新反馈时所在标签页会出现红点。“查看关系”打开关系图，分三页（MCwebsite 2.11.0-beta.11+）：**后台模组**、**代理和插件**、**子服和插件**；插件页按服务器画插件之间的 depend（实线）和 softdepend（虚线），默认只画有依赖关系的插件，只显示你是 OP 的服务器。后台模组页：箭头从模块指向它需要的模块（实线必需、虚线可选联动、红色点线替代），没有安装或已卸载、但 GitHub 上有发布的模块显示为灰色半透明；点一个模块列出它需要什么、被谁需要，已安装的版本不够时标红。关系写在每个模块的 `module.yml`（`requires` / `optional` / `replaces`，外壳 2.12.0-beta.9+）。
- **地图** 组件：把 dynmap 网页嵌在组件里，可以拖动、缩放、切换世界，并列出 dynmap 联动插件。地图上方列出所有服务器，点击切换到那台服务器的地图。服务器装了 Residence 时，地图下方固定一栏列出你在这台服务器能看到的**领地**（自己的和自己是成员的；OP / owner 看到全部）：领地名、领地主、成员（只列前两个，悬停展开全部）、我的权限；点“传送”，地图按领地的维度、位置和大小定位过去并选合适的缩放（只移动网页地图，不会在游戏里传送）。需要 2.0.0-alpha.3 或更新的插件（已在 Residence 5.1.7.7 和 6.0.4.2 上测试）。dynmap 页面经本网页转发，所以 HTTPS 页面里也能显示 http 的 dynmap，dynmap 端口也不必公开；它在沙箱里运行，碰不到本站的登录和接口。地址：`dynmap.url`，留空时使用插件报告的 dynmap 端口和 MC 服务器连接后台时的 IP。
- 连续输错密码会按 IP 和账号限制（默认 15 分钟内 10 次 / 5 次）。密码只用于让插件调用 AuthMe 校验，后台不保存、不写日志；但它会经过后台和 MC 服之间的 WebSocket，两者不在同一台机器时请让 `bridge.url` 走 `wss://` 或内网 / VPN。插件 `website.enabled: false` 可以拒绝全部网页请求。
- 网页文件在 `DataAndConfig/data_MCwebsite/web/`，可以直接修改；模块更新时只替换你没改过的文件。

**皮肤**（需要 SkinsRestorer）：

- 3D 模型显示，加载 3D 引擎和皮肤时有进度条；右上角 ⚙ 可以设置背景颜色和亮度、光照方向 / 角度 / 强度、是否显示外轮廓（外层）、手臂模型（跟随副本 / 经典 / 纤细）、动作（站立 / 呼吸 / 行走 / 奔跑 / 潜行 / 坐下 / 躺下 / 挥手 / 鞘翅飞行）和动作速度、自动旋转及方向和速度。设置随账号同步。
- “副本库”和“皮肤库”都是弹窗。
- 皮肤库按卡片平铺（正面全身图），窄屏自动减少列数；已经在自己副本库里的皮肤，“存到副本库”按钮变灰（显示“已在副本库”）。
- 第一次打开时，把 SkinsRestorer 当前给你的皮肤保存为第一个副本。之后可以上传 64×64 PNG 皮肤建立多个副本（默认最多 10 个，`skins.max_copies`），改名、切换手臂模型、下载、删除。
- **应用到服务器**：在副本库里选择要用这个皮肤的服务器（一台、几台或全部）。第一次应用时插件通过 SkinsRestorer 调用 MineSkin 生成 Mojang 签名，签名会和副本一起保存，之后应用到其他服务器时不再调用 MineSkin。在线时立即刷新，离线时下次进服生效。
- **皮肤库**（1.5 起保存在后台的 website.db，`skins.server_library`）：所有玩家都能浏览、搜索、按名称或上传时间排序、预览、下载，或“存到副本库”。玩家可以上传 PNG 文件或自己的副本（名称 2–32 个字符，名称和内容都不能与已有的重复；每人最多 `skins.library_per_player` 个，默认 20）。**玩家只能申请删除**自己上传的皮肤，由 OP / owner 批准或驳回；OP / owner 可以直接删除任何皮肤。
- 皮肤库第一次启动时会自动导入：通过认证服的 AuthMe 列出所有注册玩家，读取皮肤服 SkinsRestorer 里为每个人保存的皮肤（只用已保存的离线数据，不查询 Mojang），存进皮肤库，同时作为还没有副本的玩家的第一个副本。OP / owner 可以在皮肤库里点“从游戏服务器导入”重新导入，重复的会跳过。

**背包**：

- “我的背包”显示背包、盔甲、副手、快捷栏和末影箱，悬停查看名称、附魔（游戏里隐藏的附魔会标出来）、药水效果、耐久、描述。附魔物品、附魔书、带附魔光效组件的物品有光效；药水按效果显示颜色；**头颅**显示它自己的皮肤。在线玩家直接读取，离线玩家需要 OpenInv（不会让玩家上线，也不会触发上线事件）。
- 点**潜影盒**（带颜色）、**收纳袋**或 **Slimefun 背包**（官方版和汉化版都支持，离线玩家也可以）查看里面的物品，弹窗里同样可以悬停查看物品信息。
- 右上角“尺寸”和游戏里的界面尺寸一样：1 / 2 / 3 / 4（一格 18 / 36 / 54 / 72 像素），“自动”= 2、窄屏自动缩小。选择保存在浏览器里。
- 物品图标 = 原版材质 + 资源包：第一次查看时后台从 Mojang 下载与服务器版本一致的客户端（约 30 MB，只保留物品 / 方块的材质、模型和中文名称）。资源包按顺序叠加：`server.properties` 的 `resource-pack`（或 `inventory.resource_pack_url`），再叠加插件生成的资源包——ItemsAdder、Oraxen、Nexo、CraftEngine、ModelEngine 的输出文件会自动找到，其它的写在插件配置 `website.resource-packs` 里（`inventory.server_packs` 控制是否读取）。资源包里的同名文件优先，`CustomModelData` / `item_model` 自定义物品会显示资源包里的样子。只修改部分物品的资源包（例如 Nyaawork 家具包）也能用：资源包里任何目录下的模型和材质都会读取（如 `textures/nw/`、`models/custom/`）；`pack.mcmeta` 的覆盖层（overlays）按服务器版本对应的资源包格式启用（1.21.4+ 用物品定义，旧版本用 CustomModelData 覆盖）；由多个方块元素组成的 3D 模型按游戏物品栏里的角度画出；资源包没改到的物品继续用原版材质。带动画的材质（`.png.mcmeta`，例如 Nyaawork 吊扇的扇叶）显示为动图；旗帜按底色和每层图案画出，点开可以看配方（工作台 + 每层一步织布机）；头颅画成完整的立方体（含外层）；附魔光效沿物品轮廓流动，附魔书和带效果的药水也有光效。由插件推送、`server.properties` 里没有的资源包，可以把下载地址写进 `inventory.extra_resource_packs`（没有 SHA-1 的网址每天重新下载一次）。下载都走后台的线路检测。

**离线玩家的数据**：插件查找玩家的方式与 `/papi parse <玩家名>` 和 ParseOther 扩展完全相同（在线玩家，否则 `Bukkit.getOfflinePlayer(玩家名)`），所以网页显示的 UUID 与 `/papi parse <玩家名> %player_uuid%` 一致；即使 playerdata 里同一个名字有多个 UUID 的存档（换过正版 / 离线模式、接入群组服、导入旧存档），也不会取错。离线玩家的 PAPI 变量按离线玩家解析，结果与 `/papi parse` 相同；只认在线玩家的扩展再用 OpenInv 读取存档试一次，仍解析不了就显示原文。后台**不保存**玩家离线前的旧值（1.3.0 及以前的缓存表会在启动时删除）。皮肤组件会显示 SkinsRestorer 当前的皮肤名（`skins.name_placeholder`，默认 `%skinsrestorer_skin_name%`；旧版 SkinsRestorer 用 `%skinsrestorer_getSkinName%`，也可以写 ParseOther 的 `%parseother_unsafe_{player_name}_{skinsrestorer_skin_name}%`）。

**排行榜**（`leaderboards.enabled`；2.8.0 起不再必须装 ajLeaderboards）：

- 顶栏是“网页排行”和每台服务器的标签（记住上次选的；没有排行的服务器变灰），下面一行左边是周期（总榜 / 本小时 / 今天 / 本周 / 本月 / 今年，放不下时横向滚动），竖线右边是“设置排行榜查看”和“刷新”。
- 排行来源：**网页排行**（其它模块提供，例如 jcoin 的代币排行：管理员也列出，但显示为灰色的“不参与”，不占名次）、各服务器 **ajLeaderboards** 已经创建的排行榜（`/ajlb add <变量>`）、**Parkour**（A5H73Y）每条赛道的最好成绩（不需要 ajLeaderboards，不分周期）。代理上不能装 ajLeaderboards，所以没有代理排行。
- 每个排行榜显示前 10 名（`leaderboards.top`，最多 20）和**我的名次、数值**；点“详细”在弹窗里翻看完整榜单（每页 10 名，一直到最后一名）。完整榜单和跑酷排行需要 2.8.0 或更新的插件。
- 排行榜的名称按这个顺序决定：OP / owner 在网页上点排行榜右上角“改名”起的名字（保存在 website.db，留空恢复自动名称）> `leaderboards.names` 里写的 > 常见变量的中文名（击杀、死亡、在线时长、余额、等级等）> ajLeaderboards 里的原名（`/ajlb add` 时的变量名，ajLeaderboards 自己没有“显示名称”设置）。`leaderboards.hidden` 里的排行榜不在网页上显示。
- 每个排行榜卡片一样宽，至少能完整放下 16 个字符的玩家名和数值；组件太窄时可以左右滚动。
- **多服运算排行榜（MCwebsite 2.10.0）**：顶栏“多服运算”标签。用公式把几台服务器 ajLeaderboards 排行榜的分数算成一个新排行，例如
  `total = [survival:statistic_time_played] + [skyblock:statistic_time_played]`、`2 ^ level / time`。
  - 写法：每行一个算式，可以 `名字 = 算式` 先起名，最后一行是结果；`[服务器ID:排行榜名]` 是这个玩家在那台服务器那个排行榜上的分数（没上榜算 0）；`+ - * / ^`、`n!`、括号，函数 `sqrt abs min max floor ceil round log ln exp`，常量 `pi e`；可以是负数，可以设置保留 0–6 位小数。算不出结果的玩家（例如除以 0）不上榜。
  - 显示格式（MCwebsite 2.11.0-beta.2）：“检查并预运算”会用每个排行榜的前 100 名先算一遍，并列出每台服务器自己怎么显示分数；可以选“和某台服务器一样”，例如在线时长显示成“3天 2小时”或“3d 2h”（支持周 / 天 / 时 / 分 / 秒，中英德日的单位名和 `h:mm:ss`，也认得分数是秒、tick 还是毫秒）。新建时第一次点“保存”会先预运算。
  - 各服务器的插件读取本服 ajLeaderboards 的整张排行榜（包括离线玩家，MCwebsite 2.11.0-beta.2 起每次 100 行，避免超过后台 64 KB 的单条消息上限），网页按游戏名合并玩家、算出每个人的结果、自己排序得出前几名和“我的名次”，不取某台服务器的前几名，也不往服务器写任何东西。参与的每台服务器都要装 ajLeaderboards、有对应排行榜，而且重置时间（时区、每周第一天）一致；周期跟着组件选的周期。
  - 结果超过 `leaderboards.combo_refresh_seconds`（默认 300 秒）后，有人查看（或代币任务检测）时在后台重新运算，期间显示上次的结果和进度条（读取数据源 x / y、已运算 x / y 人）。读不到的服务器沿用上次读到的数据并标注。
  - 新建、修改、删除：owner，或在公式用到的**每一台**服务器上都是 OP 的人（修改时新旧公式都算）。名称不能重复，也不能只是数字（代币任务里的数字表示编号）。所有能看排行榜的人都能看结果；“向玩家公开计算方式”打开时也能看公式，其中 `[服务器ID:排行榜名]` 只对那台服务器的 OP 原样显示，其他人看到“服务器名·排行榜名称”。
  - 代币任务条件 `combo 编号或名称 [周期] 比较符 值`（jcoin 1.6.0），例如 `combo 3 weekly >= 100`。
- 游客也能看（看不到自己的名次），`leaderboards.guests: false` 时只有登录的玩家能看。结果缓存 `leaderboards.cache_seconds` 秒（默认 30），“刷新”按钮立即重新读取。
- 插件直接读取 ajLeaderboards 的数据库（不在服务器主线程），不需要 Vault。

**HTTPS 证书**：owner 可以在“网站状态”组件里点“修改证书设置”，在网页上切换证书方式（自签名 / 证书文件 / Cloudflare Origin CA），修改域名、Cloudflare API 令牌、有效期等，每种方式都有操作说明（Cloudflare 令牌权限、SSL 模式、Cloudflare 支持的端口）。保存时先拿到新证书并检查能否使用，成功后才改写 `config_MCwebsite.yml` 的 `https` 部分（保留注释，原文件备份到 `config-backups`），新连接立即使用新证书，不需要重启。令牌保存在 `data_MCwebsite/certs/cloudflare-token.txt`，网页上不会再显示。续期命令 `https.renew.command` 会执行系统命令，只能在配置文件里设置。

**语言**：顶栏右侧的 🌐 切换网页语言（游客和登录页也可以）：简体中文、English、繁體中文（台灣）、日本語、Deutsch。翻译文件在后台根目录的 `lang/` 里（键是网页上的中文原文，`{0}` 代表数值），缺少的条目按 `_meta.fallback` 补（日语、德语 → 英语），再缺显示中文；玩家自己输入的内容（聊天、主页、名字、CSS 等）不翻译。自己改翻译或加语言请写在 `DataAndConfig/lang/<语言代码>.json`（只写要改的条目，更新外壳不会覆盖），见 `lang/README.md`。

**长记录**（最近登录、敏感操作记录、我的敏感操作、收支记录、完成历史）只显示最近 10 条，“查看更多”在弹窗里翻页（每页 10–100 条，可以跳页）。

**排行榜** 组件只显示自己关注的排行榜：点“设置排行榜查看”，左边是全部排行榜（一级：网页排行 / 每台服务器；二级：各个排行榜），右边是我关注的，按服务器分组、组内调整顺序；顶栏选哪个标签就显示哪一组。随账号同步（游客保存在浏览器里）。没装 ajLeaderboards / Parkour 之类的运维提示只有那台服务器的 OP 看得到。

**记住的选择（2.8.0）**：地图、我的背包、玩家背包、排行榜的服务器标签，公共频道的互通组，未读标注开关，都随账号记住（游客记在浏览器里）。背包组件列出全部服务器，没装 OpenInv 的变灰、不能选（为什么变灰只告诉那台服务器的 OP）。地图组件在没有服务器装 dynmap 时也显示，只对 OP 用红字说明原因。

**服务器性能历史（MCwebsite 2.10.0，OP 组件）**：顶栏是服务器标签（自己没有 OP 的服务器灰色、不能点），左边是查询列表：TPS、MSPT、CPU（服务端进程 / 整台机器）、内存、实体数、已加载区块、在线人数、延迟、存储（磁盘已用 / 总量、世界文件夹大小）；右边是曲线图（1 小时 / 6 小时 / 24 小时 / 7 天 / 30 天，鼠标移上去看每个点的数值）。网页每 `performance.interval_seconds`（默认 60 秒）向每台服务器取一次，保留 `performance.keep_days`（默认 30 天）。延迟不需要填地址，有三种：玩家自己的延迟（服务器看到的平均 / 最高 ping）、后台 ↔ 插件的往返时间、群组服里代理到这台子服的 ping。需要 2.11.0 或更新的插件。图表颜色可以在自定义 CSS 里改（`--chart-1`～`--chart-4`、`--chart-grid`、`--chart-bg`）。

**其他功能（MCwebsite 2.11.0）**：已提权的 owner 在组件里添加按钮（名称、局域网 IP、端口、http / https、路径、谁可以使用），玩家点按钮在新标签页打开局域网里的面板（UPS 面板等），网页后台替浏览器访问。网址里只有随机名称和本次登录专用的钥匙，看不到 IP 和端口；只能填局域网地址；https 面板的自签名证书不检查。默认隔离运行（面板的脚本碰不到本网站的登录，但需要登录的面板可能用不了），可以按按钮关闭隔离。详见 [docs/lan-panels.md](docs/lan-panels.md)。

**组件标签（2.8.0）**：组件右上角的标签说明谁能看、里面有没有更高权限的功能：普通玩家组件不显示；“含OP功能”（如排行榜改名、反馈列表）、“含Owner功能”（如会话管理里的提权）、“仅OP可见”、“仅OP可见-含Owner功能”、“仅Owner可见”。

**反向代理**（Caddy、nginx、Cloudflare 橙云等）：一般不用改设置。请求来自本机或 Cloudflare 时，网页认代理转发来的域名（Host / X-Forwarded-Host），所以不需要填 `server.public_url`；访客 IP 从 X-Forwarded-For 里从右往左跳过受信任的代理取得，请求确实经过 Cloudflare 时取 `CF-Connecting-IP`，敏感操作记录和登录失败限制里记的都是玩家的真实 IP。代理不在本机（另一台机器、Docker）时，把它的 IP 填进 `server.trusted_proxies`。被拒绝时网页和后台日志都会写明浏览器的地址和网页接受的地址。

**登录保护**（MCwebsite 2.11.0-beta.11+）：同一账号或同一 IP 失败 `login.captcha_after_failures` 次（默认 5）后，下次登录要输入验证码（网页自己画的图片，不用第三方服务）；别人对你的游戏名乱输密码，你只是多输一次验证码，不会被锁住。硬上限按 IP（`max_failures_per_ip`，默认 30）和“账号 + IP”（`max_failures_per_account`，默认 10）计算。登录页提示在别人的电脑上用无痕模式（Ctrl+Shift+N）。来自很多 IP 的大流量攻击（DDoS）要靠 Cloudflare 等前置防护。2.11.0-beta.12+：同一 IP 把网页验证码答错 `login.external_captcha.after_failures` 次（默认 10）后，改用 Cloudflare Turnstile 或 Google reCAPTCHA（`login.external_captcha.provider`，默认 `none` 不启用；在 Cloudflare 或 Google 的控制台为网站域名申请 site_key / secret_key 填进去；reCAPTCHA 经 www.recaptcha.net 加载，国内也能打开）。

**多服务器（BungeeCord 等群组服）**：登录和 OP 判断只用一台**认证服务器**（`minecraft.server_id`，一般是装 AuthMe 的登录服）；账号信息里的变量、背包、数据导出从**数据服务器**读取（`minecraft.data_servers`，留空 = 所有已连接的服务器），网页上按服务器分栏或用下拉框切换。各子服可以装不同的联动插件（如只在生存服装 XConomy），某个插件只要有一台服务器装了，对应组件就会显示。皮肤用 `skins.server_id`（留空：认证服，没装 SkinsRestorer 就用第一台装了的）。

**网页注册**（2.3.0，`login.allow_register`，默认开启；认证服要装 2.3.0+ 插件）：

- 登录页的“还没有游戏账号？注册新账号”。先看一遍 /reg、/login、/changepassword 的说明，再答对三道命令小测验（选错会马上提示），才能填写游戏名、密码和确认密码。
- 规则与游戏内 /register 完全一致，直接读取认证服的 `plugins/AuthMe/config.yml`：是否开放注册、游戏名长度和允许的字符、AllowedRestrictedUser、`maxRegPerIp`（按访客的真实 IP，本机 / 内网 IP 不计数，和 AuthMe 一样）、国家保护、密码长度与 AuthMe 的密码规则；账号由插件通过 AuthMe 写入它自己的数据库（SQLite / MySQL 都可以），用 AuthMe 的加密方式。
- 注册成功后提醒“务必牢记密码”并回到登录页（游戏名已填好）。同一 IP 每小时最多尝试 10 次；成功和被拒绝的注册都记在敏感操作记录里。

**账号安全与敏感操作记录**：

- 玩家在“账号安全”里用旧密码修改自己的 AuthMe 密码；“管理员”组件（2.5.0 起是 **owner 组件**，只有已提权的 owner 能用）不需要旧密码，直接修改任何人的密码。新密码要符合 AuthMe 自己的规则（长度、常见密码、字符），由认证服的插件调用 AuthMe 修改。改完后该账号在其他设备上的网页登录会失效。
- 敏感操作：修改密码（成功和失败都记）、OP 查看他人背包、创建 / 下载 / 删除数据包、上传 / 修改 / 删除分享文件和标签、删除记录本身。玩家只能看到与自己相关的记录（自己做的或针对自己的）；OP / owner 在“管理员”组件看全部；**只有 owner 能删除**，删除本身也会留下一条记录。

**数据导出**：

- 玩家选择要导出的内容（各服的账号信息与 Matrix 绑定、PAPI 变量、背包与末影箱、存档文件 `playerdata/<uuid>.dat` / 统计 / 进度，皮肤库，网页设置与记录）和格式（JSON 始终包含，可选 CSV 表格、TXT 说明），后台排队生成；页面上有任务列表和进度条，关掉网页任务也会继续。
- 每人同时只能有 1 个任务；每次完成后冷却 `export.cooldown_minutes`（默认 10 分钟）。全站同时进行的任务数 `export.max_parallel`（默认 1），向游戏服请求之间间隔 `step_delay_ms`，大文件按 32 KB 分段读取，负载可控。
- 压缩包用 **AES-256** 加密，密码二选一：玩家的 AuthMe 密码（当场校验，只在内存里保存到打包完成），或网站生成、只显示一次的 16 位密码。请用 7-Zip / WinRAR / Bandizip 打开（Windows 资源管理器自带的解压不支持 AES）。
- 包里的 `说明.txt` 和 `MANIFEST.json` 写明每个文件的来源（哪台服务器、插件的哪个请求或网站的哪张表、采集时间、SHA-256）。
- 数据包放在 `DataAndConfig/data_MCwebsite/exports/`，可以随时重新下载，默认 `export.keep_hours: 6` 小时后自动删除。
- **解析导出包**：上传自己的数据包并输入解压密码，网页把里面的文件按目录显示成树：`.dat` 等 NBT 存档解码成可展开的树状图（常见字段带中文说明，如 生命值、经验等级、背包），JSON 同样显示为树，CSV 显示为表格，文本和图片直接显示。不需要另外安装软件；上传的文件解析完立即删除（单个数据包最大 256 MB）。

**文件分享**（最后一个标签页“文件分享”）：

- OP / owner 上传文件：标题默认取文件名，**描述必填**，内部版本号可选，选择或新建标签。登录玩家可以浏览和下载（游客默认不行，`share.allow_guest_download`）。
- 标签名全站唯一，可以有上下级，写成 `客户端/电脑/java/PCL`；文件按标签路径存放在 `DataAndConfig/data_MCwebsite/web/share/客户端/电脑/java/PCL/`，可以直接在服务器上查看。
- 支持搜索（标题、描述、文件名、版本、标签）、点标签查看（含下级标签）、按上传者筛选、按后缀分类、按上传时间 / 大小 / 名称 / 下载次数排序、列表或平铺显示；下载支持断点续传。单个文件上限 `share.max_upload_mb`（默认 1024 MB）。
- **置顶**：OP / owner 可以把文件置顶，置顶的文件在“全部文件”和它所在的每一级标签里都排在最前面（不管按什么排序；最近置顶的在前），带“📌 置顶”标记。
- **SHA-256**（2.3.0）：上传时自动计算，每个文件都显示（点一下复制）；“校验文件的 SHA-256”可以在浏览器里直接算本地文件（≤ 1 GB，不上传），也列出 Windows（certutil / Get-FileHash）、macOS（shasum）、Linux（sha256sum）的命令。页面上鼓励玩家下载后互相分享，用 SHA-256 确认拿到的文件和服务器上的一模一样。
- **下载收费与限速**（2.3.0，需要 module_jcoin 才收费）：管理文件分享的人在“价格与限速”里设置每 MB 多少代币（按大小向上取整，0 = 免费）和限速起点：文件超过 X MB 的部分按 Y MB/s 传输（每人同时最多 2 个限速下载）。付款后 24 小时内再次下载、断点续传不再扣费；管理文件分享的人下载免费且不限速。
- **标签重命名**：OP / owner 点开一个标签后可以“重命名此标签”，标签下的文件和下级标签都保留，`share/` 里对应的文件夹一起改名（和在资源管理器里给文件夹改名一样）。删除标签仍然要求标签是空的。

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

#### 群组服统一配置（插件 config.yml + 后端 config_MCserver.yml）

插件 `bridge.settings-source`：

- `plugin`（默认）：只用本服的 config.yml，和以前一样。
- `backend`：后台 `config_MCserver.yml` 的 `plugin_settings` 里写了的项覆盖本服 config.yml 的同名项，没写的仍用本服配置。先应用 `global`，再应用 `servers.<服务器 ID>`。

```yaml
# 后端 config_MCserver.yml
plugin_settings:
  global:
    message-format:
      chat: "{avatar}[{server}]<{player}> {message}"
  servers:
    lobby:            # 登录服不转发聊天
      events:
        player-chat: false
```

可以由后台下发的段：`events`、`inbound`、`relay`、`message-format`、`placeholderapi`、`formatting`、`rooms`、`binding`（只限提示文字）；连接地址、token、registration、website、看门狗始终只读插件自己的 config.yml。设置在每次连接后台时下发，插件控制台会提示“已应用后台下发的桥接设置（N 项）”；`/matrixbridge reload` 后重新下发。

#### 绑定与 Matrix 账号申请（插件 config.yml）

- `binding.placeholder-unbound` / `placeholder-loading`：`%matrixbridge_bind_id…%` 在未绑定 / 查询中时显示的文字。
- **未绑定玩家的桥接范围由后台决定**（`config_MCserver.yml` 的 `unbound_players`，默认都是 `false`）：`send_chat` 控制未绑定玩家的聊天（含游戏内 `#game` 等命令）是否转发到 Matrix 和其他服务器；`receive_messages` 控制他们能否在游戏里看到 Matrix 和跨服消息。后台直接按绑定数据过滤，并在握手后把设置告诉插件；插件 `binding.unbound-chat-hint-enabled`（2.10.0，新装默认 `false`；从旧版升级时原来的提示文字不为空就是 `true`）决定未绑定玩家第一次聊天时是否收到提示，`binding.unbound-chat-hint` 是提示文字。Matrix 那边，未绑定的人在房间说话时机器人提醒他绑定，后台 `config_MCserver.yml` 的 `binding.unbound_reminder: false` 可关掉；`matrix.ignored_users` 里的账号（例如房间里的其他机器人）不会被提醒，它们的消息也不转发到游戏（即使已绑定），但 `#list`、`#bind` 等命令照常响应。`send_join_quit`、`send_death`、`send_advancement` 分别控制未绑定玩家的上线 / 下线、死亡、进度消息是否发到 Matrix（默认也都不发）。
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
- 分别测量“直连”和每个代理到 **Matrix 服务器、GitHub、Cloudflare** 三个目标的 HTTP 往返延迟（`probe_targets` 可修改）。ICMP ping 无法经过代理，所以测的是机器人实际访问的耗时。
- 选线规则：Matrix 必须能连通；**优先选三个目标都能连通的线路**，其次选平均延迟最低的。同样能连通全部目标时，新线路要快 50 毫秒以上才切换（`switch_margin_ms`），避免来回跳。当前线路不可用或连通的目标变少时立即换。
- 检查更新、下载模块、下载原版材质、申请证书等也走选出的线路；某条线路被 GitHub 限流（HTTP 403 / 429，通常是该出口 IP 的匿名访问次数用完）时自动换下一条线路重试。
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
- 访问 GitHub 和下面的 Mojang 皮肤接口都走“自动选择线路”选中的线路，网络失败或被 GitHub 限流（403 / 429）时依次尝试其他线路。

#### 自动更新（后端）

1. 控制台输入 `update check`：显示最新版本、更新包大小和发布说明链接，以及各服务器的插件版本。
2. 输入 `update confirm`：
   - 从 GitHub 下载后端 zip，按 GitHub 提供的 SHA-256 校验，并核对包内版本号；
   - 被替换的旧文件备份到 `.update/backup-<旧版本>-<时间>/`；
   - **不会动** `DataAndConfig/`、`config.yml`、`data/`、`.venv/` 和 `module/`（模块用 `module update` 单独更新）；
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
| `module check` / `module update <模块名>\|all` / `module install <模块名>` | 检查 / 更新 / 安装模块（完成后自动 reload） |
| `migrate dataandconfig [confirm]` | 把旧版 `config.yml` + `data/` 拆分到 `DataAndConfig/` |
| `vpnlist` / `vpnlist scan` | 所有线路及延迟 / 立即重新检测 |
| `update check` | 检查新版本，并列出各服务器插件版本 |
| `update confirm` | 下载并安装最新后台外壳，然后自动重启（不改动 `module/`） |
| `help` | 命令列表（含模块注册的控制台命令） |
| `website` / `website renew` | （module_MCwebsite）网页状态 / 立即续期 HTTPS 证书 |
| `owner token get` / `owner token list` | （module_MCwebsite）生成一次性 owner 提权 token（10 分钟有效）/ 列出有效的 token |
| `owner id list` / `owner id add <游戏名>` / `owner id remove <游戏名>` | （module_MCwebsite）owner 列表 |
| `social` | （module_social）游戏互通的服务器、团队数、公共频道人数 |
| `server list` | （module_MCserver）已登记的服务器：名称、互通组、在线 / 离线 / 代理、上次连接 |
| `server create <id> <名称> <互通组> [token]` | （module_MCserver）登记服务器。互通组必填，写在 token 前面，与插件的 `bridge.relay-group` 相同（通常是 `main`）；不填 token 则随机生成并只显示一次。名称含空格时加引号 |
| `server modify <id> name <新名称>` | （module_MCserver）改显示名称（插件的 server-name 不再覆盖它）；写 `-` 恢复为插件报的名称 |
| `server modify <id> token [新token]` | （module_MCserver）更换 token，不填则随机生成；旧 token 立即失效，当前连接断开 |
| `server modify <id> group <互通组>` | （module_MCserver）改互通组；与后台互通组不同的服务器只与同组互通，不转发到 Matrix 房间 |
| `server group` / `server group <互通组> <名称>` | （module_MCserver）列出互通组；修改互通组的显示名称（网页公共频道等），`-` 恢复为互通组本身 |
| `server remove <id> confirm` | （module_MCserver）删除登记（不带 confirm 只显示提示）；玩家绑定和历史记录保留 |

> `reload` 与 `stop` 后重新启动的区别：`reload` 在同一进程内重建机器人（Matrix 会话、模块、监听端口），不会重新安装依赖、不会替换启动脚本；更新了后端本体（`app/`）时仍需重启。

后端管理工具：`python -m app.admin <add-server｜set-token｜list-servers｜set-enabled｜add-admin｜remove-admin｜list-admins>`，加 `-h` 查看参数（后台不运行时也能用；运行时直接用上面的 `server` 控制台命令更方便）。

---

## 从源码构建

```bash
./gradlew clean test shadowJar          # 插件 → build/libs/matrix-chat-bridge-<版本>.jar
cd backend && python -m unittest discover -s tests   # 后端测试（模块直接从 modules_src/ 加载）
python tools/build_modules.py           # 把 modules_src/<名字>/ 打包成 module/module_<名字>.zip（时间戳固定，内容不变则 zip 不变）
python tools/module_release_plan.py     # 与 GitHub 上各模块最新发布的 SHA-256 对比，列出需要发布的模块
```

发布约定：外壳与插件用标签 `v<版本>`；模块用标签 `module-<模块名>-v<版本>`，附件 `module_<模块名>.zip`，发布说明里写一行 `通过测试的最早外壳版本：<版本>`（`module check` 读取它），并包含单词 `bridgemodule`（模块发布页 `releases?q=bridgemodule` 靠它筛选）。外壳发布说明里链接模块发布页时把这个词写成 `bridge%6Dodule`，避免外壳发布自己也被搜出来。

插件的通用代码按 Spigot API 编译，Paper 专用代码在 `src/paper/` 中，运行时检测到 Paper（及其分支）才加载。

### 代码结构

1.3 起各部分都按功能分目录，同一类功能放在同一个目录里，每个包的 `__init__.py`（Java 为包内的类注释）列出了目录下各文件的作用：

```text
backend/app/                  后台外壳
  config/ console/ core/ database/ matrix/ modules/ network/ updates/ util/
  modapi.py                   模块开发接口（唯一的公开接口）
  formatting.py mentions.py schedule.py selfupdate.py admin.py   兼容 1.0–1.2 模块的旧导入路径
backend/modules_src/MCserver/module_mcserver/
  core/ connection/ bridge/ binding/ guard/ commands/ avatars/
backend/modules_src/MCwebsite/module_mcwebsite/
  core/ auth/ servers/ widgets/(含 layout.py 网格布局) settings/ css/ skins/ inventory/icons/
  plugins/ map/ feedback/ export/ share/ audit/ https/ config/ bundled/
  web/assets/js/  main.js dashboard.js(标签页与网格) design.js(组件箱) layout.js widgets/
src/main/java/dev/serverchatbot/matrixbridge/   插件
  command/ event/ bridge/ config/ net/ protocol/ format/ placeholder/ platform/
  bind/ register/ skin/ web/{auth,player,inventory,skin,files,plugins,pack}/
  （net/ protocol/ format/ web/skin/SkinsRestorerSkins 不依赖 Bukkit，代理版共用）
src/paper/java/…   只在 Paper 上加载的代码
src/bungee/java/dev/serverchatbot/matrixbridge/proxy/   BungeeCord / Waterfall 代理版（bungee.yml、proxy-config.yml）
```

不常修改的大文件以压缩形式随模块分发、在运行时使用：网页的 3D 引擎是 `skinview3d.bundle.js.gz`，浏览器请求时直接发送压缩版；物品材质缓存按类别存成 `textures.zip`、`models.zip`、`items.zip`、`lang.zip` 几个压缩分段，不再展开成几千个小文件。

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
