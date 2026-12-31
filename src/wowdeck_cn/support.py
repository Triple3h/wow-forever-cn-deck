"""运行日志记录与远程排障一键脱敏打包导出器（面向闲鱼/售后远程支持）。"""

from __future__ import annotations

import io
import json
import platform
import re
import shutil
import tarfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from wowdeck_cn import __version__
from wowdeck_cn.env import DeckPaths, ToolState, find_wow_forever_dir
from wowdeck_cn.maintenance import run_diagnostics
from wowdeck_cn.mirrors import get_custom_mirrors_file
from wowdeck_cn.steam import list_installed_ge_protons
from wowdeck_cn.vdf import read_shortcuts_vdf


SENSITIVE_KEYS = {
    "auth_token",
    "token",
    "sgdb_api_key",
    "api_key",
    "password",
    "secret",
    "cookie",
}

SENSITIVE_TEXT_PATTERNS = [
    re.compile(r"(Bearer\s+)[^\s\"']+", re.IGNORECASE),
    re.compile(r"((?:token|api[_-]?key|password|secret)\s*[=:]\s*)[^\s\"',;&]+", re.IGNORECASE),
    re.compile(r'(^\s*SET\s+(?:accountName|accountList|lastCharacterIndex)\s+")[^"]*(")', re.IGNORECASE | re.MULTILINE),
]


def get_log_file(paths: DeckPaths) -> Path:
    return paths.config_dir / "logs" / "wowdeck.log"


def sanitize_text(text: str) -> str:
    """脱敏日志或配置文件中的鉴权 Token、API Key 与魔兽账号名。"""
    out = text
    out = SENSITIVE_TEXT_PATTERNS[0].sub(r"\1***REDACTED***", out)
    out = SENSITIVE_TEXT_PATTERNS[1].sub(r"\1***REDACTED***", out)
    out = SENSITIVE_TEXT_PATTERNS[2].sub(r"\1***REDACTED***\2", out)
    return out


def sanitize_json_obj(obj: Any) -> Any:
    """递归脱敏 JSON 字典中的敏感键值。"""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower() in SENSITIVE_KEYS and v:
                cleaned[k] = "***REDACTED***"
            else:
                cleaned[k] = sanitize_json_obj(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_json_obj(item) for item in obj]
    if isinstance(obj, str):
        return sanitize_text(obj)
    return obj


def append_log(paths: DeckPaths, message: str, level: str = "INFO") -> Path:
    """向持久化排障日志追加一行自动脱敏记录（超过 1MB 自动轮转）。"""
    log_path = get_log_file(paths)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if log_path.is_file() and log_path.stat().st_size > 1_000_000:
        rotated = log_path.with_suffix(".log.1")
        shutil.move(str(log_path), str(rotated))

    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    safe_msg = sanitize_text(message).replace("\n", " | ")
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(f"[{ts}] [{level}] {safe_msg}\n")
    return log_path


def _disk_free_gb(path: Path) -> Optional[float]:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
        return round(usage.free / (1024**3), 2)
    except OSError:
        return None


