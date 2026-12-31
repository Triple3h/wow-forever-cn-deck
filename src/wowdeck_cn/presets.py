"""Config.wtf 与账号 CVar 幂等合并、画质档位切换与首次引导提示。"""

from __future__ import annotations

import json
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from wowdeck_cn import get_repo_root


SET_LINE_RE = re.compile(r'^\s*SET\s+([A-Za-z0-9_]+)\s+"([^"]*)"\s*$')

GRAPHICS_PRESETS = {
    "balanced": ("均衡档（45 FPS / 推荐日常与 OLED）", "balanced.wtf"),
    "battery": ("续航省电档（30 FPS / 外出长续航）", "battery.wtf"),
    "performance": ("流畅性能档（60 FPS / 副本插电推荐）", "performance.wtf"),
}


def parse_wtf_cvars(text: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for line in text.splitlines():
        m = SET_LINE_RE.match(line)
        if m:
            result[m.group(1)] = m.group(2)
    return result


def merge_wtf_content(existing_text: str, updates: Dict[str, str]) -> str:
    """
    幂等合并 WTF 配置：
    - 保留用户原有的其他 CVar 与注释顺序
    - 原地更新已存在的键
    - 追加缺失的键
    """
    updated_keys = set()
    output_lines: List[str] = []

    for line in existing_text.splitlines():
        m = SET_LINE_RE.match(line)
        if m and m.group(1) in updates:
            key = m.group(1)
            output_lines.append(f'SET {key} "{updates[key]}"')
            updated_keys.add(key)
        else:
            output_lines.append(line)

    for key, val in updates.items():
        if key not in updated_keys:
            output_lines.append(f'SET {key} "{val}"')

    return "\n".join(output_lines).rstrip("\n") + "\n"


def _backup_file(path: Path) -> Optional[Path]:
    if not path.is_file():
        return None
    bak = path.with_name(f"{path.name}.bak.{int(time.time())}")
    shutil.copy2(path, bak)
    return bak


def apply_graphics_preset(wow_forever_dir: Path, preset_id: str = "balanced") -> Tuple[Path, int]:
    """将 Steam Deck 画质与手柄 CVar 预设幂等写入 `_forever_/WTF/Config.wtf`。"""
    if preset_id not in GRAPHICS_PRESETS:
        raise KeyError(f"不支持的画质档位: {preset_id}")

    _, filename = GRAPHICS_PRESETS[preset_id]
    preset_path = get_repo_root() / "presets" / "config_wtf" / filename
    updates = parse_wtf_cvars(preset_path.read_text(encoding="utf-8"))

    wtf_dir = wow_forever_dir / "WTF"
    wtf_dir.mkdir(parents=True, exist_ok=True)
    config_wtf = wtf_dir / "Config.wtf"

    existing = config_wtf.read_text(encoding="utf-8", errors="replace") if config_wtf.is_file() else ""
    _backup_file(config_wtf)
    merged = merge_wtf_content(existing, updates)
    config_wtf.write_text(merged, encoding="utf-8")
    return config_wtf, len(updates)


def apply_account_cvars(wow_forever_dir: Path) -> List[Path]:
    """自动扫描 WTF/Account/<账号>/config-cache.wtf 并注入常用掌机友好 CVar。"""
    notes_path = get_repo_root() / "presets" / "saved_vars" / "deck_layout_notes.json"
    notes = json.loads(notes_path.read_text(encoding="utf-8"))
    default_cvars: Dict[str, str] = notes.get("default_account_cvars", {})

    account_root = wow_forever_dir / "WTF" / "Account"
    if not account_root.is_dir():
        return []

    modified: List[Path] = []
    for entry in sorted(account_root.iterdir()):
        if entry.is_symlink() or not entry.is_dir() or entry.name.lower() == "savedvariables":
            continue
        cache_wtf = entry / "config-cache.wtf"
        if cache_wtf.is_symlink():
            continue
        existing = cache_wtf.read_text(encoding="utf-8", errors="replace") if cache_wtf.is_file() else ""
        _backup_file(cache_wtf)
        cache_wtf.write_text(merge_wtf_content(existing, default_cvars), encoding="utf-8")
        modified.append(cache_wtf)
    return modified


def get_first_launch_tips(profile_id: str) -> List[str]:
    notes_path = get_repo_root() / "presets" / "saved_vars" / "deck_layout_notes.json"
    notes = json.loads(notes_path.read_text(encoding="utf-8"))
    return list(notes.get("first_launch_tips", {}).get(profile_id, []))
