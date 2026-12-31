# Changelog

## 2.12.0-beta.23 + module_MCserver 1.11.0-beta.1 - 2026-12-31

Pre-release. Shell 2.12.0-beta.23 (plugin code unchanged: Paper as 2.12.0-beta.22, proxy as 2.12.0-beta.4) and
module_MCserver 1.11.0-beta.1.

- The backend no longer exits (or hangs before starting the modules) when Matrix cannot be reached or refuses the login.
  Modules and the WebSocket port start first; the Matrix connection runs in the background and a failed attempt is
  retried after 1, 2, 4, 8, 16 … minutes (doubling, at most once a day; back to 1 minute once connected). During an
  attempt a network error fails at once instead of nio's endless retries; once connected, nio's own retrying keeps the
  sync loop alive as before. A server error on the saved session (e.g. 502 from a proxy) keeps the access token
  instead of deleting it; only an invalid token (`M_UNKNOWN_TOKEN` …) triggers a new password login.
- Console: `status` shows the Matrix state (connected / failures, next retry, reason); `matrix retry` retries at once.
- While not connected, sending to Matrix raises at once and `ensure_room` answers None (no hanging callers).
  Module API: `context.matrix_connected`, `await context.wait_matrix()`.
- module_MCserver 1.11.0-beta.1 (with shell 2.12.0-beta.23+; older shells behave as before): event rooms, the plugins'
  own room settings and player avatars wait for the Matrix connection; while Matrix is down, game chat still crosses
  to the other game servers (not to Matrix; one warning per outage instead of an error per message).

## module_MCwebsite 2.12.0-beta.10 - 2026-12-29

Pre-release (module only; the translations of the new text come with the next shell).

- 账号信息: an OP given by LuckPerms auto-op (plugin 2.12.0-beta.22 answers `opSource: "luckperms"`) shows a dashed OP
  badge; hovering the server's row (tapping it on phones) floats a small “来自 LuckPerms” note under the badge without
  moving the row, and the badge's tooltip explains it (luckperms.autoop, OP on join, removed on quit). The widget's
  data carries `opSource` (`ops` / `luckperms` / none). With older plugins nothing changes.

## 2.12.0-beta.22 - 2026-12-29

Pre-release. Shell and plugin 2.12.0-beta.22 (Paper plugin code changed; proxy as 2.12.0-beta.4); no module changes.

- LuckPerms auto-op: on servers where LuckPerms gives OP (`auto-op: true` in its config.yml; that also turns off
  vanilla `/op`), a player is OP only while online — LuckPerms sets OP from the `luckperms.autoop` node when they join
  and always removes it when they quit, so ops.json never lists them while offline and the website called them a
  player of that server once they left. `web.player` now also answers OP when LuckPerms would make the player OP here:
  the node in their cached LuckPerms permission data with this server's static contexts (same exact-key check as
  LuckPerms; per-world grants are not seen), the user loaded from LuckPerms' storage off the server thread (at most 5
  s). Such answers carry `opSource: "luckperms"`. The CoreProtect rights of an offline asker use the same check.
  Without LuckPerms, or with `auto-op: false`, nothing changes.

## 2.12.0-beta.21 - 2026-12-29

Pre-release. Shell 2.12.0-beta.21, plugin code unchanged (Paper as 2.12.0-beta.16, proxy as 2.12.0-beta.4); no module
changes. Brings the en / ja / de / zh-TW translations of the strings added by module_MCwebsite 2.12.0-beta.8 / beta.9
(names and descriptions of the built-in looks 草地 海洋 纸张 高对比 下界 末地, the library help text).

## module_MCwebsite 2.12.0-beta.9 - 2026-12-26

Pre-release (module only; shell stays 2.12.0-beta.20 — the translations of the new names come with the next shell).

- Six more built-in looks in the public CSS library, generated from the variable list like 浅色 / 深色 with some
  values changed: 草地 (light green), 海洋 (teal), 纸张 (cream paper), 高对比 (black on white, strong borders),
  下界 (dark red / lava orange) and 末地 (dark purple). Text colours keep a 4.5:1 contrast on cards and white button
  text on the accent (a test checks this).
- Loading a built-in look accepts any built-in key (`builtin:<key>`); an unknown key still answers 400.

## module_MCwebsite 2.12.0-beta.8 - 2026-12-26

Pre-release (module only; shell stays 2.12.0-beta.20).

- Built-in looks revision 4 (跟随系统 / 浅色 / 深色; slots loaded from them are offered the update): text colours reach a
  4.5:1 contrast — accent #2563eb (white button text 5.2:1, was 3.7:1), 成功 #15803d and 警告 #b45309 on white (were
  3.3:1 / 3.2:1), muted #5f6773; dark: accent #2f6fe0 (white text 4.7:1), danger #e5484d, deeper background #0e1116.
  Cards get a light shadow and 12px corners, dialogs and popups a softer, larger shadow, the top bar is translucent
  (blurred).
- Interaction states in style.css: buttons, chips and tabs react to hover and press; keyboard focus shows an accent
  outline; a focused input gets an accent border and ring; table rows highlight on hover; checkboxes use the accent;
  placeholder, selection and scrollbar colours follow the look; no transitions with “reduce motion”.
- 敏感操作记录 dialog: the delete controls are on their own line below the pager (the date field no longer stretches).

## 2.12.0-beta.20 - 2026-12-26

