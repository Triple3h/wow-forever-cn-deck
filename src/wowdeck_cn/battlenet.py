"""只读 Battle.net Agent 的 product.db。字段号见 README 中的战网安装记录。"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Optional

from wowdeck_cn.discovery import WOW_NAMES

_MAX_DB_SIZE = 8 * 1024 * 1024
_OP_NONE = (1 << 64) - 1  # protobuf int32 的 -1 经符号扩展后写入 varint


@dataclass(frozen=True)
class Download:
    status: str
    fraction: Optional[float] = None
    remaining_bytes: Optional[int] = None
    backfill: bool = False


def _varint(data: bytes, pos: int):
    value = 0
    for shift in range(0, 64, 7):
        if pos >= len(data):
            break
        byte = data[pos]
        pos += 1
        if shift == 63 and byte > 1:
            break
        value |= (byte & 127) << shift
        if byte < 128:
            return value, pos
    raise ValueError("无效的 varint")


def _fields(data: bytes):
    pos = 0
    while pos < len(data):
        tag, pos = _varint(data, pos)
        number, wire = divmod(tag, 8)
        if not 0 < number < 1 << 29:
            raise ValueError("字段号越界")
        if wire == 0:
            value, pos = _varint(data, pos)
        else:
            if wire == 2:
                size, pos = _varint(data, pos)
            elif wire in (1, 5):
                size = 8 if wire == 1 else 4
            else:
                raise ValueError("无法识别的字段类型")
            if size > len(data) - pos:
                raise ValueError("记录不完整")
            value = data[pos:pos + size]
            pos += size
        yield number, wire, value


def _message(data: bytes, *, integers=(), blobs=(), doubles=()):
    """仅读取所需的单值字段。遇到类型变化或冲突记录时放弃判断。"""
    result = {}
    for number, wire, value in _fields(data):
        if number not in integers and number not in blobs and number not in doubles:
            continue
        expected = 0 if number in integers else 1 if number in doubles else 2
        if wire != expected or number in result:
            raise ValueError("字段类型或数量异常")
        if wire == 1:
            value = struct.unpack("<d", value)[0]
            if not 0 <= value <= 1:
                raise ValueError("进度超出范围")
        result[number] = value
    return result


def _same_game(settings: bytes, wine: Path, game: Optional[Path]) -> bool:
    fields = _message(settings, blobs=(1, 13))
    if fields.get(13, b"").strip(b"/\\").lower() not in (b"", b"_forever_"):
        return False
    path = PureWindowsPath(fields.get(1, b"").decode("utf-8"))
    if not path.is_absolute() or len(path.drive) != 2 or ".." in path.parts:
        return False
    if game is None:
        # 客户端尚未落盘时只允许展示当前战网唯一一份《无限》的下载进度。
        return True
    drive = path.drive.lower()
    root = wine / "drive_c" if drive == "c:" else wine / "dosdevices" / drive
    if drive == "z:" and not root.is_symlink():
        root = Path("/")
    folder = root.joinpath(*path.parts[1:])
    if folder.name != "_forever_":
        folder /= "_forever_"
    return folder.resolve() == game.resolve()


def _pending_download(update: dict, backfill: dict, operation: int) -> Download:
    status = "paused" if backfill.get(3) else "incomplete"
    if operation not in (_OP_NONE, 0, 1):  # 修复等任务不能借用上一次下载的进度
        return Download(status)
    # 两个阶段各有进度和剩余量，不能用主下载的总量计算补下载百分比。
    filling = operation == 1 or (operation != 0 and (
        backfill.get(5, 0) > 0 or 0 < backfill.get(1, 0) < 1
    ))
    if filling:
        fraction, remaining = backfill.get(1), backfill.get(5)
    else:
        fraction, remaining = update.get(2), update.get(5)
        total = update.get(4)
        if total and remaining:
            if remaining > total:
                return Download(status)
            fraction = (total - remaining) / total
        elif fraction == 0 and not (total or remaining or operation == 0):
            fraction = None  # 空闲的进度也会写成 0
    # 当前阶段结束并不意味着已安装完成。不要显示冲突的 100% 或剩余 0 B。
    if fraction == 1:
        fraction = None
    return Download(status, fraction, remaining or None, filling)


def _cached_status(cached: bytes, operations: bytes) -> Download:
    state = _message(cached, blobs=(1, 2, 3, 4))
    base = _message(state.get(1, b""), integers=(1, 2, 3, 4, 5), blobs=(18, 20))
    backfill = _message(state.get(2, b""), doubles=(1,), integers=(3, 5))
    repair = _message(state.get(3, b""), doubles=(1,))
    update = _message(state.get(4, b""), doubles=(2,), integers=(4, 5))
    operation = _message(operations, integers=(1,)).get(1, _OP_NONE)

    flags = [base.get(n) for n in (1, 2, 3)]  # installed、playable、update_complete
    # 闲置的修复和补下载也可能记录为 0，不能单凭它们判定仍在下载。
    partial = any(0 < value < 1 for value in (backfill.get(1, 0), repair.get(1, 0), update.get(2, 0)))
    if (operation != _OP_NONE or backfill.get(3) or backfill.get(5) or update.get(5)
            or base.get(18) or base.get(20) or partial or 0 in flags
            or (update.get(4) and update.get(2) == 0) or (base.get(4) and base.get(5) != 1)):
        return _pending_download(update, backfill, operation)
    return Download("complete" if flags == [1, 1, 1] else "unknown")


def _product_status(data: bytes, wine: Path, game: Optional[Path]) -> Download:
    installing = False
    matches = []
    for number, wire, value in _fields(data):
        if number not in (1, 2):
            continue
        if wire != 2:
            raise ValueError("安装记录类型异常")
        # Database.product_install 和 active_installs 的产品代码分别在字段 2 和 1。
        if number == 2:
            handshake = _message(value, blobs=(1, 2))
            if any(code.lower() == b"wowf" for code in handshake.values()):
                installing = True
            continue
        install = _message(value, blobs=(2, 3, 4, 5))
        if install.get(2, b"").lower() != b"wowf" or not _same_game(install.get(3, b""), wine, game):
            continue
        matches.append(_cached_status(install.get(4, b""), install.get(5, b"")))
    result = matches[0] if len(matches) == 1 else Download("unknown")
    if installing and result.status not in ("incomplete", "paused"):
        return Download("incomplete")
    return result


def download_info(wine: Path, game: Optional[Path]) -> Download:
    db = wine / "drive_c/ProgramData/Battle.net/Agent/product.db"
    try:
        if not db.is_file():
            return Download("unknown")
        with db.open("rb") as stream:
            data = stream.read(_MAX_DB_SIZE + 1)
        if len(data) > _MAX_DB_SIZE:
            return Download("unknown")
        result = _product_status(data, wine, game)
        if result.status == "complete" and (game is None or not any(
            (game / name).is_file() and (game / name).stat().st_size > 0 for name in WOW_NAMES
        )):
            return Download("unknown")
        return result
    except (OSError, ValueError, RuntimeError):
        # Agent 写入中、路径临时卸载或记录格式不兼容时，等待下次检测。
        return Download("unknown")
