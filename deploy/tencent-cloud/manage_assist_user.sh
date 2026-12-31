#!/usr/bin/env bash
# 在腾讯云服务器创建受限的反向隧道专用账户 wowassist（仅允许 127.0.0.1 回环转发，无 Shell 权限）
# 用法（需在腾讯云上以 root 执行）：
#   sudo bash manage_assist_user.sh init
#   sudo bash manage_assist_user.sh add-key "<客户临时公钥>" [限制转发端口，如10022]
#   sudo bash manage_assist_user.sh clear-keys

set -euo pipefail

ASSIST_USER="${WOWASSIST_USER:-wowassist}"
SSH_CONF="/etc/ssh/sshd_config.d/90-wowdeck-assist.conf"

if [[ "$(id -u)" -ne 0 ]]; then
    echo "[错误] 请使用 sudo 或 root 权限运行本脚本。"
    exit 1
fi

cmd="${1:-init}"
case "$cmd" in
    init)
        if ! id "$ASSIST_USER" >/dev/null 2>&1; then
            useradd -m -s /bin/false "$ASSIST_USER"
            echo "-> 已创建受限账户: $ASSIST_USER"
        else
            echo "-> 账户 $ASSIST_USER 已存在"
        fi
        mkdir -p "/home/${ASSIST_USER}/.ssh"
        chmod 700 "/home/${ASSIST_USER}/.ssh"
        touch "/home/${ASSIST_USER}/.ssh/authorized_keys"
        chmod 600 "/home/${ASSIST_USER}/.ssh/authorized_keys"
        chown -R "${ASSIST_USER}:${ASSIST_USER}" "/home/${ASSIST_USER}/.ssh"

        mkdir -p /etc/ssh/sshd_config.d
        cat > "$SSH_CONF" <<EOF
Match User ${ASSIST_USER}
    PasswordAuthentication no
    PubkeyAuthentication yes
    PermitTTY no
    X11Forwarding no
    AllowAgentForwarding no
    GatewayPorts no
    AllowTcpForwarding yes
    ForceCommand /bin/false
EOF
        sshd -t
        systemctl reload sshd 2>/dev/null || systemctl reload ssh
        echo "-> 已完成 sshd 最小权限隔离配置 ($SSH_CONF)"
        ;;
    add-key)
        pubkey="${2:-}"
        rport="${3:-10022}"
        if [[ -z "$pubkey" ]]; then
            echo "用法: sudo bash $0 add-key \"<ssh-ed25519 ...>\" [remote_port]"
            exit 1
        fi
        auth_file="/home/${ASSIST_USER}/.ssh/authorized_keys"
        printf 'no-agent-forwarding,no-X11-forwarding,no-pty,permitlisten="127.0.0.1:%s" %s\n' "$rport" "$pubkey" >> "$auth_file"
        chown "${ASSIST_USER}:${ASSIST_USER}" "$auth_file"
        chmod 600 "$auth_file"
        echo "-> 已添加临时公钥（仅允许反向监听 127.0.0.1:${rport}）"
        ;;
    clear-keys)
        auth_file="/home/${ASSIST_USER}/.ssh/authorized_keys"
        : > "$auth_file"
        echo "-> 已清空 ${ASSIST_USER} 全部临时公钥"
        ;;
    *)
        echo "用法: sudo bash $0 {init | add-key <pubkey> [port] | clear-keys}"
        exit 1
        ;;
esac
