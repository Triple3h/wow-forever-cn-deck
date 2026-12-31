"""SteamOS 环境、Steam 目录、Proton 前缀与《魔兽世界：无限》客户端自动探测。"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_GAME_BASE_NAME = "WoWForeverCN"
CONFIG_DIR_NAME = "wow-forever-cn-deck"


@dataclass
class DeckPaths:
    home: Path
    steam_root: Path
    game_base_dir: Path
    config_dir: Path
    decky_root: Path
    steam_user_id: Optional[str] = None

    @property
    def prefix_dir(self) -> Path:
        return self.game_base_dir / "pfx"

    @property
    def wine_drive_c(self) -> Path:
        return self.prefix_dir / "pfx" / "drive_c"

    @property
    def backup_dir(self) -> Path:
        return self.game_base_dir / "backups"

    @property
    def cache_dir(self) -> Path:
        return self.game_base_dir / "cache"

    @property
    def compat_tools_dir(self) -> Path:
        return self.steam_root / "compatibilitytools.d"

    @property
    def steam_config_vdf(self) -> Path:
        return self.steam_root / "config" / "config.vdf"

    @property
    def state_file(self) -> Path:
        return self.config_dir / "state.json"

    @property
    def userdata_dir(self) -> Optional[Path]:
        if not self.steam_user_id:
            return None
        return self.steam_root / "userdata" / self.steam_user_id

    @property
    def shortcuts_vdf(self) -> Optional[Path]:
        ud = self.userdata_dir
        if not ud:
            return None
        return ud / "config" / "shortcuts.vdf"

    @property
    def grid_dir(self) -> Optional[Path]:
        ud = self.userdata_dir
        if not ud:
            return None
        return ud / "config" / "grid"


@dataclass
class ToolState:
    mirror_id: str = "auto"
    profile_id: str = "deckui_lite"
    graphics_preset: str = "balanced"
    game_base_dir: str = ""
    wow_forever_dir: str = ""
    battlenet_exe: str = ""
    proton_name: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "mirror_id": self.mirror_id,
            "profile_id": self.profile_id,
            "graphics_preset": self.graphics_preset,
            "game_base_dir": self.game_base_dir,
            "wow_forever_dir": self.wow_forever_dir,
            "battlenet_exe": self.battlenet_exe,
            "proton_name": self.proton_name,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ToolState":
        return cls(
            mirror_id=str(data.get("mirror_id", "auto")),
            profile_id=str(data.get("profile_id", "deckui_lite")),
            graphics_preset=str(data.get("graphics_preset", "balanced")),
            game_base_dir=str(data.get("game_base_dir", "")),
            wow_forever_dir=str(data.get("wow_forever_dir", "")),
            battlenet_exe=str(data.get("battlenet_exe", "")),
            proton_name=str(data.get("proton_name", "")),
            extra=dict(data.get("extra", {})),
        )


def detect_steam_root(home: Path) -> Path:
    """探测 Steam 根目录（优先原生 SteamOS 路径，其次 Flatpak 与符号链接）。"""
    candidates = [
        home / ".local" / "share" / "Steam",
        home / ".steam" / "steam",
        home / ".steam" / "root",
        home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
    ]
    for path in candidates:
        if path.exists():
            return path.resolve()
    return candidates[0]


def detect_steam_user_id(steam_root: Path) -> Optional[str]:
    """选取最近修改的 Steam userdata 数字 ID。"""
    userdata = steam_root / "userdata"
    if not userdata.is_dir():
        return None
    candidates: List[Path] = []
    for entry in userdata.iterdir():
        if entry.is_dir() and entry.name.isdigit() and entry.name != "0":
            candidates.append(entry)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0].name


def build_deck_paths(
    home: Optional[Path] = None,
    steam_root: Optional[Path] = None,
    game_base_dir: Optional[Path] = None,
    steam_user_id: Optional[str] = None,
) -> DeckPaths:
    resolved_home = Path(home or os.environ.get("WOWDECK_HOME") or Path.home()).expanduser()
    resolved_steam = Path(
        steam_root
        or os.environ.get("WOWDECK_STEAM_ROOT")
        or detect_steam_root(resolved_home)
    ).expanduser()
    resolved_game_base = Path(
        game_base_dir
        or os.environ.get("WOWDECK_GAME_BASE")
        or (resolved_home / "Games" / DEFAULT_GAME_BASE_NAME)
    ).expanduser()
    config_dir = Path(
        os.environ.get("XDG_CONFIG_HOME", str(resolved_home / ".config"))
    ) / CONFIG_DIR_NAME
    decky_root = resolved_home / "homebrew"
    uid = steam_user_id or detect_steam_user_id(resolved_steam)
    return DeckPaths(
        home=resolved_home,
        steam_root=resolved_steam,
        game_base_dir=resolved_game_base,
        config_dir=config_dir,
        decky_root=decky_root,
        steam_user_id=uid,
    )


def load_state(paths: DeckPaths) -> ToolState:
    if not paths.state_file.is_file():
        return ToolState(game_base_dir=str(paths.game_base_dir))
    try:
        data = json.loads(paths.state_file.read_text(encoding="utf-8"))
        state = ToolState.from_dict(data)
        if not state.game_base_dir:
            state.game_base_dir = str(paths.game_base_dir)
        return state
    except (OSError, json.JSONDecodeError):
        return ToolState(game_base_dir=str(paths.game_base_dir))


def save_state(paths: DeckPaths, state: ToolState) -> None:
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    tmp = paths.state_file.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(paths.state_file)


def find_battlenet_exe(paths: DeckPaths, state: Optional[ToolState] = None) -> Optional[Path]:
    """自动定位已安装的 Battle.net.exe（优先固定 Prefix，其次标准 compatdata）。"""
    candidates: List[Path] = []
    if state and state.battlenet_exe:
        candidates.append(Path(state.battlenet_exe))

    rel_paths = [
        Path("Program Files (x86)") / "Battle.net" / "Battle.net.exe",
        Path("Program Files") / "Battle.net" / "Battle.net.exe",
        Path("Battle.net") / "Battle.net.exe",
    ]
    for drive_c in [paths.wine_drive_c, paths.prefix_dir / "drive_c"]:
        for rel in rel_paths:
            candidates.append(drive_c / rel)

    compatdata = paths.steam_root / "steamapps" / "compatdata"
    if compatdata.is_dir():
        for entry in sorted(compatdata.iterdir()):
            for rel in rel_paths:
                candidates.append(entry / "pfx" / "drive_c" / rel)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def find_wow_forever_dir(
    paths: DeckPaths,
    state: Optional[ToolState] = None,
    flavor_dir: str = "_forever_",
) -> Optional[Path]:
    """自动探测《魔兽世界：无限》`_forever_` 目录（覆盖 Prefix、~/Games、TF 卡与 compatdata）。"""
    candidates: List[Path] = []
    if state and state.wow_forever_dir:
        saved = Path(state.wow_forever_dir)
        candidates.append(saved)
        candidates.append(saved / flavor_dir)

    search_roots = [
        paths.wine_drive_c / "Program Files (x86)" / "World of Warcraft",
        paths.wine_drive_c / "Program Files" / "World of Warcraft",
        paths.wine_drive_c / "World of Warcraft",
        paths.prefix_dir / "drive_c" / "Program Files (x86)" / "World of Warcraft",
        paths.game_base_dir / "World of Warcraft",
        paths.home / "Games" / "World of Warcraft",
        paths.home / "myGame" / "World of Warcraft",
        Path("/run/media/mmcblk0p1/World of Warcraft"),
        Path("/run/media/mmcblk0p1/Games/World of Warcraft"),
    ]
    for root in search_roots:
        candidates.append(root / flavor_dir)

    compatdata = paths.steam_root / "steamapps" / "compatdata"
    if compatdata.is_dir():
        for entry in sorted(compatdata.iterdir()):
            candidates.append(
                entry / "pfx" / "drive_c" / "Program Files (x86)" / "World of Warcraft" / flavor_dir
            )

    for candidate in candidates:
        if candidate.is_dir() and candidate.name == flavor_dir:
            return candidate
    return None


def is_steamos() -> bool:
    os_release = Path("/etc/os-release")
    if not os_release.is_file():
        return False
    try:
        text = os_release.read_text(encoding="utf-8", errors="ignore").lower()
        return "steamos" in text or "bazzite" in text
    except OSError:
        return False


def has_zenity() -> bool:
    return bool(shutil.which("zenity")) and bool(
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ) and not bool(os.environ.get("SSH_CONNECTION"))


def has_desktop_session() -> bool:
    """判断当前是否处于本地图形桌面会话（支持 SteamOS 桌面与 macOS 本地预览，排除 SSH）。"""
    if os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"):
        return False
    if sys.platform == "darwin":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def linux_to_wine_path(path: Path, wine_drive_c: Path) -> str:
    """将 Linux 路径转换为 Wine 内部路径（C:\\... 或 Z:\\...）。"""
    resolved = path.resolve()
    resolved_c = wine_drive_c.resolve()
    try:
        rel = resolved.relative_to(resolved_c)
        return "C:\\" + str(rel).replace("/", "\\")
    except ValueError:
        return "Z:" + str(resolved).replace("/", "\\")
