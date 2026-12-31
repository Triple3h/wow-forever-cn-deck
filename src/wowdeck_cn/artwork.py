"""为 Steam 库中的非 Steam 游戏安装封面、背景和标志。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from wowdeck_cn import get_repo_root
from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import USER_AGENT, download_file


SGDB_API_BASE = "https://www.steamgriddb.com/api/v2"
SGDB_GAMES = {"battlenet": 5248250, "wow_forever": 33707}
GRID_SUFFIXES = {"capsule": "p", "wide": "", "hero": "_hero", "logo": "_logo"}
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")

# 旧版工具箱离线生成的六张渐变占位图。只升级内容完全一致的文件。
LEGACY_PLACEHOLDERS = {
    "00e33225cd1c72c1ddb2de15b133ed6a30eec42307c1d203420d5ac9968e5dd4",
    "f4ef17d4abc10250175682ca5af60ef8fc3a6192cbfe15239a7bfd83a410e3fa",
    "1786b9d38130addba1549411514d1bc4210a65f2c60e9be436f5b475febe9edd",
    "325f31e57a2c9ccec92a285561bd35a076add0bb20b7f1f857301175b6dc2e77",
    "306e3df41ea3cc721c85eafa9f66463344e7eeba99cc642b6811944e96007736",
    "2a02ed1fc89ce098a01b87febfc6ddf015d4877eec95a602afea281c73ac35b6",
}


@dataclass
class ArtworkResult:
    appid: int
    source: str
    written_files: List[Path] = field(default_factory=list)


def _sgdb_get(endpoint: str, api_key: str, timeout_sec: int = 12) -> dict:
    req = urllib.request.Request(
        f"{SGDB_API_BASE}/{endpoint}",
        headers={"Authorization": f"Bearer {api_key.strip()}", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_image(kind: str, game_id: int, key: str, directory: Path) -> Optional[Path]:
    endpoints = {
        "capsule": f"grids/game/{game_id}?dimensions=600x900",
        "wide": f"grids/game/{game_id}?dimensions=920x430,460x215",
        "hero": f"heroes/game/{game_id}",
        "logo": f"logos/game/{game_id}",
    }
    payload = _sgdb_get(endpoints[kind], key)
    for item in payload.get("data") or []:
        url = item.get("url") or ""
        ext = Path(urllib.parse.urlsplit(url).path).suffix.lower()
        if ext in IMAGE_EXTENSIONS and url.startswith("https://"):
            path = download_file(url, directory / (kind + ext), timeout_sec=20)
            with path.open("rb") as image:
                header = image.read(12)
            if (header.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
                    or (header.startswith(b"RIFF") and header[8:] == b"WEBP")):
                return path
            return None
    return None


def _legacy_artwork(path: Path, theme: str, kind: str) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    size = path.stat().st_size
    # 旧版暗夜精灵竖图（SteamGridDB 70819），按原文件大小和内容精确匹配。
    if theme == "wow_forever" and kind == "capsule" and size == 1_016_253:
        return hashlib.sha256(path.read_bytes()).hexdigest() == (
            "6d3c77141f350b38f3e878dcef2bea6a55936779d4844a8f48e277254c066063"
        )
    return size < 32768 and hashlib.sha256(path.read_bytes()).hexdigest() in LEGACY_PLACEHOLDERS


def _install(grid: Path, appid: int, directory: Path, *, theme: str = "", key: str = "",
             only_missing: bool = False) -> ArtworkResult:
    """按图片类型独立补齐，保留不同扩展名的自定义图。在线缺图时用随包原图。"""
    result = ArtworkResult(appid, "bundled" if theme else "custom_dir")
    grid.mkdir(parents=True, exist_ok=True)
    existing = {}
    for path in grid.iterdir():
        if path.name.startswith(str(appid)) and path.suffix.lower() in IMAGE_EXTENSIONS:
            existing.setdefault(path.stem, []).append(path)

    online_count = 0
    for kind, suffix in GRID_SUFFIXES.items():
        stem = f"{appid}{suffix}"
        old = existing.get(stem, [])
        if only_missing and any(not _legacy_artwork(p, theme, kind) for p in old):
            continue
        with tempfile.TemporaryDirectory(dir=grid) as tmp:
            source = None
            # SteamGridDB 的通用魔兽条目混有多个版本，自动补图固定使用《无限》配套封面。
            use_forever_cover = only_missing and theme == "wow_forever" and kind in ("capsule", "wide")
            if key and not use_forever_cover:
                try:
                    source = _download_image(kind, SGDB_GAMES[theme], key, Path(tmp))
                except (OSError, ValueError, RuntimeError, AttributeError, TypeError):
                    key = ""  # 断网时其余图片直接用本地原图
                if source:
                    online_count += 1
            if not source:
                source = next((directory / (kind + ext) for ext in IMAGE_EXTENSIONS
                               if (directory / (kind + ext)).is_file()), None)
                if not source:
                    continue
                source = shutil.copyfile(source, Path(tmp) / source.name)
            dst = grid / (stem + source.suffix)
            source.replace(dst)
            result.written_files.append(dst)
            for prior in old:
                if prior != dst and _legacy_artwork(prior, theme, kind):
                    prior.unlink()
    if online_count:
        result.source = "steamgriddb" if online_count == len(result.written_files) else "steamgriddb + bundled"
    return result


def install_custom_artwork_dir(grid_dir: Path, appid: int, custom_dir: Path) -> ArtworkResult:
    result = _install(grid_dir, appid, custom_dir)
    if not result.written_files:
        raise FileNotFoundError(f"未在 {custom_dir} 中找到 capsule/wide/hero/logo 图片文件")
    return result


def apply_shortcut_artwork(
    paths: DeckPaths,
    appid: int,
    *,
    theme: str = "wow_forever",
    sgdb_api_key: Optional[str] = None,
    custom_dir: Optional[Path] = None,
    only_missing: bool = False,
    offline: bool = False,
) -> Optional[ArtworkResult]:
    if not paths.grid_dir:
        return None
    if custom_dir:
        if only_missing:
            return _install(paths.grid_dir, appid, custom_dir, only_missing=True)
        return install_custom_artwork_dir(paths.grid_dir, appid, custom_dir)
    if theme not in SGDB_GAMES:
        raise ValueError(f"未知游戏封面主题：{theme}")

    key = "" if offline else (sgdb_api_key or os.environ.get("STEAMGRIDDB_API_KEY") or "").strip()
    directory = get_repo_root() / "assets" / "steam" / theme
    return _install(paths.grid_dir, appid, directory, theme=theme, key=key, only_missing=only_missing)
