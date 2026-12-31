#!/usr/bin/env bash
# wow-forever-cn-deck 一键引导脚本
# 用法（桌面模式 Konsole）：
#   curl -fsSL https://raw.githubusercontent.com/Triple3h/wow-forever-cn-deck/main/install.sh | bash

set -euo pipefail

REPO_SLUG="${WOWDECK_REPO:-Triple3h/wow-forever-cn-deck}"
BRANCH="${WOWDECK_BRANCH:-main}"
INSTALL_DIR="${WOWDECK_INSTALL_DIR:-$HOME/.local/share/wow-forever-cn-deck}"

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

    TMP_TAR="$(mktemp "${TMPDIR:-/tmp}/wowdeck-cn-XXXXXX")"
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
    # 后面用 exec 启动工具箱，成功时不会触发 EXIT 清理。
    rm -f "$TMP_TAR"
    trap - EXIT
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

# 与自更新共用补齐逻辑。新参数让缓存的旧程序报错退出，避免误用旧版的覆盖行为。
WOWDECK_HOME="$HOME" python3 "$INSTALL_DIR/wowdeck-cn.py" self-update --ensure-desktop

echo "-> 正在启动双模向导..."
exec python3 "$INSTALL_DIR/wowdeck-cn.py" "$@"
