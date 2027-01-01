"""零第三方依赖的本地 Web 桌面启动器（回环鉴权、SSE 实时日志、互斥后台任务与独立窗口拉起）。"""

from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from wowdeck_cn import __version__, get_repo_root
from wowdeck_cn.addons import install_addon_zip, install_profile_addons, load_addons_manifest
from wowdeck_cn.artwork import apply_shortcut_artwork
from wowdeck_cn.battlenet import Download, download_info
from wowdeck_cn.curseforge import install_curseforge_linux
from wowdeck_cn.decky import DECKY_INSTALL_CMD, install_decky_plugin
from wowdeck_cn.env import (
    DeckPaths,
    ToolState,
    find_battlenet_exe,
    find_wow_forever_dir,
    is_steamos,
    load_state,
    save_state,
)
from wowdeck_cn.discovery import (
    MODES, Inventory, choose_environment, find_heybox_exe, for_exe, mode_paths, proton_root, scan, target_game,
)
from wowdeck_cn.maintenance import (
    backup_wow_data,
    list_backups,
    restore_wow_backup,
    run_diagnostics,
    uninstall_toolbox,
)
from wowdeck_cn.mirrors import load_effective_mirrors, remove_custom_mirror, save_custom_mirror
from wowdeck_cn.presets import GRAPHICS_PRESETS, apply_graphics_preset
from wowdeck_cn.remote_assist import (
    RemoteAssistConfig,
    get_assist_status,
    start_remote_assist,
    stop_remote_assist,
)
from wowdeck_cn.steam import (
    list_installed_ge_protons,
    restart_steam_safely,
)
from wowdeck_cn.support import append_log, export_support_bundle
from wowdeck_cn.ui import MenuChoice, UIAdapter
from wowdeck_cn.updater import (
    check_remote_version,
    ensure_desktop_shortcuts,
    is_newer_version,
    perform_self_update,
)
from wowdeck_cn.workflows import (
    artwork_ids,
    load_effective_manifest,
    mount_heybox,
    repair_shortcuts,
    resolve_ordered_mirrors,
    run_phase1_prepare_battlenet,
    run_phase2_setup_forever,
    save_environment,
)


WINDOW_START_TIMEOUT = 20.0
STATIC_DIR = Path(__file__).resolve().parent / "webui_assets"

PRESET_HINTS = {
    "balanced": ("45 FPS 均衡", "Steam Deck OLED / LCD 日常团本与练级首选"),
    "battery": ("30 FPS 续航", "外出便携省电，风扇安静"),
    "performance": ("60 FPS 流畅", "高帧率手感优先，适合 PvP 与操作党"),
}

PROFILE_SHORT_NAMES = {
    "deckui_lite": "DeckUIForever",
    "consoleport_pro": "ConsolePort",
    "native_clean": "原生手柄",
}


