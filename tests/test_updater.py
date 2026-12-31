import io
import json
import os
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn import get_repo_root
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

    def test_stale_mirror_archive_keeps_current_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            installed = root / "installed"
            installed.mkdir()
            entry = installed / "wowdeck-cn.py"
            entry.write_text("# intact", encoding="utf-8")
            remote = RemoteVersionInfo(version="9.9.9", repo="example/toolbox", branch="main")

            def stale_download(url, dest, **kwargs):
                return _build_fake_release_tar(dest, "9.9.8")

            with patch("wowdeck_cn.updater.download_file", side_effect=stale_download):
                with self.assertRaisesRegex(ValueError, "9.9.8.*9.9.9"):
                    perform_self_update(paths, [], install_dir=installed, remote_info=remote)
            self.assertEqual(entry.read_text(encoding="utf-8"), "# intact")
            self.assertFalse(list(root.glob(".installed.bak.*")))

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

    def test_install_sh_persists_custom_mirror_and_creates_desktop_shortcut(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            (home / "Desktop").mkdir(parents=True)
            install_dir = root / "installed_app"
            repo_root = get_repo_root()
            env = dict(os.environ)
            env.update(
                {
                    "HOME": str(home),
                    "XDG_CONFIG_HOME": str(home / ".config"),
                    "WOWDECK_INSTALL_DIR": str(install_dir),
                    "WOWDECK_MIRROR_URL": "https://mirror.example.invalid/gh/",
                    "WOWDECK_MIRROR_TOKEN": "tok_persist_test",
                    "WOWDECK_MIRROR_NAME": "测试高速源",
                }
            )
            proc = subprocess.run(
                ["bash", str(repo_root / "install.sh"), "--version"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            cfg_dir = home / ".config" / "wow-forever-cn-deck"
            custom_file = cfg_dir / "custom_mirrors.json"
            state_file = cfg_dir / "state.json"
            self.assertTrue(custom_file.is_file())
            self.assertTrue(state_file.is_file())
            mirrors = json.loads(custom_file.read_text(encoding="utf-8"))["mirrors"]
            self.assertEqual(mirrors[0]["github_prefix"], "https://mirror.example.invalid/gh/")
            self.assertEqual(mirrors[0]["auth_token"], "tok_persist_test")
            state = json.loads(state_file.read_text(encoding="utf-8"))
            self.assertEqual(state["mirror_id"], "custom")
            desktop_file = home / "Desktop" / "wow-forever-cn-deck.desktop"
            self.assertTrue(desktop_file.is_file())
            desktop_text = desktop_file.read_text(encoding="utf-8")
            self.assertIn("assets/icon.svg", desktop_text)
            self.assertIn("StartupWMClass=wow-forever-cn-deck", desktop_text)


if __name__ == "__main__":
    unittest.main()
