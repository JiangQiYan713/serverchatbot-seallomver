# 局域网面板转发（预留，尚未实现）

目标：通过 module_MCwebsite（已经有公网 HTTPS 和登录）访问只在局域网里的面板，例如 UPS 面板
（`https://192.168.x.x`，自签名证书），以及其他自定义的局域网 http / https 服务。

## 预留的内容

- 配置段名 `lan_proxy`（`config_MCwebsite.example.yml` 末尾有注释掉的示例，目前不读取）。
- 网址前缀 `/lan/<id>/`（现在没有任何路由使用）。
- 组件 id `lan`（“局域网面板”，现在没有登记）。

## 计划的做法

```yaml
lan_proxy:
  enabled: false
  targets:
    - id: ups                      # 网址里的名字：/lan/ups/
      name: UPS 面板
      url: https://192.168.1.20    # 只能转发到这里列出的地址，网页上不能填地址
      tls: fingerprint             # verify（正常校验）| fingerprint（只认这张证书）| insecure（不校验）
      fingerprint: "AB:CD:..."     # tls: fingerprint 时，面板证书的 SHA-256 指纹
      access: owner                # owner | op | players（名单）
      players: []
```

- **反向代理**：`/lan/<id>/<路径>` 由网页后台用 aiohttp 转发到 `url/<路径>`，返回内容原样给浏览器；
  支持 WebSocket（很多面板用它刷新实时数据）。
- **自签名证书**：推荐 `tls: fingerprint`，只信任那一张证书（第一次可以在控制台命令里读出指纹并确认）；
  `insecure` 只在完全信任的内网里用。浏览器看到的始终是网页自己的正式证书。
- **登录和权限**：必须先登录网页，按 `access` 判断；默认只有 owner。网页自己的 Cookie、
  `Authorization` 不转发给面板；面板设置的 Cookie 改到 `/lan/<id>/` 路径下，不和网页的混在一起。
  每次打开记入敏感操作记录。
- **路径问题**：面板里写死的绝对路径（`/static/app.js`）在 `/lan/<id>/` 下会找不到。转发时改写
  `Location` 头和 HTML 里的绝对链接；改写不了的面板，可以改用独立子域名（`ups.example.org`，需要 DNS 和证书）。
- **组件**：“局域网面板”组件，顶栏是面板标签，内容是 iframe；也可以“在新标签页打开”。
- **安全**：只转发配置里列出的地址（不会变成任意地址的代理），限制请求体大小和频率，
  转发时去掉 `X-Forwarded-*` 等可能被面板误信的头。

## 还要确认的事

- UPS 面板是什么软件（NUT / apcupsd / 厂商自带）：如果它有 API，也可以不转发整个页面，
  直接读数据画成网页组件（电量、负载、市电状态），更简单也更安全。
- 面板自己有没有登录（转发后仍然要在面板里再登录一次）。
