"""只读盘点、选择与校验。扫描结果不授予工具箱对外部容器的所有权。"""
from __future__ import annotations

import shlex
import struct
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from wowdeck_cn.vdf import parse_text_vdf, read_shortcuts_vdf

if TYPE_CHECKING:
    from wowdeck_cn.env import DeckPaths, ToolState


MODES = {"reuse": "复用已有环境", "addons": "仅配置手柄和插件", "isolated": "独立安装"}
BNET_NAMES = ("battle.net.exe", "battle.net launcher.exe")
WOW_NAMES = ("Wow.exe", "WoW.exe", "WowF.exe", "WoWF.exe", "WowForever.exe", "WoWForever.exe")
FLAVORS = ("_forever_", "_retail_", "_classic_", "_classic_era_", "_classic_progression_", "_ptr_", "_beta_")


def children(path: Path):
    try:
        return sorted(path.iterdir())
    except OSError:
        return []


def libraries(paths: DeckPaths):
    roots = [paths.steam_root]
    for parent in ("steamapps", "config"):
        try:
            data = parse_text_vdf((paths.steam_root / parent / "libraryfolders.vdf").read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError):
            continue
        for key, entries in data.items():
            if key.lower() != "libraryfolders" or not isinstance(entries, dict):
                continue
            for index, entry in entries.items():
                value = entry.get("path") if isinstance(entry, dict) else entry
                if index.isdigit() and value and Path(value).is_absolute():
                    roots.append(Path(value))
    media = children(Path("/run/media"))
    for mount in media + children(Path("/run/media") / paths.home.name):
        roots.extend((mount, mount / "SteamLibrary"))
    return list(dict.fromkeys(roots))


def shortcut_exe(entry: dict) -> Path:
    return Path(str(entry.get("Exe") or entry.get("exe") or "").strip().strip('"')).expanduser()


def same_executable(left: Path, right: Path) -> bool:
    if not left.is_absolute():
        return False
    if left.name.lower() in BNET_NAMES and right.name.lower() in BNET_NAMES:
        return left.parent.resolve() == right.parent.resolve()
    return left.resolve() == right.resolve()


def launch_options(entry: dict) -> str:
    return entry.get("LaunchOptions") or entry.get("launchoptions", "")


def shortcut_prefix(entry: dict) -> Optional[Path]:
    try:
        for arg in shlex.split(launch_options(entry)):
            if arg.startswith("STEAM_COMPAT_DATA_PATH="):
                value = Path(arg.split("=", 1)[1]).expanduser()
                if value.is_absolute():
                    return value
    except ValueError:
        pass
    return None


def proton_root(path: Path) -> Optional[Path]:
    # BattleNet_drive_c 等目录可能是玩家指向 Proton 虚拟 C 盘的链接。
    for candidate in (path.absolute(), path.resolve()):
        for parent in candidate.parents:
            if parent.name == "drive_c" and parent.parent.name == "pfx":
                return parent.parent.parent
    return None


def launcher_entries(paths: DeckPaths, exe: Path):
    """只取普通启动入口，其他游戏的 --exec 入口可能有自己的容器。"""
    if paths.shortcuts_vdf:
        for entry in read_shortcuts_vdf(paths.shortcuts_vdf):
            if (entry.get("appid") and "--exec" not in launch_options(entry).lower()
                    and same_executable(shortcut_exe(entry), exe)):
                yield entry


def entry_prefix(paths: DeckPaths, entry: dict) -> Optional[Path]:
    explicit = shortcut_prefix(entry)
    if explicit:
        return explicit if (explicit / "pfx/drive_c").is_dir() else None
    if "STEAM_COMPAT_DATA_PATH=" in launch_options(entry):
        return None  # 不执行或猜测包含变量、引号不完整等自定义启动命令。
    # Steam 按快捷方式 AppID 分配容器，程序文件本身可能位于另一个容器。
    if entry.get("appid"):
        candidates = set()
        for root in libraries(paths):
            prefix = root / "steamapps/compatdata" / str(entry["appid"])
            if (prefix / "pfx/drive_c").is_dir():
                candidates.add(prefix.resolve())
        if candidates:
            return candidates.pop() if len(candidates) == 1 else None
    return proton_root(shortcut_exe(entry))


def mode_paths(paths: DeckPaths, state: Optional[ToolState]) -> DeckPaths:
    if state and state.extra.get("environment_mode") == "isolated":
        root = paths.game_base_dir / "isolated"
        if any(p.is_symlink() for p in (root, root / "pfx", root / "pfx/pfx", root / "pfx/pfx/drive_c")):
            raise ValueError("独立容器指向其他位置，已停止。")
        return replace(paths, compat_data=root / "pfx")
    return paths


