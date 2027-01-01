"""用合成的 Agent 记录模拟下载，不需要安装战网或 protobuf。"""
import struct
import tempfile
import unittest
from pathlib import Path

from wowdeck_cn.battlenet import Download, download_info


def varint(value):
    data = bytearray()
    while value >= 128:
        data.append(128 | (value & 127))
        value >>= 7
    data.append(value)
    return bytes(data)


def field(number, value):
    if isinstance(value, bytes):
        return varint(number * 8 + 2) + varint(len(value)) + value
    if isinstance(value, float):
        return varint(number * 8 + 1) + struct.pack("<d", value)
    return varint(number * 8) + varint(value)


READY = field(1, 1) + field(2, 1) + field(3, 1)
ROOT = rb"C:\Program Files (x86)\World of Warcraft"


def record(*, product=b"wowf", path=ROOT, subfolder=b"_forever_", base=READY,
           backfill=b"", repair=b"", update=b"", operations=b""):
    settings = field(1, path) + field(13, subfolder)
    state = field(1, base) + field(2, backfill) + field(3, repair) + field(4, update)
    return field(1, field(2, product) + field(3, settings) + field(4, state) + field(5, operations))


class TestBattleNet(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wine = Path(tmp.name) / "pfx"
        self.db = self.wine / "drive_c/ProgramData/Battle.net/Agent/product.db"
        self.db.parent.mkdir(parents=True)
        self.game = self.wine / "drive_c/Program Files (x86)/World of Warcraft/_forever_"
        self.game.mkdir(parents=True)
        self.exe = self.game / "Wow.exe"
        self.exe.write_bytes(b"MZ")

    def check(self, data, expected):
        self.db.write_bytes(data)
        self.assertEqual(download_info(self.wine, self.game).status, expected)

    def test_playable_or_even_ready_flags_can_still_have_pending_work(self):
        for kwargs in (
            {"base": field(1, 1) + field(2, 1) + field(3, 0)},
            {"base": READY + field(4, 1) + field(5, 0)},
            {"base": READY + field(18, b"pending")},
            {"base": READY + field(20, b"pending")},
            {"update": field(2, 1.0) + field(5, 1024)},
            {"update": field(2, 0.0) + field(4, 1024)},
            {"update": field(2, 0.85)},
            {"backfill": field(5, 1)},
            {"backfill": field(1, 0.2)},
            {"repair": field(1, 0.2)},
            {"operations": field(1, 0)},
            {"operations": field(1, 1)},
            {"operations": field(1, 2)},
        ):
            with self.subTest(kwargs=kwargs):
                self.check(record(**kwargs), "incomplete")
        self.check(record() + field(2, field(1, b"wowf")), "incomplete")
        self.check(record(backfill=field(3, 1) + field(5, 42)), "paused")

    def test_download_estimates_only_use_current_phase(self):
        update = field(4, 40_000_000_000) + field(5, 15_000_000_000)
        self.db.write_bytes(record(update=update) + field(2, field(1, b"wowf")))
        self.assertEqual(download_info(self.wine, self.game), Download("incomplete", 0.625, 15_000_000_000))
        self.db.write_bytes(record(update=update, backfill=field(1, 0.125) + field(3, 1) + field(5, 512)))
        self.assertEqual(download_info(self.wine, self.game), Download("paused", 0.125, 512, True))
        self.db.write_bytes(record(update=update, operations=field(1, 2)))
        self.assertEqual(download_info(self.wine, self.game), Download("incomplete"))
        self.db.write_bytes(record(update=update) + record(update=update))
        self.assertEqual(download_info(self.wine, self.game), Download("unknown"))

    def test_missing_or_contradictory_download_fields(self):
        for data, expected in [
            (field(2, 0.25), Download("incomplete", 0.25)),
            (field(5, 123), Download("incomplete", None, 123)),
            (field(4, 250) + field(5, 250), Download("incomplete", 0.0, 250)),
            (field(4, 250) + field(5, 251), Download("incomplete")),
            (field(2, 1.0) + field(5, 1), Download("incomplete", None, 1)),
            (field(2, 1.0) + field(5, 0), Download("complete")),
        ]:
            with self.subTest(data=data):
                self.db.write_bytes(record(update=data))
                self.assertEqual(download_info(self.wine, self.game), expected)

    def test_finished_with_idle_repair_and_backfill(self):
        data = record(backfill=field(1, 0.0) + field(5, 0), repair=field(1, 0.0),
                      update=field(2, 1.0) + field(4, 65536) + field(5, 0),
                      operations=field(1, (1 << 64) - 1))
        self.check(record(product=b"wow") + data + field(2, field(1, b"wow")), "complete")
        self.exe.write_bytes(b"")
        self.check(data, "unknown")
        self.exe.unlink()
        self.check(data, "unknown")

    def test_wrong_product_path_or_ambiguous_record(self):
        self.check(record(product=b"wow") + record(path=rb"C:\other"), "unknown")
        self.check(record(subfolder=b"_retail_"), "unknown")
        self.check(record() + record(), "unknown")
        self.check(record(path=ROOT + rb"\_forever_", subfolder=b""), "complete")
        self.check(record(path=rb"D:\World of Warcraft"), "unknown")
        (self.wine / "dosdevices").mkdir()
        (self.wine / "dosdevices/d:").symlink_to(self.game.parent.parent)
        self.check(record(path=rb"D:\World of Warcraft"), "complete")

    def test_unknown_when_missing_corrupt_or_incompatible(self):
        self.assertEqual(download_info(self.wine, self.game).status, "unknown")
        for data in (b"", b"\x80" * 12, record()[:-1], record() + b"\x00",
                     record(base=field(1, 1) + field(2, 1)), record(base=READY + field(3, 0)),
                     record(update=field(2, b"1")), record(update=field(2, float("nan")))):
            with self.subTest(data=data):
                self.check(data, "unknown")
