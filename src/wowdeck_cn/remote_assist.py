"""方案三：临时加密反向 SSH 远程协助模块（仅回环绑定，用完即关，零公网裸露）。"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from wowdeck_cn.env import DeckPaths


ASSIST_STATE_FILENAME = "remote_assist_state.json"
HOST_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
USER_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class RemoteAssistConfig:
    relay_host: str
    relay_ssh_port: int = 22
    relay_user: str = "wowassist"
    remote_port: int = 10022
    local_ssh_port: int = 22
    local_mirror_port: Optional[int] = None
    remote_mirror_port: int = 18080
    identity_file: Optional[Path] = None

    def validate(self) -> None:
        host = self.relay_host.strip()
        if not host or not HOST_RE.match(host):
            raise ValueError(f"无效的中转服务器地址（IP 或域名）: {self.relay_host!r}")
        if not self.relay_user.strip() or not USER_RE.match(self.relay_user.strip()):
            raise ValueError(f"无效的中转用户名: {self.relay_user!r}")
        for label, port in (
            ("relay_ssh_port", self.relay_ssh_port),
            ("remote_port", self.remote_port),
            ("local_ssh_port", self.local_ssh_port),
            ("remote_mirror_port", self.remote_mirror_port),
        ):
            if not (1 <= int(port) <= 65535):
                raise ValueError(f"端口号超出范围 (1-65535): {label}={port}")
        if self.remote_port < 1024:
            raise ValueError(f"remote_port 建议使用 1024 以上非特权端口（如 10000-10099），当前: {self.remote_port}")
        if self.local_mirror_port is not None and not (1024 <= int(self.local_mirror_port) <= 65535):
            raise ValueError(f"local_mirror_port 需在 1024-65535 范围内，当前: {self.local_mirror_port}")


def get_assist_state_file(paths: DeckPaths) -> Path:
    return paths.config_dir / ASSIST_STATE_FILENAME


def build_reverse_ssh_command(cfg: RemoteAssistConfig) -> List[str]:
    """
    构造安全的反向 SSH 隧道命令：
    - 强制在腾讯云侧仅绑定 127.0.0.1:<remote_port>，避免将客户 Steam Deck SSH 暴露到公网。
    - 可选叠加 -L 将腾讯云内网镜像网关加密转发到客户机 127.0.0.1:<local_mirror_port>。
    - -N -T 不申请远程 Shell，配合服务端 ForceCommand 实现最小权限。
    """
    cfg.validate()
    cmd = [
        "ssh",
        "-N",
        "-T",
        "-p",
        str(cfg.relay_ssh_port),
        "-o",
        "ExitOnForwardFailure=yes",
        "-o",
        "ServerAliveInterval=30",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-R",
        f"127.0.0.1:{cfg.remote_port}:127.0.0.1:{cfg.local_ssh_port}",
    ]
    if cfg.local_mirror_port is not None:
        cmd.extend(
            [
                "-L",
                f"127.0.0.1:{cfg.local_mirror_port}:127.0.0.1:{cfg.remote_mirror_port}",
            ]
        )
    if cfg.identity_file:
        cmd.extend(["-i", str(cfg.identity_file), "-o", "IdentitiesOnly=yes"])
    cmd.append(f"{cfg.relay_user.strip()}@{cfg.relay_host.strip()}")
    return cmd


def build_operator_connect_hint(cfg: RemoteAssistConfig, local_user: str = "deck") -> str:
    """生成给技术支持（你本人）的连接命令提示。"""
    cfg.validate()
    lines = [
        f"ssh -J root@{cfg.relay_host.strip()}:{cfg.relay_ssh_port} -p {cfg.remote_port} {local_user}@127.0.0.1"
    ]
    if cfg.local_mirror_port is not None:
        lines.append(
            f"# 连接后可直接在客户机使用加密隧道镜像（无需公网开放 Token）：\n"
            f"WOWDECK_MIRROR_URL=http://127.0.0.1:{cfg.local_mirror_port}/gh/ python3 wowdeck-cn.py phase2"
        )
    return "\n".join(lines)


def check_local_sshd_status() -> Dict[str, Any]:
    """检测本机 ssh / sshd 是否可用与是否已启动（只读，不修改系统配置）。"""
    has_ssh_client = bool(shutil.which("ssh"))
    sshd_active = False
    if shutil.which("systemctl"):
        try:
            proc = subprocess.run(
                ["systemctl", "is-active", "sshd"],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            sshd_active = proc.returncode == 0 and proc.stdout.strip() == "active"
        except Exception:
            sshd_active = False
    return {
        "has_ssh_client": has_ssh_client,
        "sshd_active": sshd_active,
        "start_hint": "passwd  # 若未设置 deck 密码；然后执行: sudo systemctl start sshd",
        "stop_hint": "sudo systemctl stop sshd",
    }


def load_assist_state(paths: DeckPaths) -> Optional[Dict[str, Any]]:
    sf = get_assist_state_file(paths)
    if not sf.is_file():
        return None
    try:
        return json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def get_assist_status(paths: DeckPaths) -> Dict[str, Any]:
    state = load_assist_state(paths)
    local = check_local_sshd_status()
    if not state:
        return {"active": False, "local_sshd": local}

    pid = int(state.get("pid") or 0)
    alive = _is_pid_running(pid)
    if not alive:
        # 自动清理失效陈旧状态文件
        sf = get_assist_state_file(paths)
        if sf.is_file():
            sf.unlink(missing_ok=True)
        return {"active": False, "stale_cleaned": True, "local_sshd": local}

    return {
        "active": True,
        "pid": pid,
        "relay_host": state.get("relay_host", ""),
        "remote_port": state.get("remote_port"),
        "local_mirror_port": state.get("local_mirror_port"),
        "started_at": state.get("started_at", ""),
        "operator_hint": state.get("operator_hint", ""),
        "local_sshd": local,
    }


def start_remote_assist(
    paths: DeckPaths,
    cfg: RemoteAssistConfig,
    *,
    background: bool = False,
) -> Dict[str, Any]:
    """启动反向 SSH 隧道（后台模式记录 PID，方便结束后一键关闭）。"""
    cmd = build_reverse_ssh_command(cfg)
    if not shutil.which("ssh"):
        raise RuntimeError("系统未找到 ssh 命令，无法发起远程协助隧道。")

    existing = get_assist_status(paths)
    if existing.get("active"):
        raise RuntimeError(f"已存在运行中的远程协助会话 (PID={existing['pid']})，请先执行 remote-assist stop。")

    operator_hint = build_operator_connect_hint(cfg)
    if not background:
        proc = subprocess.run(cmd, check=False)
        return {"exit_code": proc.returncode, "command": cmd, "operator_hint": operator_hint}

    paths.config_dir.mkdir(parents=True, exist_ok=True)
    log_path = paths.config_dir / "logs" / "remote_assist.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as log_fh:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=log_fh,
            start_new_session=True,
        )

    state = {
        "pid": proc.pid,
        "relay_host": cfg.relay_host.strip(),
        "relay_ssh_port": cfg.relay_ssh_port,
        "relay_user": cfg.relay_user.strip(),
        "remote_port": cfg.remote_port,
        "local_mirror_port": cfg.local_mirror_port,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "operator_hint": operator_hint,
        "log_file": str(log_path),
    }
    sf = get_assist_state_file(paths)
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(sf)
    return {"active": True, **state}


def stop_remote_assist(paths: DeckPaths, remove_temp_key: bool = False) -> Dict[str, Any]:
    """一键停止后台远程协助隧道并清理状态文件。"""
    state = load_assist_state(paths)
    sf = get_assist_state_file(paths)
    if not state:
        return {"stopped": False, "message": "当前没有运行中的远程协助会话。"}

    pid = int(state.get("pid") or 0)
    killed = False
    if pid > 0 and _is_pid_running(pid):
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(10):
                if not _is_pid_running(pid):
                    break
                time.sleep(0.1)
            if _is_pid_running(pid):
                os.kill(pid, signal.SIGKILL)
            killed = True
        except OSError:
            pass

    if remove_temp_key:
        temp_key = paths.config_dir / "temp_assist_key"
        if temp_key.is_file():
            temp_key.unlink(missing_ok=True)
        temp_pub = paths.config_dir / "temp_assist_key.pub"
        if temp_pub.is_file():
            temp_pub.unlink(missing_ok=True)

    if sf.is_file():
        sf.unlink(missing_ok=True)

    return {
        "stopped": killed,
        "pid": pid,
        "message": (
            f"已关闭远程协助隧道 (PID={pid})。若此前开启了 sshd，建议同时执行: sudo systemctl stop sshd"
            if killed
            else "远程协助进程已不在运行，已清理状态记录。"
        ),
    }
