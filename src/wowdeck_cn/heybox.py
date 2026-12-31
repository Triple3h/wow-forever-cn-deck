"""黑盒工坊（Windows 版）同 Proton 容器挂载与中文字体自动补齐（防豆腐块）。"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from wowdeck_cn.env import DeckPaths
from wowdeck_cn.discovery import find_heybox_exe, for_exe
from wowdeck_cn.steam import build_proton_launch_options, register_entry
from wowdeck_cn.vdf import make_shortcut_entry


SHORTCUT_HEYBOX_NAME = "黑盒工坊 (国服魔兽插件)"
HEYBOX_DOWNLOAD_PAGE = "https://www.xiaoheihe.cn/workshop"

# 常见 Linux / SteamOS / Windows 中文字体文件名关键词（按优先级排序）
CJK_FONT_KEYWORDS = (
    "notosanscjk",
    "sourcehansans",
    "wqy-zenhei",
    "wqy-microhei",
    "wenquanyi",
    "msyh",
    "simhei",
    "simsun",
    "pingfang",
)

FONT_EXTENSIONS = {".ttf", ".ttc", ".otf"}


def install_cjk_fonts_to_prefix(
    paths: DeckPaths,
    search_dirs: Optional[Iterable[Path]] = None,
    max_fonts: int = 3,
) -> List[Path]:
    """
    将宿主机系统中的中文字体复制到共享 Proton 容器的 drive_c/windows/Fonts/，
    解决黑盒工坊、国服战网弹窗在 Wine/Proton 下中文显示为方块（豆腐块）的问题。
    采用实体复制而非软链，确保 Steam Pressure Vessel 容器隔离下依然可读。
    """
    fonts_dst = paths.wine_drive_c / "windows" / "Fonts"
    fonts_dst.mkdir(parents=True, exist_ok=True)

    dirs = list(search_dirs) if search_dirs is not None else [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        paths.home / ".local" / "share" / "fonts",
        paths.home / ".fonts",
    ]

    candidates: List[Tuple[int, Path]] = []
    for base in dirs:
        if not base.is_dir():
            continue
        for f in base.rglob("*"):
            if not f.is_file() or f.suffix.lower() not in FONT_EXTENSIONS:
                continue
            lower_name = f.name.lower()
            for priority, kw in enumerate(CJK_FONT_KEYWORDS):
                if kw in lower_name:
                    candidates.append((priority, f))
                    break

    candidates.sort(key=lambda item: (item[0], len(item[1].name), item[1].name.lower()))

    copied: List[Path] = []
    seen_names = set()
    for _, src in candidates:
        if src.name in seen_names:
            continue
        dst = fonts_dst / src.name
        if not dst.is_file():
            shutil.copy2(src, dst)
        copied.append(dst)
        seen_names.add(src.name)
        if len(copied) >= max_fonts:
            break
    return copied


def register_heybox_shortcut(
    paths: DeckPaths,
    exe_path: Path,
    proton_name: str,
    *,
    font_search_dirs: Optional[Iterable[Path]] = None,
) -> Tuple[int, List[Path]]:
    """
    将黑盒工坊（安装包或已安装主程序）写入 Steam 非 Steam 快捷方式，
    已安装程序沿用原容器，安装包使用调用方选定的战网容器。
    返回 (appid, installed_font_paths)。
    """
    if not paths.shortcuts_vdf:
        raise RuntimeError("未检测到 Steam userdata 目录，请先登录一次 Steam。")
    if not exe_path.is_file():
        raise FileNotFoundError(f"未找到指定的黑盒工坊可执行文件: {exe_path}")

    installer = exe_path.name.lower() != "heyboxwow.exe"
    if not installer:
        paths = for_exe(paths, exe_path)
    paths.prefix_dir.mkdir(parents=True, exist_ok=True)
    fonts = install_cjk_fonts_to_prefix(paths, search_dirs=font_search_dirs)

    entry = make_shortcut_entry(
        app_name=SHORTCUT_HEYBOX_NAME,
        exe=str(exe_path),
        start_dir=str(exe_path.parent),
        launch_options=build_proton_launch_options(paths),
        tags=["魔兽世界", "黑盒工坊"],
    )
    appid = register_entry(paths, entry, proton_name, installer=installer)
    return appid, fonts