def for_exe(paths: DeckPaths, exe: Path) -> DeckPaths:
    """外部容器仅作为启动上下文，缓存、备份与卸载路径始终独立。"""
    if paths.compat_data == paths.game_base_dir / "isolated/pfx":
        return paths
    prefixes = {entry_prefix(paths, entry) for entry in launcher_entries(paths, exe)}
    if not prefixes:
        prefix = proton_root(exe)
    else:
        # 同一个程序可由多个 Steam 入口在不同容器里启动，不能按 VDF 顺序猜。
        prefix = prefixes.pop() if len(prefixes) == 1 else None
    return replace(paths, compat_data=prefix)


def valid_game(path: Path) -> bool:
    if path.name != "_forever_" or not path.is_dir() or path.resolve().name != "_forever_":
        return False
    return any((path / name).is_file() for name in WOW_NAMES) or (
        (path / "WTF/Config.wtf").is_file() and (path / "Interface/AddOns").is_dir()
    )


def game_directory(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path.name not in FLAVORS:
        path = path / "_forever_"
    if not valid_game(path):
        raise ValueError("请选择有效的《无限》_forever_ 或其上级目录。空目录、正式服和怀旧服不能用于配置。")
    return path


@dataclass
class Inventory:
    bnet: list[Path] = field(default_factory=list)
    wow: list[Path] = field(default_factory=list)
    heybox: list[Path] = field(default_factory=list)
    other: list[Path] = field(default_factory=list)
    shortcuts: list[str] = field(default_factory=list)

    def as_dict(self):
        return {key: list(map(str, values)) for key, values in vars(self).items()}


def scan(paths: DeckPaths, state: Optional[ToolState] = None) -> Inventory:
    result = Inventory()
    paths = mode_paths(paths, state)
    isolated = bool(state and state.extra.get("environment_mode") == "isolated")
    drives = [paths.wine_drive_c, paths.prefix_dir / "drive_c"]
    roots = []
    if not isolated:
        drives.append(paths.home / "BitOfJoy/BattleNet_drive_c")
        roots.extend((paths.game_base_dir, paths.home / "Games", paths.home / "myGame"))
        for lib in libraries(paths):
            roots.extend((lib, lib / "Games", lib / "steamapps/common"))
            drives.extend(p / "pfx/drive_c" for p in children(lib / "steamapps/compatdata"))

    def add(items, path):
        if isolated and not path.resolve().is_relative_to(paths.prefix_dir.resolve()):
            return
        if all(not same_executable(path, old) for old in items):
            items.append(path)

    def executable(path):
        name = path.name.lower()
        if name in ("battle.net.exe", "battle.net launcher.exe", "heyboxwow.exe") and path.is_file():
            add(result.heybox if name == "heyboxwow.exe" else result.bnet, path)

    if state:
        executable(Path(state.battlenet_exe))
        executable(Path(state.extra.get("heybox_exe") or ""))
        if state.wow_forever_dir:
            saved = Path(state.wow_forever_dir)
            roots.append(saved.parent if saved.name in FLAVORS else saved)
    try:
        shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf) if paths.shortcuts_vdf else []
    except (OSError, ValueError, struct.error):
        shortcuts = []
    for entry in shortcuts:
        exe = shortcut_exe(entry)
        if not exe.is_absolute():
            continue
        if isolated and not exe.resolve().is_relative_to(paths.prefix_dir.resolve()):
            continue
        if exe.name.lower() in ("battle.net.exe", "battle.net launcher.exe", "heyboxwow.exe", "launch-wowf.bat") or exe.parent.name in FLAVORS:
            result.shortcuts.append(entry.get("AppName") or entry.get("appname") or exe.name)
            executable(exe)
            if exe.parent.name in FLAVORS:
                roots.append(exe.parent.parent)
        prefix = shortcut_prefix(entry)
        if prefix and not isolated:
            drives.append(prefix / "pfx/drive_c")

    for drive in dict.fromkeys(drives):
        if not drive.is_dir():
            continue
        for base in (drive, drive / "Program Files (x86)", drive / "Program Files"):
            roots.append(base / "World of Warcraft")
            executable(base / "Battle.net/Battle.net.exe")
            executable(base / "Battle.net/Battle.net Launcher.exe")
            for folder in ("heyboxwow", "HeyboxWorkshop"):
                executable(base / folder / "heyboxwow.exe")
        local = drive / "users/steamuser/AppData/Local"
        for base in (local, local / "Programs"):
            executable(base / "heyboxwow/heyboxwow.exe")
    for root in dict.fromkeys(roots):
        for base in (root, root / "World of Warcraft"):
            if not base.is_dir():
                continue
            if valid_game(base / "_forever_"):
                add(result.wow, base / "_forever_")
            for flavor in FLAVORS[1:]:
                if (base / flavor).is_dir():
                    add(result.other, base / flavor)
    return result


