# 旧版部署脚本（0.4.x）

这些是 0.4.x 时代用 SSH 上传并安装后台 / 插件的 PowerShell 和 shell 脚本，2.5.0 起从仓库根目录移到这里归档。
现在的安装和升级方式见根目录 [README.md](../../README.md)（后台控制台 `update check` / `update confirm`、`module install` / `module update`）。

如果仍要使用：把 `deploy.local.example.psd1` 复制到**仓库根目录**并改名为 `deploy.local.psd1`（已在 .gitignore 里），
在仓库根目录准备好 `dist\` 里的安装包，然后运行这里的 `deploy-*.ps1`。脚本会以仓库根目录为项目目录。

| 文件 | 用途 |
|---|---|
| `deploy-0.4.0.ps1` | 上传并安装 0.4.0 后台和插件 |
| `deploy-0.4.0-*-hotfix.ps1` | 0.4.0 的几个热修复包 |
| `deploy-0.4.9.ps1`、`install-0.4.9.sh` | 上传并安装 0.4.9 后台 |
| `deploy/` | 读取 `deploy.local.psd1` 的公共函数和远端安装脚本 |
| `deploy.local.example.psd1` | SSH 目标配置示例 |
