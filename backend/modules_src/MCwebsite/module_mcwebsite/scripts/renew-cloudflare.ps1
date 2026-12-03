# 用 Posh-ACME + Cloudflare DNS 验证申请 / 续期 Let's Encrypt 证书（Windows）。
# 由后台在证书快到期时执行（config_MCwebsite.yml → https.renew.command）：
#   powershell -ExecutionPolicy Bypass -File DataAndConfig/data_MCwebsite/scripts/renew-cloudflare.ps1
#
# 后台会传入环境变量 MCWEB_HOSTNAMES（逗号分隔）、MCWEB_CERT_FILE、MCWEB_KEY_FILE，
# 以及线路检测选出的代理 HTTPS_PROXY。Windows PowerShell 5.1 只支持 http:// 代理；
# 代理是 socks5:// 时请安装 PowerShell 7 并把命令里的 powershell 换成 pwsh。
#
# 先填写下面两项。Cloudflare 令牌权限：区域 → DNS → 编辑（Zone / DNS / Edit）。
$CfToken = "在这里填写 Cloudflare API 令牌"
$Email = "you@example.com"

$ErrorActionPreference = "Stop"
if (-not $env:MCWEB_HOSTNAMES) { throw "缺少 MCWEB_HOSTNAMES（请通过后台运行，或手动设置环境变量）" }
if ($env:HTTPS_PROXY -and $env:HTTPS_PROXY -like "http*" -and $PSVersionTable.PSVersion.Major -lt 6) {
    [System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy($env:HTTPS_PROXY)
}
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if (-not (Get-Module -ListAvailable -Name Posh-ACME)) {
    Write-Output "安装 Posh-ACME ..."
    Install-Module -Name Posh-ACME -Scope CurrentUser -Force
}
Import-Module Posh-ACME
Set-PAServer LE_PROD

$domains = $env:MCWEB_HOSTNAMES -split "," | ForEach-Object { $_.Trim() } | Where-Object { $_ }
$pluginArgs = @{ CFToken = (ConvertTo-SecureString $CfToken -AsPlainText -Force) }
# 还没到续期时间时 New-PACertificate 不会重新申请，直接用已有证书。
$cert = New-PACertificate $domains -AcceptTOS -Contact $Email -Plugin Cloudflare -PluginArgs $pluginArgs
if (-not $cert) { $cert = Get-PACertificate $domains[0] }
if (-not $cert) { throw "没有拿到证书" }

New-Item -ItemType Directory -Force -Path (Split-Path $env:MCWEB_CERT_FILE) | Out-Null
New-Item -ItemType Directory -Force -Path (Split-Path $env:MCWEB_KEY_FILE) | Out-Null
Copy-Item $cert.FullChainFile $env:MCWEB_CERT_FILE -Force
Copy-Item $cert.KeyFile $env:MCWEB_KEY_FILE -Force
Write-Output "证书已写入 $env:MCWEB_CERT_FILE"