def selected(items, saved="", *, strict=False):
    if saved:
        path = Path(saved).resolve()
        for item in items:
            if same_executable(item, path):
                return item
        if strict:
            raise ValueError(f"已选择的路径不可用，请检查挂载或重新选择环境：{path}")
        return None
    if len(items) == 1:
        return items[0]
    if strict and len(items) > 1:
        raise ValueError("检测到多个安装，请在「已有环境」中选择，或使用 environment 命令指定路径。\n" + "\n".join(map(str, items)))
    return None


def find_battlenet_exe(paths, state=None, *, strict=False, inventory=None):
    return selected((inventory or scan(paths, state)).bnet, state and state.battlenet_exe, strict=strict)


def find_wow_forever_dir(paths, state=None, flavor_dir="_forever_", *, inventory=None, strict=False):
    if flavor_dir != "_forever_":
        return None
    saved = state and state.wow_forever_dir
    if saved and Path(saved).name not in FLAVORS:
        saved = Path(saved) / "_forever_"
    return selected((inventory or scan(paths, state)).wow, saved, strict=strict)


def find_heybox_exe(paths, state=None, *, strict=False, inventory=None):
    saved = state and state.extra.get("heybox_exe")
    if saved and Path(saved).name.lower() != "heyboxwow.exe":
        saved = None  # 旧版本也会保存安装包路径
    return selected((inventory or scan(paths, state)).heybox, saved, strict=strict)


def target_game(paths, state, override=None):
    game = game_directory(Path(override)) if override else find_wow_forever_dir(paths, state, strict=True)
    if not game:
        raise FileNotFoundError("未检测到有效的 _forever_，请先选择游戏目录。")
    if state.extra.get("environment_mode") == "isolated" and not game.resolve().is_relative_to(mode_paths(paths, state).prefix_dir.resolve()):
        raise ValueError("独立安装模式只允许配置独立容器内的游戏。")
    for rel in ("Interface", "Interface/AddOns", "WTF", "WTF/Config.wtf", "WTF/Account"):
        if (game / rel).is_symlink():
            raise ValueError(f"{rel} 是符号链接，为保护原配置已停止。")
    return game


def choose_environment(paths, state, mode, *, bnet=None, wow=None, heybox=None):
    """全部验证成功后才切换，不安装软件、不修改 Steam。"""
    if mode not in MODES:
        raise ValueError("未知环境模式")
    if mode == "addons" and (bnet or heybox):
        raise ValueError("仅配置模式只接受游戏目录。")
    if mode == "isolated" and any((bnet, wow, heybox)):
        raise ValueError("独立安装不能同时指定外部程序或游戏。")
    proposed = replace(state, extra=dict(state.extra), battlenet_exe="", wow_forever_dir="", proton_name="")
    for key in ("bnet_appid", "wowf_appid", "heybox_appid", "heybox_exe"):
        proposed.extra.pop(key, None)
    proposed.extra["environment_mode"] = mode
    if mode == "isolated":
        mode_paths(paths, proposed)
    else:
        inventory = scan(paths, replace(state, extra={**state.extra, "environment_mode": "reuse"}))

        def pick(value, choices, names):
            exe = Path(value).expanduser().resolve() if value else selected(choices, strict=True)
            if exe and (not exe.is_file() or exe.name.lower() not in names):
                raise ValueError(f"请选择已安装的主程序：{', '.join(names)}")
            return str(exe or "")

        game = game_directory(Path(wow)) if wow else selected(inventory.wow, strict=True)
        if mode == "addons" and not game:
            raise ValueError("仅配置模式需要先选择《无限》客户端。")
        proposed.wow_forever_dir = str(game or "")
        if mode == "reuse":
            proposed.battlenet_exe = pick(bnet, inventory.bnet, BNET_NAMES)
            proposed.extra["heybox_exe"] = pick(heybox, inventory.heybox, ("heyboxwow.exe",))
    return proposed
