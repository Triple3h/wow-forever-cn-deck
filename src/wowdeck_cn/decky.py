"""Decky Loader 检测与插件一键安装（WoWDeck-Input / FrostDeck / WoWDeck）。"""

from __future__ import annotations

import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

from wowdeck_cn.addons import load_addons_manifest, resolve_github_addon_download_url
from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import MirrorConfig, download_file


DECKY_INSTALL_CMD = (
    "curl -L https://github.com/SteamDeckHomebrew/decky-installer/releases/latest/download/install_release.sh | sh"
)

PLUGIN_DIR_KEYWORDS = {
    "wowdeck_input": ("wowdeck", "input"),
    "frostdeck": ("frostdeck",),
    "wowdeck": ("wowdeck",),
}


@dataclass
class DeckyStatus:
    decky_installed: bool
    plugins_dir: Path
    installed_plugins: Dict[str, bool] = field(default_factory=dict)

    @property
    def wowdeck_input_installed(self) -> bool:
        return bool(self.installed_plugins.get("wowdeck_input"))

    @property
    def addon_manager_installed(self) -> bool:
        return bool(self.installed_plugins.get("frostdeck") or self.installed_plugins.get("wowdeck"))


def check_decky_status(paths: DeckPaths) -> DeckyStatus:
    plugins_dir = paths.decky_root / "plugins"
    service_bin = paths.decky_root / "services" / "PluginLoader"
    decky_installed = plugins_dir.is_dir() or service_bin.is_file()
    installed: Dict[str, bool] = {k: False for k in PLUGIN_DIR_KEYWORDS}

    if plugins_dir.is_dir():
        dir_names = [child.name.lower() for child in plugins_dir.iterdir() if child.is_dir()]
        for dname in dir_names:
            if "wowdeck" in dname and "input" in dname:
                installed["wowdeck_input"] = True
            elif "frostdeck" in dname:
                installed["frostdeck"] = True
            elif "wowdeck" in dname:
                installed["wowdeck"] = True

    return DeckyStatus(
        decky_installed=decky_installed,
        plugins_dir=plugins_dir,
        installed_plugins=installed,
    )


def download_decky_plugin_zip(
    plugin_id: str,
    paths: DeckPaths,
    mirrors: List[MirrorConfig],
) -> Path:
    manifest = load_addons_manifest()
    plugins = manifest["decky_plugins"]
    if plugin_id not in plugins:
        raise KeyError(f"未知 Decky 插件: {plugin_id}")

    spec = plugins[plugin_id]
    direct_url = spec.get("direct_zip_url", "").strip()
    try:
        url, filename = resolve_github_addon_download_url(
            spec["repo"],
            spec.get("asset_pattern", r".*\.zip$"),
        )
    except Exception:
        if not direct_url:
            raise
        url = direct_url
        filename = Path(direct_url).name

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    dest = paths.cache_dir / filename
    try:
        return download_file(url, dest, mirrors=mirrors, timeout_sec=60)
    except Exception:
        if direct_url and direct_url != url:
            return download_file(direct_url, dest, mirrors=mirrors, timeout_sec=60)
        raise


def install_decky_plugin(
    plugin_id: str,
    paths: DeckPaths,
    mirrors: List[MirrorConfig],
) -> Tuple[bool, Path, str]:
    """
    下载指定 Decky 插件最新 Release ZIP，优先直接解压至 ~/homebrew/plugins/；
    若未装 Decky 或目录属于 root 权限，则保留 ZIP 并给出清晰的游戏模式导入说明。
    """
    manifest = load_addons_manifest()
    display_name = manifest["decky_plugins"][plugin_id]["name"]
    zip_path = download_decky_plugin_zip(plugin_id, paths, mirrors)
    status = check_decky_status(paths)

    if not status.decky_installed:
        return (
            False,
            zip_path,
            f"已下载 {display_name} 至 {zip_path}。\n"
            f"尚未检测到 Decky Loader，装好 Decky 后在“开发者 -> 从 ZIP 安装插件”选择该文件即可。",
        )

    try:
        with tempfile.TemporaryDirectory(prefix=f"wowdeck_{plugin_id}_") as tmp:
            tmp_path = Path(tmp)
            dest_resolved = tmp_path.resolve()
            with zipfile.ZipFile(zip_path, "r") as zf:
                for info in zf.infolist():
                    target = (tmp_path / info.filename).resolve()
                    if not str(target).startswith(str(dest_resolved)):
                        raise ValueError(f"非法 ZIP 路径: {info.filename}")
                zf.extractall(tmp_path)

            plugin_roots = [
                p.parent for p in tmp_path.rglob("plugin.json") if "__MACOSX" not in p.parts
            ]
            if not plugin_roots:
                return (
                    False,
                    zip_path,
                    f"已下载 {zip_path}，请在 Decky 开发者模式选择“从 ZIP 安装插件”导入。",
                )

            src = plugin_roots[0]
            dst = status.plugins_dir / src.name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            return True, zip_path, f"已直接安装 {display_name} 至 {dst}，重启 Decky 或切回游戏模式生效。"
    except PermissionError:
        return (
            False,
            zip_path,
            f"已下载 {zip_path}，因 ~/homebrew/plugins 需要 root 权限，请在游戏模式打开 Decky -> 设置 -> 开发者 -> 从 ZIP 文件安装插件，直接选择该压缩包即可。",
        )


def install_wowdeck_input(
    paths: DeckPaths,
    mirrors: List[MirrorConfig],
) -> Tuple[bool, Path, str]:
    """向后兼容封装：安装 WoWDeck-Input 中文输入/语音插件。"""
    return install_decky_plugin("wowdeck_input", paths, mirrors)
