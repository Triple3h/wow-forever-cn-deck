"""工具箱自更新与 SteamOS 桌面/开始菜单快捷入口维护（原子替换、失败自动回滚、走当前加速镜像）。"""

from __future__ import annotations

import json
import os
import shutil
import tarfile
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from wowdeck_cn import __version__, get_repo_root
from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import MirrorConfig, download_file, fetch_json, rewrite_github_url


DEFAULT_REPO_SLUG = "Triple3h/wow-forever-cn-deck"
DEFAULT_BRANCH = "main"
DESKTOP_FILENAME = "wow-forever-cn-deck.desktop"


@dataclass(frozen=True)
class RemoteVersionInfo:
    version: str
    repo: str
    branch: str
    notes: str = ""
    archive_url: str = ""

    def resolved_archive_url(self) -> str:
        if self.archive_url.strip():
            return self.archive_url.strip()
        return f"https://github.com/{self.repo}/archive/refs/heads/{self.branch}.tar.gz"


def parse_semver(version: str) -> Tuple[int, ...]:
    cleaned = version.strip().lstrip("vV")
    parts: List[int] = []
    for seg in cleaned.split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer_version(remote_version: str, local_version: str = __version__) -> bool:
    return parse_semver(remote_version) > parse_semver(local_version)


def load_local_version_meta(repo_root: Optional[Path] = None) -> dict:
    root = repo_root or get_repo_root()
    vf = root / "version.json"
    if vf.is_file():
        try:
            return json.loads(vf.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return {"version": __version__, "repo": DEFAULT_REPO_SLUG, "branch": DEFAULT_BRANCH, "notes": ""}


def check_remote_version(
    mirrors: List[MirrorConfig],
    *,
    repo: Optional[str] = None,
    branch: Optional[str] = None,
    timeout_sec: int = 12,
) -> RemoteVersionInfo:
    """
    通过当前配置的镜像源拉取远端 version.json（绕开 GitHub API 匿名限流，仅 ~200 字节）。
    带缓存穿透时间戳参数，防止反代长时间缓存旧版本号。
    """
    local_meta = load_local_version_meta()
    target_repo = (repo or os.environ.get("WOWDECK_REPO") or local_meta.get("repo") or DEFAULT_REPO_SLUG).strip()
    target_branch = (branch or os.environ.get("WOWDECK_BRANCH") or local_meta.get("branch") or DEFAULT_BRANCH).strip()

    raw_url = f"https://raw.githubusercontent.com/{target_repo}/{target_branch}/version.json"
    bust_suffix = f"?t={int(time.time())}"

    last_err: Optional[Exception] = None
    candidates: List[Tuple[str, dict]] = []
    seen = set()
    for m in mirrors:
        rewritten = rewrite_github_url(raw_url, m) + bust_suffix
        if rewritten not in seen:
            candidates.append((rewritten, m.build_headers()))
            seen.add(rewritten)
    direct = raw_url + bust_suffix
    if direct not in seen:
        candidates.append((direct, {}))

    for url, headers in candidates:
        try:
            data = fetch_json(url, timeout_sec=timeout_sec, headers=headers)
            if isinstance(data, dict) and data.get("version"):
                return RemoteVersionInfo(
                    version=str(data["version"]),
                    repo=str(data.get("repo") or target_repo),
                    branch=str(data.get("branch") or target_branch),
                    notes=str(data.get("notes") or ""),
                    archive_url=str(data.get("archive_url") or ""),
                )
        except Exception as exc:
            last_err = exc

    raise RuntimeError(f"无法获取远端版本信息（已尝试 {len(candidates)} 个源）: {last_err}")


def ensure_desktop_shortcuts(
    paths: DeckPaths,
    install_dir: Optional[Path] = None,
) -> List[Path]:
    """仅补齐缺失的桌面和开始菜单入口，返回本次新建的路径。"""
    target_dir = (install_dir or get_repo_root()).resolve()
    entry_script = target_dir / "wowdeck-cn.py"
    icon_file = target_dir / "assets" / "icon.svg"
    icon_value = str(icon_file) if icon_file.is_file() else "applications-games"
    desktop_content = (
        "[Desktop Entry]\n"
        "Name=魔兽世界：无限（国服）工具箱\n"
        "Comment=Steam Deck 战网、插件、布局、中文语音与一键更新管理\n"
        f'Exec=python3 "{entry_script}" --ui auto\n'
        f"Path={target_dir}\n"
        f"Icon={icon_value}\n"
        "StartupWMClass=wow-forever-cn-deck\n"
        "Terminal=false\n"
        "Type=Application\n"
        "Categories=Game;Utility;\n"
    )

    written: List[Path] = []
    targets = [paths.home / ".local" / "share" / "applications" / DESKTOP_FILENAME]
    if (paths.home / "Desktop").is_dir():
        targets.insert(0, paths.home / "Desktop" / DESKTOP_FILENAME)

    for dst in targets:
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            # 独占创建也会跳过失效的符号链接，不会跟随链接改写用户文件。
            stream = dst.open("x", encoding="utf-8")
        except FileExistsError:
            continue
        with stream:
            stream.write(desktop_content)
            try:
                os.fchmod(stream.fileno(), 0o755)
            except OSError:
                pass
        written.append(dst)

    return written


def _safe_extract_tar_strip1(archive_path: Path, dest_dir: Path) -> None:
    """安全解压 GitHub tar.gz 归档（剥离顶层目录并防路径穿越）。"""
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            parts = Path(member.name).parts
            if len(parts) <= 1:
                continue
            rel = Path(*parts[1:])
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"更新包包含非法路径: {member.name}")
            target = (dest_dir / rel).resolve()
            if not str(target).startswith(str(dest_resolved)):
                raise ValueError(f"更新包路径穿越检测拦截: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is not None:
                    with extracted, target.open("wb") as out:
                        shutil.copyfileobj(extracted, out)
                    if member.mode & 0o111:
                        try:
                            target.chmod(0o755)
                        except OSError:
                            pass


def perform_self_update(
    paths: DeckPaths,
    mirrors: List[MirrorConfig],
    *,
    install_dir: Optional[Path] = None,
    remote_info: Optional[RemoteVersionInfo] = None,
    repo: Optional[str] = None,
    branch: Optional[str] = None,
    force: bool = False,
) -> dict:
    """
    安全执行工具箱原地远程自更新：
    - 走当前加速镜像下载最新归档
    - 解压到临时目录并校验核心文件完整
    - 保留 .git（若用户在开发克隆目录内运行则拒绝暴力覆写 .git，提示用 git pull）
    - 原子替换应用文件，失败自动回滚，绝不触碰 ~/.config 与 ~/Games 数据
    - 补齐缺失的桌面与开始菜单快捷入口，保留已有入口
    """
    target_dir = (install_dir or get_repo_root()).resolve()
    if (target_dir / ".git").exists() and not force:
        raise RuntimeError(
            f"检测到 {target_dir} 是 Git 开发仓库，建议直接执行 git pull 更新（或加 --force 强制覆盖安装）。"
        )

    info = remote_info or check_remote_version(mirrors, repo=repo, branch=branch)
    if not force and not is_newer_version(info.version, __version__):
        return {
            "updated": False,
            "local_version": __version__,
            "remote_version": info.version,
            "notes": info.notes,
            "message": f"当前已是最新版本 (v{__version__})，无需更新。",
        }

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    archive_path = paths.cache_dir / f"wowdeck-cn-update-{info.version}.tar.gz"
    download_file(info.resolved_archive_url(), archive_path, mirrors=mirrors, timeout_sec=90)

    with tempfile.TemporaryDirectory(prefix="wowdeck_self_update_") as tmp:
        staging = Path(tmp) / "new_app"
        staging.mkdir(parents=True, exist_ok=True)
        _safe_extract_tar_strip1(archive_path, staging)

        if not (staging / "wowdeck-cn.py").is_file() or not (staging / "src" / "wowdeck_cn" / "__init__.py").is_file():
            raise ValueError("下载的更新包结构不完整（缺少 wowdeck-cn.py 或 src/wowdeck_cn），已中止更新。")

        # 镜像可能分别缓存版本清单和 main 分支归档，替换前核对实际下载的版本。
        try:
            packaged = json.loads((staging / "version.json").read_text(encoding="utf-8"))
            packaged_version = packaged["version"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError("更新包缺少有效的 version.json，已保留当前版本。") from exc
        if packaged_version != info.version:
            raise ValueError(
                f"更新包版本 {packaged_version} 与检查到的 {info.version} 不一致，"
                "已保留当前版本。请稍后重试或切换镜像。"
            )

        backup_dir = target_dir.parent / f".{target_dir.name}.bak.{int(time.time())}"
        target_dir.parent.mkdir(parents=True, exist_ok=True)

        # 原子替换目录（如失败自动把备份挪回）
        had_existing = target_dir.exists()
        if had_existing:
            shutil.move(str(target_dir), str(backup_dir))
        try:
            shutil.copytree(staging, target_dir)
            for script in (target_dir / "wowdeck-cn.py", target_dir / "install.sh"):
                if script.is_file():
                    script.chmod(0o755)
        except Exception:
            if target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            if had_existing and backup_dir.exists():
                shutil.move(str(backup_dir), str(target_dir))
            raise
        else:
            if backup_dir.exists():
                shutil.rmtree(backup_dir, ignore_errors=True)

    shortcuts = ensure_desktop_shortcuts(paths, install_dir=target_dir)
    return {
        "updated": True,
        "local_version": __version__,
        "remote_version": info.version,
        "notes": info.notes,
        "install_dir": str(target_dir),
        "shortcuts": [str(p) for p in shortcuts],
        "message": f"已更新至 v{info.version}！重新打开桌面图标即可使用新版本。",
    }
