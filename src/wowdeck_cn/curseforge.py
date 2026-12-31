"""CurseForge Linux 客户端（AppImage）一键下载、安装与桌面快捷方式创建。"""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional, Tuple

from wowdeck_cn.addons import load_addons_manifest
from wowdeck_cn.env import DeckPaths
from wowdeck_cn.net import download_file


def get_curseforge_appimage_path(paths: DeckPaths) -> Path:
    return paths.home / "Applications" / "CurseForge.AppImage"


def is_curseforge_installed(paths: DeckPaths) -> bool:
    return get_curseforge_appimage_path(paths).is_file()


def install_curseforge_linux(
    paths: DeckPaths,
    *,
    download_url: Optional[str] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Tuple[Path, Optional[Path]]:
    """
    从 Overwolf 官方渠道下载 CurseForge Linux ZIP，安全提取 AppImage 到 ~/Applications/CurseForge.AppImage，
    赋予可执行权限并在 ~/Desktop 生成桌面图标。
    返回 (appimage_path, desktop_file_path_or_none)。
    """
    manifest = load_addons_manifest()
    url = download_url or manifest["curseforge_linux"]["download_url"]

    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    zip_path = paths.cache_dir / "curseforge-latest-linux.zip"
    download_file(url, zip_path, mirrors=None, timeout_sec=120, progress_cb=progress_cb)

    appimage_dst = get_curseforge_appimage_path(paths)
    appimage_dst.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="wowdeck_cf_") as tmp:
        tmp_path = Path(tmp)
        dest_resolved = tmp_path.resolve()
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                target = (tmp_path / info.filename).resolve()
                if not str(target).startswith(str(dest_resolved)):
                    raise ValueError(f"CurseForge 压缩包包含非法路径: {info.filename}")
            zf.extractall(tmp_path)

        appimages = sorted(tmp_path.rglob("*.AppImage"))
        if not appimages:
            raise ValueError("下载的 CurseForge 压缩包中未找到 .AppImage 文件")

        tmp_target = appimage_dst.with_suffix(".AppImage.tmp")
        shutil.copy2(appimages[0], tmp_target)
        current_mode = tmp_target.stat().st_mode
        tmp_target.chmod(current_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        tmp_target.replace(appimage_dst)

    desktop_dir = paths.home / "Desktop"
    desktop_file: Optional[Path] = None
    if desktop_dir.is_dir():
        desktop_file = desktop_dir / "CurseForge.desktop"
        desktop_file.write_text(
            "[Desktop Entry]\n"
            "Name=CurseForge (魔兽插件管理)\n"
            "Comment=管理《魔兽世界：无限》插件（支持 DeckUIForever / DeckKit / ConsolePort）\n"
            f'Exec="{appimage_dst}" --no-sandbox\n'
            "Icon=applications-games\n"
            "Terminal=false\n"
            "Type=Application\n"
            "Categories=Game;Utility;\n",
            encoding="utf-8",
        )
        os.chmod(desktop_file, 0o755)

    return appimage_dst, desktop_file
