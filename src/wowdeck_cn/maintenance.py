"""维护工具箱：环境健康诊断、全量备份/还原、系统更新修复与干净卸载。"""

from __future__ import annotations

import shutil
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from wowdeck_cn.curseforge import get_curseforge_appimage_path, is_curseforge_installed
from wowdeck_cn.decky import check_decky_status
from wowdeck_cn import get_repo_root
from wowdeck_cn.heybox import find_heybox_exe
from wowdeck_cn.env import (
    DeckPaths,
    ToolState,
    find_battlenet_exe,
    find_wow_forever_dir,
    is_steamos,
)
from wowdeck_cn.discovery import scan, mode_paths, for_exe, same_executable, shortcut_exe
from wowdeck_cn.presets import parse_wtf_cvars
from wowdeck_cn.steam import (
    entry_identity,
    entry_key,
    list_installed_ge_protons,
    managed_files,
    save_managed,
)
from wowdeck_cn.vdf import read_shortcuts_vdf, write_shortcuts_vdf


@dataclass
class DiagnosticItem:
    name: str
    ok: bool
    detail: str


def run_diagnostics(paths: DeckPaths, state: ToolState, inventory=None) -> List[DiagnosticItem]:
    inventory = inventory or scan(paths, state)
    items: List[DiagnosticItem] = []

    items.append(
        DiagnosticItem(
            name="操作系统",
            ok=True,
            detail="SteamOS / Bazzite" if is_steamos() else "通用 Linux / 开发测试环境",
        )
    )
    items.append(
        DiagnosticItem(
            name="Steam 根目录",
            ok=paths.steam_root.is_dir(),
            detail=str(paths.steam_root),
        )
    )
    items.append(
        DiagnosticItem(
            name="Steam 用户 ID",
            ok=bool(paths.steam_user_id),
            detail=paths.steam_user_id or "未检测到（请先登录一次 Steam）",
        )
    )

    protons = list_installed_ge_protons(paths)
    items.append(
        DiagnosticItem(
            name="GE-Proton 兼容层",
            ok=bool(protons),
            detail=protons[0] if protons else "未安装（阶段一将自动下载）",
        )
    )

    bnet = find_battlenet_exe(paths, state, inventory=inventory)
    items.append(
        DiagnosticItem(
            name="国服战网 (Battle.net.exe)",
            ok=bnet is not None,
            detail=str(bnet) if bnet else ("请选择已有战网或检查挂载" if inventory.bnet or state.battlenet_exe else "未检测到战网"),
        )
    )

    wowf = find_wow_forever_dir(paths, state, inventory=inventory)
    items.append(
        DiagnosticItem(
            name="《魔兽世界：无限》客户端 (_forever_)",
            ok=wowf is not None,
            detail=str(wowf) if wowf else ("请选择已有客户端或检查挂载" if inventory.wow or state.wow_forever_dir else "未检测到《无限》"),
        )
    )

    if wowf:
        cfg = wowf / "WTF" / "Config.wtf"
        cvars = parse_wtf_cvars(cfg.read_text(encoding="utf-8", errors="ignore")) if cfg.is_file() else {}
        gamepad_on = cvars.get("GamePadEnable") == "1"
        addons_dir = wowf / "Interface" / "AddOns"
        addon_count = sum(1 for p in addons_dir.iterdir() if p.is_dir()) if addons_dir.is_dir() else 0
        items.append(
            DiagnosticItem(
                name="游戏内手柄与插件",
                ok=gamepad_on and addon_count > 0,
                detail=f"GamePadEnable={cvars.get('GamePadEnable', '未设置')}，已装插件目录 {addon_count} 个",
            )
        )

    if paths.shortcuts_vdf and paths.shortcuts_vdf.is_file():
        shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf)
        has_bnet = any((bnet and same_executable(shortcut_exe(s), bnet)) or
                       s.get("appid") == state.extra.get("bnet_appid") for s in shortcuts)
        has_wowf = any(shortcut_exe(s).name == "launch-wowf.bat" or
                       s.get("appid") == state.extra.get("wowf_appid") for s in shortcuts)
        bnet_status = "已配置" if has_bnet else "沿用原启动方式" if bnet else "缺失"
        items.append(
            DiagnosticItem(
                name="Steam 非 Steam 快捷方式",
                ok=has_bnet or has_wowf,
                detail=f"战网={bnet_status}，直进无限={'已配置' if has_wowf else '缺失'}",
            )
        )
    else:
        items.append(
            DiagnosticItem(
                name="Steam 非 Steam 快捷方式",
                ok=False,
                detail="shortcuts.vdf 尚未生成",
            )
        )

    decky = check_decky_status(paths)
    items.append(
        DiagnosticItem(
            name="Decky 插件生态（输入/插件管理）",
            ok=decky.decky_installed and decky.wowdeck_input_installed,
            detail=(
                f"Decky={'已装' if decky.decky_installed else '未装'}，"
                f"WoWDeck-Input={'已装' if decky.wowdeck_input_installed else '未装'}，"
                f"FrostDeck={'已装' if decky.installed_plugins.get('frostdeck') else '未装'}，"
                f"WoWDeck={'已装' if decky.installed_plugins.get('wowdeck') else '未装'}"
            ),
        )
    )

    cf_ok = is_curseforge_installed(paths)
    items.append(
        DiagnosticItem(
            name="CurseForge 客户端（可选桌面插件管理）",
            ok=cf_ok,
            detail=str(get_curseforge_appimage_path(paths)) if cf_ok else "未安装（可在主菜单一键安装 Linux AppImage）",
        )
    )

    hb = find_heybox_exe(paths, state, inventory=inventory)
    hb_paths = for_exe(mode_paths(paths, state), hb) if hb else mode_paths(paths, state)
    fonts_dir = hb_paths.wine_drive_c / "windows" / "Fonts"
    font_count = sum(1 for p in fonts_dir.iterdir() if p.is_file()) if fonts_dir.is_dir() else 0
    items.append(
        DiagnosticItem(
            name="黑盒工坊（可选国服整合包管理）",
            ok=hb is not None,
            detail=(
                f"{hb}（容器内已补字体 {font_count} 个）"
                if hb
                else f"未挂载（支持复用同一 Proton 容器并自动补齐中文字体；当前容器字体 {font_count} 个）"
            ),
        )
    )
    return items