class EventBus:
    """线程安全的 SSE 事件广播总线。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: List[queue.Queue] = []

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    def publish(self, event: str, payload: Dict[str, Any]) -> None:
        item = (event, payload)
        with self._lock:
            dead: List[queue.Queue] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(item)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(item)
                    except queue.Empty:
                        dead.append(q)
            for q in dead:
                if q in self._subscribers:
                    self._subscribers.remove(q)


class WebJobUI(UIAdapter):
    """将同步 workflows 的 UIAdapter 调用转为 SSE 实时日志与结果捕获。"""

    mode_name = "web"

    def __init__(self, paths: DeckPaths, bus: EventBus) -> None:
        self.paths = paths
        self.bus = bus
        self.last_info_title: str = ""
        self.last_info_message: str = ""

    def info(self, title: str, message: str) -> None:
        self.last_info_title = title
        self.last_info_message = message
        append_log(self.paths, f"[WEB INFO] {title}: {message.splitlines()[0] if message else ''}")
        self.bus.publish("log", {"level": "ok", "text": f"[{title}] {message}"})

    def warn(self, title: str, message: str) -> None:
        self.last_info_title = title
        self.last_info_message = message
        append_log(self.paths, f"[WEB WARN] {title}: {message}", level="WARN")
        self.bus.publish("log", {"level": "warn", "text": f"[{title}] {message}"})

    def error(self, title: str, message: str) -> None:
        append_log(self.paths, f"[WEB ERROR] {title}: {message}", level="ERROR")
        self.bus.publish("log", {"level": "error", "text": f"[{title}] {message}"})

    def log(self, message: str) -> None:
        append_log(self.paths, message)
        self.bus.publish("log", {"level": "step", "text": message})

    def confirm(self, title: str, message: str, default: bool = True) -> bool:
        self.log(f"自动采用表单确认项 [{title}] = {default}")
        return default

    def choose(self, title: str, prompt: str, choices: List[MenuChoice]) -> Optional[str]:
        return choices[0][0] if choices else None

    def pick_directory(self, title: str, initial: Optional[Path] = None) -> Optional[Path]:
        return initial

    def pick_file(self, title: str, initial: Optional[Path] = None, pattern: str = "*.zip") -> Optional[Path]:
        return None

    def prompt_text(
        self,
        title: str,
        prompt: str,
        default: str = "",
        hide_text: bool = False,
    ) -> Optional[str]:
        return default


class JobManager:
    """单任务互斥后台执行器（Single-Flight Lock）。"""

    def __init__(self, paths: DeckPaths, bus: EventBus) -> None:
        self.paths = paths
        self.bus = bus
        self._lock = threading.Lock()
        self._running = False
        self._current_action = ""
        self._current_title = ""

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "action": self._current_action,
                "title": self._current_title,
            }

    def start(
        self,
        action: str,
        title: str,
        fn: Callable[[WebJobUI], Dict[str, Any]],
    ) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._current_action = action
            self._current_title = title

        def _worker() -> None:
            job_ui = WebJobUI(self.paths, self.bus)
            self.bus.publish("job_start", {"action": action, "title": title})
            try:
                result = fn(job_ui) or {}
                self.bus.publish(
                    "job_done",
                    {
                        "action": action,
                        "title": title,
                        "summary": result.get("summary") or f"{title}已完成",
                        "modal_title": result.get("modal_title") or job_ui.last_info_title,
                        "modal_message": result.get("modal_message") or job_ui.last_info_message,
                        "result": result,
                    },
                )
            except Exception as exc:
                append_log(self.paths, f"Web 任务 [{action}] 失败: {exc}", level="ERROR")
                self.bus.publish(
                    "job_error",
                    {"action": action, "title": title, "error": str(exc)},
                )
            finally:
                with self._lock:
                    self._running = False
                    self._current_action = ""
                    self._current_title = ""

        threading.Thread(target=_worker, daemon=True, name=f"wowdeck-job-{action}").start()
        return True


def game_detection(paths: DeckPaths, state: ToolState, inventory: Inventory, override: str = "") -> dict:
    bnet = find_battlenet_exe(paths, state, inventory=inventory)
    active = mode_paths(paths, state)
    if bnet:
        active = for_exe(active, bnet)
    if override:
        try:
            game = target_game(paths, state, override)
        except (OSError, ValueError, RuntimeError):
            game = None
    else:
        game = find_wow_forever_dir(paths, state, inventory=inventory)

    download = Download("unknown")
    if game:
        # 已选战网的启动容器不明时，不能借用工具箱默认容器中的旧记录。
        prefix = active.compat_data if bnet else proton_root(game) or active.prefix_dir
        if prefix:
            download = download_info(prefix / "pfx", game)
    elif not override:
        download = Download("choose" if inventory.wow else "waiting")
        if bnet and active.compat_data and not inventory.wow and not state.wow_forever_dir:
            pending = download_info(active.compat_data / "pfx", None)
            if pending.status in ("paused", "incomplete"):
                download = pending
    progress = None
    if download.fraction is not None or download.remaining_bytes is not None:
        progress = {
            "fraction": download.fraction,
            "remaining_bytes": download.remaining_bytes,
            "backfill": download.backfill,
        }
    return {
        "status": download.status,
        "download_progress": progress,
        "wow_forever_dir": str(game or ""),
        "battlenet_exe": str(bnet or ""),
        "prefix_dir": "容器待确认，请使用原战网入口" if bnet and not active.compat_data else str(active.prefix_dir),
    }


def build_state_snapshot(paths: DeckPaths, job_manager: JobManager, *, override: str = "") -> Dict[str, Any]:
    """构建前端一次性渲染所需的完整状态快照。"""
    state = load_state(paths)
    manifest = load_addons_manifest()
    inventory = scan(paths, state)
    diags = run_diagnostics(paths, state, inventory)
    mode = state.extra.get("environment_mode", "reuse")
    all_installs = scan(paths) if mode == "isolated" else inventory
    protons = list_installed_ge_protons(paths)
    detection = game_detection(paths, state, inventory, override)
    wowf = Path(detection["wow_forever_dir"]) if detection["wow_forever_dir"] else None
    heybox = find_heybox_exe(paths, state, inventory=inventory)
    mirrors, _, _ = load_effective_mirrors(paths)
    backups = list_backups(paths)
    assist = get_assist_status(paths)

    profiles_list = [
        {
            "id": pid,
            "name": spec["name"],
            "short_name": PROFILE_SHORT_NAMES.get(pid, pid),
            "description": spec.get("description", ""),
        }
        for pid, spec in manifest.get("profiles", {}).items()
    ]
    presets_list = [
        {
            "id": key,
            "label": label,
            "short_name": PRESET_HINTS.get(key, (key, ""))[0],
            "hint": PRESET_HINTS.get(key, (key, ""))[1],
        }
        for key, (label, _) in GRAPHICS_PRESETS.items()
    ]

    version_items = [
        {
            "category": "兼容层",
            "name": "GE-Proton",
            "version": manifest["proton_ge"].get("pinned_version", "latest"),
            "repo": manifest["proton_ge"]["repo"],
        }
    ]
    for aid, spec in manifest.get("addons", {}).items():
        if spec.get("pinned_version"):
            version_items.append(
                {
                    "category": "游戏内插件",
                    "name": spec.get("name", aid),
                    "version": spec["pinned_version"],
                    "repo": spec["repo"],
                }
            )
    for pid, spec in manifest.get("decky_plugins", {}).items():
        version_items.append(
            {
                "category": "Decky 掌机插件",
                "name": spec.get("name", pid),
                "version": spec.get("pinned_version", "latest"),
                "repo": spec["repo"],
            }
        )

    is_mac = sys.platform == "darwin"
    steamos_flag = is_steamos()
    platform_label = "SteamOS / Bazzite" if steamos_flag else ("macOS 预览模式" if is_mac else "Linux 桌面")

    return {
        "version": __version__,
        "platform": {
            "os": sys.platform,
            "is_steamos": steamos_flag,
            "is_mac": is_mac,
            "label": platform_label,
            "default_dry_run": is_mac,
        },
        "paths": {
            "game_base_dir": str(paths.game_base_dir),
            "prefix_dir": detection["prefix_dir"],
            "steam_root": str(paths.steam_root),
        },
        "state": state.to_dict(),
        "environment": {
            "mode": mode,
            "modes": MODES,
            "candidates": all_installs.as_dict(),
            "configured": "environment_mode" in state.extra,
            "addon_count": sum(p.is_dir() for p in (wowf / "Interface/AddOns").glob("*")) if wowf else 0,
        },
        "detected": {
            "heybox_exe": str(heybox or ""),
            "proton_name": protons[0] if protons else (state.proton_name or ""),
            "wow_forever_dir": detection["wow_forever_dir"],
            "battlenet_exe": detection["battlenet_exe"],
            "game_status": detection["status"],
            "download_progress": detection["download_progress"],
        },
        "diagnostics": [{"name": d.name, "ok": d.ok, "detail": d.detail} for d in diags],
        "profiles": profiles_list,
        "presets": presets_list,
        "mirrors": [
            {
                "id": m.id,
                "name": m.name,
                "prefix": m.github_prefix or "直连",
                "has_token": bool(m.auth_token),
            }
            for m in mirrors
        ],
        "backups": [
            {
                "name": b.name,
                "path": str(b),
                "size_kb": max(1, b.stat().st_size // 1024),
            }
            for b in backups[:20]
        ],
        "versions": {
            "pinned_at": manifest.get("pinned_at", ""),
            "items": version_items,
        },
        "remote_assist": {
            "active": bool(assist.get("active")),
            "pid": assist.get("pid"),
            "relay_host": assist.get("relay_host", ""),
            "remote_port": assist.get("remote_port"),
            "sshd_active": bool(assist.get("local_sshd", {}).get("sshd_active")),
            "sshd_hint": assist.get("local_sshd", {}).get("start_hint", ""),
        },
        "decky_install_cmd": DECKY_INSTALL_CMD,
        "job": job_manager.status(),
    }


def pick_host_path(kind: str = "directory", pattern: str = "*") -> Dict[str, Any]:
    """Host File-Chooser Bridge：调用操作系统原生文件/目录选择框返回真实路径。"""
    if sys.platform == "darwin" and shutil.which("osascript"):
        if kind == "directory":
            script = 'POSIX path of (choose folder with prompt "请选择目录")'
        else:
            script = 'POSIX path of (choose file with prompt "请选择文件")'
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return {"path": proc.stdout.strip().rstrip("/") if kind == "directory" else proc.stdout.strip()}
        return {"path": None, "cancelled": True}

    if shutil.which("kdialog"):
        cmd = ["kdialog", "--getexistingdirectory", str(Path.home())] if kind == "directory" else [
            "kdialog", "--getopenfilename", str(Path.home()), pattern
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return {"path": proc.stdout.strip()}
        return {"path": None, "cancelled": True}

    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection"]
        if kind == "directory":
            cmd.append("--directory")
        elif pattern and pattern != "*":
            cmd.append(f"--file-filter={pattern} | {pattern}")
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return {"path": proc.stdout.strip()}
        return {"path": None, "cancelled": True}

    return {"path": None, "message": "当前系统未检测到原生对话框工具，请直接粘贴路径。"}


ACTION_TITLES = {
    "environment": "选择已有环境",
    "phase1": "阶段一：备好容器与国服战网",
    "phase2": "阶段二：插件、画质与直进配置",
    "restart_steam": "安全关闭 Steam",
    "update_addons": "一键更新套餐插件",
    "switch_preset": "切换 Steam Deck 画质档位",
    "install_decky": "安装 Decky 掌机插件",
    "import_zip": "导入本地插件 ZIP",
    "install_curseforge": "安装 CurseForge Linux 客户端",
    "mount_heybox": "挂载黑盒工坊并补齐字体",
    "apply_artwork": "写入 Steam 游戏库封面",
    "backup": "全量备份 AddOns 与 WTF",
    "restore": "从备份还原配置",
    "repair": "SteamOS 更新后一键修复",
    "refresh_desktop": "补齐桌面与开始菜单入口",
    "uninstall": "清理并卸载工具配置",
    "select_mirror": "切换下载镜像源",
    "set_mirror": "保存并启用自定义镜像源",
    "remove_mirror": "移除自定义镜像源",
    "check_update": "检查工具箱远端新版本",
    "self_update": "远程更新工具箱本程序",
    "export_support": "一键导出脱敏排障日志包",
    "remote_assist_start": "开启临时加密反向 SSH 协助隧道",
    "remote_assist_stop": "断开远程协助隧道并清理密钥",
}


def startup_update(paths: DeckPaths) -> Optional[Dict[str, str]]:
    """仅查询版本清单，不测速、不写配置、不占用安装任务。"""
    if (get_repo_root() / ".git").exists():
        # 开发目录受自更新保护，不能通过弹窗安装。
        return None
    preferred = load_state(paths).mirror_id
    mirrors, _, _ = load_effective_mirrors(paths)
    mirrors.sort(key=lambda mirror: mirror.id != preferred)
    try:
        info = check_remote_version(mirrors, timeout_sec=3)
    except RuntimeError:
        return None
    if not re.fullmatch(r"v?[0-9]+\.[0-9]+\.[0-9]+", info.version) or not is_newer_version(info.version):
        return None
    return {"version": info.version, "notes": info.notes}


def dispatch_action(
    paths: DeckPaths,
    action: str,
    params: Dict[str, Any],
    dry_run: bool,
    ui: WebJobUI,
) -> Dict[str, Any]:
    """执行具体业务动作，统一支持真实执行与 Dry-Run 安全预演。"""
    state = load_state(paths)

    if action == "environment":
        proposed = choose_environment(paths, state, params.get("mode"), bnet=params.get("bnet"),
                                      wow=params.get("wow"), heybox=params.get("heybox"))
        if not dry_run:
            save_environment(paths, proposed, ui)
        return {"summary": "预演通过，未保存选择" if dry_run else "已保存选择并检查 Steam 游戏库封面"}

    if action == "phase1":
        res = run_phase1_prepare_battlenet(
            paths,
            state,
            ui,
            sgdb_api_key=params.get("sgdb_key") or None,
            use_latest=bool(params.get("use_latest")),
            dry_run=dry_run,
        )
        return {"summary": "阶段一预演完成" if dry_run else "阶段一执行完成", "data": res}

    if action == "phase2":
        wow_override = Path(params["wow_dir"]).expanduser() if params.get("wow_dir") else None
        if dry_run and not wow_override and not find_wow_forever_dir(paths, state, strict=True):
            profile_id = params.get("profile") or state.profile_id
            preset_id = params.get("preset") or state.graphics_preset
            ui.log("预演模式：未在本机检测到 _forever_，使用演示路径推演阶段二流程...")
            ui.log(f"计划安装手柄 UI 套餐: {profile_id}")
            ui.log(f"计划写入画质与手柄预设: {GRAPHICS_PRESETS.get(preset_id, (preset_id,))[0]}")
            ui.log("计划写入 Steam 直进快捷方式「魔兽世界：无限 (国服直进)」与艾泽拉斯封面")
            if params.get("install_decky_input", True):
                ui.log("计划安装 Decky 插件: WoWDeck-Input（中文拼音 + 背键语音转文字）")
            if params.get("decky_manager") in ("frostdeck", "wowdeck"):
                ui.log(f"计划安装游戏模式插件管理器: {params['decky_manager']}")
            ui.info(
                "阶段二预演（Dry-Run）",
                f"套餐: {profile_id}\n画质档位: {preset_id}\n中文输入插件: {'安装' if params.get('install_decky_input', True) else '跳过'}\n"
                f"Decky 管理器: {params.get('decky_manager', 'skip')}\n\n（预演模式未修改任何文件）",
            )
            return {"summary": "阶段二预演完成"}

        if not dry_run:
            detection = game_detection(paths, state, scan(paths, state), params.get("wow_dir") or "")
            if detection["status"] in ("incomplete", "paused"):
                raise ValueError("战网安装或更新尚未完成，请完成下载后再配置。")
            if detection["status"] == "unknown" and params.get("download_confirmed") is not True:
                raise ValueError("无法确认战网下载状态，请核实下载完成后重新确认配置。")
        res = run_phase2_setup_forever(
            paths,
            state,
            ui,
            profile_id=params.get("profile") or state.profile_id,
            graphics_preset=params.get("preset") or state.graphics_preset,
            wow_dir_override=wow_override,
            overwrite=params.get("overwrite") is True,
            install_decky_input=bool(params.get("install_decky_input", True)),
            decky_manager_id=params.get("decky_manager", "skip"),
            sgdb_api_key=params.get("sgdb_key") or None,
            dry_run=dry_run,
        )
        return {"summary": "阶段二预演完成" if dry_run else "阶段二执行完成", "data": res}

    if action == "restart_steam":
        if dry_run:
            ui.info("预演模式", "将执行 steam -shutdown 安全关闭 Steam（预演未执行）。")
            return {"summary": "已预演关闭 Steam"}
        restart_steam_safely()
        ui.info("已发送关闭信号", "请等待数秒后重新打开 Steam 即可看到新快捷方式与封面。")
        return {"summary": "已安全关闭 Steam"}

    if action == "update_addons":
        profile = params.get("profile") or state.profile_id
        if dry_run:
            ui.log(f"预演模式：将按当前镜像源更新套餐 [{profile}] 的全部固化插件。")
            ui.info("插件更新预演", f"目标套餐: {profile}\n将自动校验 .toc 并安全覆盖安装（预演未修改文件）。")
            return {"summary": "插件更新预演完成"}
        wow_dir = target_game(paths, state, params.get("wow_dir"))
        mirrors = resolve_ordered_mirrors(paths, state, ui)
        manifest = load_effective_manifest(paths, mirrors)
        backup_wow_data(paths, wow_dir)
        report = install_profile_addons(
            wow_dir, profile, mirrors, paths.cache_dir, manifest=manifest, status_cb=ui.log
        )
        state.profile_id = profile
        save_state(paths, state)
        ui.info("插件更新完成", f"已安装/更新: {', '.join(report.installed_folders) or '无'}\n失败: {len(report.failed_addons)}")
        return {"summary": f"已更新 {len(report.installed_folders)} 个插件目录"}

    if action == "switch_preset":
        preset = params.get("preset") or state.graphics_preset
        if preset not in GRAPHICS_PRESETS:
            raise ValueError(f"未知画质档位: {preset}")
        if dry_run:
            ui.info("画质档位预演", f"将幂等合并 {GRAPHICS_PRESETS[preset][0]} 至 Config.wtf（预演未修改文件）。")
            return {"summary": "画质档位预演完成"}
        wow_dir = target_game(paths, state, params.get("wow_dir"))
        backup_wow_data(paths, wow_dir)
        cfg, count = apply_graphics_preset(wow_dir, preset)
        state.graphics_preset = preset
        save_state(paths, state)
        ui.info("画质切换完成", f"已写入 {cfg}（{count} 项 CVar），档位：{GRAPHICS_PRESETS[preset][0]}")
        return {"summary": f"已切换至 {GRAPHICS_PRESETS[preset][0]}"}

    if action == "install_decky":
        plugin_id = str(params.get("plugin_id") or "")
        if dry_run:
            ui.info("Decky 插件预演", f"将下载固化版 Decky 插件 [{plugin_id}] 并解压到 ~/homebrew/plugins（预演未修改文件）。")
            return {"summary": f"已预演安装 {plugin_id}"}
        mirrors = resolve_ordered_mirrors(paths, state, ui)
        manifest = load_effective_manifest(paths, mirrors)
        _, _, msg = install_decky_plugin(plugin_id, paths, mirrors, manifest=manifest)
        ui.info("Decky 插件安装完成", msg)
        return {"summary": f"{plugin_id} 安装完成"}

    if action == "import_zip":
        zip_path = Path(str(params.get("zip_path") or "")).expanduser()
        if dry_run:
            ui.info("ZIP 导入预演", f"将自动探测 {zip_path} 内 .toc 并防穿越解压到 AddOns（预演未修改文件）。")
            return {"summary": "ZIP 导入预演完成"}
        if not zip_path.is_file():
            raise FileNotFoundError(f"找不到插件压缩包: {zip_path}")
        wow_dir = target_game(paths, state, params.get("wow_dir"))
        backup_wow_data(paths, wow_dir)
        folders = install_addon_zip(zip_path, wow_dir)
        ui.info("本地插件导入成功", f"已安装至 AddOns：{', '.join(folders)}")
        return {"summary": f"已导入 {len(folders)} 个插件目录"}

    if action == "install_curseforge":
        if dry_run:
            ui.info("CurseForge 预演", "将下载官方 Linux AppImage 到 ~/Applications/CurseForge.AppImage 并生成桌面图标（预演未修改文件）。")
            return {"summary": "CurseForge 安装预演完成"}
        ui.log("正在从 Overwolf 官方下载 CurseForge Linux AppImage...")
        appimage, desktop_file = install_curseforge_linux(paths)
        ui.info("CurseForge 安装完成", f"AppImage: {appimage}\n桌面快捷方式: {desktop_file or '未创建'}")
        return {"summary": "CurseForge 安装完成"}

    if action == "mount_heybox":
        mount_heybox(paths, state, ui, params.get("exe"), dry_run)
        return {"summary": "挂载预演完成" if dry_run else "黑盒工坊挂载完成"}

    if action == "apply_artwork":
        if dry_run:
            ui.info("封面配置预演", "将按 本地目录 > SteamGridDB > 内置社区原图 顺序写入 Steam grid 目录（预演未修改文件）。")
            return {"summary": "封面写入预演完成"}
        bnet_id, wowf_id = artwork_ids(paths, state)
        if not bnet_id and not wowf_id:
            raise RuntimeError("尚未记录 Steam 快捷方式 AppID，请先执行阶段一/阶段二或“一键修复”。")
        sgdb_key = params.get("sgdb_key") or state.extra.get("sgdb_api_key")
        custom_dir = Path(params["artwork_dir"]).expanduser() if params.get("artwork_dir") else None
        results: List[str] = []
        if bnet_id:
            r = apply_shortcut_artwork(paths, int(bnet_id), theme="battlenet", sgdb_api_key=sgdb_key)
            if r:
                results.append(f"国服战网: {r.source} ({len(r.written_files)} 张)")
        if wowf_id:
            r = apply_shortcut_artwork(paths, int(wowf_id), theme="wow_forever", sgdb_api_key=sgdb_key, custom_dir=custom_dir)
            if r:
                results.append(f"魔兽世界：无限: {r.source} ({len(r.written_files)} 张)")
        ui.info("游戏库封面已写入", "\n".join(results) or "未找到可写入目录")
        return {"summary": "封面写入完成"}

    if action == "backup":
        if dry_run:
            ui.info("备份预演", f"将打包 AddOns 与 WTF 保存至 {paths.backup_dir}（预演未修改文件）。")
            return {"summary": "备份预演完成"}
        wow_dir = target_game(paths, state, params.get("wow_dir"))
        arc = backup_wow_data(paths, wow_dir)
        ui.info("备份完成", f"已保存至:\n{arc}")
        return {"summary": f"已创建备份 {arc.name}"}

    if action == "restore":
        archive = Path(str(params.get("archive") or "")).expanduser()
        if dry_run:
            ui.info("还原预演", f"将从 {archive.name} 还原 AddOns 与 WTF（预演未修改文件）。")
            return {"summary": "还原预演完成"}
        wow_dir = target_game(paths, state, params.get("wow_dir"))
        restored = restore_wow_backup(archive, wow_dir)
        ui.info("还原成功", f"已恢复 {len(restored)} 个文件/目录。")
        return {"summary": f"已还原 {len(restored)} 项"}

    if action == "repair":
        if dry_run:
            ui.info("一键修复预演", "将补齐缺失的桌面和开始菜单入口、Steam 快捷方式、游戏库封面和手柄模板（预演未修改文件）。")
            return {"summary": "一键修复预演完成"}
        repair_shortcuts(paths, state, ui)
        return {"summary": "一键修复完成"}

    if action == "refresh_desktop":
        if dry_run:
            ui.info("快捷入口预演", "只补齐缺失的桌面和开始菜单入口，预演未写入文件。")
            return {"summary": "快捷入口预演完成"}
        written = ensure_desktop_shortcuts(paths)
        summary = f"已补齐 {len(written)} 处快捷入口" if written else "已有快捷入口保持不变"
        ui.info("快捷入口检查完成", "\n".join(str(p) for p in written) or summary)
        return {"summary": summary}

    if action == "uninstall":
        remove_prefix = bool(params.get("remove_prefix"))
        if dry_run:
            ui.info("卸载预演", f"将清理快捷方式、手柄模板与缓存（remove_prefix={remove_prefix}，预演未删除任何文件）。")
            return {"summary": "卸载预演完成"}
        removed = uninstall_toolbox(mode_paths(paths, state), remove_prefix_and_game=remove_prefix)
        ui.info("卸载完成", "\n".join(removed) if removed else "未发现需要清理的项目")
        return {"summary": "卸载清理完成"}

    if action == "select_mirror":
        mid = str(params.get("mirror_id") or "auto")
        if dry_run:
            ui.info("镜像切换预演", f"将切换默认镜像源为 {mid}（预演未写入配置）。")
            return {"summary": f"预演切换源至 {mid}"}
        state.mirror_id = mid
        save_state(paths, state)
        ui.info("下载源已切换", f"当前下载镜像源已设置为：{mid}")
        return {"summary": f"已切换至 {mid}"}

    if action == "set_mirror":
        url = str(params.get("url") or "").strip()
        if not url:
            raise ValueError("请输入自定义镜像前缀 URL。")
        name = str(params.get("name") or "自建加速源").strip()
        if dry_run:
            ui.info("自定义镜像预演", f"将保存自建源 [{name}] -> {url}（鉴权 Token 已加密隐藏，预演未写入）。")
            return {"summary": "自定义镜像预演完成"}
        saved = save_custom_mirror(
            paths,
            mirror_id="custom",
            name=name,
            github_prefix=url,
            auth_token=str(params.get("token") or "").strip(),
            manifest_url=str(params.get("manifest_url") or "").strip(),
        )
        state.mirror_id = saved.id
        save_state(paths, state)
        ui.info("自定义镜像已启用", f"{saved.name} ({saved.id}) -> {saved.github_prefix}")
        return {"summary": f"已启用 {saved.name}"}

    if action == "remove_mirror":
        mid = str(params.get("mirror_id") or "custom")
        if dry_run:
            ui.info("移除镜像预演", f"将移除 {mid} 并恢复自动测速（预演未修改配置）。")
            return {"summary": "移除镜像预演完成"}
        ok = remove_custom_mirror(paths, mid)
        if state.mirror_id == mid:
            state.mirror_id = "auto"
            save_state(paths, state)
        ui.info("操作完成", "已移除自建源并切回自动测速。" if ok else "未找到已保存的自建源。")
        return {"summary": "已切回自动测速"}

    if action == "check_update":
        ui.log("正在通过当前加速源检查远端 version.json...")
        mirrors = resolve_ordered_mirrors(paths, state, ui)
        info = check_remote_version(mirrors)
        newer = is_newer_version(info.version, __version__)
        status_text = f"发现新版本 v{info.version}！" if newer else "当前已是最新版本。"
        ui.info("远端版本检查", f"本地: v{__version__} | 远端: v{info.version}\n{status_text}\n{info.notes}")
        return {"summary": f"远端版本 v{info.version}"}

    if action == "self_update":
        if dry_run:
            ui.info("自更新预演", "将通过当前镜像源更新程序，只补齐缺失的桌面和开始菜单入口（预演未修改文件）。")
            return {"summary": "自更新预演完成"}
        mirrors = resolve_ordered_mirrors(paths, state, ui)
        # 不信任前端提供的下载地址，且只安装玩家确认的版本。
        expected = params.get("expected_version")
        info = check_remote_version(mirrors) if expected else None
        if info and info.version != expected:
            raise ValueError("下载源的版本已变化，请重新检查助手更新。")
        res = perform_self_update(paths, mirrors, remote_info=info)
        ui.info("工具箱自更新", res["message"])
        return {"summary": res["message"]}

    if action == "export_support":
        if dry_run:
            ui.info("排障包预演", "将导出自动脱敏的 wowdeck-support-*.tar.gz（隐藏 Token 与账号名，不含登录态；预演未写入）。")
            return {"summary": "排障包预演完成"}
        bundle = export_support_bundle(paths, state)
        ui.info("远程排障日志包已导出", f"文件路径:\n{bundle}\n\n已自动脱敏，可直接发给技术支持定位问题。")
        return {"summary": f"已导出 {bundle.name}"}

    if action == "remote_assist_start":
        relay_host = str(params.get("relay_host") or "").strip()
        if not relay_host:
            raise ValueError("请填写中转服务器 IP 或域名。")
        remote_port = int(params.get("remote_port") or 10022)
        mirror_port = params.get("mirror_port")
        if dry_run:
            ui.info(
                "远程协助预演",
                f"将建立加密反向 SSH 隧道至 {relay_host}（仅绑定对方 127.0.0.1:{remote_port}，mirror_port={mirror_port}）。\n（预演未实际拉起 SSH）",
            )
            return {"summary": "远程协助预演完成"}
        temp_key = paths.config_dir / "temp_assist_key"
        cfg = RemoteAssistConfig(
            relay_host=relay_host,
            remote_port=remote_port,
            local_mirror_port=int(mirror_port) if mirror_port else None,
            identity_file=temp_key if temp_key.is_file() else None,
        )
        res = start_remote_assist(paths, cfg, background=True)
        ui.info("远程协助隧道已开启", f"PID: {res['pid']}\n技术支持连接命令:\n{res['operator_hint']}")
        return {"summary": f"隧道已启动 (PID={res['pid']})"}

    if action == "remote_assist_stop":
        if dry_run:
            ui.info("断开远程协助预演", "将终止后台反向 SSH 进程并清理临时密钥（预演未执行）。")
            return {"summary": "已预演断开隧道"}
        res = stop_remote_assist(paths, remove_temp_key=bool(params.get("remove_temp_key", True)))
        ui.info("远程协助已停止", res["message"])
        return {"summary": res["message"]}

    raise ValueError(f"未知操作: {action}")


class WowDeckHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        paths: DeckPaths,
        session_token: str,
        keep_alive: bool = False,
    ) -> None:
        super().__init__(server_address, handler_cls)
        self.paths = paths
        self.session_token = session_token
        self.keep_alive = keep_alive
        self.dry_run = False
        self.bus = EventBus()
        self.jobs = JobManager(paths, self.bus)
        self.last_heartbeat = time.monotonic()
        self.client_seen = False
        self.ui_ready = False
        self.shutdown_requested_at: Optional[float] = None
        self._stop_event = threading.Event()


def _make_handler() -> type[BaseHTTPRequestHandler]:
    class WowDeckRequestHandler(BaseHTTPRequestHandler):
        server: WowDeckHTTPServer  # type: ignore[assignment]

        def handle(self) -> None:
            try:
                super().handle()
            except (ConnectionResetError, BrokenPipeError):
                # 窗口可能在后台检查返回前关闭，客户端已断开。
                return

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _valid_hosts(self) -> set[str]:
            port = self.server.server_port
            return {f"127.0.0.1:{port}", f"localhost:{port}", "127.0.0.1", "localhost"}

        def _check_host_and_origin(self, require_same_origin: bool = False) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            if host and host not in self._valid_hosts():
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin:
                port = self.server.server_port
                allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
                if origin not in allowed_origins:
                    return False
            elif require_same_origin:
                # 某些 sendBeacon / 本机 curl 不一定带 Origin，此时仍强校验 token
                return True
            return True

        def _extract_token(self, parsed_query: Dict[str, List[str]]) -> str:
            hdr = (self.headers.get("X-WowDeck-Token") or "").strip()
            if hdr:
                return hdr
            vals = parsed_query.get("token")
            return vals[0].strip() if vals else ""

        def _check_token(self, parsed_query: Dict[str, List[str]]) -> bool:
            provided = self._extract_token(parsed_query)
            return bool(provided) and secrets.compare_digest(provided, self.server.session_token)

        def _send_json(self, payload: Dict[str, Any], status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _send_bytes(self, data: bytes, content_type: str, cache: str = "no-store") -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            if not self._check_host_and_origin():
                self._send_json({"error": "非法 Host 或跨站来源"}, HTTPStatus.FORBIDDEN)
                return

            path = parsed.path
            # 白名单静态资源（仅样式、前端脚本和徽记图标，无敏感数据）
            if path == "/static/style.css":
                self._send_bytes((STATIC_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
                return
            if path == "/static/app.js":
                self._send_bytes((STATIC_DIR / "app.js").read_bytes(), "application/javascript; charset=utf-8")
                return
            if path == "/assets/icon.svg":
                icon_path = get_repo_root() / "assets" / "icon.svg"
                if icon_path.is_file():
                    self._send_bytes(icon_path.read_bytes(), "image/svg+xml", cache="public, max-age=3600")
                    return
                self._send_json({"error": "icon not found"}, HTTPStatus.NOT_FOUND)
                return
            if path == "/assets/hero":
                assets_dir = get_repo_root() / "assets"
                for fname, mime in (
                    ("hero-azeroth.webp", "image/webp"),
                    ("hero-azeroth.jpg", "image/jpeg"),
                    ("hero-azeroth.png", "image/png"),
                ):
                    hero_path = assets_dir / fname
                    if hero_path.is_file():
                        self._send_bytes(hero_path.read_bytes(), mime, cache="public, max-age=3600")
                        return
                self._send_json({"error": "hero artwork not found"}, HTTPStatus.NOT_FOUND)
                return

            # 主页与所有 API 强制校验会话 Token
            if not self._check_token(query):
                self._send_json({"error": "未授权：缺少或无效的本地会话令牌"}, HTTPStatus.FORBIDDEN)
                return

            self.server.client_seen = True
            self.server.last_heartbeat = time.monotonic()
            self.server.shutdown_requested_at = None

            if path == "/" or path == "/index.html":
                html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("__WOWDECK_TOKEN_PLACEHOLDER__", self.server.session_token)
                self._send_bytes(html.encode("utf-8"), "text/html; charset=utf-8")
                return

            if path == "/api/game-detection":
                paths = self.server.paths
                state = load_state(paths)
                override = query.get("wow_dir", [""])[0]
                self._send_json(game_detection(paths, state, scan(paths, state), override))
                return

            if path == "/api/state":
                self.server.ui_ready = True
                snapshot = build_state_snapshot(self.server.paths, self.server.jobs, override=query.get("wow_dir", [""])[0])
                if self.server.dry_run:
                    snapshot["platform"]["default_dry_run"] = True
                    snapshot["platform"]["dry_run_locked"] = True
                self._send_json(snapshot)
                return

            if path == "/api/startup-update":
                self._send_json({"update": None if self.server.dry_run else startup_update(self.server.paths)})
                return

            if path == "/api/events":
                self._handle_sse()
                return

            self._send_json({"error": "Not Found"}, HTTPStatus.NOT_FOUND)

        def _handle_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            sub_q = self.server.bus.subscribe()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while not self.server._stop_event.is_set():
                    try:
                        event, payload = sub_q.get(timeout=10.0)
                        data_str = json.dumps(payload, ensure_ascii=False)
                        chunk = f"event: {event}\ndata: {data_str}\n\n".encode("utf-8")
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                self.server.bus.unsubscribe(sub_q)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(parsed.query)
            if not self._check_host_and_origin(require_same_origin=True):
                self._send_json({"error": "跨站请求已被拒绝 (Origin/Host 校验失败)"}, HTTPStatus.FORBIDDEN)
                return
            if not self._check_token(query):
                self._send_json({"error": "未授权：会话令牌无效"}, HTTPStatus.FORBIDDEN)
                return

            length = int(self.headers.get("Content-Length") or "0")
            body_raw = self.rfile.read(min(length, 256 * 1024)) if length > 0 else b"{}"
            try:
                payload = json.loads(body_raw.decode("utf-8")) if body_raw.strip() else {}
            except json.JSONDecodeError:
                self._send_json({"error": "请求体 JSON 格式错误"}, HTTPStatus.BAD_REQUEST)
                return

            path = parsed.path
            if path == "/api/heartbeat":
                self.server.client_seen = True
                self.server.last_heartbeat = time.monotonic()
                self.server.shutdown_requested_at = None
                self._send_json({"ok": True})
                return

            if path == "/api/shutdown":
                self.server.shutdown_requested_at = time.monotonic()
                self._send_json({"ok": True})
                return

            if path == "/api/pick-path":
                kind = str(payload.get("kind") or "directory")
                pattern = str(payload.get("pattern") or "*")
                self._send_json(pick_host_path(kind=kind, pattern=pattern))
                return

            if path == "/api/action":
                action = str(payload.get("action") or "").strip()
                if action not in ACTION_TITLES:
                    self._send_json({"error": f"不支持的操作: {action}"}, HTTPStatus.BAD_REQUEST)
                    return
                params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
                dry_run = self.server.dry_run or bool(payload.get("dry_run"))
                title = ACTION_TITLES[action]

                started = self.server.jobs.start(
                    action,
                    title,
                    lambda ui: dispatch_action(self.server.paths, action, params, dry_run, ui),
                )
                if not started:
                    self._send_json(
                        {"error": "当前已有任务正在执行，请等待完成后再触发新操作。"},
                        HTTPStatus.CONFLICT,
                    )
                    return
                self._send_json({"ok": True, "action": action, "title": title}, HTTPStatus.ACCEPTED)
                return

            self._send_json({"error": "Not Found"}, HTTPStatus.NOT_FOUND)

    return WowDeckRequestHandler


def create_webui_server(
    paths: DeckPaths,
    *,
    port: int = 0,
    keep_alive: bool = False,
    session_token: Optional[str] = None,
) -> WowDeckHTTPServer:
    token = session_token or secrets.token_urlsafe(32)
    return WowDeckHTTPServer(
        ("127.0.0.1", port),
        _make_handler(),
        paths=paths,
        session_token=token,
        keep_alive=keep_alive,
    )


class WindowUnavailable(RuntimeError):
    """系统内嵌窗口无法启动，桌面入口可改用本地向导。"""


def launch_app_window(url: str) -> subprocess.Popen:
    if sys.platform == "darwin":
        template = Path(__file__).with_name("window.js")
        command = ["/usr/bin/osascript", "-l", "JavaScript", "-"]
    else:
        # SteamOS 的 qml 一般不在 PATH 中。直接加载窗口也会验证 QtWebEngine 模块。
        qml = (shutil.which("/usr/lib/qt6/bin/qml") or shutil.which("qml6")
               or shutil.which("/usr/lib64/qt6/bin/qml") or shutil.which("qml"))
        if not qml:
            raise WindowUnavailable("找不到系统 Qt 6 QML 运行程序。")
        template = Path(__file__).with_name("window.qml")
        command = [qml, "-f", "/dev/stdin"]

    # 通过匿名文件传入窗口和本次会话地址，避免在进程参数、磁盘缓存中暴露令牌。
    try:
        source = template.read_text(encoding="utf-8").replace('"__WOWDECK_URL__"', json.dumps(url))
        with tempfile.TemporaryFile() as script:
            script.write(source.encode("utf-8"))
            script.seek(0)
            return subprocess.Popen(command, stdin=script, env={**os.environ, "QML_DISABLE_DISK_CACHE": "1"})
    except OSError as exc:
        raise WindowUnavailable(f"无法启动内嵌窗口：{exc}") from exc


def _stop_window(window: subprocess.Popen) -> None:
    if window.poll() is None:
        window.terminate()
        try:
            window.wait(timeout=3)
        except subprocess.TimeoutExpired:
            window.kill()
            window.wait()


def run_web_ui(
    paths: DeckPaths,
    *,
    port: int = 0,
    open_window: bool = True,
    keep_alive: bool = False,
    dry_run: bool = False,
) -> int:
    """桌面模式跟随窗口进程退出。仅手动访问模式依赖页面连接和心跳。"""
    with create_webui_server(paths, port=port, keep_alive=keep_alive) as server:
        server.dry_run = dry_run
        base = f"http://127.0.0.1:{server.server_port}/"
        url = f"{base}?token={server.session_token}"
        append_log(paths, f"启动本地工具箱: {base}")
        if not open_window or keep_alive:
            print(f"[wowdeck-cn] 本地服务地址: {url}", flush=True)
        window = launch_app_window(url) if open_window else None
        deadline = time.monotonic() + WINDOW_START_TIMEOUT
        server.timeout = 0.3
        try:
            while True:
                server.handle_request()
                now = time.monotonic()
                if server.jobs.status()["running"]:
                    continue
                if window is not None:
                    code = window.poll()
                    if code is None:
                        if not server.ui_ready and now >= deadline:
                            raise WindowUnavailable("内嵌窗口未能及时加载工具箱。")
                        continue
                    if code and not server.ui_ready:
                        raise WindowUnavailable(f"系统网页组件启动失败（退出码 {code}）。")
                    if not keep_alive:
                        return 1 if code else 0
                elif not keep_alive and server.bus.subscriber_count() == 0:
                    if server.shutdown_requested_at is not None and now - server.shutdown_requested_at >= 4:
                        return 0
                    if server.client_seen and now - server.last_heartbeat >= 15:
                        return 0
        except KeyboardInterrupt:
            return 0
        finally:
            server._stop_event.set()
            if window is not None:
                _stop_window(window)
