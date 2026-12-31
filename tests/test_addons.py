import tempfile
import unittest
import zipfile
from pathlib import Path

from wowdeck_cn.addons import install_addon_zip, load_addons_manifest
from wowdeck_cn.net import MirrorConfig, load_mirrors, rewrite_github_url
from wowdeck_cn import get_repo_root


class TestAddonsAndMirrors(unittest.TestCase):
    def test_extract_github_archive_single_addon(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "DeckUIForever-main.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("DeckUIForever-main/DeckUIForever.toc", "## Interface: 11508\n")
                zf.writestr("DeckUIForever-main/core.lua", "print('ok')\n")

            wowf = tmp_path / "_forever_"
            installed = install_addon_zip(zip_path, wowf, fallback_name="DeckUIForever")
            self.assertEqual(installed, ["DeckUIForever"])
            self.assertTrue((wowf / "Interface" / "AddOns" / "DeckUIForever" / "DeckUIForever.toc").is_file())

    def test_extract_multi_module_addon_like_consoleport(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "ConsolePort.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("ConsolePort-3.0.0/ConsolePort/ConsolePort.toc", "## Title: ConsolePort\n")
                zf.writestr("ConsolePort-3.0.0/ConsolePort/init.lua", "")
                zf.writestr("ConsolePort-3.0.0/ConsolePort_Bar/ConsolePort_Bar.toc", "## Title: Bar\n")
                zf.writestr("ConsolePort-3.0.0/ConsolePort_Bar/bar.lua", "")

            wowf = tmp_path / "_forever_"
            installed = install_addon_zip(zip_path, wowf)
            self.assertEqual(sorted(installed), ["ConsolePort", "ConsolePort_Bar"])
            self.assertTrue((wowf / "Interface" / "AddOns" / "ConsolePort_Bar" / "ConsolePort_Bar.toc").is_file())

    def test_reject_zip_slip_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zip_path = tmp_path / "evil.zip"
            with zipfile.ZipFile(zip_path, "w") as zf:
                zf.writestr("../pwned.txt", "bad")
            with self.assertRaises(ValueError):
                install_addon_zip(zip_path, tmp_path / "_forever_")

    def test_mirror_rewrite_only_touches_github_urls(self):
        mirror = MirrorConfig(id="ghfast", name="ghfast", github_prefix="https://ghfast.top/")
        gh_url = "https://github.com/eliog/DeckForeverAddon/archive/HEAD.zip"
        self.assertEqual(rewrite_github_url(gh_url, mirror), "https://ghfast.top/" + gh_url)

        bnet_url = "https://www.battlenet.com.cn/download/getInstaller?os=win&installer=Battle.net-Setup-CN.exe"
        self.assertEqual(rewrite_github_url(bnet_url, mirror), bnet_url)

    def test_manifests_valid(self):
        addons = load_addons_manifest()
        self.assertEqual(addons["battlenet_cn"]["region_flag"], "--setregion=CN")
        self.assertEqual(addons["battlenet_cn"]["client_flavor_dir"], "_forever_")
        for pid in ("deckui_lite", "consoleport_pro", "native_clean"):
            self.assertIn(pid, addons["profiles"])

        mirrors, probe_url, timeout = load_mirrors(get_repo_root() / "manifests" / "mirrors.json")
        self.assertGreaterEqual(len(mirrors), 3)
        self.assertTrue(probe_url.startswith("https://"))
        self.assertGreater(timeout, 0)


if __name__ == "__main__":
    unittest.main()
