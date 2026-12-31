import os
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn.artwork import apply_shortcut_artwork, install_custom_artwork_dir
from wowdeck_cn.curseforge import get_curseforge_appimage_path, install_curseforge_linux, is_curseforge_installed
from wowdeck_cn.decky import check_decky_status, install_decky_plugin
from wowdeck_cn.env import build_deck_paths
from wowdeck_cn.heybox import SHORTCUT_HEYBOX_NAME, find_heybox_exe, register_heybox_shortcut
from wowdeck_cn.vdf import read_shortcuts_vdf


class TestNewIntegrations(unittest.TestCase):
    def _make_paths(self, root: Path):
        home = root / "home"
        (home / "Desktop").mkdir(parents=True)
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "202601" / "config").mkdir(parents=True)
        return build_deck_paths(home=home, steam_root=steam, game_base_dir=home / "Games" / "WoWForeverCN")

    def test_bundled_and_custom_artwork(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            appid = 3000001234

            res = apply_shortcut_artwork(paths, appid, theme="wow_forever", offline=True)
            self.assertEqual(res.source, "bundled")
            self.assertEqual(len(res.written_files), 4)
            for p in res.written_files:
                magic = b"\xff\xd8" if p.suffix == ".jpg" else b"\x89PNG\r\n\x1a\n"
                self.assertTrue(p.read_bytes().startswith(magic))

            # 自定义本地目录导入
            custom_dir = root / "my_art"
            custom_dir.mkdir()
            (custom_dir / "capsule.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE_CAPSULE")
            (custom_dir / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE_LOGO")
            res2 = install_custom_artwork_dir(paths.grid_dir, appid, custom_dir)
            self.assertEqual(res2.source, "custom_dir")
            self.assertEqual(len(res2.written_files), 2)
            self.assertTrue((paths.grid_dir / f"{appid}_logo.png").is_file())

    def test_automatic_wow_covers_stay_on_forever_with_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            appid = 3000001234
            apply_shortcut_artwork(paths, appid, offline=True)
            covers = [paths.grid_dir / f"{appid}{suffix}.png" for suffix in ("p", "")]
            originals = [path.read_bytes() for path in covers]
            for path in covers:
                path.unlink()
            with patch("wowdeck_cn.artwork._sgdb_get", side_effect=AssertionError):
                apply_shortcut_artwork(paths, appid, sgdb_api_key="key", only_missing=True)
            self.assertEqual([path.read_bytes() for path in covers], originals)

    def test_artwork_partial_online_results_and_second_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            appid = 3000001234
            grid = paths.grid_dir
            grid.mkdir()
            custom = grid / f"{appid}p.webp"
            custom.write_bytes(b"mine")
            payload = {"data": [{"url": "https://example.org/wide.png"}]}

            def download(url, dest, **kwargs):
                dest.write_bytes(b"\x89PNG\r\n\x1a\nwide")
                return dest

            with patch("wowdeck_cn.artwork._sgdb_get", side_effect=[payload, OSError("offline")]) as api, \
                 patch("wowdeck_cn.artwork.download_file", side_effect=download):
                result = apply_shortcut_artwork(paths, appid, theme="battlenet", sgdb_api_key="key", only_missing=True)
                self.assertEqual(len(result.written_files), 3)
                self.assertIn("920x430", api.call_args_list[0].args[0])
                self.assertEqual(custom.read_bytes(), b"mine")
                self.assertTrue((grid / f"{appid}.png").read_bytes().endswith(b"wide"))
                self.assertTrue((grid / f"{appid}_hero.jpg").is_file())
                self.assertTrue((grid / f"{appid}_logo.png").is_file())
                api.reset_mock()
                again = apply_shortcut_artwork(paths, appid, theme="battlenet", sgdb_api_key="key", only_missing=True)
                self.assertEqual(again.written_files, [])
                api.assert_not_called()

    def test_curseforge_appimage_install_and_desktop_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            fake_zip = root / "curseforge-latest-linux.zip"
            with zipfile.ZipFile(fake_zip, "w") as zf:
                zf.writestr("CurseForge-1.260.0.AppImage", "#!/bin/sh\necho cf\n")

            def fake_download(url, dest, **kwargs):
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(fake_zip.read_bytes())
                return dest

            with patch("wowdeck_cn.curseforge.download_file", side_effect=fake_download):
                appimage, desktop_file = install_curseforge_linux(paths)

            self.assertEqual(appimage, get_curseforge_appimage_path(paths))
            self.assertTrue(is_curseforge_installed(paths))
            self.assertTrue(bool(appimage.stat().st_mode & stat.S_IXUSR))
            self.assertIsNotNone(desktop_file)
            self.assertTrue(desktop_file.is_file())
            self.assertIn("CurseForge.AppImage", desktop_file.read_text(encoding="utf-8"))

    def test_decky_plugins_frostdeck_and_wowdeck_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            (paths.decky_root / "plugins").mkdir(parents=True)

            def fake_zip_download(plugin_id, p, mirrors, **kwargs):
                z = root / f"{plugin_id}.zip"
                folder = "FrostDeck" if plugin_id == "frostdeck" else "WoWDeck"
                with zipfile.ZipFile(z, "w") as zf:
                    zf.writestr(f"{folder}/plugin.json", '{"name": "' + folder + '"}')
                    zf.writestr(f"{folder}/main.py", "pass\n")
                return z

            with patch("wowdeck_cn.decky.download_decky_plugin_zip", side_effect=fake_zip_download):
                ok1, _, _ = install_decky_plugin("frostdeck", paths, [])
                ok2, _, _ = install_decky_plugin("wowdeck", paths, [])

            self.assertTrue(ok1)
            self.assertTrue(ok2)
            status = check_decky_status(paths)
            self.assertTrue(status.decky_installed)
            self.assertTrue(status.installed_plugins["frostdeck"])
            self.assertTrue(status.installed_plugins["wowdeck"])
            self.assertTrue(status.addon_manager_installed)

    def test_heybox_shared_prefix_and_cjk_fonts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            fake_fonts_src = root / "sys_fonts"
            fake_fonts_src.mkdir()
            (fake_fonts_src / "NotoSansCJK-Regular.ttc").write_bytes(b"FAKE_CJK_FONT")
            (fake_fonts_src / "DejaVuSans.ttf").write_bytes(b"LATIN_ONLY")

            hb_exe = paths.wine_drive_c / "Program Files" / "heyboxwow" / "heyboxwow.exe"
            hb_exe.parent.mkdir(parents=True, exist_ok=True)
            hb_exe.write_bytes(b"MZ_HEYBOX")

            self.assertEqual(find_heybox_exe(paths), hb_exe)
            appid, copied_fonts = register_heybox_shortcut(
                paths,
                hb_exe,
                "GE-Proton9-27",
                font_search_dirs=[fake_fonts_src],
            )
            self.assertGreaterEqual(appid, 0x80000000)
            self.assertEqual([p.name for p in copied_fonts], ["NotoSansCJK-Regular.ttc"])
            self.assertTrue((paths.wine_drive_c / "windows" / "Fonts" / "NotoSansCJK-Regular.ttc").is_file())

            shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf)
            hb_entries = [s for s in shortcuts if s["AppName"] == SHORTCUT_HEYBOX_NAME]
            self.assertEqual(len(hb_entries), 1)
            self.assertFalse(paths.grid_dir.exists())
            self.assertIn(str(paths.prefix_dir), hb_entries[0]["LaunchOptions"])


if __name__ == "__main__":
    unittest.main()
