#!/bin/sh
# 用 acme.sh + Cloudflare DNS 验证申请 / 续期 Let's Encrypt 证书（Linux / macOS）。
# 由后台在证书快到期时执行（config_MCwebsite.yml → https.renew.command），也可以手动运行。
#
# 后台会传入：
#   MCWEB_HOSTNAMES   证书域名，逗号分隔（https.hostnames）
#   MCWEB_CERT_FILE   证书要写到的位置（https.files.cert）
#   MCWEB_KEY_FILE    私钥要写到的位置（https.files.key）
#   HTTPS_PROXY       线路检测选出的代理（use_route_proxy: true 且有可用代理时）
#
# 先填写下面两项。Cloudflare 令牌权限：区域 → DNS → 编辑（Zone / DNS / Edit）。
CF_Token="${CF_Token:-在这里填写 Cloudflare API 令牌}"
EMAIL="${ACME_EMAIL:-you@example.com}"

set -eu
export CF_Token
: "${MCWEB_HOSTNAMES:?缺少 MCWEB_HOSTNAMES（请通过后台运行，或手动 export）}"
ACME="${ACME_HOME:-$HOME/.acme.sh}/acme.sh"
if [ ! -x "$ACME" ]; then
  echo "安装 acme.sh ..."
  curl -fsSL https://get.acme.sh | sh -s email="$EMAIL"
fi

FIRST=""
DOMAINS=""
for host in $(echo "$MCWEB_HOSTNAMES" | tr ',' ' '); do
  [ -z "$FIRST" ] && FIRST="$host"
  DOMAINS="$DOMAINS -d $host"
done

# 退出码 2 表示还没到续期时间，不算失败。
set +e
"$ACME" --issue --server letsencrypt --dns dns_cf $DOMAINS
code=$?
set -e
if [ "$code" -ne 0 ] && [ "$code" -ne 2 ]; then
  exit "$code"
fi

mkdir -p "$(dirname "$MCWEB_CERT_FILE")" "$(dirname "$MCWEB_KEY_FILE")"
"$ACME" --install-cert -d "$FIRST" --key-file "$MCWEB_KEY_FILE" --fullchain-file "$MCWEB_CERT_FILE"
echo "证书已写入 $MCWEB_CERT_FILE"
