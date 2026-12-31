import io
import stat
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn.env import build_deck_paths
from wowdeck_cn.updater import (
    RemoteVersionInfo,
    ensure_desktop_shortcuts,
    is_newer_version,
    parse_semver,
    perform_self_update,
)


def _build_fake_release_tar(dest: Path, version: str, *, include_entry: bool = True) -> Path:
    with tarfile.open(dest, "w:gz") as tf:
        files = {
            "wow-forever-cn-deck-main/version.json": f'{{"version": "{version}"}}\n'.encode("utf-8"),
            "wow-forever-cn-deck-main/src/wowdeck_cn/__init__.py": f'__version__ = "{version}"\n'.encode("utf-8"),
            "wow-forever-cn-deck-main/install.sh": b"#!/usr/bin/env bash\necho ok\n",
        }
        if include_entry:
            files["wow-forever-cn-deck-main/wowdeck-cn.py"] = b"#!/usr/bin/env python3\nprint('v_new')\n"
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = 0o755 if name.endswith((".py", ".sh")) else 0o644
            tf.addfile(info, io.BytesIO(data))
    return dest


class TestUpdater(unittest.TestCase):
    def _make_paths(self, root: Path):
        home = root / "home"
        (home / "Desktop").mkdir(parents=True)
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "1001" / "config").mkdir(parents=True)
        return build_deck_paths(home=home, steam_root=steam, game_base_dir=home / "Games" / "WoWForeverCN")

    def test_semver_comparison(self):
        self.assertEqual(parse_semver("v0.2.1"), (0, 2, 1))
        self.assertTrue(is_newer_version("0.3.0", "0.2.0"))
        self.assertFalse(is_newer_version("0.2.0", "0.2.0"))
        self.assertFalse(is_newer_version("0.1.9", "0.2.0"))

    def test_ensure_desktop_shortcuts_writes_desktop_and_app_menu(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            install_dir = paths.home / ".local" / "share" / "wow-forever-cn-deck"
            (install_dir / "assets").mkdir(parents=True)
            (install_dir / "wowdeck-cn.py").write_text("pass\n", encoding="utf-8")
            (install_dir / "assets" / "icon.svg").write_text("<svg/>\n", encoding="utf-8")

            written = ensure_desktop_shortcuts(paths, install_dir=install_dir)
            self.assertEqual(len(written), 2)
            for p in written:
                self.assertTrue(p.is_file())
                self.assertTrue(bool(p.stat().st_mode & stat.S_IXUSR))
                text = p.read_text(encoding="utf-8")
                self.assertIn("wowdeck-cn.py", text)
                self.assertIn("魔兽世界：无限（国服）工具箱", text)
                self.assertIn("assets/icon.svg", text)
                self.assertIn("StartupWMClass=wow-forever-cn-deck", text)

    def test_perform_self_update_atomic_replace_and_refreshes_shortcuts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            install_dir = paths.home / ".local" / "share" / "wow-forever-cn-deck"
            install_dir.mkdir(parents=True)
            (install_dir / "wowdeck-cn.py").write_text("# old\n", encoding="utf-8")
            (install_dir / "old_file.txt").write_text("stale\n", encoding="utf-8")

            fake_tar = _build_fake_release_tar(root / "release.tar.gz", "9.9.9")

            def fake_download(url, dest, **kwargs):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(fake_tar.read_bytes())
                return dest

            remote = RemoteVersionInfo(version="9.9.9", repo="Triple3h/wow-forever-cn-deck", branch="main", notes="test")
            with patch("wowdeck_cn.updater.download_file", side_effect=fake_download):
                res = perform_self_update(paths, [], install_dir=install_dir, remote_info=remote)

            self.assertTrue(res["updated"])
            self.assertEqual(res["remote_version"], "9.9.9")
            self.assertIn("v_new", (install_dir / "wowdeck-cn.py").read_text(encoding="utf-8"))
            self.assertFalse((install_dir / "old_file.txt").exists())
            self.assertTrue((paths.home / "Desktop" / "wow-forever-cn-deck.desktop").is_file())
            self.assertTrue((paths.home / ".local" / "share" / "applications" / "wow-forever-cn-deck.desktop").is_file())

    def test_perform_self_update_guards_git_dev_repo_and_corrupt_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            dev_dir = root / "dev_repo"
            (dev_dir / ".git").mkdir(parents=True)
            with self.assertRaises(RuntimeError):
                perform_self_update(paths, [], install_dir=dev_dir)

            # 残缺压缩包必须拒绝替换并保留旧文件
            install_dir = root / "installed"
            install_dir.mkdir()
            (install_dir / "wowdeck-cn.py").write_text("# intact\n", encoding="utf-8")
            bad_tar = _build_fake_release_tar(root / "bad.tar.gz", "9.9.9", include_entry=False)

            def fake_download(url, dest, **kwargs):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(bad_tar.read_bytes())
                return dest

            remote = RemoteVersionInfo(version="9.9.9", repo="Triple3h/wow-forever-cn-deck", branch="main")
            with patch("wowdeck_cn.updater.download_file", side_effect=fake_download):
                with self.assertRaises(ValueError):
                    perform_self_update(paths, [], install_dir=install_dir, remote_info=remote)
            self.assertEqual((install_dir / "wowdeck-cn.py").read_text(encoding="utf-8"), "# intact\n")


if __name__ == "__main__":
    unittest.main()