def _add_bytes_to_tar(tf: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mtime = int(time.time())
    tf.addfile(info, io.BytesIO(data))


def export_support_bundle(
    paths: DeckPaths,
    state: ToolState,
    *,
    output_dir: Optional[Path] = None,
) -> Path:
    """
    一键导出远程排障压缩包（.tar.gz），包含：
    - 人类可读排障总览 summary.txt（环境、磁盘、诊断、快捷方式、插件清单）
    - 结构化 diagnostics.json
    - 自动脱敏后的 state.json / custom_mirrors.json / Config.wtf / 启动脚本 / 运行日志
    严禁打包登录态、Steam Cookie 或 SavedVariables 隐私数据。
    """
    if output_dir is None:
        desktop = paths.home / "Desktop"
        output_dir = desktop if desktop.is_dir() else paths.backup_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    ts = time.strftime("%Y%m%d-%H%M%S")
    bundle_path = output_dir / f"wowdeck-support-{ts}.tar.gz"

    diag_items = run_diagnostics(paths, state)
    wowf = find_wow_forever_dir(paths, state)
    protons = list_installed_ge_protons(paths)

    addon_folders: List[str] = []
    if wowf and (wowf / "Interface" / "AddOns").is_dir():
        addon_folders = sorted(p.name for p in (wowf / "Interface" / "AddOns").iterdir() if p.is_dir())

    shortcuts_summary: List[Dict[str, Any]] = []
    if paths.shortcuts_vdf and paths.shortcuts_vdf.is_file():
        for sc in read_shortcuts_vdf(paths.shortcuts_vdf):
            shortcuts_summary.append(
                {
                    "AppName": sc.get("AppName", ""),
                    "appid": sc.get("appid", 0),
                    "Exe": sc.get("Exe", ""),
                    "LaunchOptions": sanitize_text(str(sc.get("LaunchOptions", ""))),
                }
            )

    structured = {
        "tool_version": __version__,
        "exported_at": ts,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "disk_free_gb": {
            "home": _disk_free_gb(paths.home),
            "game_base": _disk_free_gb(paths.game_base_dir),
        },
        "ge_protons": protons,
        "diagnostics": [{"name": d.name, "ok": d.ok, "detail": d.detail} for d in diag_items],
        "wow_forever_dir": str(wowf) if wowf else "",
        "addon_folders": addon_folders,
        "shortcuts": shortcuts_summary,
    }

    summary_lines = [
        f"=== wow-forever-cn-deck 远程排障报告 v{__version__} ({ts}) ===",
        f"系统信息: {structured['platform']} | Python {structured['python_version']}",
        f"可用磁盘: Home={structured['disk_free_gb']['home']} GB | 游戏目录={structured['disk_free_gb']['game_base']} GB",
        f"已装 GE-Proton: {', '.join(protons) or '无'}",
        f"镜像设置: {state.mirror_id} | 套餐: {state.profile_id} | 画质: {state.graphics_preset}",
        "",
        "--- 健康自检 ---",
    ]
    for d in diag_items:
        summary_lines.append(f"[{'OK' if d.ok else '待处理'}] {d.name}: {d.detail}")

    summary_lines.append("")
    summary_lines.append(f"--- 已装插件目录 ({len(addon_folders)} 个) ---")
    summary_lines.append(", ".join(addon_folders) if addon_folders else "无")

    summary_lines.append("")
    summary_lines.append(f"--- Steam 快捷方式 ({len(shortcuts_summary)} 个) ---")
    for sc in shortcuts_summary:
        summary_lines.append(f"* {sc['AppName']} (AppID={sc['appid']}) -> {sc['Exe']} | {sc['LaunchOptions']}")

    with tarfile.open(bundle_path, "w:gz") as tf:
        _add_bytes_to_tar(tf, "summary.txt", ("\n".join(summary_lines) + "\n").encode("utf-8"))
        _add_bytes_to_tar(
            tf,
            "diagnostics.json",
            (json.dumps(structured, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        _add_bytes_to_tar(
            tf,
            "state_sanitized.json",
            (json.dumps(sanitize_json_obj(state.to_dict()), ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

        cm_file = get_custom_mirrors_file(paths)
        if cm_file.is_file():
            try:
                cm_data = json.loads(cm_file.read_text(encoding="utf-8"))
                _add_bytes_to_tar(
                    tf,
                    "custom_mirrors_sanitized.json",
                    (json.dumps(sanitize_json_obj(cm_data), ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
            except Exception:
                pass

        if wowf and (wowf / "WTF" / "Config.wtf").is_file():
            raw_cfg = (wowf / "WTF" / "Config.wtf").read_text(encoding="utf-8", errors="replace")
            _add_bytes_to_tar(tf, "Config_wtf_sanitized.txt", sanitize_text(raw_cfg).encode("utf-8"))

        launcher_dir = paths.wine_drive_c / "wowdeck_cn"
        if launcher_dir.is_dir():
            for bat in sorted(launcher_dir.glob("*.bat")):
                raw_bat = bat.read_text(encoding="utf-8", errors="replace")
                _add_bytes_to_tar(tf, f"launcher_scripts/{bat.name}", sanitize_text(raw_bat).encode("utf-8"))

        log_path = get_log_file(paths)
        if log_path.is_file():
            raw_log = log_path.read_text(encoding="utf-8", errors="replace")
            # 最多保留尾部 200KB 日志，避免排障包过大
            tail_log = raw_log[-200_000:]
            _add_bytes_to_tar(tf, "wowdeck.log", sanitize_text(tail_log).encode("utf-8"))

    return bundle_path
