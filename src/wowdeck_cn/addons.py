"""《魔兽世界：无限》插件自动拉取、多层级 .toc 识别解压与本地 ZIP 导入引擎。"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from wowdeck_cn import get_repo_root
from wowdeck_cn.net import MirrorConfig, download_file, fetch_latest_github_release


@dataclass
class AddonInstallReport:
    profile_id: str
    skipped_folders: List[str] = field(default_factory=list)
    installed_folders: List[str] = field(default_factory=list)
    succeeded_addons: List[str] = field(default_factory=list)
    installed_versions: Dict[str, str] = field(default_factory=dict)
    failed_addons: Dict[str, str] = field(default_factory=dict)
    manual_hints: List[Dict[str, str]] = field(default_factory=list)


def load_addons_manifest(
    manifest_path: Optional[Path] = None,
    remote_override: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    path = manifest_path or (get_repo_root() / "manifests" / "addons.json")
    base = json.loads(path.read_text(encoding="utf-8"))
    if remote_override and isinstance(remote_override, dict):
        merged = dict(base)
        for section in ("battlenet_cn", "proton_ge", "curseforge_linux"):
            if isinstance(remote_override.get(section), dict):
                merged[section] = {**base.get(section, {}), **remote_override[section]}
        for section in ("decky_plugins", "addons", "profiles"):
            if isinstance(remote_override.get(section), dict):
                merged[section] = {**base.get(section, {}), **remote_override[section]}
        return merged
    return base


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    dest_resolved = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            target = (dest_dir / info.filename).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"检测到非法 ZIP 路径（路径穿越）: {info.filename}")
        zf.extractall(dest_dir)


def _discover_addon_roots(extract_root: Path, fallback_name: Optional[str] = None) -> List[tuple[Path, str]]:
    """
    自动识别解压目录中的插件根目录（兼容单层 ZIP、GitHub 源码包、多模块合集如 ConsolePort）。
    返回 [(source_dir, target_addon_folder_name), ...]。
    """
    toc_dirs: List[Path] = []
    for path in sorted(extract_root.rglob("*.toc")):
        if path.is_file() and "__MACOSX" not in path.parts:
            parent = path.parent
            if parent not in toc_dirs:
                toc_dirs.append(parent)

    if not toc_dirs:
        return []

    # 过滤掉已被父级插件目录包含的子目录（保留最浅层插件根）
    toc_dirs.sort(key=lambda p: len(p.parts))
    selected: List[Path] = []
    for candidate in toc_dirs:
        if any(parent in candidate.parents for parent in selected):
            continue
        selected.append(candidate)

    results: List[tuple[Path, str]] = []
    for src_dir in selected:
        tocs = sorted(src_dir.glob("*.toc"))
        # 如果是 GitHub 归档顶层目录（如 Repo-main / Repo-1.2.0），优先用 .toc 文件名作为正式插件目录名
        dir_name = src_dir.name
        is_archive_wrapper = (
            src_dir == extract_root
            or (src_dir.parent == extract_root and re.search(r"-(main|master|HEAD|v?\d+\.\d+.*)$", dir_name))
        )
        if is_archive_wrapper:
            # 优先匹配主 .toc（不含 -Classic/-Vanilla/-TBC 等后缀），否则取第一个 .toc stem 或 fallback
            primary_tocs = [
                t for t in tocs
                if not re.search(r"[_-](Vanilla|Classic|Mainline|TBC|WOTLK|Cata|Mists|Wrath)$", t.stem, re.IGNORECASE)
            ]
            if primary_tocs:
                target_name = primary_tocs[0].stem
            elif fallback_name:
                target_name = fallback_name
            else:
                target_name = re.sub(r"[_-](Vanilla|Classic|Mainline|TBC|WOTLK|Cata|Mists|Wrath)$", "", tocs[0].stem, flags=re.IGNORECASE)
        else:
            target_name = dir_name
        results.append((src_dir, target_name))

    return results


def install_addon_zip(
    zip_path: Path,
    wow_forever_dir: Path,
    *,
    fallback_name: Optional[str] = None,
    preserve_existing: bool = False,
    skipped: Optional[List[str]] = None,
) -> List[str]:
    """将任意魔兽插件 ZIP 安全解压并安装到 `_forever_/Interface/AddOns/`，返回安装的目录名列表。"""
    addons_dir = wow_forever_dir / "Interface" / "AddOns"
    if not addons_dir.resolve().is_relative_to(wow_forever_dir.resolve()):
        raise ValueError("AddOns 指向游戏目录之外，已停止写入。")
    addons_dir.mkdir(parents=True, exist_ok=True)

    installed: List[str] = []
    with tempfile.TemporaryDirectory(prefix="wowdeck_addon_") as tmp:
        tmp_path = Path(tmp)
        _safe_extract_zip(zip_path, tmp_path)
        addon_roots = _discover_addon_roots(tmp_path, fallback_name=fallback_name)
        if not addon_roots:
            raise ValueError(f"压缩包中未发现任何 .toc 插件描述文件: {zip_path.name}")

        for src_dir, target_name in addon_roots:
            if target_name in ("", ".", "..") or Path(target_name).name != target_name:
                raise ValueError("非法插件目录名")
            dst_dir = addons_dir / target_name
            if preserve_existing and any(p.name.casefold() == target_name.casefold() for p in addons_dir.iterdir()):
                if skipped is not None:
                    skipped.append(target_name)
                continue
            if dst_dir.is_symlink():
                raise ValueError(f"跳过符号链接插件：{target_name}")
            with tempfile.TemporaryDirectory(dir=addons_dir) as tmp_stage:
                staging_dir = Path(tmp_stage) / "new"
                shutil.copytree(src_dir, staging_dir)
                if dst_dir.exists():
                    if preserve_existing:
                        continue
                    shutil.rmtree(dst_dir)
                staging_dir.rename(dst_dir)
            installed.append(target_name)

    return installed


def resolve_github_addon_download_url(
    repo: str,
    asset_pattern: str = r".*\.zip$",
) -> tuple[str, str]:
    """解析 GitHub 插件最新下载链接，返回 (url, filename)。无 Release 时回退默认分支源码包。"""
    release = fetch_latest_github_release(repo)
    if release:
        regex = re.compile(asset_pattern, re.IGNORECASE)
        for asset in release.get("assets", []):
            if regex.match(asset.get("name", "")):
                return asset["browser_download_url"], asset["name"]
        tag = release.get("tag_name")
        if tag:
            repo_name = repo.split("/")[-1]
            return f"https://github.com/{repo}/archive/refs/tags/{tag}.zip", f"{repo_name}-{tag}.zip"

    repo_name = repo.split("/")[-1]
    return f"https://github.com/{repo}/archive/HEAD.zip", f"{repo_name}-HEAD.zip"


def resolve_addon_download(
    spec: Dict[str, Any],
    *,
    use_latest: bool = False,
) -> tuple[str, str, str]:
    """
    解析插件下载地址、缓存文件名与版本号字符串，返回 (url, filename, version_label)。
    默认优先使用 manifests/addons.json 中固化的稳定版本链接（零 GitHub API 依赖）；
    当 use_latest=True 或未配置 pinned_url 时才动态查询上游最新 Release。
    """
    source_type = spec.get("source_type", "github_release_or_archive")
    if source_type == "direct_url":
        url = str(spec["url"])
        filename = str(spec.get("pinned_filename") or f"{spec.get('id', 'addon')}.zip")
        version = str(spec.get("pinned_version") or "custom")
        return url, filename, version

    if not use_latest and spec.get("pinned_url"):
        url = str(spec["pinned_url"])
        filename = str(spec.get("pinned_filename") or Path(url).name)
        version = str(spec.get("pinned_version") or "pinned")
        return url, filename, version

    url, filename = resolve_github_addon_download_url(
        spec["repo"],
        spec.get("asset_pattern", r".*\.zip$"),
    )
    return url, filename, "latest"


def install_profile_addons(
    wow_forever_dir: Path,
    profile_id: str,
    mirrors: List[MirrorConfig],
    cache_dir: Path,
    *,
    manifest: Optional[Dict[str, Any]] = None,
    use_latest: bool = False,
    status_cb: Optional[Callable[[str], None]] = None,
    preserve_existing: bool = False,
) -> AddonInstallReport:
    """按预设套餐批量下载并安装插件，返回详细安装报告。"""
    data = manifest or load_addons_manifest()
    profiles = data["profiles"]
    if profile_id not in profiles:
        raise KeyError(f"未知插件套餐: {profile_id}")

    profile = profiles[profile_id]
    addon_catalog = data["addons"]
    report = AddonInstallReport(profile_id=profile_id)
    cache_dir.mkdir(parents=True, exist_ok=True)

    for addon_id in profile.get("addons", []):
        spec = addon_catalog[addon_id]
        name = spec["name"]
        source_type = spec.get("source_type", "github_release_or_archive")
        if source_type not in ("github_release_or_archive", "github_release", "direct_url"):
            continue
        folder = spec.get("fallback_addon_name")
        if preserve_existing and folder and (wow_forever_dir / "Interface/AddOns" / folder).exists():
            report.skipped_folders.append(folder)
            continue
        ver_hint = spec.get("pinned_version", "latest") if not use_latest else "latest"
        if status_cb:
            status_cb(f"正在安装 {name} ({ver_hint}) ...")
        try:
            url, filename, resolved_ver = resolve_addon_download(spec, use_latest=use_latest)
            zip_path = cache_dir / filename
            download_file(url, zip_path, mirrors=mirrors, timeout_sec=60)
            folders = install_addon_zip(
                zip_path,
                wow_forever_dir,
                fallback_name=folder,
                preserve_existing=preserve_existing,
                skipped=report.skipped_folders,
            )
            report.installed_folders.extend(folders)
            report.succeeded_addons.append(name)
            report.installed_versions[addon_id] = resolved_ver
        except Exception as exc:
            report.failed_addons[name] = str(exc)

    for hint_id in profile.get("optional_hints", []):
        spec = addon_catalog.get(hint_id)
        if spec:
            report.manual_hints.append(
                {
                    "id": hint_id,
                    "name": spec["name"],
                    "homepage": spec.get("homepage", ""),
                    "note": spec.get("note", ""),
                }
            )

    return report