Pre-release. Shell 2.12.0-beta.20, plugin code unchanged (Paper as 2.12.0-beta.16, proxy as 2.12.0-beta.4); no module
changes. Brings `tools/ui_audit.py` as used for the module_MCwebsite 2.12.0-beta.6 / beta.7 releases: `--try-rows N`
(every widget N rows below its minimum height), `--try-columns 0` (keep each widget's width), and the “a character per
line” check counting only an element's own text.

## Module minimum heights - 2026-12-25

Pre-release modules only (shell stays 2.12.0-beta.19, plugin unchanged): module_MCwebsite 2.12.0-beta.7, module_birthday
1.0.0-beta.4, module_export 1.0.0-beta.3, module_jcoin 1.7.0-beta.4, module_social 1.9.0-beta.5, module_coreprotect
1.1.0-beta.4, module_FAWE 1.3.0-beta.4, module_perf 1.0.0-beta.2.

- Every widget with a minimum height of 3 rows or more was checked one row lower on a 1024px desktop (the smallest
  desktop cells); lowered where the main content or the main control still shows without scrolling:
  3 → 2 rows: 账号信息, 网站状态, 生日, 数据导出, 代币, 隐私设置, 团队-贡献库记录;
  4 → 3 rows: 生日管理, CoreProtect 记录, 结构文件管理, 服务器性能历史, 个人主页, 团队-主页, 团队-成员管理;
  5 → 4 rows: 代币管理. Kept: widgets whose main button would scroll out of sight (password forms, 贡献, 升级, 查看记录表)
  or whose main content would not show (CSS slots, the notice editor, inventories, chats, map, file and task lists).
- `tools/ui_audit.py --try-rows N`: checks every widget N rows below its minimum height (desktop only, the size is
  changed in the page only); `--try-columns 0` keeps each widget's own width.

## module_MCwebsite 2.12.0-beta.6 - 2026-12-25

Pre-release (module only; shell stays 2.12.0-beta.19).

- 服务器概况: in a widget narrower than 300px the 版本 column folds under the server name as one small line (the proxy's
  client range · software; a sub-server's status), so the 群组服 row is no longer tall and the table no longer cut.
- `tools/ui_audit.py`: the “a character per line” check counts only an element's own text (no false alarm on a chip
  with an unread badge).

## 2.12.0-beta.19 - 2026-12-25

Pre-release. Shell 2.12.0-beta.19 (`tools/ui_audit.py --try-columns`, translations), plugin code unchanged (Paper as
2.12.0-beta.16, proxy as 2.12.0-beta.4). module_MCwebsite 2.12.0-beta.5, module_social 1.9.0-beta.4, module_birthday
1.0.0-beta.3, module_export 1.0.0-beta.2, module_LANlink 1.0.0-beta.2.

- Minimum width 2 columns (checked at 2 columns on 1280px and 1024px desktops, all content visible): 账号信息, 管理员,
  敏感操作记录, 用户反馈, 会话管理 (module_MCwebsite); 数据导出 (module_export); 其他功能 (module_LANlink); 生日
  (module_birthday); 黑名单, 关注与好友, 聊天记录导出, 隐私设置, 个人主页, 团队-主页, 团队-设置, 团队-贡献榜, 团队-贡献库
  (module_social). Kept at 3: widgets with record tables (账号安全, 代币, 团队-成员管理, 在线玩家, 生日管理…), forms with
  many fields (CoreProtect 记录, 自定义 CSS, 结构文件管理) and the chats, maps and inventories.
- module_MCwebsite 2.12.0-beta.5: in widgets narrower than 220px long buttons take two lines and inputs never get wider
  than the widget; key-value lists (账号信息…) put the value under its name below 260px.
- module_birthday 1.0.0-beta.3: own stylesheet; in a narrow widget the name takes a line and the date and “in N days”
  the next. module_social 1.9.0-beta.4: 隐私设置 selects and 团队-贡献库 controls stay inside a 2-column widget; long
  names in 团队-贡献榜 are shortened; 团队-成员管理 points to 团队-设置 for join approval.
- `tools/ui_audit.py --try-columns N [--tall] [--desktop-width W]`: checks every widget at N columns on the desktop
  (the size is changed in the page only), to find out which widgets can get a smaller minimum width.

## 2.12.0-beta.18 - 2026-12-25

Pre-release. Shell 2.12.0-beta.18 (translations, `tools/ui_audit.py`), plugin code unchanged (Paper as
2.12.0-beta.16, proxy as 2.12.0-beta.4). module_MCwebsite 2.12.0-beta.4, module_social 1.9.0-beta.3, module_FAWE
1.3.0-beta.3, module_coreprotect 1.1.0-beta.3.

- module_social 1.9.0-beta.3: 团队-管理 is split into four widgets: 团队-设置 (name, avatar, how to join, approval,
  conditions; same widget id, so saved layouts keep it), 团队-公告, 团队-贡献库 (upgrade, grants) and 团队-贡献库记录.
  With module_MCwebsite 2.12.0-beta.4+ a layout that has the old widget gets the three new ones once, below it (older
  module_MCwebsite: add them from the widget box). 私信: in a widget narrower than 480px only one pane shows — the
  conversation list, then the conversation with “← 会话列表” — and the minimum width is 3 columns.
- module_MCwebsite 2.12.0-beta.4: widgets may declare `split_from` (placed once below the widget they were split
  from; `splitsPlaced` in the settings). 我的背包 / 玩家背包: with the 自动 size the slots shrink to the widget's width
  (minimum width 3 columns). 敏感操作记录: the widget shows the newest five as one line each and a “查看记录表” button;
  the table (pages, deleting) is in a dialog, cards on phones (minimum width 3 columns). Phones: every widget's
  title bar has 收起 / 展开 (remembered per device). The title bar shortens the 仅OP可见… tag before the title.
  自定义 CSS: the long note at the bottom is folded under 说明.
- module_FAWE 1.3.0-beta.3: 结构文件管理 has tabs (各服务器 / 上传限额 / 安全提醒 / 上传锁定 / 上传检查); each server is
  one line (FAWE version, 正常 or the problem) that opens for the details (open by itself when something is wrong).
- module_coreprotect 1.1.0-beta.3: 查看结果 runs the lookup and shows the table in a dialog (pages in its footer,
  cards on phones); the widget keeps a one-line status and “再次打开结果”.
- `backend/tools/ui_audit.py`: the layout check used for these releases (every widget at its minimum size on a
  1280px desktop and 390 / 360px phones: overflow, a character per line, tall rows, page overflow, script errors);
  run it against a test site before a release.

## 2.12.0-beta.17 - 2026-12-25

Pre-release. Shell 2.12.0-beta.17 (translations), plugin code unchanged (Paper as 2.12.0-beta.16, proxy as
2.12.0-beta.4). Widget layout review on phones and at the smallest widget sizes: module_MCwebsite 2.12.0-beta.3,
module_plugins 1.0.0-beta.2, module_FAWE 1.3.0-beta.2, module_jcoin 1.7.0-beta.3, module_social 1.9.0-beta.2,
module_birthday 1.0.0-beta.2, module_coreprotect 1.1.0-beta.2, module_resourcepack 1.0.0-beta.2.

- module_MCwebsite 2.12.0-beta.3: a widget body is a CSS container (`card`), so widgets can lay out by their own
  width, not the screen's. Badges and statuses in tables never wrap a character per line; checkbox labels wrap
  instead of running out of a narrow widget; tables in a widget narrower than 520px scroll inside themselves; grids
  with a minimum column width (排行榜, CSS 公共库, 设计面板…) no longer push a 360px phone sideways; 插件检测 shows the
  server list above the plugins in narrow widgets. The top bar scrolls away on phones (wrapped in three rows it took a
  fifth of the screen). 用户反馈: the version list is a one-line summary that opens on click (open by itself when a
  module failed to start). 账号信息: each server is one line (online / last seen) that opens on click (open when online
  or the only one); the note about offline placeholders appears once.
- module_plugins 1.0.0-beta.2: in a narrow widget the version goes under the plugin name and the web category under
  the status (three columns instead of five); own stylesheet, so it works with older module_MCwebsite as before.
- Smaller minimum widths (3 columns): 任务, 个人主页, 公共频道, 团队-主页 / 频道 / 成员管理 / 管理, 生日管理, 结构文件库,
  结构文件管理, CoreProtect 记录, 材质包托管; 代币管理 5 → 4. Checked at 3 columns: no overflow.
- module_FAWE 1.3.0-beta.2: file names keep at least 7em in the file table, the date may take two lines in a narrow
  widget. module_coreprotect 1.1.0-beta.2: in a narrow widget each label sits above its field.

## 2.12.0-beta.16 - 2026-12-25

Pre-release. Shell and Paper plugin 2.12.0-beta.16 (proxy plugin unchanged as 2.12.0-beta.4), module_coreprotect
1.1.0-beta.1, module_MCwebsite 2.12.0-beta.2.

- Plugin: coreprotect.lookup with `kind` (CoreProtect's `a:`: block, click, kill, container, item, inventory, chat,
  command, session, sign, username) through CoreProtect's LookupOptions API (CE 23+; found by reflection as before),
  with sub actions, include / exclude blocks, items or entities, users / excluded users, a whole world or a radius,
  chat / command prefixes. A filter the kind does not take, a missing player for name changes, a radius without the
  world or x / y / z, a prefix under 3 characters is an error. coreprotect.info also returns the kinds this
  CoreProtect can look up and the names to suggest (online players, players who played here). Older CoreProtect:
  block / click / kill as before. Requests without `kind` (module_coreprotect 1.0.0-beta.1) work as before. Feature
  `coreprotect_kinds`.
- module_coreprotect 1.1.0-beta.1: all kinds in the widget; every field says 必填 or 可选 (time always; a player for
  name changes; x, y, z and the radius with "coordinates + radius"; a player or a radius for rollbacks), fields a kind
  does not take are hidden and refused by the API, the equivalent `/co lookup …` command under the form, custom time
  spans, player names autocompleted like the inventory lookup (online and known players, CoreProtect's #sources) with
  a "me" chip and online chips, result columns by kind (item / entity, amount, chat or command text, old names).
  Rollbacks / restores: block and kill records (CoreProtect's API has no other rollbacks), never a whole world. With a
  plugin before 2.12.0-beta.16 the widget offers block / click / kill and sends the old request.
- module_MCwebsite 2.12.0-beta.2: 关系图 draws soft dependencies dashed again; a double line now means two modules or
  plugins point at each other (A → B and B → A, e.g. FAWE needs MCwebsite, MCwebsite can use FAWE): both edges share
  one route side by side, each with its own style and arrow.

## 2.12.0-beta.15 - 2026-12-24

Pre-release. Shell 2.12.0-beta.15 (translations, module relations), plugin code unchanged (Paper as 2.12.0-beta.14,
proxy as 2.12.0-beta.4), module_MCwebsite 2.12.0-beta.1, new module_perf, module_plugins, module_export,
module_birthday and module_LANlink 1.0.0-beta.1.

- module_MCwebsite 2.12.0-beta.1 (needs shell 2.12.0-beta.14+): 服务器性能历史, 插件检测, 数据导出, 生日 / 生日管理 and
  其他功能 moved into their own modules. `module update MCwebsite` from an earlier version installs them (module.yml
  `split`). On their first start each copies its rows from `data_MCwebsite/website.db` into its own database once
  (perf_samples, export_jobs, birthdays + birthday_gifts + birthday_greetings, lan_links with the same ids and slugs)
  and leaves the old tables as they are; export packages not yet expired move to `data_export/packages/`, the plugin
  version cache is copied. Their `config_<name>.yml` (made from the example by the shell) takes over the old section
  of config_MCwebsite.yml once (`performance`, `plugins`, `export`, `birthdays`; comments kept), so a site that had
  e.g. exports turned off keeps them off. URLs (/api/perf, /api/plugins/check, /api/exports…, /api/birthday,
  /api/admin/birthday…, /api/links…, /lan/…), widget ids and saved layouts are unchanged; a URL of a module that is
  not running answers 404 naming it, and the log names the module to install when its old data is still in
  website.db. 关系图: a soft dependency (plugin softdepend, module "optional") is drawn as a double line, a hard one
  as a single line; MCwebsite lists the split modules, FAWE, resourcepack and coreprotect as optional.
- Website extensions (for modules): `routes` (own URLs under /api/ and /lan/ with method, regex and handler, which
  gets a RouteCall: viewer, JSON body, session keys), a widget id may equal the extension name, and new service
  helpers (plugin reports, servers, AuthMe password check, a player's website records for exports, online players,
  permission checks, the old config sections and website.db tables, `adopt_section`).
- New modules: module_perf, module_plugins, module_export, module_birthday, module_LANlink 1.0.0-beta.1 (each needs
  module_MCwebsite 2.12.0-beta.1+); a module started while module_MCwebsite is older says so. They register their
  widgets again after module_MCwebsite was reloaded.
- Shell: module relations know the new modules; the i18n extractor reads their Python messages.

## 2.12.0-beta.14 - 2026-12-24

Pre-release. Shell 2.12.0-beta.14, plugin 2.12.0-beta.14 (Paper code changed, proxy as 2.12.0-beta.4),
module_MCwebsite 2.11.0-beta.13, module_FAWE 1.3.0-beta.1, new module_coreprotect 1.0.0-beta.1.

- Plugin (Paper): `coreprotect.info` / `coreprotect.lookup` / `coreprotect.rollback` / `coreprotect.restore`
  (feature `coreprotect`) call CoreProtect's API by reflection (the legacy calls of API 6+; `performPartialLookup`
  for paging when there), off the server thread; the asker's coreprotect.* rights are checked on the server
  thread (online: Bukkit permissions, offline: OP; an elevated website owner may do everything). A rollback /
  restore must name players or a radius. `web.plugins` reports plugin.yml `provides`; CoreProtect is listed in
  hello.integrations.
- New module_coreprotect 1.0.0-beta.1: the CoreProtect 记录 widget for OPs of a server (lookup by time, players,
  blocks, excluded blocks, actions, world + coordinates + radius, "use my position", 50 rows a page; rollback /
  restore with the same filter after a confirmation, at most `max_change_days` / `max_radius`, one at a time per
  server, audit log `coreprotect.rollback` / `coreprotect.restore`).
- module_MCwebsite 2.11.0-beta.13: 关系图 → plugin tabs honour plugin.yml `provides` (FastAsyncWorldEdit
  provides WorldEdit, so WorldEditSelectionVisualizer's depend on WorldEdit points at FAWE instead of a missing
  plugin); for plugins before 2.12.0-beta.14 the well-known ones are assumed. Audit types for module_coreprotect.
- module_FAWE 1.3.0-beta.1: the preview outlines the origin block (where your feet are when pasting), and once
  more faintly through the blocks in front of it.
- Shell: a module.yml may say `split: {before, modules}`; `module update` from a version before `before` also
  installs those modules (features that moved out keep working; a failure there is only a warning). Module
  relations know module_coreprotect.

## 2.12.0-beta.13 - 2026-12-24

Pre-release. Shell 2.12.0-beta.13 (translations, module relations), plugin code unchanged (Paper as 2.12.0-beta.10,
proxy as 2.12.0-beta.4), module_MCwebsite 2.11.0-beta.12, new module_resourcepack 1.0.0-beta.1.

- New module_resourcepack 1.0.0-beta.1 (needs module_MCwebsite 2.11.0-beta.12+): the 材质包托管 widget for elevated
  owners. Upload several resource pack zips (streamed to disk, stored once per content as
  `data_resourcepack/packs/<sha1>.zip`, `pack.mcmeta` read without unpacking: pack_format, description, warnings
  when it is not at the root, no `assets/`, encrypted entries); each shows its sha1, a direct link
  `/pub/resourcepack/<sha1>.zip` (no login, cached for a year as the bytes never change, downloads counted) and
  the server.properties lines with `:` `/` `=` `#` `!` and spaces escaped, each copied with one click. A folder
  tree (create, rename, move, delete – contents move up), packs dragged or moved into folders, renamed, deleted
  (the file goes with its last entry); uploads, edits and deletions are in the audit log. Warns when the site is
  opened on an IP or plain http (the Minecraft client needs a valid https certificate); `public_url` fixes the
  domain for the links.
- module_MCwebsite 2.11.0-beta.12:
  - Extensions: `upload_dir` streams uploads into a temporary file there (`_path`, `_size`, `_type`, `_name`)
    instead of memory; `async public(path, ip)` returning `website.PublicFile` serves `/pub/<name>/<path>`
    without login (Cache-Control, Content-Disposition).
  - Login: after `login.external_captcha.after_failures` (default 10) wrong captcha answers from one IP, the next
    logins need Cloudflare Turnstile or Google reCAPTCHA v2 (`login.external_captcha.provider`, default `none`;
    reCAPTCHA through www.recaptcha.net). The token is checked by the backend (503 when the service is
    unreachable); the Content-Security-Policy allows the provider's script and frame only when configured.
- Shell: module relations know module_resourcepack (for older module.yml readers).

## 2.12.0-beta.12 - 2026-12-24

Pre-release. Shell 2.12.0-beta.12 (translations only), plugin code unchanged (Paper as 2.12.0-beta.10, proxy as
2.12.0-beta.4), module_MCwebsite 2.11.0-beta.11, module_social 1.9.0-beta.1.

- module_MCwebsite 2.11.0-beta.11:
  - Login: `login.captcha_after_failures` (default 5) failures for the account or from the IP ask for a captcha on
    the next login (`GET /api/captcha`, a picture drawn with Pillow, one try, 5 minutes, 30 per IP per 10
    minutes; `/api/me` says `captcha` for the IP; `POST /api/login` answers 428 without / with a wrong one). The
    hard limits are per IP (`max_failures_per_ip`, default now 30) and per account + IP
    (`max_failures_per_account`, default now 10), so typing wrong passwords for someone's name no longer locks
    them out. The login page suggests a private window (Ctrl+Shift+N) on someone else's computer.
  - Silent security alerts for modules: `website.security_alert(kind, player, detail, ip=)` files
    `security.xss` / `security.link` / `security.other` in the audit log with no target, so the player concerned
    does not see it among their own records; the audit widget shows how many there were in the last 7 days and
    filters them (`action=security`). Extension viewers carry `hosts` (the site's host names as reached).
  - 关系图 tabs: 后台模组 / 代理和插件 / 子服和插件; the plugin tabs draw each server's plugins with their
    `depend` / `softdepend` (`GET /api/feedback/plugins`, only servers the viewer is OP of), plugins without a
    relation listed under the picture unless "显示没有依赖关系的插件" is ticked.
- module_social 1.9.0-beta.1:
  - Messages, DMs and profiles that try to run code in others' browsers (`<script>`, event attributes,
    `javascript:`, `<iframe>`…) are sent as before — the allow-list already removed the script — and alert the
    team silently (`security.xss`).
  - Profile links that could cost visitors their account (a host hidden behind `@`, look-alikes of the site's
    host, `xn--` names, bare IPs, program downloads, this site's `/api/`) are links for their author only:
    others get `blockedLinks` and see the text; new ones alert silently (`security.link`).
  - Profile CSS: `position: fixed / sticky` become `absolute / relative` and `contain` is dropped, so the
    popup's `contain: layout paint` holds.

## 2.12.0-beta.11 - 2026-12-23

Pre-release. Shell 2.12.0-beta.11 (translations only), plugin code unchanged (Paper as 2.12.0-beta.10, proxy as
2.12.0-beta.4), module_FAWE 1.2.0-beta.1, module_MCwebsite 2.11.0-beta.10.

- module_FAWE 1.2.0-beta.1:
  - Silent auditing instead of refusing: uploads (and edited files) by players without OP keep only what they
    may place (`upload.command_policy: strip`, the default; `refuse` / `allow` as before, `refuse_commands:
    false` still means `allow`): blocks in `upload.strip_blocks` (command blocks, structure / jigsaw blocks,
    bedrock, barrier, light, end portal (frame), reinforced deepslate, budding amethyst, spawners, vaults…)
    become air with their block entities, command block minecarts are removed, `run_command` click events (JSON
    text, 1.21.5+ NBT text, books, item names) and `Command` fields are emptied. The upload succeeds; a
    `stripped` alert tells the server's OPs and owners what was taken out.
  - Uploads are jobs (`POST upload?job=1`, then `GET job?id=`): the page shows how far inflating got. A file
    inflating past `max_raw_mb`: inflating stops, a `locked` alert is recorded, the player and every IP they used
    (website logins / sessions via `website.known_ips`, and IPs seen by the library) are locked out of uploads
    and edits until an owner lifts it (结构文件管理 → 上传锁定, audited `fawe.unlock`); the uploader's page keeps
    seeing a growing count, later attempts only hear that the file queue is busy (503).
  - 3D preview: the hovered block (or entity) is outlined; containers, signs and entities show their data as
    JSON in a popup with inventory slots (chests, barrels, shulker boxes, hoppers, dispensers, furnaces, brewing
    stands, item frames, armor stands / mob equipment, minecarts…) and sign text; click pins it (Esc closes).
    `材质包渲染 T` draws block faces from the server's resource packs over vanilla (`POST textures`, a job with
    progress that can be cancelled with `DELETE job`); `生物群系 M` (off by default) mixes biome colours into
    the blocks, with a legend.
- module_MCwebsite 2.11.0-beta.10: `website.block_textures(server, block ids)` (block faces from the item-icon
  layers into one atlas; `inventory/icons/blocks.py`), `website.known_ips(name)`, the audit type `fawe.unlock`;
  查看关系: circles keep apart, other circles move off lines, each line takes the bend that passes no circle
  and version labels sit where they cover nothing (30 test graphs: 63 line-through-circle cases → 0).

## 2.12.0-beta.10 - 2026-12-22

Pre-release. Shell 2.12.0-beta.10 (translations only), plugin 2.12.0-beta.10 (Paper code changed; proxy as
2.12.0-beta.4), module_FAWE 1.1.0-beta.1.

- module_FAWE 1.1.0-beta.1: editing schematics on the website (the 编辑 tab of the preview), saved as a new file
  (or over one) in the same library; files from the shared folder go into the viewer's own library.
  - Blocks: ordered replace rules `from → to`; `from` is a block id (every state), one full state or `*`;
    "keep the state" carries properties the new block also has (the server's registry says which); optionally
    only inside a range (typed, or two blocks clicked in 3D). Clicking a block fills in `from`. The 3D preview
    and the material list follow every rule (same rules in `edit-rules.js` and `edit.py`); each rule shows how
    many blocks it changes. Block entities whose block becomes another block are dropped.
  - Biomes: per-biome or all-at-once replacement (v3 per block, v1 / v2 per column).
  - Entities: remove by type or one by one (removed ones disappear from the preview).
  - Saving: `POST /api/ext/fawe/edit` applies the plan with typed NBT (everything else in the file, its
    format and version stay as they were), asks the plugin to confirm new block states / biomes exist, then
    runs the upload checks (size, command blocks with silent alerts, quotas) and writes it like an upload
    (audited as `fawe.upload` with `editedFrom`). `GET /api/ext/fawe/registry` gives the server's block,
    biome and entity ids and block property names (cached 10 minutes).
- Plugin: `fawe.registry` and `fawe.validate` (feature `fawe_edit`; `Bukkit.createBlockData` decides).
- Tests: generated test schematics use a fixed gzip time (a test compared two files made in different seconds).

## 2.12.0-beta.9 - 2026-12-22

Pre-release. Shell 2.12.0-beta.9, plugin 2.12.0-beta.9 (Paper code changed; proxy as 2.12.0-beta.4),
module_MCwebsite 2.11.0-beta.9, new module_FAWE 1.0.0-beta.1.

- module_FAWE 1.0.0-beta.1 (FastAsyncWorldEdit 2.16.3+): 结构文件库 and 结构文件管理.
  - Players list, upload (drag and drop), download and delete the schematics in their FAWE folder
    (`schematics/<uuid>/`, needs `paths.per-player-schematics: true`) per server, by their FAWE permissions
    (`worldedit.schematic.save / load / list / delete`; offline: as last seen online). Owners and the server's
    OPs see every library and the shared folder.
  - Quotas: the stricter of the website quota (default 20 MB / 50 files, per player) and FAWE's own
    `limits.<group>.schem-file-size-limit / schem-file-num-limit` (`fawe.limit.<group>`), checked by the
    backend and again by the plugin when the file is written.
  - Upload checks (FAWE has none): gzip only, streaming decompression with a cap (compression bombs), NBT depth
    / tag / string limits, size and block data length, command blocks and click commands (refused for non-OPs).
    Suspicious uploads and forged / out-of-permission requests are recorded silently (alerts for the server's
    OPs and owners, audit log).
  - 3D preview in a near full-screen dialog (WebGL2, a module worker builds the mesh): block colours from the
    server's item icons, XOZ grid, XYZ axes, box, compass, entities, the paste origin; keys R/0/Home, 1/3/7
    (Ctrl: opposite), F, P, G/X/B/O/E, arrows, +/−; hover shows block and position relative to the origin.
  - The management widget shows FAWE's own settings per server: per-player folders, default limits, region
    restrictions (mode), limit groups, the default group's inventory mode.
- Plugin: `fawe.info / access / list / read / write.begin / write.chunk / write.end / write.abort / delete /
  owners` (feature `fawe_files`), chunked (32 KB) with SHA-256, atomic writes and the quota checked again.
- 用户反馈 → 查看关系: a map of the backend modules (requires / optional / replaces) including modules that are
  only released on GitHub (grey); too-old versions are marked. Shell: `module.yml` `requires` / `optional` /
  `replaces`, `context.modules()` gives `relations`, `context.module_catalog()`; module release notes may carry
  `<!-- module-relations: requires=A,B@1.0.0 optional=C -->`.

## 2.12.0-beta.8 - 2026-12-21

Pre-release. Shell 2.12.0-beta.8 (translations only), plugin code unchanged (Paper as 2.12.0-beta.6, proxy as
2.12.0-beta.4), module_MCwebsite 2.11.0-beta.8, module_jcoin 1.7.0-beta.2.

- Wider dialogs: `openDialog(title, { wide: "xl" })` is up to 1240px (`wide: true` stays 860px). Used by the
  map's residence list, the paged record dialogs (transactions, task history, audit log, logins), the
  cross-server leaderboard editor, the skin libraries and the public CSS library.
- Residence list: the location wraps between position and size; on phones each residence is a card.
- Two columns (`.dialog-columns`, one column under 960px): the jcoin task editor (settings left, conditions
  and dependency table right) and the cross-server leaderboard editor (formula left, check and preview right).
- Phones: tables in paged record dialogs and the leaderboard editor become cards (`cardTables()`); check
  boxes and rows in dialogs wrap; nothing in these dialogs scrolls sideways.

## 2.12.0-beta.7 - 2026-12-21

Pre-release. Shell 2.12.0-beta.7 (translations only), plugin code unchanged (Paper as 2.12.0-beta.6, proxy as
2.12.0-beta.4), module_MCwebsite 2.11.0-beta.7, module_jcoin 1.7.0-beta.1.

- module_jcoin 1.7.0-beta.1: tasks can be checked on the website. Tick "网站（登录 / 打开网页时）" in a task:
  it is checked when a registered player (not a guest) logs in to the website, or opens it while logged in
  (at most every 10 minutes). Only the player's name is known there: `%player_name%` / `%player%`, team
  contribution, 多服运算排行 and parkour finishes work; other conditions are reported in the task's dependency
  table. Shown to players under 全服共通. Reward commands need a chosen command server. A line may now start
  with the placeholder: `%player_name% != tax` is `papi %player_name% != tax`.
- module_MCwebsite: `website.on_visit(listener)` / `off_visit` for other modules (logins, and opening the site).

- 服务器概况:
  - Connection address under a BungeeCord proxy or a server not behind one; players click it to copy. Set
    in the widget by the owner or an OP of that server (a proxy: OP of all its sub-servers that have the
    plugin). New table `server_addresses`; audit `servers.address`. `PUT /api/servers/address`.
  - A proxy's version column: the client versions it accepts (BungeeCord's game version, e.g. `1.8.x-1.21.x`)
    and its software version, from `web.plugins` (any proxy plugin), kept 10 minutes.
- 服务器性能历史:
  - Two kinds of value over the same time share one chart with a left and a right y axis (right-axis lines
    dashed): game servers TPS / MSPT, CPU / 内存, 已加载区块 / 实体数, 在线人数 / 延迟; proxies 在线人数 / 子服
    (one axis), CPU / 内存; the backend CPU / 内存, 网络（线路）/ 可用线路. The lists went from 9 / 6 / 6 to 5 / 4 / 4.
  - Counts (players, entities, chunks, sub-servers, routes …) are whole numbers in every bucket.
  - Proxy latency: one line per sub-server, "Bungee代理-<name>"; the sub-server's own line is "Bungee代理-本服".
    The proxy's average / slowest lines are no longer drawn (the same pings again). Nothing is pinged twice:
    the proxy pings its sub-servers every 30 s and a sample reads that result.
  - Click a legend item to bring its line to the front.

## 2.12.0-beta.6 - 2026-12-21

Pre-release. Shell 2.12.0-beta.6 (translations only), plugin 2.12.0-beta.6 (Paper code changed), module_MCwebsite 2.11.0-beta.6.

- Paper plugin on Windows: 服务器性能历史 shows the CPU cores too (per-core busy % from the PDH counters
  `\Processor(n)\% Processor Time`, allowed cores from `GetProcessAffinityMask`, the server thread's
  core from `GetCurrentProcessorNumber`). Uses the JNA the Minecraft server ships (checked: Paper 1.21.1
  JNA 5.14.0, 1.21.11 5.17.0, 26.4.1 5.19.1-mojang); the plugin does not bundle it. The native library
  is loaded and the counters opened in an async task, never on the server thread; per-core values are one
  sample old. First processor group only (≤ 64 logical processors). Not for the proxy on Windows
  (BungeeCord has no JNA). Not yet run on a real Windows server.
- module_MCwebsite 2.11.0-beta.6: texts of the core list updated for Windows.

## 2.12.0-beta.5 - 2026-12-21

Pre-release. Shell 2.12.0-beta.5 (translations only), plugin code unchanged since 2.12.0-beta.4, module_MCwebsite 2.11.0-beta.5.

- 服务器性能历史:
  - A line keeps its colour whatever else is in the chart: fixed items by their place in the item's list,
    named lines (worlds, modules, sub-servers) by their name. Before, colours went by the order of the
    lines that had data, so they changed when one was missing.
  - Items without data in the range stay in the legend (greyed); the hover box lists every line and says
    无数据 where a line has no value at that moment (e.g. players' ping with nobody online).
  - Bot backend, 文件占用: MCwebsite's data split into 数据-MCwebsite（不含 share） and （仅 share） (the 共享文件).
  - Bot backend: the 磁盘 page is gone (only the free space of the bot's own machine; not sampled any more).
- Map: the dynmap address the backend uses (usually a LAN one) is shown under the map to that server's
  OPs; owners see it for every server, other players never.

## 2.12.0-beta.4 - 2026-12-21

Pre-release. Shell and plugin 2.12.0-beta.4 (Paper and proxy code changed), module_MCwebsite 2.11.0-beta.4.

服务器性能历史:
- Fix: BungeeCord proxies were not listed (the widget only took data servers, which leave proxies out).
  A proxy with an older plugin is listed but disabled ("需要 2.12.0-beta.3+").
- Fix: 代理→本服 could stay at one value (e.g. 12566 ms) for days. It came from the proxy's status
  message, which the proxy only sent again when a sub-server went up or down, so the first ping after
  start (slow while the sub-server starts) stayed. Now each sub-server's ping comes from the proxy's own
  sample (`sub:<name>`, also drawn per sub-server on the proxy's 延迟 page), and the proxy plugin sends its
  status again when a ping changes by ≥ 50 ms and ≥ 25 %. Explained on the 延迟 page.
- Storage: disk total / used replaced by the free space (`diskFreeGb`); older samples are converted when
  read. The world folders are one line each (`world:<folder>`; the old sum stays as 世界文件夹合计（旧插件）).
- Bot backend: 数据 → 总数据, plus one line per module (`data:<module>`).
- CPU (Linux): the busy % of every core, the cores the process may use (taskset / container cpuset) and
  the core the main thread ("Server thread" on Paper, the bot's main thread) last ran on, under the chart.
- Lines beyond the fifth get computed colours.

## 2.12.0-beta.3 - 2026-12-20

Pre-release. Shell and plugin 2.12.0-beta.3 (Paper and proxy code changed), module_MCwebsite 2.11.0-beta.3,
module_social 1.8.1-beta.1.

- Fix: 其他功能 LAN panels (UPS …) showed only text, without backgrounds or working buttons. Panels use
  paths from their root (`/static/…`, `fetch("/api/…")`), which pointed at the website instead of the panel.
  - `/lan/<key>/<name>/x` now maps to the panel's `/x`; the button's path is the start page.
  - Root paths in HTML and CSS are rewritten, and an injected script moves `fetch`, XHR, WebSocket,
    EventSource, `window.open`, `history` and URL attributes set by scripts under the button.
  - CSS served as `text/plain` is sent as `text/css`; no `nosniff` under `/lan/`.
  - Isolated panels: their cookies get `SameSite=None; Secure` and same-panel requests carry them
    (CORS with credentials, preflight answered), so logins work in the sandbox.
- Phones (≤ 720 px): widgets are one column in the tab's own phone order and size to their content
  (no PC widths and heights); a strip on the right is left free for scrolling the page. Editing on a phone
  only changes the order and which widgets are in the tab (`order` in the tab's layout); PC positions
  and sizes stay. Narrow-screen fixes for tables, the map, jcoin progress, social privacy and chats.
- Map: the Residence list opens from a 领地 button as a dialog. "+n" in 成员 / 我的权限 expands on click
  (the hover version flickered). Flags set to false show red, true ones green, as in the game
  (plugin 2.12.0-beta.3 sends `denied`; older plugins only the green ones).
- 服务器性能历史: each kind of tab has its own list.
  - BungeeCord proxies (plugin 2.12.0-beta.3, `web.perf` on the proxy): players and their ping,
    sub-servers reachable / total and the proxy's ping to them, CPU, memory, disk and the proxy folder.
  - 机器人后台 (owners only): Matrix latency of the route in use and of each probe target, working /
    total routes (`network.route_selection`), connected MC servers, process / machine CPU and memory, disk,
    and the space taken by the program, modules, data, configs and logs (measured every 30 minutes).
- Shell: `ModuleContext.layout` (read-only) for modules that need the backend's folders.

## 2.12.0-beta.2 - 2026-12-19

Pre-release. Shell and plugin 2.12.0-beta.2 (Paper and proxy code changed), module_MCwebsite 2.11.0-beta.2.

- module_MCwebsite: 多服运算排行榜 显示格式. 检查并预运算 works the formula out over the top 100 of each board
  and lists how each source server shows its scores; the creator can show the results the same way, e.g.
  play time as "3天 2小时" or "3d 2h" (weeks … seconds in Chinese / English / German / Japanese, `h:mm:ss`;
  scores in seconds, ticks or milliseconds). A new board is worked out in advance on the first 保存.
  New column `combo_boards.display`, added on start.
- Fix: 多服运算排行榜 got no rows from a server with a long ajLeaderboards board, and that server's
  plugin was disconnected ("与机器人后台断开: 关闭码 1009"). A page of 500 rows is about 100 KB, over the
  bot's 64 KB limit for one message.
  - module_MCwebsite asks for 100 rows at a time (works with every plugin version).
  - The plugin ends a `web.leaderboard.page` page at about 40 KB (`hasMore`, the caller goes on).
  - Paper and proxy plugin: a reply over 64 KB is sent as an error reply ("回复有 … KB，超过机器人后台的
    64 KB 上限") and any other too-big message is dropped with a warning, so the connection stays up.

## 2.12.0-beta.1 - 2026-12-19

Pre-release. Shell and plugin 2.12.0-beta.1 (Paper and proxy code changed), module_MCwebsite 2.11.0-beta.1.

**Not compatible with module_MCwebsite before 1.5.0** any more: the plugin no longer answers the requests
only those used (`web.skin.library.list` / `add` / `remove`); `website.skin-library` is gone from both
plugin configs. The proxy's `proxy.servers` (never used by the backend) is gone too.

- Plugin: `MatrixBridgePlugin` split by job: `placeholder/Placeholders`, `format/OutboundRenderer` (and
  `format/OutboundText`), `bridge/InboundMessages`, `bridge/ControlMessages`, `bridge/OutageNotices`,
  `bridge/Features`. No change in behaviour.
- module_MCwebsite 2.11.0-beta.1:
  - 其他功能 widget: owner-set buttons that open LAN panels (UPS …) in a new tab through the website
    (`/lan/<session key>/<random name>/…`; LAN addresses only; self-signed https accepted; sandboxed by
    default, per button; WebSockets; cookies and redirects kept under the button; audit `links.*`).
  - 多服运算排行榜: a board changed or deleted while it was being worked out no longer gets the old formula's
    result saved; names must be unique and not a bare number (jcoin's `combo` condition finds boards by id or name).
  - 服务器性能历史: old samples expire after `performance.keep_days` also while sampling is turned off.
  - Removed code nothing called any more (the 1.4 server skin records, the old server drop-down, …).
- `--fake` module 1.1.0: answers `web.perf`.
- Backend tests renamed by feature (`test_shell_*`, `test_mcserver_*`, `test_web_*`, `test_jcoin_*`, `test_social_*`).
- docs: ARCHITECTURE.md (where everything lives, what to change for common additions), lan-panels.md;
  protocol.zh-CN.md had an old half copy in front of the current text; both protocol documents list the
  requests added since 2.2.0.

## 2.11.0 - 2026-12-18

Stable release. Shell and plugin 2.11.0 (Paper code changed; proxy code as in 2.7.3), module_MCwebsite 2.10.0,
module_jcoin 1.6.0.

- Plugin: `web.perf` (TPS, MSPT, process / machine CPU, heap, entities, loaded chunks, players and their
  average / highest ping, disk use, world folder size measured off the server thread every 30 minutes);
  `web.leaderboard.page` returns up to 500 rows per request. Feature `web_perf`.
- module_MCwebsite 2.10.0 (`config_version` 13):
  - 多服运算排行榜: formulas over several servers' ajLeaderboards boards (`[server:board]`, + - * / ^ !,
    functions, constants, named lines, negative values, 0–6 decimals), worked out and sorted by the
    website from every server's whole board, players merged by name, read-only. Results per board and
    period, refreshed in the background after `leaderboards.combo_refresh_seconds` with a progress bar;
    unreadable servers lend their last rows. Created / changed / deleted by owners or OPs of every server
    used; formulas public on request, `[server:board]` names only to that server's OPs. Followable like
    other boards (source `combo`); website service `combo_score()` / `combo_boards()`.
  - 服务器性能历史 widget (OP): server tabs (greyed where not OP), metric list, SVG charts over
    1 h – 30 days; samples every `performance.interval_seconds`, kept `performance.keep_days`. Latency:
    players' ping, backend ↔ plugin round trip, proxy → sub-server ping.
  - Appearance variables `--chart-1`…`--chart-4`, `--chart-grid`, `--chart-bg`, `--progress-fill`
    (built-in looks revision 3).
- module_jcoin 1.6.0: task condition `combo <id-or-name> [period] <op> <value>` (needs module_MCwebsite
  2.10.0; shown in the dependency table), `start period` works with it.

## 2.10.0 - 2026-12-18

Stable release. Shell and plugin 2.10.0 (Paper code changed; proxy code as in 2.7.3), module_MCserver 1.10.0.

- Behind the proxy, sub-servers send their own chat to Matrix again. Since 2.6.0 the proxy reported
  all chat, without the sub-server's `message-format` layout, so Matrix showed the backend default
  `[server]<player> message` (and ignored the sub-server's `events.player-chat`). A 2.10.0 plugin
  announces `proxied_chat`; the backend answers `serverChat: true` in `bridge_policy`, takes that
  server's chat and drops the proxy's copy (relayed to standalone servers only, not back into the
  proxy's network). Joins / quits and the website's public channel stay the proxy's. Older plugins,
  or a sub-server whose plugin is not connected, keep the proxy's line. A binding made through the
  proxy counts for the sub-server's own chat.
- Plugin: `binding.unbound-chat-hint-enabled` switches the in-game hint for unbound players (new
  installs: off). `config-version` 6: an old file gets `true` if its hint text was set (or left at the
  default) and `false` if it was emptied; an emptied text gets the default text back.
  `plugin_settings` may set it too.
- module_MCserver 1.10.0 (`config_version` 5):
  - `binding.unbound_reminder` (default `true`): the Matrix-side “你还没有绑定 Minecraft 玩家 ID” notice.
  - `matrix.ignored_users`: Matrix accounts (other bots) that are never reminded and whose room
    messages and media are not forwarded to the game, even when bound. Their `#` commands still work;
    their bound players' game chat is forwarded as usual.

## 2.9.0 - 2026-12-18

Stable release. Shell 2.9.0 (the plugin is only renumbered: Paper code as in 2.8.0, proxy code as in
2.7.3), module_MCwebsite 2.9.0, module_jcoin 1.5.0.

- Shell 2.9.0: a module zip or folder in `module/` whose name starts with `--` is not loaded; the
  console warns about it and `module` / `#module` list it under “未启用列表”
  (`ModuleContext.disabled_modules()`); `module update` leaves it alone.
- `backend/modules_src/--fake`: the --fake module, a stand-in for module_MCserver with fake servers,
  players and plugin answers for debugging the website (`config_fake.yml`; console `fake join|quit|up|down`).
  Rename it to `fake` to use it; it refuses to start next to module_MCserver. Not released.
- module_MCwebsite 2.9.0: 服务器概况 has a section 历史注册服务器 (OPs only): servers registered with
  the backend that are not connected, with their last connection; 用户反馈 lists the switched-off
  modules as （未启用）.
- module_jcoin 1.5.0:
  - No ticked server now means no server (it used to mean every server). Tasks saved before get,
    once, the servers of their `server` line or every registered server. The editor has 全选 / 全不选.
  - A plugin dependency table per task (PlaceholderAPI / ajLeaderboards / Parkour per ticked server,
    module_social for `team contribute`), shown in the editor (检查依赖, and before saving: problems
    are listed first, a second click saves anyway) and in 代币管理. Problems are grouped by source:
    代币模组 (the backend: module_MCserver / module_social, a plugin too old for coin tasks),
    任务设置 (conditions, nothing ticked, ticked servers gone or offline) and 任务所需插件 (servers).
  - A task is checked only on ticked servers that have every plugin it needs; when none can, it is
    paused (暂停检测), not failing silently. States: 正常 / 部分服务器可检测 / 等服务器上线 /
    未勾选服务器 / 暂停检测.
  - 任务 widget: server tabs (全服共通 + each server, remembered). 全服共通 is worked out from the
    servers connected now. Tasks that cannot be checked are greyed (暂未开放 / 服务器未连接 /
    暂停检测); the reasons are shown to coin managers only.
  - Its styles are in `jcoin.css` of the module (works with older module_MCwebsite).

## 2.8.0 - 2026-12-18

Stable release. Shell and plugin 2.8.0 (Paper edition; the proxy edition is unchanged since 2.7.3),
module_MCwebsite 2.8.0, module_social 1.8.0, module_jcoin 1.4.0.

- Shell 2.8.0: `ModuleContext.modules()`, every loaded module with its version and state.
- Plugin 2.8.0 (Paper): `web.parkour` (Parkour by A5H73Y: courses and each player's best time, paged)
  and `web.leaderboard.page` (one page of an ajLeaderboards board), both off the server thread.
- module_MCwebsite 2.8.0:
  - 用户反馈: three groups, 后台外壳 / 后台模块 (every loaded module, from the shell) / 前端插件.
  - Leaderboards: tabs for 网页排行 and each server (remembered); periods on the left (scrolling),
    `|`, then 设置排行榜查看 and 刷新 on the right; boards from other modules (jcoin), ajLeaderboards
    and Parkour; 详细 pages through a whole board 10 at a time; the follow dialog is a tree
    (web rankings / each server → boards) with the followed boards grouped by server. Follows now
    carry a source (`ajlb` / `parkour` / `web`); old ones are read as ajLeaderboards.
  - Map and leaderboard widgets no longer need dynmap / ajLeaderboards to be on the page; what is
    missing is said inside, in red, only to OPs of the server concerned.
  - Inventory widgets: horizontal server tabs listing every server; servers without OpenInv are
    grey and cannot be picked. Map, inventory and leaderboard tabs are remembered per account
    (`PUT /api/prefs`; guests: the browser).
  - Account info: no 网页身份 row (the OP badges per server say it).
  - Widget tags: 含OP功能 / 含Owner功能 / 仅OP可见 / 仅OP可见-含Owner功能 / 仅Owner可见 instead of
    “OP 组件” (`extras` on widgets, also for extensions).
  - Plugin check: the optional-plugin analysis speaks only about the server itself; refreshing after
    检查最新版本 keeps the scroll position (any widget refreshing itself does).
  - Extensions may give web rankings: `async leaderboards(viewer)`.
- module_social 1.8.0: the public channel's relay groups are horizontal tabs in the top bar with
  unread counts (the choice is remembered); opening a channel marks and scrolls to the first unread
  message (以下是新消息), switchable separately for the public channel, direct messages and team
  channels (on by default).
- module_jcoin 1.4.0: the coin ranking moved to the leaderboard widget (网页排行), admins listed as
  “不参与”.

## 2.7.3 - 2026-12-16

Stable release. Shell and plugin 2.7.3, module_social 1.7.3.

- Plugin 2.7.3 (proxy edition only; the Paper edition is unchanged since
  2.7.2): public-channel lines are sent as the message only, like the Paper
  edition's default `chat-format: "{message}"`. Before, the proxy put
  "name: " in front, so the website bubble showed the name twice.
- module_social 1.7.3: drops that "name: " prefix itself when an older proxy
  plugin sends it, and removes it once from public-channel lines already stored.

## 2.7.2 - 2026-12-16

Stable release. Shell and plugin 2.7.2, module_MCserver 1.9.1,
module_MCwebsite 2.7.2, module_social 1.7.2.

- Plugin 2.7.2 (Paper and proxy): new request `web.groups`, a player's
  LuckPerms groups (primary group, inherited groups with display names,
  prefix), looked up off the server thread; LuckPerms is reported in the
  integrations.
- module_MCserver 1.9.1: `player_bindings()`, every Matrix binding of a player.
- module_MCwebsite 2.7.2:
  - Account info: the Matrix binding is one row at the top (it belongs to the
    account); each server shows the player's LuckPerms groups and an OP badge
    when the player is OP there; proxies with LuckPerms show their groups.
  - Plugin check: fixed "null" between the latest version and its status;
    sub-servers where the viewer is not OP say so instead of asking for the
    plugin; an optional-plugin analysis by role lists what is missing and which
    website features it affects (network-wide features covered by another
    server are marked); this project's plugin shows "仅版本跟进" when a newer
    release has the same code (release notes carry
    `<!-- plugin-code: paper=<version> proxy=<version> -->`).
- module_social 1.7.2: forgiving someone on the blacklist, lifting a channel
  ban and removing someone from a team blacklist ask first, with a friendly
  message.
- Shell 2.7.2: translations.

## 2.7.1 - 2026-12-16

Stable release. Shell and plugin 2.7.1 (no plugin code changes),
module_MCwebsite 2.7.1, module_social 1.7.1.

- module_MCwebsite 2.7.1: in a BungeeCord network the website no longer falls
  back to a server without AuthMe while the auth server has not (re)connected;
  the login page names the auth server it waits for. Among servers with AuthMe
  one with every required plugin is preferred. The backend logs whenever the
  server used for website logins changes, and `MCwebsite` status shows it.
- module_social 1.7.1: the read position is kept per relay group. The public
  channel's management dialog lists the game-chat switches by relay group
  (with rename for owners) and has a tidier mute / ban form.
- Shell 2.7.1: translations.

## 2.7.0 - 2026-12-16

Stable release. Shell and plugin 2.7.0, module_MCserver 1.9.0,
module_MCwebsite 2.7.0, module_social 1.7.0.

- Plugin 2.7.0 (proxy edition): every 30 seconds reads the listeners'
  `priorities` from BungeeCord's config.yml and `authServers` /
  `allServersAreAuthServers` from `plugins/AuthMeBungee/config.yml` (nothing
  else of it), and reports each sub-server's `priority` and `authServer`.
  AuthMeBungee is listed in the proxy's integrations.
- module_MCserver 1.9.0: `networks()` has `priority`, `authServer` and the
  network's `relayGroup`; servers have `relayGroup`; new `groups()`,
  `rename_group()`, `group_name()` (relay groups keep their id, the owner can
  give them a display name); console `server group [<group> <name>]`.
- module_MCwebsite 2.7.0: website login picks AuthMeBungee's auth servers
  first, in the proxy's priority order. The plugin check has two columns
  (server list, plugin details), keeps the category filter, judges required
  plugins by role (proxy: AuthMeBungee + SkinsRestorer; auth servers and
  standalone servers: AuthMe + PlaceholderAPI; other sub-servers:
  PlaceholderAPI) and looks up latest versions only when asked (all, or one
  plugin with its own "检查" button).
- module_social 1.7.0: one public-channel view per relay group, picked in the
  channel's top bar; website messages and red packets go only to that group's
  servers; game lines are filed under their server's group (older lines are in
  the backend's group). Elevated owners can rename a group.

## 2.6.2 - 2026-12-16

Stable release. Shell and plugin 2.6.2, module_MCserver 1.8.3,
module_MCwebsite 2.6.1.

- Plugin 2.6.2 (proxy edition): pings every sub-server every 30 seconds (a
  server list ping) and reports `reachable`, the latency or the error in its
  sub-server list. The proxy-config.yml example uses
  `server create proxy 群组服 main`.
- module_MCserver 1.8.3: each sub-server in `networks()` has a `state` from
  the proxy's ping and its own plugin's connection: ok, unreachable (plugin
  connected, proxy cannot reach it: wrong address or firewall), no_plugin,
  plugin_offline (registered, plugin not connected), down (not running),
  unknown (proxy offline or older than 2.6.2).
- module_MCwebsite 2.6.1: the server overview and the plugin check show that
  state ("未装插件", "插件未连接后台", "未运行", "代理连不上", "状态未知")
  with the reason, the proxy's error or latency; a sub-server that is down
  shows "—" players. A sub-server used to be "未装插件" even when it was
  simply not running.
- Shell 2.6.2: translations.

## module_MCserver 1.8.2 - 2026-12-16

- `server create <id> <name> <group> [token]`: the relay group is now
  required and comes before the token (`group=main` is accepted too). Without
  it the console explains the syntax and names the backend's relay group.
  This replaces 1.8.1's optional `[group=<group>]`.

## module_MCserver 1.8.1 - 2026-12-16

- `server create <id> <name> [token] [group=<group>]`: the relay group can be
  given (default: the backend's relay group, as before).
- `server modify <id> group <group>` changes it. A group other than the
  backend's one only relays between its own servers and does not reach the
  Matrix room; the console says so.

## 2.6.1 - 2026-12-16

Stable release. Shell and plugin 2.6.1 (plugin: no code changes),
module_MCserver 1.8.0.

- module_MCserver 1.8.0: backend console command `server`:
  - `server list`: registered servers with name, relay group, online / offline
    / proxy state and last connection.
  - `server create <id> <name> [token]`: registers a server in the backend's
    relay group; without a token one is generated and shown once.
  - `server modify <id> name <name>`: sets the display name (the plugin's
    server-name no longer overrides it; `-` goes back to the plugin's name).
  - `server modify <id> token [token]`: rotates the token (generated when
    omitted); the old token stops working and the current connection is
    closed.
  - `server remove <id> confirm`: deletes the registration (without
    `confirm` only explains); bindings and history stay.
- Shell 2.6.1: `Database.delete_server` (needed by `server remove`).

## 2.6.0 - 2026-12-16

Stable release. Shell and plugin 2.6.0, module_MCserver 1.7.0,
module_MCwebsite 2.6.0, module_social 1.6.0, module_jcoin 1.3.4.

- Plugin 2.6.0: **BungeeCord / Waterfall proxy edition** in the same jar
  (`bungee.yml`; Paper still reads `plugin.yml`). The proxy connects as its
  own server (`role: proxy`) and reports its sub-servers. It owns chat, joins
  and quits for the whole network (labelled with the sub-server), relays chat
  between sub-servers by group (`cross-server-chat`: format
  `&7{servername}-{playername}:{msg}`, optional LuckPerms `{prefix}`,
  `groups`, `default-group`, `exclude`; chat is never cancelled), shows Matrix
  / website / relay messages to players, answers `#list` per sub-server and
  serves the website's skins through SkinsRestorer on the proxy (UUIDs:
  online players, Mojang for online-mode proxies, else offline UUIDs).
  `/matrixproxy` shows the status, `/matrixproxy reload` reloads.
- Plugin 2.6.0 (Paper): behind a connected proxy (bridge_policy `proxied`)
  the plugin stops sending chat / join / quit and the social copies; deaths,
  advancements and website requests are unchanged. The connection code no
  longer depends on Bukkit (shared with the proxy edition).
- module_MCserver 1.7.0: networks. Sub-servers are linked to the proxy when
  their server id (or display name) equals the sub-server's name in the
  proxy. While the proxy is connected, linked sub-servers get `proxied` in
  their bridge policy, their chat / join / quit copies are dropped, and group
  messages (Matrix, relays, `#list`) go to the proxy instead. A binding made
  on the sub-server counts for the proxy's events. The online board and
  `#ping` leave the proxy out. New `minecraft.networks()`; `servers()` and
  `known_servers()` carry `role` and `proxiedBy`. The last sub-server list is
  kept while the proxy is offline.
- module_MCwebsite 2.6.0: the server overview groups each network's
  sub-servers (also those without the plugin: "未装插件"). The plugin check
  lists the proxy's plugins, then each sub-server, with a note where the
  plugin is missing. Website requests never go to a proxy, except skins when
  SkinsRestorer runs on the proxy (then only there); the authentication server
  is never the proxy.
- module_social 1.6.0: public-channel lines through the proxy carry their
  sub-server (unlinked ones: `<proxy>/<name>` with the proxy's display name);
  social requests skip sub-servers behind a connected proxy.
- module_jcoin 1.3.4: the admin server table leaves proxies out.

## 2.5.3 - 2026-12-16

Stable release. Shell and plugin 2.5.3 (plugin: no code changes; shell:
translations), module_MCserver 1.6.0, module_MCwebsite 2.5.3, module_social
1.5.0, module_jcoin 1.3.3.

- module_MCserver 1.6.0: `minecraft.known_servers()` lists every registered
  server, connected or not (the backend's own server table: the server id the
  plugin connects with, checked against its own token, the display name,
  online, last seen).
- module_social 1.5.0:
  - Game messages from a server that is offline keep its name, drawn grey (a
    server the backend no longer knows: grey "OfflineServer"); it used to show
    the raw server id in the accent colour.
  - 清除格式 in the chat input works again: the toolbar buttons used the
    selection saved by the last colour / emoji panel instead of the current
    one. It now removes every inline format (bold, colours, gradients,
    spoilers) of the selection, splitting formats that reach outside it; with
    nothing selected it clears the whole message. Gradients skip emoji (they
    keep their own colour), in the chat and in Markdown.
  - Markdown 清除格式 (profiles, team notices) pairs the HTML tags: a format
    that reaches outside the selection is closed before it and reopened after
    it, so no tag is left unbalanced; selections ending inside a tag are fine.
  - The profile popup is wider, with two columns when there is room: avatar,
    name, status, buttons, the 3D skin (a switch in the editor, on by
    default), online / team / follows and the page list on the left, the text
    scrolling on the right; one column on narrow screens. `{{skin_3D}}` left
    the example template (it still works).
- module_MCwebsite 2.5.3: item tooltips show in profiles drawn with their
  owner's CSS (the popup is a Shadow DOM; the tooltip went behind it).
- module_jcoin 1.3.3: offline servers keep their names in the task list, the
  task editor and the server table (marked 离线); tasks keep them as before.

## 2.5.2 - 2026-12-15

Stable release. Shell and plugin 2.5.2 (plugin: no code changes; shell:
translations), module_MCwebsite 2.5.2, module_jcoin 1.3.2, module_social
1.4.2. module_MCserver stays 1.5.0.

- Notices, error messages and text questions are dialogs in the page's look
  too, instead of the browser's alert() / prompt() boxes. core.js adds
  `alertDialog(text, { title })`, `errorDialog(error)` (title 操作失败) and
  `promptDialog(title, label, { value, ok, placeholder, maxLength })`
  (resolves the text, or null when cancelled; Enter submits). Converted:
  registration success, 文件分享 (tag rename, errors), 排行榜 (display
  name), 皮肤 (renaming a copy, asking to delete from the library), 自定义
  CSS (notices, errors), 会话 / 安全 / 插件 / 导出 / 生日管理 errors, 代币
  (new / renamed tags, 立即检测 result, errors) and the social widgets
  (调用他人的 Markdown, the 私信 hint, team request notice, chat errors).
  jcoin and social fall back to the browser's boxes with MCwebsite older
  than 2.5.2.

## 2.5.1 - 2026-12-15

Stable release. Shell and plugin 2.5.1 (plugin: no code changes; shell:
translations), module_MCwebsite 2.5.1, module_jcoin 1.3.1, module_social
1.4.1. module_MCserver stays 1.5.0.

- Confirmations everywhere are a dialog in the page's look (the player's own
  CSS applies) instead of the browser's confirm() box: `confirmDialog(title,
  text, { ok, danger })` in core.js, used by 组件箱 (deleting a tab), 文件分享
  (paid download, deleting), 安全 (deleting log entries), 生日 / 生日管理,
  皮肤 (copies, the library), 自定义 CSS (discarding edits, clearing,
  overwriting, the public library), 代币 (transfers, examples, tags, tasks)
  and the social widgets (chat: deleting a message, leaving, channel bans).
  jcoin and social use it when MCwebsite 2.5.1+ is installed and fall back to
  the browser's box on older versions.
- The 0.4.x deployment scripts (deploy-0.4.*.ps1, install-0.4.9.sh,
  deploy.local.example.psd1, deploy/) moved to docs/legacy/ with a README;
  they now take the repository root as the project folder.

## 2.5.0 - 2026-12-14

Stable release. Shell and plugin 2.5.0, module_MCwebsite 2.5.0, module_social
1.4.0, module_jcoin 1.3.0, module_MCserver 1.5.0 (jcoin, MCserver and
MCwebsite have the same code as 1.3.0-alpha.1, 1.5.0-alpha.1 and
2.5.0-alpha.3; module_game and module_demo stay 1.1.0-alpha.1).

Since 1.4.1, the last stable release (details in the pre-release entries below):
- Website: themes with variables, custom CSS with a public library, review,
  checks and traceable versions; the 组件箱 layout; languages (简体中文,
  繁體中文, English, 日本語, Deutsch); HTTPS; per-server OPs and owner IDs;
  birthdays; leaderboards; the dynmap map with Residence claims; the skin
  library and 3D skins; file sharing; data export; registration from the
  login page; owner-only password resets.
- module_jcoin: coins, transfers with tax, tasks with conditions, limited-time
  tasks and reward commands, placeholders.
- module_social: profiles (Markdown with formats, pages and variables, drawn
  with the owner's CSS), the public channel linked with every server's chat,
  follows / friends and private messages linked with whispers, red packets,
  privacy settings, blocks, exports, and teams (channel, contribution pool,
  upgrades, subsidies, join approval, blacklist, member history, time
  limits).
- Plugin: everything the website needs from the servers (ViaVersion,
  Residence, ajLeaderboards, SkinsRestorer, AuthMe, Slimefun backpacks,
  PlaceholderAPI).

Changes since 2.5.0-alpha.4:
- social: every confirmation in the social widgets is a dialog in the page's
  look (joining a team, creating one, contributing, deleting the pool log,
  blocking a player, replacing the profile text, deleting an attachment);
  before, some used the browser's own box.
- Refactoring (same behaviour): the team widgets moved from web/social.js to
  web/teams.js; the shared helpers (status line, error handling, the
  confirmation dialog) live in web/common.js; the team tables of social.db
  moved from store.py to team_store.py (a mixin of SocialStore).
- README: the current version line was still 1.3.1-alpha.1.

Upgrading from 1.4.x: replace the plugin jar on every server, update the shell
(`update check`, `update confirm`), then `module update` (MCwebsite, MCserver);
`module install jcoin` and `module install social` add the new modules.

## 2.5.0-alpha.4 - 2026-12-14

Pre-release (alpha). Shell and plugin 2.5.0-alpha.4 (plugin: no code
changes; shell: translations), social 1.4.0-alpha.4. MCwebsite stays
2.5.0-alpha.3.

social 1.4.0-alpha.4
- Creating a team is no longer limited after leaving one (a disbanded
  team's coins are not returned, so there is nothing to bypass); the 24 h
  limit applies to joining only.

## 2.5.0-alpha.3 - 2026-12-14

Pre-release (alpha). Shell and plugin 2.5.0-alpha.3 (plugin: no code
changes; shell: translations), module MCwebsite 2.5.0-alpha.3, social
1.4.0-alpha.3.

MCwebsite 2.5.0-alpha.3
- i18n: a value inside a translated pattern may itself match one more
  pattern (“还要 {1}” with “1 小时 58 分钟”).

social 1.4.0-alpha.3
- New widget 团队-成员管理: roles (confirmed in a dialog), transfer, moving
  out, blacklisting; join requests (approve / refuse / blacklist); the team
  blacklist (search by name, add, remove; blacklisting a member moves them
  out); the member history (`team_events`: create, request, approve, reject,
  join, leave, remove, vice / member, transfer, block / unblock, inactive;
  kept `teams.member_log_days`, default 180). Owners view any team read only.
- 团队-管理 is about the team itself: name, join mode, the new “加入需要审批”
  switch, condition, notice, avatar, and 贡献库管理 (upgrade and subsidy on
  their own rows, the pool log).
- 团队-主页 lists every team for everybody, in a team or not: thumbnails that
  open the full avatar, 查看 (notice and members), 已加入 / 申请加入 /
  已申请 / 取消申请, a greyed 加入 where the team blacklisted you (the API
  answers 403 “你已被这个团队拉黑”), and “leave your team first”.
- Time limits: no leaving within `teams.leave_after_hours` (2) of joining;
  after leaving no joining another team (creating one is allowed) for
  `teams.join_again_hours` (24) and no coming back for `teams.return_days`
  (7). Being moved out does not count. Leaving is confirmed in a dialog.
- New tables team_requests, team_bans, team_events, team_leaves and the
  column teams.approval (added on start).
- Chat input: an emoji inserted next to coloured text keeps the default
  colour.

## 2.5.0-alpha.2 - 2026-12-14

Pre-release (alpha). Shell and plugin 2.5.0-alpha.2 (plugin: no code
changes; shell: translations), module MCwebsite 2.5.0-alpha.2, social
1.4.0-alpha.2.

MCwebsite 2.5.0-alpha.2
- Fixed a stray "null" between 下载 and 关闭 in the public CSS library's 信息
  dialog, and before 保存 in the slot editor of the slot in use. Dialog
  parts (`openDialog` tools / body / foot) now leave out null like `el()`.

social 1.4.0-alpha.2
- Profile Markdown: underline `__…__`, spoiler `||…||`, text colour and
  highlight (`<span data-mx-color>` / `<span data-mx-bg-color>`, `<font
  color>`, sub / sup …, allow-listed and built as DOM nodes), nested quotes
  and lists, checklists, GFM tables with alignment, code blocks with a
  language label, `<details><summary>` collapsible sections, `\` escapes,
  and `=== 分页 ===` page breaks with page buttons and 上一页 / 下一页.
- The profile and team-notice editors get the chat toolbar (formats, colour
  palette / custom / gradient, highlight, emoji, clear) plus block buttons
  (heading, quote, lists, link, table, code block, collapsible, divider,
  page break). The example template's second page lists every format.
- 团队-频道 is laid out like 公共频道 (title on top, messages filling the
  card, input at the bottom; owners' team picker above), same default size.
- Chat input: after applying a gradient the cursor moves after the text, so
  an emoji or typing no longer replaces it.
- The profile editor no longer shows "null" when the website has no CSS slots.

## 2.5.0-alpha.1 - 2026-12-14

Pre-release (alpha). Shell and plugin 2.5.0-alpha.1 (plugin: no code
changes), module MCwebsite 2.5.0-alpha.1, social 1.4.0-alpha.1 (jcoin stays
1.3.0-alpha.1, MCserver 1.5.0-alpha.1).

MCwebsite 2.5.0-alpha.1
- AuthMe passwords: the 管理员 widget (setting anyone's password without the
  old one) is now an owner widget; `POST /api/admin/password` needs an
  elevated owner (OPs of the login server could do it before). Players still
  change their own password with the old one in 账号安全.
- CSS traceability: the header is now a block, `@mcweb-css { key: value; }`,
  which looks like code but is skipped by browsers (not a CSS at-rule); the
  old `/* @mcweb-css … */` comment is still read. The example CSS and the
  built-in looks carry one (with this module's version as `web`).
- 检查 CSS (`POST /api/css/check`, the slot editor's 检查 button and the
  library's 信息): unknown / misspelt variables with suggestions, var() of
  variables that exist nowhere, class names and ids the website's own files
  never use, syntax errors, properties and values the browser rejects
  (CSS.supports), and the website variables a theme does not set — those
  added after its declared `web` version marked new (`ADDED` in
  css/builtin.py).
- Public CSS library 信息 (`GET /api/css/library/<id>/info`) for everybody:
  traceability info, declared version, check results (also of a change
  waiting for review). The author and OPs / owners edit name / category /
  description, download the CSS (and the pending version) and upload a new
  version from a slot or a .css file (`PUT /api/css/library/<id>/content`;
  players' versions wait for review).
- Grid view of the library: long descriptions are clamped instead of the
  buttons being cut off.
- `ext.registry.css_active(name)`: the CSS a player's website uses.

social 1.4.0-alpha.1
- The whole profile popup (title, buttons, content) is drawn with its
  owner's CSS. 主页外观 now defaults to the CSS the owner's own website uses;
  one of the owner's slots or the visitor's own look can still be chosen.
  Without CSS (default look or an empty slot) the visitor's look is used.
  Texts inside the styled popup are translated too.

## 2.4.0-alpha.1 - 2026-12-13

Pre-release (alpha). Shell and plugin 2.4.0-alpha.1 (plugin: no code
changes), module MCwebsite 2.4.0-alpha.1, social 1.3.0-alpha.1 (jcoin stays
1.3.0-alpha.1, MCserver 1.5.0-alpha.1).

Shell
- Language files: Japanese now covers about 1840 texts (1290 added); new
  texts in en / ja / de; zh-TW regenerated with OpenCC (s2twp).
- `tools/theme_css.py`: regenerates the variable blocks of style.css and
  social.css from one list (`--check` for CI / tests).

MCwebsite 2.4.0-alpha.1
- Themes: every colour that was hard-coded is now a variable (inputs,
  shadows, backdrop, links, top bar, inventory and tooltips, medals,
  birthdays, pins, warnings…). The three built-in looks (跟随系统 / 浅色 /
  深色) set all of them (built-in revision 2; slots loaded from a built-in
  look are offered the update like public CSS). Dark values are derived
  with color-mix so old light slots stay readable.
- The example CSS lists every variable with a note (light and dark) and
  every customisable element, grouped by page, top bar, buttons, cards,
  dialogs, login, overview / map, skin, inventory, leaderboards, birthdays,
  the CSS widget, file sharing and social.
- 生日管理: past birthdays (within `birthdays.past_days`) show as “N 天前”
  instead of “362 天”; the column is now “距离生日”.
- `/api/head/<name>.png?skin=1` returns the skin texture (for 3D views).
- Refactoring (same behaviour): `js/skinviewer.js` (the 3D stage, shared
  with module_social), `js/cssscope.js` (scoping CSS into Shadow DOM),
  `relative_day()` / `whenText()` shared by both birthday widgets,
  `ext.registry.viewer_settings / css_slots / css_slot` for modules.

social 1.3.0-alpha.1
- Chat: messages from game servers have grey names and dashed bubbles, web
  messages blue names; your own game messages are on the right like your
  web messages (also in HTML exports).
- The emoji / format buttons above the input follow the theme (they were
  white on light themes).
- Profiles: `{{skin_3D}}` shows the owner's 3D skin with the owner's
  viewer settings (background, pose, light…); it is in the template.
  “主页外观”: the visitor's own look or one of the owner's CSS slots 1–3,
  applied inside the profile only (Shadow DOM); external images, @import,
  expression() and the like are removed (attachments via
  `url("/api/ext/social/file/ID")` work).
- New social CSS variables (`--social-web-name`, `--social-game-name`,
  `--social-toolbar-text`, `--social-unread`…).
- Refactoring (same behaviour): channels.py split into channels / dms /
  packets / exports; schema migrations listed in `ADDED_COLUMNS`.

## module_social 1.2.0-alpha.2 - 2026-12-12

- Privacy: “everyone except my followers” and “everyone except people I
  follow” are gone from 个人主页 / 调用 Markdown / 生日 (following someone
  should never hide things from them). The choices are now 仅自己 / 仅好友 /
  我关注的人 (friends included) / 所有人. Saved old values fall back to
  仅自己, so nothing becomes visible to someone it was hidden from.

## 2.3.0-alpha.1 - 2026-12-12

Pre-release (alpha). Shell and plugin 2.3.0-alpha.1, module MCwebsite
2.3.0-alpha.1, jcoin 1.3.0-alpha.1, social 1.2.0-alpha.1 (MCserver stays
1.5.0-alpha.1). config_MCwebsite.yml config_version 12
(`login.allow_register`, `birthdays.past_days`).

Plugin
- `web.register.rules` / `web.register` (feature `web_register`): registers
  an AuthMe account with the same checks as `/register`, read from
  `plugins/AuthMe/config.yml` (registration enabled, name length and
  characters, AllowedRestrictedUser, maxRegPerIp with the visitor's IP,
  country protection, AuthMe's password rules); saved through AuthMe's data
  source and hash. Tested against AuthMe 5.7.0 and 6.0.1.
- `jcoin.commands` (feature `jcoin_commands`): runs task reward commands as
  the console with delays, PlaceholderAPI resolved for the player (online
  or offline), optionally only when the player is online.

MCwebsite 2.3.0-alpha.1
- Registration from the login page: a short lesson on /reg, /login and
  /changepassword, a quiz that must be answered correctly, name + password
  typed twice; on success a reminder to remember the password and back to
  the login page with the name filled in. 10 attempts per IP per hour;
  audited (`account.register`).
- Birthdays: also the last `birthdays.past_days` days (default 5);
  visibility follows module_social's new privacy setting.
- File sharing: SHA-256 shown for every file (click to copy) and a dialog to
  verify a local file in the browser or with certutil / Get-FileHash /
  shasum / sha256sum; a note encourages passing files on. With jcoin,
  downloads cost coins per MB (rounded up; free again for 24 hours after
  paying; managers download free) and the part past a threshold is
  limited to X MB/s (at most 2 limited downloads per player). Settings in
  “价格与限速” (audited as `share.settings`).
- Languages: English covers the whole website again; 繁體中文 regenerated;
  日本語 and Deutsch grow from 192 to 547 texts.

jcoin 1.3.0-alpha.1
- Enabled servers per task (intersected with `server` condition lines).
- Reward commands (same syntax as birthday gifts, `{player}` `{task}`
  `{server}` `{date}` and PlaceholderAPI) on a chosen server, optionally
  waiting until the player is online there; pending commands are listed
  and dropped after 30 days.
- Limited-time tasks: open dates such as `12-24~12-26`, `2027-01-01`,
  ranges across the new year; shown 7 days ahead as a preview; a one-time
  limited task can be done again each time it opens. New example tag
  “节日” with “圣诞节在线 10 分钟”.

social 1.2.0-alpha.1
- A conversation with yourself (“我自己”): notes only you see, never sent
  into the game; red packets there are refused when claimed and refunded.
- Conversations ordered by the newest message; pins (pinned first, also by
  newest message).
- Privacy: follow = everyone / only people I follow / nobody (the odd
  “everyone except followers” becomes “everyone”); DMs = friends / only me
  and owners; new “who can see my birthday”.

## 2.2.0-alpha.1 - 2026-12-12

Pre-release (alpha). Shell and plugin 2.2.0-alpha.1, module MCwebsite
2.2.0-alpha.1, jcoin 1.2.0-alpha.1, social 1.1.0-alpha.1 (MCserver stays
1.5.0-alpha.1). config_social.yml config_version 2 (`channel.game_format`).

Languages (shell + MCwebsite)
- 🌐 in the top bar (also for guests and on the login page): 简体中文,
  English, 繁體中文（台灣）, 日本語 and Deutsch. The website is written in
  Chinese; `lang/<code>.json` in the backend maps those texts (with `{0}`
  for values) to another language, falling back along `_meta.fallback`
  (ja / de → en) and then to Chinese. `DataAndConfig/lang/<code>.json`
  overrides or adds languages and survives shell updates. Texts the players
  wrote (chat, profiles, names, CSS…) are never translated.
  `tools/i18n_extract.py [--check]` lists the texts of the website.

Website
- Long logs show the 10 newest; “查看更多” opens pages (10–100 per page,
  jump to a page): recent logins, all / my sensitive operations, coin
  transactions (mine and all), task completion history.
- 排行榜 shows only followed boards: “设置排行榜查看” lists every board of
  every server with the counted variable, follow / unfollow and order them
  (synced with the account; guests keep them in the browser).
- 自定义 CSS: the public library opens in a dialog (list or grid); every
  “预览” button is drawn with that CSS (Shadow DOM). A `/* @mcweb-css … */`
  header is the CSS's traceability info (versions…), shown for slots and
  library entries; the example CSS starts with one filled with this
  website's versions. Slots loaded from a public CSS see newer revisions
  and can update, ignore this one or stop notices (per slot).

module_social 1.1.0-alpha.1
- Fixed: left chat bubbles were as wide as the name / time row; bubbles now
  fit their text on both sides.
- Format buttons show when they are active; one colour toolbox (Minecraft
  palette, any #RRGGBB, gradient over the selection); spoiler (click to
  reveal; &k in game, with a hint); the 44 emoji of the Minecraft font.
- Chats load the newest 100 messages and the next 100 when scrolled to the
  top, down to the oldest kept message.
- 🔍 筛选: by sender (also banned or former members), keyword / emoji, red
  packets or game chat, and a date range; “定位到原文” jumps to the message.
  Hidden and deleted messages follow the usual visibility.
- Red packets pay the transfer tax like transfers (rounded down).
- 关注与好友: friends get “发消息” (opens the 私信 widget, switching to its
  tab; asks to add the widget when it is not on the page); blocking is a
  red “!” that unfolds into 拉黑 on hover and asks before blocking. Profiles
  of friends also have “发消息”.
- Website lines in game follow `channel.game_format`
  (default `&8[web]{player_name}: &r{msg}`), rich text converted.
- CSS variables for the social widgets (`--social-danger`, bubble colours,
  red packets, highlight).

jcoin 1.2.0-alpha.1
- Paged transactions and completion history.

Plugin 2.2.0-alpha.1
- `social.say` renders `format` (`{player_name}`, `{msg}`).

## MCwebsite 2.1.0-alpha.2 - 2026-12-10

Pre-release (alpha), module MCwebsite only (shell and plugin stay
2.1.0-alpha.1).

- Reverse proxies without `server.public_url`: requests from this machine
  (Caddy / nginx on the same host), from Cloudflare and from
  `server.trusted_proxies` may forward the host the visitor typed
  (X-Forwarded-Host, Forwarded: host=), so the login no longer fails with
  "请求来源无效" when the proxy rewrites Host. A refused request names the
  browser's origin and the accepted ones (page and backend log).
- The visitor's IP (sensitive-operation log, login limits, sessions):
  X-Forwarded-For is read from the right past trusted proxies (the old
  left-most entry could be forged by the visitor), CF-Connecting-IP only when
  the request really came through Cloudflare (its published IP ranges). This
  machine is trusted without settings.

## 2.1.0-alpha.1 - 2026-12-09

Pre-release (alpha). Shell and plugin 2.1.0-alpha.1 (no shell code change
besides the version), module MCwebsite 2.1.0-alpha.1, MCserver
1.5.0-alpha.1, jcoin 1.1.0-alpha.1 and the new module social 1.0.0-alpha.1.
config_MCwebsite.yml config_version 11 (`management`; `owners` is now only
imported once).

Permissions (MCwebsite)
- OPs are per server: an OP manages only the data of servers whose op-list
  has them (other players' inventories, online players, plugin check,
  claims of everyone, leaderboard names, servers that birthday gifts run
  commands on). Every data server is asked; re-checked every 5 minutes.
- Owners: owner IDs (console `owner id list|add|remove`, the old `owners`
  list is imported once) must enter a one-time token from the console
  (`owner token get`, valid 10 minutes, activates one session once, then
  deleted; `owner token list`) in the 会话管理 widget. Without it they are
  players / OPs like everyone else. Removing an owner ID ends its elevation.
- Website-wide functions follow `management.<area>` (css, skins, share,
  birthdays, feedback, audit, jcoin, social): `owner` (default) or `op`.
- Extensions get `viewer.ops`, `viewer.server_op(id)`, `viewer.can(area)`,
  file uploads and file answers (`website.File`), heads (`/api/head/<name>.png`,
  `?body=1` for the whole skin), shared inventories and the birthday text.

Website
- 网页风格设计 is now 组件箱; the looks note is gone (it is in the Custom
  CSS widget). Logging out, other devices and owner elevation moved to the
  new 会话管理 widget (put on the first tab once).
- With module_social the birthday is set in the profile; the 生日 widget
  lists the coming birthdays.

module_social 1.0.0-alpha.1 (new)
- 个人主页: a Markdown popup with variables (profile fields, coins, team,
  counts, online, PlaceholderAPI values of the owner, head, whole skin, the
  owner's inventory, attachments); template and reuse of others' Markdown;
  gender, status, birthday; attachments compressed (re-encoded pictures,
  LZMA) into a visible 15 MB quota.
- 公共频道: rich text, powers (everyone 20, moderators 50, owner 100, guests
  0), mute (0 = forever), ban, hiding others' messages for moderators and
  the sender, edit / delete with history; every server's chat with its
  format and server name, web lines in game, per-server bridge settings;
  red packets (even / random with a standard deviation, refunded after 24 h).
- 关注与好友, 私信 (friends only; whispers in game ⇄ website), 隐私设置
  (default: only yourself), 黑名单 (原谅), 聊天记录导出 (HTML / TXT, also for
  banned or former members), owners read channels without joining.
- 团队-主页 / 团队-频道 / 团队-贡献榜 / 团队-管理: create for 5000 coins,
  join modes and conditions, leader / vice leaders / members with level
  caps, avatar (1000×1000 and 100×100), notice, contribution pool (tax),
  upgrades, subsidies, a pool log only owners delete (kept 30 days),
  inactive leaders (90 days) replaced by the top contributor.

jcoin 1.1.0-alpha.1
- 代币管理 follows `management.jcoin`; task condition `team contribute`;
  `spend` / `grant` / `BalanceError` for other modules.

MCserver 1.5.0-alpha.1
- `minecraft.add_event_listener(prefix, callback)` for plugin messages of
  other modules (social_chat / social_whisper / social_join).

Plugin
- `social.enable` / `social.say` / `social.tell`; feature `social`; chat
  lines, whispers between players and joins for module_social; `web.player`
  reports an online player's skin texture.

## 2.0.0-alpha.3 - 2026-12-09

Pre-release (alpha). Shell and plugin 2.0.0-alpha.3 (plugin fix only; no
shell code change besides the version). Modules unchanged (MCwebsite
2.0.0-alpha.2, jcoin 1.0.0-alpha.1, MCserver 1.4.0).

Plugin
- Fixed: the map's Residence list failed with "插件内部错误" on servers
  without WorldEdit / WorldGuard (`NoClassDefFoundError:
  com/sk89q/worldedit/bukkit/WorldEditPlugin`). Reflecting on Residence's main
  class resolves every method signature, some of which use those plugins'
  types; the plugin now goes through `ResidenceApi` instead.
- Residence 5.x keys claim members by player name (6.x by UUID): both are
  read, so members and "我的权限" also show on 5.x.
- Tested on Paper 1.21.4 with Residence 5.1.7.7 and 6.0.4.2 (CMILib
  1.6.1.4), including upgrading 5.1.7.7 claim data to 6.0.4.2.
- Unexpected errors while answering the website are logged with their stack
  trace, and the website shows the error type ("插件内部错误（…，详见游戏服务器
  控制台）").

## 2.0.0-alpha.2 - 2026-12-08

Pre-release (alpha). Shell and plugin 2.0.0-alpha.2 (no shell code change
besides the version), module MCwebsite 2.0.0-alpha.2 and the new module
jcoin 1.0.0-alpha.1 (both work on shell 1.3.0-alpha.1; the Residence list,
jcoin's task checks and its placeholders need plugin 2.0.0-alpha.2);
MCserver stays 1.4.0. config_MCwebsite.yml config_version 10
(`customization.max_pending_per_player` replaces `max_public_per_player`).

Website
- Custom CSS reworked (fixes the stylesheet in use and the editor getting out
  of step): three private slots per player (edit in a dialog, download,
  enable, request upload, clear); the slot in use shows a grey "启用中", an
  empty slot in use means the default look. The example CSS is a download.
  The public library can only be previewed and loaded into a slot (which is
  overwritten); it lists the built-in 跟随系统 / 浅色 / 深色 looks, which replace
  the theme option of 网页风格设计. Uploads are unlimited, at most
  `customization.max_pending_per_player` (5) wait for review at a time; a slot
  loaded from one's own entry can update it. Old settings (own CSS, the
  public entry in use, the light / dark theme) move into the slots on first
  use without changing the look. The global gap between widgets and grid
  lines moved into this widget.
- Code editor: line numbers no longer get cut off while scrolling; word wrap
  (no horizontal scrolling); highlighting changes colours only.
- 网页风格设计: OPs / owners open "依赖" on a widget's title bar to see the
  backend modules it needs, the plugins at least one MC server must have (or
  that it only needs the website) and optional plugins.
- Map: a server bar above the map; with Residence a pinned list below it of
  the claims the player owns or belongs to (OPs: all) with owner, members
  (first two, all on hover) and the player's flags; "传送" moves the map to the
  claim's world, position and a zoom that fits its size.
- Extensions: other modules add widgets, API routes (`/api/ext/<name>/…`),
  files (`/ext/<name>/…`) and 账号信息 lines through the new "website" service
  (see `ext/registry.py`). Placements of widgets whose module is not loaded
  are kept.

module jcoin 1.0.0-alpha.1 (new; needs MCwebsite)
- A currency bound to Minecraft names, integers in [-2147483646, 2147483647],
  stored in the shell's data folder (`data_jcoin/jcoin.db`) with a ledger of
  every change.
- 代币 widget: balance, rank, transfers (the tax rate set by OPs is taken from
  the amount, rounded down), top 10, own ledger. 账号信息 shows 代币余额.
- 任务 widget: tasks by tag, progress bars (e.g. `%player_level% >= 15`, start 0,
  value 2 → 2/15; or 0/1 and 1/1 when hidden), completion history filtered by
  tag; OPs view anyone's history. Online players are checked every
  `tasks.check_seconds`; a completed task pays its reward and says so in game.
- 代币管理 widget (OP / owner): coin name, tax rate, set / add anyone's coins
  (in the sensitive-operation log), a tag tree (add, rename, delete empty
  tags), tasks with tag, period (once / daily / weekly / monthly / every N
  hours), reward (negative allowed, may be hidden from players), description
  and conditions only admins see: `papi`, `ajlb`, `parkour finish`,
  `parkour best`, `server`, `start <n>|period`, `progress hidden|<n>`;
  "检查写法", "立即检测"; six example tasks, disabled.
- Placeholders `%jcoin_value%`, `%jcoin_top%` (server OPs and website owners
  are not ranked), `%jcoin_name%`, `%jcoin_top_<1-10>_name|value%`.

Plugin
- `web.residences` (Residence, by reflection), `jcoin.sync` / `jcoin.check` /
  `jcoin.notify`, the `jcoin` PlaceholderAPI expansion, Parkour's
  ParkourFinishEvent counted for tasks, ajLeaderboards scores per player;
  `hello.features` adds `jcoin`; Parkour is reported in integrations.

## 2.0.0-alpha.1 - 2026-12-07

Pre-release (alpha) of the next major version. Shell and plugin
2.0.0-alpha.1 (no shell code change besides the version), module MCwebsite
2.0.0-alpha.1 (works on shell 1.3.0-alpha.1; birthdays need plugin
2.0.0-alpha.1); MCserver stays 1.4.0. config_MCwebsite.yml config_version 9
(adds `customization.review` and the `birthdays` section; upgrades itself).
Saved page layouts stay valid: the 管理员 widget keeps its id; the audit log
moved to the new 敏感操作记录 widget, which has to be placed once.

Website
- Birthday widget: set one's birthday once (month and day, bound to the game
  name, public or not; changes go through an OP / owner) and see who has a
  birthday in the next `birthdays.upcoming_days` days.
- 生日管理 widget (OP / owner): change, clear or set anyone's birthday;
  birthday gifts: commands the console runs on chosen servers when the player
  is online on their birthday (once per server and day), written like an
  mcfunction with `#` comments, `wait <seconds>` and `{player}` / `{server}` /
  `{date}`; an example (title, announcement, particles, fireworks, a
  PlayerParticles line, a cake); "试发" runs a gift now for an online player.
  `birthdays.gift_role` (op / owner) decides who may edit gifts.
- File sharing: OPs pin files; pinned files come first in "全部文件" and in
  every tag, whatever the sort. OPs rename tags (files and sub-tags stay; the
  folder under share/ is renamed too).
- The 管理员 widget keeps the AuthMe password change; the audit log is its own
  widget, 敏感操作记录. On the day: a banner with confetti and
  fireworks on the page (once a day, "再放一次" in the widget), and in game a
  title, chat greeting, particles and sound on every server the player is on,
  announced to everyone there (once per server and day; `birthdays.*`).
  29 February is celebrated on 28 February in other years.
- Custom CSS: a Notepad++-like editor (line numbers, CSS highlighting with
  `--code-*` colours, line / column), showing the stylesheet in use (also a
  public one); a "示例 CSS" dialog with every variable and element of the
  site, to copy or put into the editor; the library says which entry is in
  use and greys out its "使用" button instead of hiding it.
- CSS library review (`customization.review`, on by default): players'
  entries, and their new content for listed entries, wait for an OP / owner
  ("通过" / "驳回"; "预览修改"); until then only the author and OPs see them.
- Leaderboards: OPs rename boards on the page (stored in website.db, before
  `leaderboards.names`); every board card is the same width and fits a
  16-character name and the value.
- Server overview: with ViaVersion (+ ViaBackwards / ViaRewind) the version
  column shows the client range that can join; ProtocolSupport and Geyser /
  floodgate are named.
- Dialogs: title and filters stay on top, buttons at the bottom (skin
  library upload, forms), only the middle scrolls.
- Wider custom fonts: buttons, chips, badges and headers no longer wrap a
  few characters; share tiles and the tag tree wrap long names inside.
- Plugin detection: ajLeaderboards, ViaVersion, ViaBackwards, ViaRewind,
  ProtocolSupport, Geyser and floodgate count as optional for the website.

Plugin
- `web.birthday` (title, message, particles, sound; announcement; the gift's
  commands run as the console with their delays).
- `web.overview` adds `crossVersion` (ViaVersion's supported client versions
  by reflection; the other cross-version plugins by name).
- plugin.yml soft-depends on ViaVersion, ViaBackwards, ViaRewind,
  ProtocolSupport and Geyser-Spigot.

## 1.5.0-beta.2 - 2026-12-07

Pre-release (beta). Shell and plugin 1.5.0-beta.2 (no shell code change
besides the version), module MCwebsite 1.5.0-beta.2 (works on shell
1.3.0-alpha.1); MCserver stays 1.4.0. config_MCwebsite.yml config_version 8
(adds the `leaderboards` section; upgrades itself).

Website
- Leaderboard widget (ajLeaderboards, optional): every board the server has,
  the top entries (`leaderboards.top`, default 10) and the player's own rank
  and value, per period; common placeholders get Chinese names, boards can be
  renamed (`leaderboards.names`) or hidden (`leaderboards.hidden`); guests
  can view (`leaderboards.guests`); results cached `leaderboards.cache_seconds`.
- Inventory: item tooltips also inside container windows (Slimefun backpacks,
  shulker boxes: the modal dialog covered the tooltip); sizes 1–4 like the
  game's GUI scale (18 × scale px per slot) or automatic, kept in the browser.
- Skin library: tiles with a full-body front view, two columns on phones;
  "存到副本库" is greyed out for skins already among one's copies.

Plugin
- `web.leaderboards` (ajLeaderboards by reflection, works without Vault).
- plugin.yml soft-depends on Slimefun and ajLeaderboards, so they are enabled
  before the plugin reports its integrations.

## 1.5.0-beta.1 - 2026-12-06

Pre-release (beta). Shell and plugin 1.5.0-beta.1 (no shell code change
besides the version), module MCwebsite 1.5.0-beta.1 (works on shell
1.3.0-alpha.1); MCserver stays 1.4.0. config_MCwebsite.yml config_version 7
(adds `skins.library_per_player`; upgrades itself).

Website
- HTTPS from the website (owner, 网站状态 widget → 修改证书设置): self-signed,
  certificate files or Cloudflare Origin CA, with the hostnames, Cloudflare
  API token (stored in data_MCwebsite/certs/cloudflare-token.txt, never shown
  again), validity, renew-before days and route proxy, and step-by-step
  instructions for each mode (Cloudflare token permissions, SSL mode, proxied
  ports). The new certificate is obtained and checked first; only then are
  the `https` keys of config_MCwebsite.yml rewritten in place (comments kept,
  backup in config-backups) and the running site switched to it without a
  restart. `https.renew.command` cannot be set from the website.
- Skin library stored by the website (website.db) instead of SkinsRestorer's
  storage, which its public API cannot list and whose internals changed:
  players upload PNG files or their copies (unique names and contents,
  `skins.library_per_player`), download any entry, save it into their
  copies; uploaders ask for deletion, OP / owner delete or reject.
  The first start imports every AuthMe-registered player's skin that
  SkinsRestorer has stored (no Mojang lookups) into the library, and as the
  first copy of players who have none; OP / owner can import again.
- Copies are applied to the servers the player picks (or all). The texture
  Mojang signed is kept with the copy, so later applies skip MineSkin.
- Data export: "解析导出包" uploads one's own package with its password and
  shows every file as a tree: NBT (.dat) decoded with hints for common
  player-file keys, JSON, CSV tables, text and images. Nothing is kept.

Plugin
- `web.skin.of`, `web.authme.names`; `web.skin.apply` takes and returns the
  signed texture (`value` / `signature`).

## 1.4.1 - 2026-12-06

Fixes for the inventory view. Shell and plugin 1.4.1 (no shell code change
besides the version), module MCwebsite 1.4.1 (works on shell 1.3.0-alpha.1);
MCserver stays 1.4.0. No config changes. Vanilla textures are downloaded
again once (banner textures are now kept).

Website
- Items sometimes showed their name ("吊扇", "舞萌"…) instead of an icon: the
  page now keeps using the previous icon set while a changed one (a new or
  daily re-downloaded pack, a changed plugin pack list) is prepared, keeps the
  last plugin pack list when the server is busy, does not remember a failed
  render, and falls back to the vanilla icon before the name.
- Player heads are drawn as cubes (head and hat layer); they were a flat
  slab that looked like the top layer only. Old 64×32 head textures with an
  opaque hat area hide it, as the game does.
- Banners: base colour and every pattern layer instead of oak planks; click
  a banner for its recipe (crafting table, then one loom step per layer with
  the dye, the pattern item when needed, and the banner after each step).
- Glint follows the item's outline and is clearly visible; enchanted books
  always shimmer, potions with effects too (as before 1.19.4).
- Animated textures (.png.mcmeta) give animated icons (APNG), e.g. the
  turning blades of Nyaawork's ceiling fan.

Plugin
- Item names also from the item_name component; banner patterns.
- Slimefun backpacks: every known API shape is tried (`getAsync(ItemStack)`,
  `getAsync(ItemStack, Consumer, boolean)`, `getAsync(ItemStack, Consumer)`,
  `PlayerProfile.getBackpack`), and the error shown names the real cause.

## 1.4.0 - 2026-12-06

Release. Everything from 1.4.0-beta.1, plus the changes below. Shell, plugin
and modules MCserver / MCwebsite 1.4.0 (the modules work on shell
1.3.0-alpha.1; no shell code change besides the version).
config_MCwebsite.yml config_version 6 (upgrades itself); plugin config
unchanged (config-version 5).

Website
- Page design: while editing, every widget in the tab shows its real content
  under a grey shade (the mouse cannot reach the widget), so a size can be
  judged with what the widget actually shows. Widgets already loaded are
  reused when entering / leaving the editor instead of loading again.
- Inventory icons from resource packs that change only some items (furniture
  packs such as Nyaawork):
  - every texture / model / item definition of a pack is kept, wherever the
    pack puts them (`textures/nw/…`, `models/custom/…`); before only
    `item/` and `block/` folders were, so such models had no textures;
  - pack.mcmeta overlays are applied by the server's resource pack format
    (read from the client's version.json, or a table), so the 1.21.4+ item
    definitions a pack keeps in an overlay are used on 1.21.4+ servers and
    the CustomModelData overrides on older ones;
  - models made of elements are drawn the way the game draws them in a slot:
    every face of every element, element rotation, UV and face rotation, the
    model's display.gui transform, the game's GUI shading, back to front.
    Furniture, stairs, fences, anvils… now look like they do in game;
  - item-definition tints (constant, dye, potion, firework, map colour,
    custom_model_data defaults) and the game's own pre-1.21.4 tints
    (firework star overlay, leather);
  - items the packs do not change keep the vanilla textures.
- `inventory.extra_resource_packs`: more pack URLs layered on top (for packs a
  plugin pushes that server.properties does not list). Packs from a URL
  without SHA-1 are downloaded again once a day. Packs extracted by
  1.4.0-beta.1 are extracted again once.

Plugin
- Firework stars report their colour (the average of their colours).

## 1.4.0-beta.1 - 2026-12-05

Pre-release (beta). Shell and plugin 1.4.0-beta.1 (no shell code change besides
the version); modules MCserver 1.4.0-beta.1 and MCwebsite 1.4.0-beta.1 (both
work on shell 1.3.0-alpha.1); game and demo unchanged. Plugin config-version 5,
config_MCwebsite.yml config_version 5 (both upgrade themselves).

Plugin
- `web.plugins`: every plugin with version, enabled state and plugin.yml
  website / authors / dependencies, plus dynmap's web server port.
- Items: hidden enchantments, the glint override component, potion type,
  effects and the colour the game gives the bottle, player-head skins,
  shulker box and bundle contents, the Slimefun item id; contents of Slimefun
  backpacks (upstream `PlayerProfile.getBackpack` and the Chinese fork's
  `PlayerBackpack.getAsync`, by reflection; works for offline players).
- `web.pack.list` / `web.pack.read`: resource pack zips generated by
  ItemsAdder, Oraxen, Nexo, CraftEngine, ModelEngine, or listed in
  `website.resource-packs`, read in 32 KB chunks (only listed files).
- `web.skin.library.list / add / remove`: SkinsRestorer custom skins (listing
  uses SkinsRestorer's storage adapter; adding refuses a taken name or a
  texture another custom skin has). `website.skin-library: false` makes it
  read-only.

module_MCserver 1.4.0-beta.1
- Server info includes the IP the plugin connects from (used to reach dynmap).

module_MCwebsite 1.4.0-beta.1
- Page design ("网页风格设计", top right): own tabs, each widget in one tab,
  10-column grid of square cells with drag / resize, minimum sizes, no
  overlaps, optional gaps; phones get one column. Default: tab 首页 with the
  server overview. Only the visible tab's widgets load, with progress bars.
  The design panel holds the theme and sessions (log out, other devices).
  Replaces the settings dialog; the file sharing page is the last tab.
- Custom CSS widget and public CSS library (`customization.public_library`,
  `max_public_per_player`).
- Feedback widget: versions for everyone, link to the issue form
  (`.github/ISSUE_TEMPLATE/feedback.yml`), new-issue notice for OP / owner
  (`feedback.*`). The site widget no longer shows the module version.
- Map widget: dynmap embedded through a sandboxed proxy (`/map/<key>/…`);
  `dynmap.url` may be left empty; dynmap add-ons are listed.
- Plugin check (OP / owner): all plugins, required / optional / unrelated,
  newest version from SpigotMC / Modrinth / Hangar / GitHub (`plugins.*`).
- Skins: poses and rotation settings; copies and the server skin library as
  dialogs; upload a copy to a server, save a server skin as a copy; players
  can only request deletion of their uploads, OP / owner approve or delete.
- Inventory: heads, effects, hidden enchantments, containers and Slimefun
  backpacks; resource packs from plugins layered over the server.properties
  pack (`inventory.server_packs`).

## 1.3.1-alpha.1 - 2026-12-03

Pre-release. Plugin 1.3.1-alpha.1 (shell 1.3.1-alpha.1 only carries it, no shell
code change); module MCwebsite 1.3.1-alpha.1 (works on shell 1.3.0-alpha.1).

Plugin
- Players are found like `/papi parse <name>` and ParseOther do: the online
  player, else `Bukkit.getOfflinePlayer(name)` (Paper's non-blocking cached
  lookup first). Scanning `getOfflinePlayers()` could return another UUID's
  player file with the same last known name, so the website showed a wrong
  UUID (and that file's inventory / data) for offline players. The UUID is
  also cross-checked against `%player_uuid%`.
- Offline placeholders are resolved through PAPI for the OfflinePlayer first
  (same result as `/papi parse`); OpenInv is only tried for values PAPI
  could not answer.

module_MCwebsite 1.3.1-alpha.1
- Removed the stored last-online placeholder values (the `player_cache`
  table is dropped on start): unanswered variables show their original text.
- `skins.name_placeholder` (default `%skinsrestorer_skin_name%`; works with
  ParseOther, e.g. `%parseother_unsafe_{player_name}_{skinsrestorer_skin_name}%`):
  the skin widget shows the current SkinsRestorer skin name and uses it as the
  label of copy one. config_version 4.

## 1.3.0-alpha.1 - 2026-12-03

Pre-release. Shell and plugin 1.3.0-alpha.1; modules MCserver 1.3.0-alpha.1 and
MCwebsite 1.3.0-alpha.1 (both need shell 1.3.0-alpha.1); game and demo unchanged.

Code layout
- Every part is organised by feature: shell `app/{config,console,core,database,
  matrix,modules,network,updates,util}`, MCserver `core/ connection/ bridge/
  binding/ guard/ commands/ avatars/`, MCwebsite `core/ auth/ servers/ widgets/
  settings/ skins/ inventory/icons/ players/ export/ share/ audit/ …`, the web
  front end as ES modules (`web/assets/js/`, `widgets/`), the plugin in
  `command/ event/ bridge/ … web/{auth,player,inventory,skin,files}/`. Large
  classes (Database, BotCore, MinecraftModule, WebApp, WebStore) are split into
  mixins, one per concern. `app.config`, `app.database`, `app.network`,
  `app.updates`, `app.formatting`, `app.mentions`, `app.schedule`,
  `app.selfupdate` and `python -m app.admin` keep working for 1.0–1.2 modules.
- Rarely changed large files ship compressed: `skinview3d.bundle.js.gz`
  (served gzip-encoded) and texture caches stored as segment zips
  (textures / models / items / lang) instead of thousands of loose files.

module_MCserver 1.3.0-alpha.1
- `plugin_settings` (global + servers.<id>): bridging settings pushed to
  plugins with `bridge.settings-source: backend` in `bridge_policy.settings`;
  rooms set there win for such servers. config_version 4.

Plugin 1.3.0-alpha.1
- `bridge.settings-source: plugin | backend` (config-version 4); with
  `backend` the pushed sections (events, inbound, relay, message-format,
  placeholderapi, formatting, rooms, binding texts) are laid over config.yml.
- New module requests: `web.password.change` (AuthMe `changePassword` after
  AuthMe's own password rules), `web.files.list` / `web.files.read` (the
  player's playerdata .dat, stats and advancements, chosen by UUID, 32 KB
  chunks; online players are saved first).

module_MCwebsite 1.3.0-alpha.1
- Several servers: one authentication server (AuthMe, ops.json), data from
  every data server (`minecraft.data_servers`); account info per server,
  inventory server switch, icon sets per server version / resource pack,
  `skins.server_id`.
- Data export: contents and formats (JSON / CSV / TXT), background queue
  (survives closing the page), one task per player, cooldown (10 min),
  controlled load, AES-256 zip with the AuthMe password or a one-time
  generated password, sources in `说明.txt` / `MANIFEST.json`, packages kept
  6 h in `data_MCwebsite/exports/`. New dependency: pyzipper.
- File sharing: OP / owner upload (description required, optional internal
  version, unique hierarchical tags stored as `web/share/<tag path>/`),
  search, tag tree, uploader / extension filters, sorting, list / grid view,
  Range downloads.
- AuthMe password changes: players with the old password, OP / owner for
  anyone (OP / owner accounts need an owner); other web sessions end.
- Sensitive-operation log: players see their own entries, OP / owner all,
  only owners delete (the deletion is logged too).
- config_version 3: `minecraft.data_servers`, `skins.server_id`, `password`,
  `export`, `share`.

## 1.2.0-alpha.1 - 2026-12-03

Pre-release. Shell and plugin 1.2.0-alpha.1; modules MCserver 1.2.0-alpha.1,
MCwebsite 1.2.0-alpha.1, game 1.1.0-alpha.1 and demo 1.1.0-alpha.1 (unchanged,
first released on their own).

Releases
- The shell and every module are released separately in this repository:
  shell and plugin under `v<version>`, modules under `module-<Name>-v<version>`
  with one asset `module_<Name>.zip`. Unchanged modules are not released
  again (`tools/module_release_plan.py` compares zip SHA-256 with the last
  release). Each module release states the earliest shell version it was
  tested with; `module.yml` repeats it as `min_shell`, and the loader refuses
  modules that need a newer shell.
- The shell zip contains no modules, and `update confirm` never touches
  `module/` any more.

Shell
- Console `module check`, `module update <name>|all`, `module install <name>`
  (SHA-256 checked, old zip kept in `module/.backup/`, reload afterwards).
  `module_updates.auto_check` / `interval` (default `1d`) report new module
  versions in the console.
- An upgraded install whose `module/` is empty but which used Minecraft or
  games before (0.x `config.yml`, or an existing `config_MCserver.yml` /
  `config_game.yml`) installs those modules from GitHub on first start.
- Route selection measures every route against the Matrix homeserver,
  GitHub and Cloudflare (`network.route_selection.probe_targets`): routes
  reaching all targets win, then the lowest average latency; the homeserver
  must be reachable. `vpnlist` shows each target.
- GitHub answers 403 / 429 (rate limit of the exit IP) now make update
  checks and downloads try the next route instead of failing.
- `config_console.yml` gets `config_version` 2 and is upgraded like module
  configs. Config upgrades now insert missing nested keys with their
  comments into the matching section instead of rewriting the file.

module_MCserver 1.2.0-alpha.1 (needs shell 1.2.0-alpha.1)
- `unbound_players.send_join_quit`, `send_death`, `send_advancement`
  (default false): join/quit, death and advancement messages of players
  without a Matrix binding are not sent to Matrix. `config_MCserver.yml`
  is now version 3.

module_MCwebsite 1.2.0-alpha.1 (needs shell 1.2.0-alpha.1, plugin 1.2.0)
- Skin widget (needs SkinsRestorer 15.9+): 3D viewer (skinview3d, bundled
  with its licences) with a loading progress bar and a settings panel
  (background colour / brightness, light direction / angle / intensity,
  outer layer, arm model, rotation), synced per account. Skin library: the
  current SkinsRestorer skin becomes copy one, uploads (64×64 / 64×32 PNG,
  re-encoded) become further copies, rename / change arm model / delete,
  and "enable" applies a copy in game through SkinsRestorer + MineSkin.
  No more skin lookups at Mojang by name.
- Inventory widgets: "我的背包" (player) and "玩家背包" (OP: any player).
  Icons are rendered from the vanilla client of the server's version
  (downloaded from Mojang on first use; only item/block textures, models
  and en_us / zh_cn names kept) overlaid by the server resource pack,
  following 1.21.4+ item definitions and pre-1.21.4 CustomModelData
  overrides; heads, chests and the shield get special icons.
- Offline players: PlaceholderAPI values are resolved on the player loaded
  by OpenInv; values still empty fall back to the last online value (dated).
- Config version 2: `skins.max_copies`, `inventory.vanilla_textures`,
  `resource_pack_url`, `resource_pack_max_mb`.

Plugin 1.2.0-alpha.1
- New module requests: `web.inventory` (online players, offline ones through
  OpenInv's `loadPlayer` – no join event), `web.skin.current` and
  `web.skin.apply` (SkinsRestorer API; MineSkin signs uploaded PNGs).
- `web.player` reports `offlineAccount` (name-based UUID) and resolves
  placeholders of offline players through OpenInv when installed
  (`placeholderSource`); `web.overview` reports `onlineMode` and the server
  resource pack.

## 1.1.0-alpha.1 - 2026-12-03

Pre-release.

Plugin
- PlaceholderAPI placeholders are resolved one at a time: a misspelled
  placeholder, a missing expansion, a null result or an exception keeps the
  original `%text%` and the rest of the line still resolves (templates,
  `placeholderapi.extra`, website info).
- Bridging scope for players without a Matrix binding comes from the backend
  (`bridge_policy` after each hello): their chat is not sent, and Matrix /
  relay messages are shown only to bound players, when the backend says so.
  Unbound players get `binding.unbound-chat-hint` once per login.
- `hello` reports `features` and `integrations` (AuthMe, PlaceholderAPI,
  dynmap, SkinsRestorer, Residence, XConomy, OpenInv with versions).
- Answers `module_request` from backend modules: `web.auth` (AuthMe password
  check through AuthMe's API by reflection; tested with AuthMe 5.7.0, API
  unchanged in 6.0.1), `web.player`, `web.overview`. `website.enabled: false`
  refuses them all.
- config-version 3 (`binding.unbound-chat-hint`, `website.enabled`),
  upgraded automatically with a backup.

Backend
- New module `module_MCwebsite` (separate download, `bundled: false`):
  HTTPS player site with AuthMe or guest login, player / op / owner widgets,
  per-account widget settings and custom CSS synced across devices,
  login rate limits, self-signed / file / Cloudflare Origin CA certificates,
  renew command with the route-scan proxy, sample Cloudflare DNS renew
  scripts (Posh-ACME, acme.sh). Console: `website [status|renew]`.
- module_MCserver: `unbound_players.send_chat` / `receive_messages`
  (default false): unbound players' chat is dropped (acknowledged, not
  forwarded, not relayed, no in-game `#` commands) and the policy is pushed
  to 1.1 plugins. Shared service gains `servers()`, `binding_for_player()`,
  `request()` and `RequestError`.
- Module configs with a higher `config_version` in their example are backed
  up to `DataAndConfig/config-backups/` and filled in automatically.
  `config_MCserver.yml` is now version 2.
- New dependency: `cryptography` (installed by the launchers on start).
- Fix `migrate dataandconfig confirm` failing on Windows with
  `WinError 32 ... data\bridge.db`: the database copy left a handle on the
  old `bridge.db` open, and Windows cannot move an open file. All handles are
  now closed before the move; files are moved with a plain rename (retried
  briefly) so a locked file can no longer leave `data/` half deleted.

## 1.0.0-alpha.1 - 2026-12-02

Pre-release. The backend becomes a shell plus modules; the plugin runs on
Spigot as well as Paper and its forks.

Plugin
- Watchdog: no data from the backend for `bridge.watchdog.idle-timeout-seconds`
  (60) means a silently dropped connection (router reboot); the plugin
  reconnects quietly. After `fast-retry-attempts` (3) failures in a row it
  retries every `slow-retry-minutes` (10), logs each attempt and tells online
  ops, and each op who joins later, once per outage. The plugin also sends
  WebSocket pings while idle. `/matrixbridge reconnect` retries at once.
- `/matrixbridge help` (everyone) lists every command; `/matrixbridge admin
  bind <Matrix ID> <player>` and `admin unbind <player>`.
- One Matrix account may bind several Minecraft names; a name belongs to one
  Matrix account. `/matrixunbind [confirm]` shows / removes your binding.
- Built-in PlaceholderAPI expansion: `%matrixbridge_bind_id%` and
  `%matrixbridge_bind_id_<player>%` (cached, filled in from the backend).
- `/matrixreg`: request a Matrix account if not bound, if
  `registration.condition` (PAPI expression with `and/or/not`, brackets and
  comparisons) holds and once per `cooldown-days` (7); requests are kept in
  `registrations.yml`. Issuing invites is not connected yet: the player is
  told to contact the owner. Disabled by default.
- Config auto-upgrade: an older `config.yml` (by `config-version`) is backed
  up to `config-backups/` and merged into the new template with every value
  kept.
- Spigot support: common code is compiled against spigot-api; Paper-only code
  is in `src/paper` and loaded only on Paper / Purpur / Leaf. Adventure is
  bundled for Spigot (Paper keeps using its own). Tested on Paper 1.21.1;
  Spigot is compile-checked but not yet tested on a running server.
  BungeeCord is planned for the next alpha.

Backend
- Shell + modules. The shell keeps the Matrix login, main room, admins
  (`#help`, `#admin`, `#module`), the listen port, route selection,
  self-update and the console. Modules are zips (or folders) in `module/`:
  `module_MCserver` (everything Minecraft from 0.x), `module_game` (`#game`,
  with `config_game.yml`) and `module_demo` (does nothing; its
  `config_demo.yml` documents the module API). Modules are refused as a whole
  when their Matrix commands, console commands, WebSocket paths or shared
  services clash with the shell or another module.
- New console commands: `reload` (re-read config and reload modules without
  restarting the process), `module`, `migrate dataandconfig [confirm]`.
- `migrate dataandconfig confirm` splits `config.yml` + `data/` into
  `DataAndConfig/config_console.yml`, `config_MCserver.yml`,
  `data_console/bridge.db` and `data_MCserver/mcid_bind.db` + `avatar/`, keeps
  the originals in `.update/migrate-<time>/`, and restarts. The 0.x layout
  keeps working until then.
- New protocol messages for unbinding, admin binding and binding queries
  (see docs/protocol.md). Bindings table migrates to one row per Minecraft
  name.
- First run creates `DataAndConfig/config_console.yml` (replaces
  `config.example.yml`). Self-update also updates installed module zips and
  never touches `DataAndConfig/`.

## 0.5.0 - 2026-12-01

First stable 0.5 release.

Plugin
- New `message-format` section: one template per event (chat, join, quit,
  death, advancement) lays out the whole line shown in Matrix. Templates mix
  `{avatar}` `{server}` `{player}` `{displayname}` `{message}` `{world}`
  `{uuid}` `{online}` `{max_players}`, PlaceholderAPI `%xxx%`, legacy codes
  (`&0-&f`, `&#RRGGBB`, `&x&R&R&G&G&B&B`, `&l &o &n &m &k &r`, also with `§`)
  and Markdown (`**bold** *italic* __underline__ ~~strike~~ ||spoiler||
  `code``, `\` escapes). Colours become real Matrix colours; the plain body
  fallback uses Markdown. Values keep their own colours to themselves.
- Configs without `message-format` keep their `placeholderapi.*-format`
  output unchanged. The config file is commented in detail.

Backend
- Uses `message.layout` when present: fills in the avatar and the server
  display name, links mentions found in the player's text. Other Minecraft
  servers still receive the player's own text. Older plugins are unaffected.

## 0.5.0-beta.3 - 2026-12-01

- Fix: downloads (self-update zip, player skins) read only the first chunk
  of the response body. Self-update in beta.2 therefore always stopped at the
  size check without changing anything; skins could be truncated and fall
  back to Steve. Bodies are now read completely, with the size limit kept.

## 0.5.0-beta.2 - 2026-12-01

Backend
- Self-update from GitHub: console `update check` shows the latest release
  and every connected server's plugin version; `update confirm` downloads the
  backend zip, verifies its SHA-256 (GitHub asset digest), size and version,
  backs up replaced files to `.update/`, keeps `config.yml` / `data/` /
  `.venv/` and restarts. `start.bat` / `start.sh` restart on exit code 75,
  reinstall changed requirements and swap in a new launcher safely.
- Plugin version monitoring: each connected server's plugin version is
  compared with the latest release on connect and on every update check;
  outdated plugins are reported in the console with the jar download link.
  `status` lists plugin versions.
- Player avatars use the skin the server reports first (SkinsRestorer or an
  online-mode profile), then the premium skin of that name, then Steve.
  Server skins are not overwritten by the weekly Mojang refresh; identical
  textures are uploaded once; failed name lookups are retried after 6 hours
  instead of on every message.
- GitHub and Mojang requests follow the route chosen by route selection and
  fall back to the other working routes.

Plugin
- Player events carry `skinTexture`. With SkinsRestorer installed, the join
  message waits up to one second for the skin to be applied.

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
