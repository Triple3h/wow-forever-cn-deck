#!/usr/bin/env bash
# 管理腾讯云 mirror-gateway 的按单/限时 Bearer Token，并输出客户可用的 set-mirror 命令。
# 用法：
#   ./manage_token.sh add [天数，默认30] [备注，如 order_10086]
#   ./manage_token.sh list
#   ./manage_token.sh prune    # 自动清理已过期 Token 并重载 Nginx
#   ./manage_token.sh revoke <token>

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOKENS_FILE="$SCRIPT_DIR/tokens.map"
ENV_FILE="$SCRIPT_DIR/.env"

if [[ -f "$ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$ENV_FILE"
fi

SERVER_IP="${SERVER_PUBLIC_IP:-<你的腾讯云公网IP>}"
MIRROR_PORT="${MIRROR_PORT:-18080}"

touch "$TOKENS_FILE"

reload_nginx() {
    if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -q '^wowdeck-mirror-gateway$'; then
        docker exec wowdeck-mirror-gateway nginx -t
        docker exec wowdeck-mirror-gateway nginx -s reload
        echo "-> 已重载 wowdeck-mirror-gateway"
    else
        echo "-> 提示：未检测到运行中的 wowdeck-mirror-gateway 容器，启动后自动生效。"
    fi
}

cmd="${1:-list}"
case "$cmd" in
    add)
        days="${2:-30}"
        note="${3:-order}"
        token="wd_$(openssl rand -hex 12)"
        expire="$(date -d "+${days} days" +%Y-%m-%d 2>/dev/null || date -v+"${days}"d +%Y-%m-%d)"
        printf '"Bearer %s" 1; # expire=%s note=%s\n' "$token" "$expire" "$note" >> "$TOKENS_FILE"
        reload_nginx
        echo ""
        echo "=== Token 签发成功 ==="
        echo "Token   : $token"
        echo "到期时间: $expire"
        echo "备注    : $note"
        echo ""
        echo "发给客户的一键配置命令："
        echo "python3 wowdeck-cn.py set-mirror --url http://${SERVER_IP}:${MIRROR_PORT}/gh/ --name \"自建加速源\" --token \"${token}\" --manifest-url http://${SERVER_IP}:${MIRROR_PORT}/manifests/addons-custom.json"
        ;;
    list)
        echo "=== 当前生效 Token ($TOKENS_FILE) ==="
        grep -v '^[[:space:]]*$' "$TOKENS_FILE" || echo "(空)"
        ;;
    revoke)
        target="${2:-}"
        if [[ -z "$target" ]]; then
            echo "用法: $0 revoke <token>"
            exit 1
        fi
        tmp="$(mktemp)"
        grep -v "Bearer ${target}\"" "$TOKENS_FILE" > "$tmp" || true
        mv "$tmp" "$TOKENS_FILE"
        reload_nginx
        echo "-> 已吊销 Token: $target"
        ;;
    prune)
        today="$(date +%Y-%m-%d)"
        tmp="$(mktemp)"
        removed=0
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" =~ expire=([0-9]{4}-[0-9]{2}-[0-9]{2}) ]]; then
                exp="${BASH_REMATCH[1]}"
                if [[ "$exp" < "$today" ]]; then
                    removed=$((removed + 1))
                    continue
                fi
            fi
            printf '%s\n' "$line" >> "$tmp"
        done < "$TOKENS_FILE"
        mv "$tmp" "$TOKENS_FILE"
        echo "-> 已清理过期 Token: ${removed} 个"
        reload_nginx
        ;;
    *)
        echo "用法: $0 {add [days] [note] | list | revoke <token> | prune}"
        exit 1
        ;;
esac
