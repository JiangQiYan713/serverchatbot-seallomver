# 代码结构与维护说明

给以后维护和升级的人看的地图：每部分在哪、怎么连在一起、加新功能时要改哪几处。
协议细节见 [protocol.zh-CN.md](protocol.zh-CN.md)，用户功能见根目录 README。

## 1. 三个部分

| 部分 | 位置 | 语言 | 发布方式 |
|---|---|---|---|
| MC 插件（Paper 版 + 代理版，同一个 jar） | `src/` | Java 21，Gradle | `vX` 发布里的 `matrix-chat-bridge-X.jar` |
| 后台外壳 | `backend/app/` | Python 3.11+ | `vX` 发布里的 `matrix-chat-bridge-backend-X.zip` |
| 模块（模组） | `backend/modules_src/<名称>/` | Python + 网页 JS/CSS | 各自的 `module-<名称>-v<版本>` 发布 |

插件和外壳共用版本号；模块各有版本号，`module.yml` 的 `min_shell` 写通过测试的最早外壳版本。

## 2. 插件 `src/`

- `src/main/java/.../matrixbridge/`：Paper 版和代理版共用、不依赖 Bukkit 的代码
  （`protocol/` 消息格式，`net/WebSocketBridge` 连接后台，`config/`，`format/` 等），
  以及 Paper 版的主要代码：`MatrixBridgePlugin`（入口，`features` 列表在这里）、`web/`（网页模块的请求）、
  `jcoin/`、`social/`、`placeholder/`、`register/`、`skin/`。
- `src/paper/`：只有 Paper 才有的 API（`PaperPlatform`），Spigot 上不加载。
- `src/bungee/`：代理版（BungeeCord / Waterfall）：`ProxyBridgePlugin` 入口，`ProxyRequests` 代理能回答的请求，
  `NetworkLayout` 子服列表和 ping。
- `src/test/`：JUnit 测试。`./gradlew test shadowJar`。

**网页请求的流向**：后台 `MinecraftAPI.request(server_id, "web.xxx", data)` → WebSocket `module_request` →
插件 `WebRequestHandler` 的 `switch`（代理是 `ProxyRequests.handle`）→ 在主线程（`sync`）或异步执行 → `module_response`。

## 3. 后台外壳 `backend/app/`

| 目录 | 内容 |
|---|---|
| `core/` | 启动（`host.py`）、Matrix 机器人（`bot.py`）、旧布局迁移（`migrate.py`） |
| `config/` | `settings.py` 读取配置（也读 MCserver 配置里的 matrix / binding 等段），`upgrade.py` 配置升级 |
| `database/` | bridge.db：绑定、服务器、管理员、重连记录 |
| `matrix/` | Matrix 消息格式化、提及 |
| `modules/` | 模块加载器（`loader.py`：`module.yml`、`min_shell`、`after` 顺序、`--` 开头不加载） |
| `updates/` | 外壳自更新、模块更新、发布查询 |
| `network/` | 路由监测、连接会话 |
| `console/` | 控制台命令和 `python -m app.admin` |
| `modapi.py` | **模块能用的全部接口**（`ModuleContext`、`BridgeModule`）。改动它要保持 `API_VERSION = 1` 兼容 |

`app/formatting.py`、`app/mentions.py`、`app/schedule.py`、`app/selfupdate.py`、`app/admin.py` 是给旧模块（外壳 1.0–1.2 时代）
和旧文档用的转发文件，**不要删**，新代码直接用 `app/matrix/...` 等真实位置。

## 4. 模块 `backend/modules_src/`

每个模块：`module.yml` + 一个 Python 包（`module_<名称>/`，入口 `setup(context)`）+ `config_<名称>.example.yml`。
模块之间通过 `context.services` 互相调用（例如 MCserver 提供 `minecraft`，MCwebsite 提供 `website`），
可选依赖一律 `getattr(..., None)` / `hasattr` 判断，保证缺少或版本较旧时也能运行。

| 模块 | 作用 | 对外服务 |
|---|---|---|
| MCserver | 插件连接、绑定、转发、#list 等 | `minecraft`（`core/api.py` 的 `MinecraftAPI`） |
| MCwebsite | 网页 | `website`（`ext/registry.py` 的 `WebsiteAPI`） |
| jcoin | 代币和任务 | 用 `website` 注册组件 |
| social | 社交 | 用 `website`、可选 `jcoin` |
| game / demo | 小游戏 / 示例 | |
| `--fake` | 调试用假服务器（代替 MCserver），默认不加载 | 和 `MinecraftAPI` 方法一一对应 |

