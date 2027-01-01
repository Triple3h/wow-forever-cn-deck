"""Steam 库集成：GE-Proton 安装、国服战网/一键直进快捷方式、手柄模板写入。"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from wowdeck_cn import get_repo_root
from wowdeck_cn.discovery import (
    BNET_NAMES, WOW_NAMES, entry_prefix, for_exe, launch_options, launcher_entries,
    same_executable, shortcut_exe, shortcut_prefix,
)
from wowdeck_cn.env import DeckPaths, linux_to_wine_path
from wowdeck_cn.net import (
    MirrorConfig,
    download_file,
    fetch_latest_github_release,
)
from wowdeck_cn.vdf import (
    make_shortcut_entry,
    read_shortcuts_vdf,
    set_compat_tool_mapping,
    compute_shortcut_appid,
    parse_text_vdf,
    write_shortcuts_vdf,
)


SHORTCUT_BNET_NAME = "国服战网 (Battle.net CN)"
SHORTCUT_WOWF_NAME = "魔兽世界：无限 (国服直进)"


def list_installed_ge_protons(paths: DeckPaths) -> List[str]:
    """返回已安装的 GE-Proton 目录名（按版本降序）。"""
    if not paths.compat_tools_dir.is_dir():
        return []
    names = [
        p.name
        for p in paths.compat_tools_dir.iterdir()
        if p.is_dir() and p.name.startswith("GE-Proton")
    ]
    names.sort(reverse=True)
    return names


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> List[str]:
    """防路径穿越的安全 tar.gz 解压，返回顶层目录名列表。"""
    dest_resolved = dest_dir.resolve()
    top_dirs = set()
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            target = (dest_dir / member.name).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"检测到非法压缩包路径: {member.name}")
            top = Path(member.name).parts[0] if Path(member.name).parts else ""
            if top:
                top_dirs.add(top)
        tf.extractall(dest_dir)
    return sorted(top_dirs)


def resolve_ge_proton_download(
    proton_cfg: Optional[dict] = None,
    *,
    repo: str = "GloriousEggroll/proton-ge-custom",
    use_latest: bool = False,
) -> Optional[Tuple[str, str, str, Optional[str]]]:
    """
    解析 GE-Proton 下载信息，返回 (tag_name, tar_url, tar_filename, sha512_url)。
    默认优先使用 manifests/addons.json 中固化的 x86_64 稳定版本（零 GitHub API 调用、100% 命中缓存）；
    仅在 use_latest=True 或未配置固化地址时查询 GitHub Release API。
    """
    cfg = proton_cfg or {}
    if not use_latest and cfg.get("pinned_url") and cfg.get("pinned_version"):
        tag = str(cfg["pinned_version"])
        tar_url = str(cfg["pinned_url"])
        tar_name = str(cfg.get("pinned_filename") or Path(tar_url).name)
        sha_url = str(cfg.get("pinned_sha512_url") or "") or None
        return tag, tar_url, tar_name, sha_url

    target_repo = str(cfg.get("repo") or repo)
    asset_suffix = str(cfg.get("asset_suffix") or "x86_64.tar.gz")
    checksum_suffix = str(cfg.get("checksum_suffix") or "x86_64.sha512sum")

    release = fetch_latest_github_release(target_repo)
    if not release:
        return None

    assets = release.get("assets", [])
    tar_asset = next((a for a in assets if a["name"].endswith(asset_suffix)), None)
    if not tar_asset:
        # 兜底匹配非 aarch64 的 .tar.gz（Steam Deck 为 x86_64 架构）
        tar_asset = next(
            (a for a in assets if a["name"].endswith(".tar.gz") and "aarch64" not in a["name"].lower()),
            None,
        )
    if not tar_asset:
        return None

    sha_asset = next((a for a in assets if a["name"].endswith(checksum_suffix)), None)
    if not sha_asset:
        sha_asset = next(
            (a for a in assets if a["name"].endswith(".sha512sum") and "aarch64" not in a["name"].lower()),
            None,
        )
    tag_name = str(release.get("tag_name") or Path(tar_asset["name"]).stem)
    return (
        tag_name,
        tar_asset["browser_download_url"],
        tar_asset["name"],
        sha_asset["browser_download_url"] if sha_asset else None,
    )


def ensure_ge_proton(
    paths: DeckPaths,
    mirrors: List[MirrorConfig],
    *,
    repo: str = "GloriousEggroll/proton-ge-custom",
    proton_cfg: Optional[dict] = None,
    force_update: bool = False,
    use_latest: bool = False,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Tuple[str, bool]:
    """确保已安装 GE-Proton；返回 (proton_name, newly_installed)。"""
    installed = list_installed_ge_protons(paths)
    pinned_tag = str((proton_cfg or {}).get("pinned_version") or "")

    # 默认若已安装固化版本（或已装任意 GE-Proton 且未要求强制更新）则直接复用
    if not force_update:
        if pinned_tag and not use_latest and (paths.compat_tools_dir / pinned_tag).is_dir():
            return pinned_tag, False
        if installed:
            return installed[0], False

    resolved = resolve_ge_proton_download(proton_cfg, repo=repo, use_latest=use_latest)
    if not resolved:
        return (installed[0] if installed else "proton_experimental"), False

    tag_name, tar_url, tar_filename, sha_url = resolved
    if (paths.compat_tools_dir / tag_name).is_dir() and not force_update:
        return tag_name, False

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    expected_sha512: Optional[str] = None
    if sha_url:
        sha_path = paths.cache_dir / f"{tag_name}.sha512sum"
        try:
            download_file(sha_url, sha_path, mirrors=mirrors, timeout_sec=15)
            first_token = sha_path.read_text(encoding="utf-8", errors="ignore").strip().split()
            if first_token:
                expected_sha512 = first_token[0]
        except Exception:
            expected_sha512 = None

    tar_path = paths.cache_dir / tar_filename
    download_file(
        tar_url,
        tar_path,
        mirrors=mirrors,
        timeout_sec=120,
        expected_sha512=expected_sha512,
        progress_cb=progress_cb,
    )

    paths.compat_tools_dir.mkdir(parents=True, exist_ok=True)
    top_dirs = _safe_extract_tar(tar_path, paths.compat_tools_dir)
    installed_name = top_dirs[0] if top_dirs else tag_name
    return installed_name, True


def download_battlenet_cn_installer(
    paths: DeckPaths,
    installer_urls: List[str],
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """下载国服战网安装器到缓存目录（官方直连，失败自动尝试备用地址）。"""
    dest = paths.cache_dir / "Battle.net-Setup-CN.exe"
    if dest.is_file() and dest.stat().st_size > 100_000:
        return dest

    last_err: Optional[Exception] = None
    for url in installer_urls:
        try:
            return download_file(url, dest, mirrors=None, timeout_sec=60, progress_cb=progress_cb)
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"国服战网安装器下载失败，请检查网络或手动放入 {dest}: {last_err}")


def managed_files(paths: DeckPaths) -> dict:
    try:
        return json.loads((paths.config_dir / "managed.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_managed(paths: DeckPaths, records: dict) -> None:
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    tmp = paths.config_dir / "managed.json.tmp"
    tmp.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    tmp.replace(paths.config_dir / "managed.json")


def entry_key(paths, entry):
    return f"{paths.shortcuts_vdf}:{entry.get('appid')}"


def entry_identity(entry):
    return [entry.get("AppName") or entry.get("appname"), str(shortcut_exe(entry)), launch_options(entry)]


def original_proton(paths, exe, fallback):
    if not paths.shortcuts_vdf or not paths.steam_config_vdf.is_file():
        return fallback
    config = parse_text_vdf(paths.steam_config_vdf.read_text(encoding="utf-8", errors="replace"))
    for key in ("InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping"):
        config = next((v for k, v in config.items() if k.lower() == key.lower() and isinstance(v, dict)), {})
    entry = next(launcher_entries(paths, exe), None)
    if entry:
        return config.get(str(entry["appid"]), {}).get("name") or fallback
    return fallback


def _wow_shortcut(entry, game, prefix):
    exe = shortcut_exe(entry)
    if not exe.is_absolute() or not exe.is_file():
        return False
    if exe.name in WOW_NAMES and game and exe.parent.resolve() == game.resolve():
        return True
    if exe.name == "launch-wowf.bat" and prefix:
        return shortcut_prefix(entry) == prefix
    return False


def _launches_wow(entry):
    return bool(re.search(r"\blaunch\s+wowf\b", launch_options(entry), re.IGNORECASE))


def artwork_targets(paths: DeckPaths, bnet: Optional[Path], game: Optional[Path]) -> dict:
    """只按选定程序、游戏目录或直进脚本的容器匹配，不依赖玩家填写的名称。"""
    targets = {}
    if not paths.shortcuts_vdf:
        return targets
    prefix = for_exe(paths, bnet).compat_data if bnet else None
    for entry in read_shortcuts_vdf(paths.shortcuts_vdf):
        appid = entry.get("appid")
        if not isinstance(appid, int) or not appid:
            continue
        exe = shortcut_exe(entry)
        if bnet and same_executable(exe, bnet) and exe.is_file():
            if _launches_wow(entry):
                targets[appid] = "wow_forever"
            elif "--exec" not in launch_options(entry).lower():
                targets[appid] = "battlenet"
        elif _wow_shortcut(entry, game, prefix):
            targets[appid] = "wow_forever"
    return targets


def _launcher_dir(paths, battlenet_exe, prefix):
    key = compute_shortcut_appid(str(battlenet_exe.resolve()), str(prefix.resolve()))
    return paths.config_dir / "launchers" / str(key)


def register_entry(paths, entry, proton_name, *, installer=False, game=None, bnet=None, allow_create=True):
    """保留玩家入口。安装器和容器错配的直进入口只更新工具箱创建且未改动的条目。"""
    entries = read_shortcuts_vdf(paths.shortcuts_vdf)
    records = managed_files(paths)
    target = shortcut_exe(entry)
    old_setup = None
    stale_direct = None
    for old in entries:
        exe = shortcut_exe(old)
        if not old.get("appid"):
            continue
        same = same_executable(exe, target)
        options = launch_options(old)
        record = records.get(entry_key(paths, old), {})
        if entry["AppName"] == SHORTCUT_WOWF_NAME:
            if _wow_shortcut(old, game, paths.prefix_dir):
                return int(old["appid"])
            if (exe.name.lower() in BNET_NAMES and exe.is_file() and _launches_wow(old)
                    and entry_prefix(paths, old) == paths.prefix_dir):
                return int(old["appid"])
            old_prefix = shortcut_prefix(old)
            if (bnet and old_prefix and old_prefix != paths.prefix_dir
                    and record.get("identity") == entry_identity(old)
                    and exe == _launcher_dir(paths, bnet, old_prefix) / "launch-wowf.bat"
                    and (old.get("StartDir") or old.get("startdir", "")).strip('"') == str(exe.parent)):
                stale_direct = old
            continue
        if same and not installer and "--exec" not in options.lower() and not _launches_wow(old):
            return int(old["appid"])
        if same and installer and shortcut_prefix(old) == paths.prefix_dir:
            return int(old["appid"])
        if (not installer and record.get("installer") == entry["AppName"]
                and record.get("identity") == entry_identity(old) and shortcut_prefix(old) == paths.prefix_dir):
            old_setup = old
    if stale_direct:
        # 保留 AppID、封面、手柄布局、兼容层映射等，只修复脚本路径和容器。
        for key in ("Exe", "StartDir", "LaunchOptions"):
            stale_direct[key if key in stale_direct else key.lower()] = entry[key]
        records[entry_key(paths, stale_direct)]["identity"] = entry_identity(stale_direct)
        write_shortcuts_vdf(paths.shortcuts_vdf, entries)
        save_managed(paths, records)
        return int(stale_direct["appid"])
    if old_setup:
        entries.remove(old_setup)
        records.pop(entry_key(paths, old_setup))
    elif not allow_create:
        # 复用时只允许把本工具原有的安装器入口切换到主程序。
        return None
    names = {s.get("AppName") or s.get("appname") for s in entries}
    ids = {s.get("appid") for s in entries}
    name = entry["AppName"]
    index = 2
    while entry["AppName"] in names or entry["appid"] in ids:
        entry["AppName"] = f"{name} ({index})"
        entry["appid"] = compute_shortcut_appid(entry["Exe"], entry["AppName"])
        index += 1
    appid = entry["appid"]
    records[entry_key(paths, entry)] = {"identity": entry_identity(entry), "installer": name if installer else ""}
    write_shortcuts_vdf(paths.shortcuts_vdf, entries + [entry])
    set_compat_tool_mapping(paths.steam_config_vdf, appid, proton_name)
    save_managed(paths, records)
    return appid


def build_proton_launch_options(
    paths: DeckPaths,
    extra_args: str = "",
) -> str:
    """构造固定 Proton Prefix 的 Steam 启动参数，避免随机 compatdata 难找目录。"""
    prefix = str(paths.prefix_dir)
    if any(c in prefix + str(paths.steam_root) for c in ('"', '$', '`', '\\', '\n', '\r')):
        raise ValueError("容器路径含不支持的启动参数字符。")
    steam_client = str(paths.steam_root)
    base = (
        f'STEAM_COMPAT_DATA_PATH="{prefix}" '
        f'STEAM_COMPAT_CLIENT_INSTALL_PATH="{steam_client}" '
        f"%command%"
    )
    return f"{base} {extra_args}".strip()


def register_battlenet_shortcut(
    paths: DeckPaths,
    exe_path: Path,
    proton_name: str,
    region_flag: str = "--setregion=CN",
    *,
    allow_create: bool = True,
) -> Optional[int]:
    """复用已有入口或转换自己的安装器。只有允许新建时才补战网入口。"""
    if not paths.shortcuts_vdf:
        if not allow_create:
            return None
        raise RuntimeError("未检测到 Steam userdata 目录，请先至少登录一次 Steam 客户端。")

    installer = exe_path.name.lower() not in BNET_NAMES
    if not installer:
        existing = next(launcher_entries(paths, exe_path), None)
        if existing:
            return int(existing["appid"])
        paths = for_exe(paths, exe_path)
        if not paths.compat_data:
            raise ValueError("无法确认原战网容器，请使用原入口并选择「仅配置手柄和插件」。")
    if installer and not paths.prefix_dir.exists():
        paths.prefix_dir.mkdir(parents=True)
        records = managed_files(paths)
        records[str(paths.prefix_dir)] = "prefix"
        save_managed(paths, records)
    elif allow_create:
        paths.prefix_dir.mkdir(parents=True, exist_ok=True)
    entry = make_shortcut_entry(
        app_name=SHORTCUT_BNET_NAME,
        exe=str(exe_path),
        start_dir=str(exe_path.parent),
        launch_options=build_proton_launch_options(paths, region_flag),
        tags=["魔兽世界", "Battle.net CN"],
    )
    return register_entry(paths, entry, proton_name, installer=installer, allow_create=allow_create)


def generate_direct_launch_scripts(
    paths: DeckPaths,
    battlenet_exe: Path,
    *,
    product_code: str = "WoWF",
    launch_delay_sec: int = 8,
) -> Tuple[Path, Path]:
    """在工具箱目录生成冷启动延迟拉起 WoWF 的批处理脚本。"""
    paths = for_exe(paths, battlenet_exe)
    # 脚本留在工具箱目录，经 Wine Z: 访问，避免在玩家的虚拟 C 盘写入文件。
    launcher_dir = _launcher_dir(paths, battlenet_exe, paths.prefix_dir)
    launcher_dir.mkdir(parents=True, exist_ok=True)

    repo_root = get_repo_root()
    launch_tmpl = (repo_root / "presets" / "launcher" / "launch-wowf.bat.tmpl").read_text(encoding="utf-8")
    delay_tmpl = (repo_root / "presets" / "launcher" / "wowf-delay.bat.tmpl").read_text(encoding="utf-8")

    launch_bat = launcher_dir / "launch-wowf.bat"
    delay_bat = launcher_dir / "wowf-delay.bat"

    bnet_win = linux_to_wine_path(battlenet_exe, paths.wine_drive_c)
    delay_win = linux_to_wine_path(delay_bat, paths.wine_drive_c)

    launch_content = (
        launch_tmpl.replace("{{BNET_WIN_EXE}}", bnet_win)
        .replace("{{DELAY_WIN_BAT}}", delay_win)
        .replace("{{LAUNCH_DELAY_SEC}}", str(launch_delay_sec))
        .replace("{{PRODUCT_CODE}}", product_code)
    )
    launch_bat.write_text(launch_content.replace("\n", "\r\n"), encoding="utf-8")
    delay_bat.write_text(delay_tmpl.replace("\n", "\r\n"), encoding="utf-8")
    return launch_bat, delay_bat


def register_direct_launch_shortcut(
    paths: DeckPaths,
    battlenet_exe: Path,
    proton_name: str,
    *,
    product_code: str = "WoWF",
    launch_delay_sec: int = 8,
    game: Optional[Path] = None,
) -> Tuple[int, Path]:
    """生成直进脚本并写入“魔兽世界：无限 (国服直进)”Steam 快捷方式。"""
    if not paths.shortcuts_vdf:
        raise RuntimeError("未检测到 Steam userdata 目录。")

    paths = for_exe(paths, battlenet_exe)
    if not paths.compat_data:
        raise ValueError("无法确认原战网容器，已跳过创建直进入口。")
    proton_name = original_proton(paths, battlenet_exe, proton_name)
    launch_bat, _ = generate_direct_launch_scripts(
        paths,
        battlenet_exe,
        product_code=product_code,
        launch_delay_sec=launch_delay_sec,
    )
    entry = make_shortcut_entry(
        app_name=SHORTCUT_WOWF_NAME,
        exe=str(launch_bat),
        start_dir=str(launch_bat.parent),
        launch_options=build_proton_launch_options(paths),
        tags=["魔兽世界", "WoW Forever CN"],
    )
    return register_entry(paths, entry, proton_name, game=game, bnet=battlenet_exe), launch_bat


def install_controller_template(paths: DeckPaths) -> List[Path]:
    """将预调好的 Steam Input 手柄布局模板写入 Steam 模板目录。"""
    src = get_repo_root() / "presets" / "steam_input" / "wow_forever_cn_deck.vdf"
    installed: List[Path] = []
    targets = [paths.steam_root / "controller_base" / "templates" / src.name]
    if paths.userdata_dir:
        targets.append(
            paths.userdata_dir / "config" / "controller_configs" / "templates" / src.name
        )
    records = managed_files(paths)
    for dst in targets:
        if dst.exists() or dst.is_symlink():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        installed.append(dst)
        records[str(dst)] = "template"
    if installed:
        save_managed(paths, records)
    return installed


def restart_steam_safely() -> bool:
    """温和通知 Steam 重载快捷方式配置（仅在系统存在 steam 命令时执行）。"""
    if not shutil.which("steam"):
        return False
    try:
        subprocess.run(["steam", "-shutdown"], check=False, timeout=15)
        return True
    except Exception:
        return False
