"""纯 Python Steam 二进制 shortcuts.vdf 与文本 config.vdf 读写器。"""

from __future__ import annotations

import shutil
import struct
import time
import zlib
from pathlib import Path
from typing import Any, Dict, List, Tuple


TYPE_DICT = 0x00
TYPE_STRING = 0x01
TYPE_INT32 = 0x02
TYPE_END = 0x08


def compute_shortcut_appid(exe: str, app_name: str) -> int:
    """计算非 Steam 快捷方式的 32 位无符号 AppID（与 Steam 客户端及 CompatToolMapping 一致）。"""
    key = (exe + app_name).encode("utf-8")
    return (zlib.crc32(key) | 0x80000000) & 0xFFFFFFFF


def _read_cstring(data: bytes, offset: int) -> Tuple[str, int]:
    end = data.index(b"\x00", offset)
    return data[offset:end].decode("utf-8", errors="replace"), end + 1


def _parse_binary_map(data: bytes, offset: int) -> Tuple[Dict[str, Any], int]:
    result: Dict[str, Any] = {}
    while offset < len(data):
        tag = data[offset]
        offset += 1
        if tag == TYPE_END:
            return result, offset
        key, offset = _read_cstring(data, offset)
        if tag == TYPE_DICT:
            val, offset = _parse_binary_map(data, offset)
            result[key] = val
        elif tag == TYPE_STRING:
            val, offset = _read_cstring(data, offset)
            result[key] = val
        elif tag == TYPE_INT32:
            (val,) = struct.unpack_from("<I", data, offset)
            offset += 4
            result[key] = val
        else:
            raise ValueError(f"不支持的二进制 VDF 类型标记: 0x{tag:02x} (offset={offset - 1})")
    return result, offset


def _encode_binary_map(mapping: Dict[str, Any]) -> bytes:
    parts: List[bytes] = []
    for key, val in mapping.items():
        key_bytes = key.encode("utf-8") + b"\x00"
        if isinstance(val, dict):
            parts.append(bytes([TYPE_DICT]) + key_bytes + _encode_binary_map(val))
        elif isinstance(val, bool):
            parts.append(bytes([TYPE_INT32]) + key_bytes + struct.pack("<I", 1 if val else 0))
        elif isinstance(val, int):
            parts.append(bytes([TYPE_INT32]) + key_bytes + struct.pack("<I", val & 0xFFFFFFFF))
        else:
            parts.append(bytes([TYPE_STRING]) + key_bytes + str(val).encode("utf-8") + b"\x00")
    parts.append(bytes([TYPE_END]))
    return b"".join(parts)


def read_shortcuts_vdf(path: Path) -> List[Dict[str, Any]]:
    """读取 Steam shortcuts.vdf 并返回有序快捷方式列表。"""
    if not path.is_file():
        return []
    raw = path.read_bytes()
    if not raw:
        return []
    root, _ = _parse_binary_map(raw, 0)
    shortcuts_map = root.get("shortcuts", {})
    if not isinstance(shortcuts_map, dict):
        return []
    ordered_keys = sorted(
        shortcuts_map.keys(),
        key=lambda k: (0, int(k)) if str(k).isdigit() else (1, str(k)),
    )
    return [shortcuts_map[k] for k in ordered_keys if isinstance(shortcuts_map[k], dict)]