### MCwebsite 的组织方式

按功能分文件夹（`auth/ css/ skins/ leaderboards/ perf/ share/ ...`），每个功能通常有：

- `store.py`：一个 `XxxStore` 类，带 `TABLES`（建表 SQL）和可选 `COLUMNS`（给旧表加列）。
  `core/store.py` 的 `WebStore` 继承全部 Store，启动时自动建表、加列。
- `routes.py`：一个 `XxxRoutes` 类（HTTP 处理函数 + `_widget_<组件id>`）。`core/app.py` 的 `WebApp` 继承全部 Routes，
  路由也在 `core/app.py` 里登记。
- 网页前端：`web/assets/js/widgets/<组件>.js`，在 `widgets/index.js` 登记；公共函数在 `web/assets/js/core.js`。
- 外观变量：`css/builtin.py` 的 `VARIABLES`（改了要运行 `tools/theme_css.py` 重新生成 `style.css`，并在 `ADDED` 记下版本）。

## 5. 常见改动清单

**加一个网页组件**
1. `widgets/catalog.py` 加 `Widget(...)`（id、名称、权限等级、尺寸、依赖）。
2. 某个 Routes 类里加 `async def _widget_<id>(self, session)`。
3. `web/assets/js/widgets/<id>.js` 写 `render…`，在 `widgets/index.js` 登记。
4. 新 CSS 类写进 `style.css`；新颜色变量走 `css/builtin.py`。
5. 新的界面文字跑 `tools/i18n_extract.py --check`，补 `backend/lang/*.json`。

**加一个插件请求**
1. 插件 `WebRequestHandler`（或 `ProxyRequests`）的 `switch` 加 `case "web.xxx"`。
2. 需要判断插件版本时，在 `MatrixBridgePlugin` 的 `features` 加一个名称，后台用 `"名称" in server["features"]` 判断。
3. `--fake` 模块的 `request()` 也回答它（调试网页时用）。

**加一个配置项**
1. 写进 `config_<模块>.example.yml` 并提高 `config_version`：外壳（`app/config/upgrade.py`）会把旧配置缺少的键连同注释从示例复制过去，
   不改用户已有的值；需要根据旧值推算新值的迁移（例如插件的 config-version）要另外写。
2. MCwebsite 在 `config/options.py` 读取并给默认值；`tests/test_web_birthdays_css_review.py`（`PureTest.test_example_config`）检查示例配置能被读取。

**加一个代币任务条件**：`jcoin/conditions.py`（语法、描述）、`module.py` 的 `evaluate`、`health.py` 的 `MODULES`/插件依赖、`web.py` 的帮助。

## 6. 测试与发布

- 后台：在 `backend/` 下 `python -m unittest discover -s tests`。测试文件按功能命名：
  `test_shell_*`（外壳）、`test_mcserver_*`、`test_web_*`（MCwebsite）、`test_jcoin_*`、`test_social_*`、`test_module_game`；
  每个文件开头的说明写着它最早是哪个版本加的。网页测试大多继承 `test_web_basics.WebsiteTest`
  （真实 HTTPS + 假的 Minecraft 服务）或 `test_web_roles_owner_social.Website210Test`（两台服务器、OP / owner / 玩家）。
  公共工具在 `tests/support.py`。
- 插件：`./gradlew test shadowJar`。
- 前端：`node --check`（文件复制成 `.mjs`）。
- 发布：`vX`（外壳 + 插件，`--latest`，说明末尾带 `<!-- plugin-code: paper=X proxy=Y -->`，标出 Paper / 代理代码最后一次改动的版本）；
  模块 `module-<名称>-v<版本>`（`--latest=false`，说明里写“通过测试的最早外壳版本”）。`backend/tools/build_modules.py` 打包模块。

## 7. 预留接口

- 多服运算排行榜写回游戏（跨服变量）：`WebsiteAPI.combo_score()` / `combo_boards()`。
- 局域网面板转发（“其他功能”组件，2.11.0 已实现）：见 [lan-panels.md](lan-panels.md)，代码在 MCwebsite 的 `links/`。
