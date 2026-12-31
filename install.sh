#!/usr/bin/env bash
# wow-forever-cn-deck 一键引导脚本
# 用法（桌面模式 Konsole）：
#   curl -fsSL https://raw.githubusercontent.com/Triple3h/wow-forever-cn-deck/main/install.sh | bash

set -euo pipefail

REPO_SLUG="${WOWDECK_REPO:-Triple3h/wow-forever-cn-deck}"
BRANCH="${WOWDECK_BRANCH:-main}"
INSTALL_DIR="${WOWDECK_INSTALL_DIR:-$HOME/.local/share/wow-forever-cn-deck}"
DESKTOP_FILE="$HOME/Desktop/wow-forever-cn-deck.desktop"
APP_MENU_DIR="$HOME/.local/share/applications"
APP_MENU_FILE="$APP_MENU_DIR/wow-forever-cn-deck.desktop"

echo "============================================================"
echo "  《魔兽世界：无限》（国服）Steam Deck 一条龙安装工具箱"
echo "============================================================"

for cmd in python3 curl tar; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "[错误] 缺少基础命令: $cmd"
        exit 1
    fi
done

mkdir -p "$INSTALL_DIR"

# 如果当前就在本地源码目录运行，直接同步并启动，无需联网下载
SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" && -f "${BASH_SOURCE[0]}" ]]; then
    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

if [[ -n "$SCRIPT_DIR" && -f "$SCRIPT_DIR/wowdeck-cn.py" ]]; then
    echo "-> 检测到本地仓库，正在直接同步到 $INSTALL_DIR ..."
    if [[ "$SCRIPT_DIR" != "$INSTALL_DIR" ]]; then
        cp -rf "$SCRIPT_DIR/." "$INSTALL_DIR/"
        rm -rf "$INSTALL_DIR/.git"
    fi
else
    ARCHIVE_URL="https://github.com/${REPO_SLUG}/archive/refs/heads/${BRANCH}.tar.gz"
    MIRRORS=()
    if [[ -n "${WOWDECK_MIRROR_URL:-}" ]]; then
        CUSTOM_PREFIX="${WOWDECK_MIRROR_URL%/}/"
        MIRRORS+=("$CUSTOM_PREFIX")
    fi
    MIRRORS+=(
        ""
        "https://ghfast.top/"
        "https://ghproxy.net/"
        "https://gh.llkk.cc/"
    )

    TMP_TAR="$(mktemp /tmp/wowdeck-cn-XXXXXX.tar.gz)"
    trap 'rm -f "$TMP_TAR"' EXIT

    DOWNLOADED=0
    for prefix in "${MIRRORS[@]}"; do
        TARGET="${prefix}${ARCHIVE_URL}"
        echo "-> 尝试拉取工具箱: ${TARGET}"
        CURL_ARGS=(-fL --connect-timeout 8 --max-time 60)
        if [[ -n "$prefix" && -n "${WOWDECK_MIRROR_URL:-}" && "$prefix" == "${WOWDECK_MIRROR_URL%/}/" && -n "${WOWDECK_MIRROR_TOKEN:-}" ]]; then
            AUTH_HEADER="${WOWDECK_MIRROR_AUTH_HEADER:-Authorization}"
            AUTH_SCHEME="${WOWDECK_MIRROR_AUTH_SCHEME:-Bearer}"
            if [[ -n "$AUTH_SCHEME" ]]; then
                CURL_ARGS+=(-H "${AUTH_HEADER}: ${AUTH_SCHEME} ${WOWDECK_MIRROR_TOKEN}")
            else
                CURL_ARGS+=(-H "${AUTH_HEADER}: ${WOWDECK_MIRROR_TOKEN}")
            fi
        fi
        if curl "${CURL_ARGS[@]}" "$TARGET" -o "$TMP_TAR"; then
            DOWNLOADED=1
            break
        fi
    done

    if [[ "$DOWNLOADED" -ne 1 ]]; then
        echo "[错误] 无法下载仓库，请检查网络或设置环境变量 WOWDECK_REPO=<你的GitHub用户名>/wow-forever-cn-deck"
        exit 1
    fi

    echo "-> 正在解压工具箱到 $INSTALL_DIR ..."
    rm -rf "${INSTALL_DIR:?}"/*
    tar -xzf "$TMP_TAR" --strip-components=1 -C "$INSTALL_DIR"
fi

chmod +x "$INSTALL_DIR/wowdeck-cn.py" "$INSTALL_DIR/install.sh"

# 若安装时传入自定义加速源环境变量，自动持久化写入配置（后续双击图标自动沿用）
if [[ -n "${WOWDECK_MIRROR_URL:-}" ]]; then
    echo "-> 检测到自定义加速源，正在持久化保存配置..."
    MIRROR_ARGS=(
        set-mirror
        --url "${WOWDECK_MIRROR_URL}"
        --name "${WOWDECK_MIRROR_NAME:-自建加速源}"
        --id "${WOWDECK_MIRROR_ID:-custom}"
        --auth-header "${WOWDECK_MIRROR_AUTH_HEADER:-Authorization}"
        --auth-scheme "${WOWDECK_MIRROR_AUTH_SCHEME:-Bearer}"
    )
    if [[ -n "${WOWDECK_MIRROR_TOKEN:-}" ]]; then
        MIRROR_ARGS+=(--token "${WOWDECK_MIRROR_TOKEN}")
    fi
    if [[ -n "${WOWDECK_MANIFEST_URL:-}" ]]; then
        MIRROR_ARGS+=(--manifest-url "${WOWDECK_MANIFEST_URL}")
    fi
    python3 "$INSTALL_DIR/wowdeck-cn.py" "${MIRROR_ARGS[@]}"
fi

# 创建 SteamOS 桌面与开始菜单快捷入口
ICON_VALUE="applications-games"
if [[ -f "$INSTALL_DIR/assets/icon.svg" ]]; then
    ICON_VALUE="$INSTALL_DIR/assets/icon.svg"
fi

DESKTOP_CONTENT="[Desktop Entry]
Name=魔兽世界：无限（国服）工具箱
Comment=Steam Deck 战网、插件、布局、中文语音与一键更新管理
Exec=python3 \"$INSTALL_DIR/wowdeck-cn.py\" --ui auto
Path=$INSTALL_DIR
Icon=$ICON_VALUE
StartupWMClass=wow-forever-cn-deck
Terminal=false
Type=Application
Categories=Game;Utility;"

mkdir -p "$APP_MENU_DIR"
printf '%s\n' "$DESKTOP_CONTENT" > "$APP_MENU_FILE"
chmod +x "$APP_MENU_FILE"
echo "-> 已创建系统开始菜单入口: $APP_MENU_FILE"

if [[ -d "$HOME/Desktop" ]]; then
    printf '%s\n' "$DESKTOP_CONTENT" > "$DESKTOP_FILE"
    chmod +x "$DESKTOP_FILE"
    echo "-> 已创建桌面快捷图标: $DESKTOP_FILE"
fi

echo "-> 正在启动双模向导..."
exec python3 "$INSTALL_DIR/wowdeck-cn.py" "$@"