def write_shortcuts_vdf(path: Path, shortcuts: List[Dict[str, Any]], backup: bool = True) -> None:
    """将快捷方式列表原子写回 shortcuts.vdf，写入前自动备份原文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if backup and path.is_file():
        bak = path.with_name(f"{path.name}.bak.{time.time_ns()}")
        shutil.copy2(path, bak)

    indexed = {str(idx): entry for idx, entry in enumerate(shortcuts)}
    payload = _encode_binary_map({"shortcuts": indexed})
    tmp = path.with_suffix(".vdf.tmp")
    tmp.write_bytes(payload)
    tmp.replace(path)


def make_shortcut_entry(
    *,
    app_name: str,
    exe: str,
    start_dir: str,
    launch_options: str = "",
    icon: str = "",
    tags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """构造标准 Steam 非 Steam 快捷方式条目。"""
    quoted_exe = exe if exe.startswith('"') else f'"{exe}"'
    quoted_dir = start_dir if start_dir.startswith('"') else f'"{start_dir}"'
    appid = compute_shortcut_appid(quoted_exe, app_name)
    tags_map = {str(i): t for i, t in enumerate(tags or [])}
    return {
        "appid": appid,
        "AppName": app_name,
        "Exe": quoted_exe,
        "StartDir": quoted_dir,
        "icon": icon,
        "ShortcutPath": "",
        "LaunchOptions": launch_options,
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": "",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": 0,
        "FlatpakAppID": "",
        "tags": tags_map,
    }


def upsert_shortcut(shortcuts: List[Dict[str, Any]], new_entry: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], int]:
    """按 AppName 幂等更新或追加快捷方式，返回 (更新后的列表, appid)。"""
    target_name = new_entry.get("AppName")
    updated: List[Dict[str, Any]] = []
    replaced = False
    for existing in shortcuts:
        if existing.get("AppName") == target_name:
            merged = dict(existing)
            merged.update(new_entry)
            updated.append(merged)
            replaced = True
        else:
            updated.append(existing)
    if not replaced:
        updated.append(new_entry)
    return updated, int(new_entry["appid"])


# ---------------- 文本 VDF（config.vdf CompatToolMapping） ---------------- #


def _tokenize_text_vdf(text: str) -> List[str]:
    tokens: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch in "{}":
            tokens.append(ch)
            i += 1
            continue
        if ch == '"':
            i += 1
            buf: List[str] = []
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt in ('"', "\\"):
                        buf.append(nxt)
                        i += 2
                        continue
                    if nxt == "n":
                        buf.append("\n")
                        i += 2
                        continue
                    if nxt == "t":
                        buf.append("\t")
                        i += 2
                        continue
                if c == '"':
                    i += 1
                    break
                buf.append(c)
                i += 1
            tokens.append("".join(buf))
            continue
        # 未加引号的 bare token
        start = i
        while i < n and text[i] not in " \t\r\n{}":
            i += 1
        tokens.append(text[start:i])
    return tokens


def parse_text_vdf(text: str) -> Dict[str, Any]:
    tokens = _tokenize_text_vdf(text)
    pos = 0

    def parse_block() -> Dict[str, Any]:
        nonlocal pos
        node: Dict[str, Any] = {}
        while pos < len(tokens):
            tok = tokens[pos]
            if tok == "}":
                pos += 1
                return node
            key = tok
            pos += 1
            if pos >= len(tokens):
                break
            nxt = tokens[pos]
            if nxt == "{":
                pos += 1
                node[key] = parse_block()
            else:
                node[key] = nxt
                pos += 1
        return node

    return parse_block()


def _escape_vdf_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


def dump_text_vdf(data: Dict[str, Any], indent: int = 0) -> str:
    lines: List[str] = []
    pad = "\t" * indent
    for key, val in data.items():
        ek = _escape_vdf_str(str(key))
        if isinstance(val, dict):
            lines.append(f'{pad}"{ek}"')
            lines.append(f"{pad}{{")
            if val:
                lines.append(dump_text_vdf(val, indent + 1))
            lines.append(f"{pad}}}")
        else:
            ev = _escape_vdf_str(str(val))
            lines.append(f'{pad}"{ek}"\t\t"{ev}"')
    return "\n".join(lines)


def set_compat_tool_mapping(
    config_vdf_path: Path,
    appid: int,
    compat_tool_name: str,
    priority: int = 250,
    backup: bool = True,
) -> None:
    """在 Steam config.vdf 中为指定 AppID 绑定 Proton/GE-Proton 兼容工具。"""
    if config_vdf_path.is_file():
        data = parse_text_vdf(config_vdf_path.read_text(encoding="utf-8", errors="replace"))
        if backup:
            bak = config_vdf_path.with_name(f"{config_vdf_path.name}.bak.{time.time_ns()}")
            shutil.copy2(config_vdf_path, bak)
    else:
        config_vdf_path.parent.mkdir(parents=True, exist_ok=True)
        data = {}

    cur = data
    for key in ("InstallConfigStore", "Software", "Valve", "Steam", "CompatToolMapping"):
        key = next((k for k in cur if k.lower() == key.lower()), key)
        if key in cur and not isinstance(cur[key], dict):
            raise ValueError(f"Steam 配置结构异常，已停止写入 {key}")
        cur.setdefault(key, {})
        cur = cur[key]

    cur[str(appid)] = {
        "name": compat_tool_name,
        "config": "",
        "priority": str(priority),
    }

    tmp = config_vdf_path.with_suffix(".vdf.tmp")
    tmp.write_text(dump_text_vdf(data) + "\n", encoding="utf-8")
    tmp.replace(config_vdf_path)