def backup_wow_data(paths: DeckPaths, wow_forever_dir: Path) -> Path:
    """打包备份 AddOns、WTF 与工具状态文件到 backups 目录。"""
    paths.backup_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    archive = paths.backup_dir / f"wow-forever-backup-{ts}-{time.time_ns()}.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        for rel in ("Interface/AddOns", "WTF"):
            target = wow_forever_dir / rel
            if target.exists():
                tf.add(target, arcname=rel)
        if paths.state_file.is_file():
            tf.add(paths.state_file, arcname="wowdeck_state.json")
    return archive


def list_backups(paths: DeckPaths) -> List[Path]:
    if not paths.backup_dir.is_dir():
        return []
    return sorted(paths.backup_dir.glob("wow-forever-backup-*.tar.gz"), reverse=True)


def restore_wow_backup(archive_path: Path, wow_forever_dir: Path) -> List[str]:
    """从备份包安全恢复 AddOns 和 WTF（防路径穿越）。"""
    wow_forever_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = wow_forever_dir.resolve()
    restored: List[str] = []

    with tarfile.open(archive_path, "r:gz") as tf:
        members = [
            m for m in tf.getmembers()
            if m.name.startswith("Interface/AddOns") or m.name.startswith("WTF")
        ]
        for m in members:
            target = (wow_forever_dir / m.name).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"检测到非法备份路径: {m.name}")
            restored.append(m.name)
        tf.extractall(wow_forever_dir, members=members)
    return restored


def uninstall_toolbox(paths: DeckPaths, remove_prefix_and_game: bool = False) -> List[str]:
    """干净移除工具创建的快捷方式、手柄模板和包装脚本；默认保留玩家游戏本体与备份。"""
    removed: List[str] = []
    records = managed_files(paths)

    if paths.shortcuts_vdf and paths.shortcuts_vdf.is_file():
        existing = read_shortcuts_vdf(paths.shortcuts_vdf)
        filtered = [
            s for s in existing
            if records.get(entry_key(paths, s), {}).get("identity") != entry_identity(s)
        ]
        if len(filtered) != len(existing):
            write_shortcuts_vdf(paths.shortcuts_vdf, filtered)
            for entry in existing:
                records.pop(entry_key(paths, entry), None)
            removed.append("已从 Steam 库移除国服战网与无限直进快捷方式")

    launcher_dir = paths.config_dir / "launchers"
    if launcher_dir.is_dir():
        shutil.rmtree(launcher_dir)
        removed.append(f"已删除直进脚本目录: {launcher_dir}")

    for tpl in [
        paths.steam_root / "controller_base" / "templates" / "wow_forever_cn_deck.vdf",
        *(
            [paths.userdata_dir / "config" / "controller_configs" / "templates" / "wow_forever_cn_deck.vdf"]
            if paths.userdata_dir
            else []
        ),
    ]:
        if records.get(str(tpl)) == "template" and tpl.is_file() and not tpl.is_symlink():
            if tpl.read_bytes() != (get_repo_root() / "presets/steam_input" / tpl.name).read_bytes():
                continue
            records.pop(str(tpl))
            tpl.unlink()
            removed.append(f"已移除手柄模板: {tpl}")

    if paths.cache_dir.is_dir():
        shutil.rmtree(paths.cache_dir)
        removed.append(f"已清理下载缓存: {paths.cache_dir}")

    if remove_prefix_and_game and paths.prefix_dir.is_dir():
        if records.get(str(paths.prefix_dir)) == "prefix" and not paths.prefix_dir.is_symlink():
            shutil.rmtree(paths.prefix_dir)
            records.pop(str(paths.prefix_dir))
            removed.append(f"已删除工具箱创建的容器：{paths.prefix_dir}")
        else:
            removed.append(f"未确认由工具箱创建，已保留容器：{paths.prefix_dir}")
    if (paths.config_dir / "managed.json").exists():
        save_managed(paths, records)

    return removed
