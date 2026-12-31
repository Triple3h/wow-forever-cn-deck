"""Steam 库集成：GE-Proton 安装、国服战网/一键直进快捷方式、手柄模板写入。"""

from __future__ import annotations

import shutil
import subprocess
import tarfile
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from wowdeck_cn import get_repo_root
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
    upsert_shortcut,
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
        if installed and (not pinned_tag or use_latest):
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


def build_proton_launch_options(
    paths: DeckPaths,
    extra_args: str = "",
) -> str:
    """构造固定 Proton Prefix 的 Steam 启动参数，避免随机 compatdata 难找目录。"""
    prefix = str(paths.prefix_dir)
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
) -> int:
    """写入或更新“国服战网 (Battle.net CN)”快捷方式，并绑定 Proton 与 --setregion=CN。"""
    if not paths.shortcuts_vdf:
        raise RuntimeError("未检测到 Steam userdata 目录，请先至少登录一次 Steam 客户端。")

    paths.prefix_dir.mkdir(parents=True, exist_ok=True)
    shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf)
    entry = make_shortcut_entry(
        app_name=SHORTCUT_BNET_NAME,
        exe=str(exe_path),
        start_dir=str(exe_path.parent),
        launch_options=build_proton_launch_options(paths, region_flag),
        tags=["魔兽世界", "Battle.net CN"],
    )
    updated, appid = upsert_shortcut(shortcuts, entry)
    write_shortcuts_vdf(paths.shortcuts_vdf, updated)
    set_compat_tool_mapping(paths.steam_config_vdf, appid, proton_name)
    return appid


def generate_direct_launch_scripts(
    paths: DeckPaths,
    battlenet_exe: Path,
    *,
    product_code: str = "WoWF",
    launch_delay_sec: int = 8,
) -> Tuple[Path, Path]:
    """在固定 Proton Prefix 内生成冷启动延迟拉起 WoWF 的批处理包装脚本。"""
    launcher_dir = paths.wine_drive_c / "wowdeck_cn"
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
) -> Tuple[int, Path]:
    """生成直进脚本并写入“魔兽世界：无限 (国服直进)”Steam 快捷方式。"""
    if not paths.shortcuts_vdf:
        raise RuntimeError("未检测到 Steam userdata 目录。")

    launch_bat, _ = generate_direct_launch_scripts(
        paths,
        battlenet_exe,
        product_code=product_code,
        launch_delay_sec=launch_delay_sec,
    )
    shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf)
    entry = make_shortcut_entry(
        app_name=SHORTCUT_WOWF_NAME,
        exe=str(launch_bat),
        start_dir=str(launch_bat.parent),
        launch_options=build_proton_launch_options(paths),
        tags=["魔兽世界", "WoW Forever CN"],
    )
    updated, appid = upsert_shortcut(shortcuts, entry)
    write_shortcuts_vdf(paths.shortcuts_vdf, updated)
    set_compat_tool_mapping(paths.steam_config_vdf, appid, proton_name)
    return appid, launch_bat


def install_controller_template(paths: DeckPaths) -> List[Path]:
    """将预调好的 Steam Input 手柄布局模板写入 Steam 模板目录。"""
    src = get_repo_root() / "presets" / "steam_input" / "wow_forever_cn_deck.vdf"
    installed: List[Path] = []
    targets = [paths.steam_root / "controller_base" / "templates" / src.name]
    if paths.userdata_dir:
        targets.append(
            paths.userdata_dir / "config" / "controller_configs" / "templates" / src.name
        )
    for dst in targets:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        installed.append(dst)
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
