"""Steam 游戏库封面/背景/Logo 自动配置（支持 SteamGridDB API、本地自定义目录与零依赖默认封面）。"""

from __future__ import annotations

import json
import os
import shutil
import struct
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import USER_AGENT, download_file


SGDB_API_BASE = "https://www.steamgriddb.com/api/v2"

# SteamGridDB 标准尺寸与命名规则
GRID_FILES = {
    "capsule": "{appid}p.png",   # 竖版封面 (600x900)
    "wide": "{appid}.png",       # 宽版封面 (920x430)
    "hero": "{appid}_hero.png",  # 顶部横幅 (1920x620)
    "logo": "{appid}_logo.png",  # 游戏 Logo
}


@dataclass
class ArtworkResult:
    appid: int
    source: str  # "steamgriddb" | "custom_dir" | "generated"
    written_files: List[Path] = field(default_factory=list)


def _sgdb_get(endpoint: str, api_key: str, timeout_sec: int = 12) -> dict:
    url = f"{SGDB_API_BASE}/{endpoint.lstrip('/')}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "User-Agent": USER_AGENT,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _find_sgdb_game_id(queries: List[str], api_key: str) -> Optional[int]:
    for q in queries:
        encoded = urllib.parse.quote(q)
        data = _sgdb_get(f"search/autocomplete/{encoded}", api_key)
        items = data.get("data") or []
        if items:
            return int(items[0]["id"])
    return None


def _pick_first_url(payload: dict) -> Optional[str]:
    items = payload.get("data") or []
    for item in items:
        url = item.get("url")
        if url:
            return str(url)
    return None


def fetch_steamgriddb_artwork(
    grid_dir: Path,
    appid: int,
    search_queries: List[str],
    api_key: str,
) -> ArtworkResult:
    """通过 SteamGridDB v2 API 拉取竖版封面、宽版封面、Hero 背景与 Logo。"""
    grid_dir.mkdir(parents=True, exist_ok=True)
    game_id = _find_sgdb_game_id(search_queries, api_key)
    if not game_id:
        raise RuntimeError(f"SteamGridDB 未检索到游戏: {search_queries}")

    endpoints = {
        "capsule": f"grids/game/{game_id}?dimensions=600x900",
        "wide": f"grids/game/{game_id}?dimensions=920x430,460x215",
        "hero": f"heroes/game/{game_id}",
        "logo": f"logos/game/{game_id}",
    }

    written: List[Path] = []
    for kind, ep in endpoints.items():
        try:
            url = _pick_first_url(_sgdb_get(ep, api_key))
            if not url:
                continue
            dst = grid_dir / GRID_FILES[kind].format(appid=appid)
            download_file(url, dst, mirrors=None, timeout_sec=20)
            written.append(dst)
        except Exception:
            continue

    if not written:
        raise RuntimeError("SteamGridDB 未返回任何可用封面资源")
    return ArtworkResult(appid=appid, source="steamgriddb", written_files=written)


def _make_png_bytes(width: int, height: int, top_rgb: Tuple[int, int, int], bottom_rgb: Tuple[int, int, int], accent_rgb: Tuple[int, int, int]) -> bytes:
    """零依赖生成深邃艾泽拉斯金蓝渐变边框 PNG，作为无 API Key / 离线时的开箱封面。"""
    border = max(4, min(width, height) // 36)
    inner_border = border + max(2, border // 2)
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # PNG filter type 0
        t = y / max(1, height - 1)
        bg_r = int(top_rgb[0] * (1 - t) + bottom_rgb[0] * t)
        bg_g = int(top_rgb[1] * (1 - t) + bottom_rgb[1] * t)
        bg_b = int(top_rgb[2] * (1 - t) + bottom_rgb[2] * t)

        is_y_outer = y < border or y >= height - border
        is_y_gold = (border <= y < inner_border) or (height - inner_border <= y < height - border)

        if is_y_outer:
            rows.extend(bytes([14, 18, 28]) * width)
            continue

        row = bytearray(width * 3)
        for x in range(width):
            pos = x * 3
            if x < border or x >= width - border:
                row[pos : pos + 3] = bytes([14, 18, 28])
            elif is_y_gold or (border <= x < inner_border) or (width - inner_border <= x < width - border):
                row[pos : pos + 3] = bytes(accent_rgb)
            else:
                # 中心微弱径向提亮
                dx = (x - width / 2) / max(1, width / 2)
                dy = (y - height / 2) / max(1, height / 2)
                glow = max(0.0, 1.0 - (dx * dx + dy * dy)) * 0.25
                row[pos] = min(255, int(bg_r + accent_rgb[0] * glow))
                row[pos + 1] = min(255, int(bg_g + accent_rgb[1] * glow))
                row[pos + 2] = min(255, int(bg_b + accent_rgb[2] * glow))
        rows.extend(row)

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def install_generated_artwork(
    grid_dir: Path,
    appid: int,
    *,
    theme: str = "wow_forever",
) -> ArtworkResult:
    """生成开箱即用的竖版/宽版/横幅默认封面（无需联网、无需 API Key）。"""
    grid_dir.mkdir(parents=True, exist_ok=True)
    if theme == "battlenet":
        palette = ((12, 34, 68), (8, 18, 38), (0, 174, 255))
    else:
        palette = ((20, 32, 62), (10, 15, 28), (212, 168, 72))

    specs = [
        ("capsule", 300, 450),
        ("wide", 460, 215),
        ("hero", 640, 206),
    ]
    written: List[Path] = []
    for kind, w, h in specs:
        dst = grid_dir / GRID_FILES[kind].format(appid=appid)
        dst.write_bytes(_make_png_bytes(w, h, *palette))
        written.append(dst)
    return ArtworkResult(appid=appid, source="generated", written_files=written)


def install_custom_artwork_dir(grid_dir: Path, appid: int, custom_dir: Path) -> ArtworkResult:
    """从本地目录导入自定义封面（识别 capsule.png / wide.png / hero.png / logo.png）。"""
    grid_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    for kind, template in GRID_FILES.items():
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            candidate = custom_dir / f"{kind}{ext}"
            if candidate.is_file():
                dst = grid_dir / template.format(appid=appid)
                shutil.copy2(candidate, dst)
                written.append(dst)
                break
    if not written:
        raise FileNotFoundError(f"未在 {custom_dir} 中找到 capsule/wide/hero/logo 图片文件")
    return ArtworkResult(appid=appid, source="custom_dir", written_files=written)


def apply_shortcut_artwork(
    paths: DeckPaths,
    appid: int,
    *,
    theme: str = "wow_forever",
    sgdb_api_key: Optional[str] = None,
    custom_dir: Optional[Path] = None,
) -> Optional[ArtworkResult]:
    """按优先级配置 Steam 游戏库封面：本地自定义目录 > SteamGridDB API > 零依赖默认封面。"""
    if not paths.grid_dir:
        return None

    if custom_dir and custom_dir.is_dir():
        return install_custom_artwork_dir(paths.grid_dir, appid, custom_dir)

    key = (sgdb_api_key or os.environ.get("STEAMGRIDDB_API_KEY") or "").strip()
    if key:
        queries = (
            ["World of Warcraft: Forever", "World of Warcraft Classic", "World of Warcraft"]
            if theme == "wow_forever"
            else ["Battle.net", "Blizzard Battle.net"]
        )
        try:
            return fetch_steamgriddb_artwork(paths.grid_dir, appid, queries, key)
        except Exception:
            pass

    return install_generated_artwork(paths.grid_dir, appid, theme=theme)
