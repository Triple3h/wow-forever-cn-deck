import json
import os
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn.addons import load_addons_manifest
from wowdeck_cn.cli import main as cli_main
from wowdeck_cn.env import ToolState, build_deck_paths, save_state
from wowdeck_cn.mirrors import (
    load_custom_mirrors,
    load_effective_mirrors,
    remove_custom_mirror,
    resolve_mirrors_for_session,
    save_custom_mirror,
)
from wowdeck_cn.net import MirrorConfig
from wowdeck_cn.support import append_log, export_support_bundle, sanitize_text


class TestSupportAndPluggableMirrors(unittest.TestCase):
    def _make_paths(self, root: Path):
        home = root / "home"
        (home / "Desktop").mkdir(parents=True)
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "30001" / "config").mkdir(parents=True)
        (steam / "compatibilitytools.d" / "GE-Proton9-27").mkdir(parents=True)
        return build_deck_paths(home=home, steam_root=steam, game_base_dir=home / "Games" / "WoWForeverCN")

    def test_custom_mirror_persistence_auth_header_and_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            saved = save_custom_mirror(
                paths,
                mirror_id="vip_custom",
                name="VIP 专属高速源",
                github_prefix="https://cdn.example.com/gh",
                auth_token="sk_secret_token_999",
                auth_header="X-Mirror-Token",
                auth_scheme="",
                manifest_url="https://cdn.example.com/addons.json",
            )
            self.assertEqual(saved.github_prefix, "https://cdn.example.com/gh/")
            self.assertEqual(saved.build_headers()["X-Mirror-Token"], "sk_secret_token_999")

            loaded = load_custom_mirrors(paths)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].id, "vip_custom")

            effective, _, _ = load_effective_mirrors(paths)
            self.assertEqual(effective[0].id, "vip_custom")

            # 环境变量可临时覆盖为第一优先级
            with patch.dict(
                os.environ,
                {
                    "WOWDECK_MIRROR_URL": "https://env-cdn.example.com/gh",
                    "WOWDECK_MIRROR_TOKEN": "env_tok_123",
                },
            ):
                best, ordered, _ = resolve_mirrors_for_session(paths, preferred_id="auto")
                self.assertEqual(best.id, "env_custom")
                self.assertEqual(best.build_headers()["Authorization"], "Bearer env_tok_123")
                self.assertGreater(len(ordered), 2)

            self.assertTrue(remove_custom_mirror(paths, "vip_custom"))
            self.assertEqual(load_custom_mirrors(paths), [])

    def test_remote_manifest_override_merges_cleanly(self):
        merged = load_addons_manifest(
            remote_override={
                "addons": {
                    "vip_class_pack": {
                        "id": "vip_class_pack",
                        "name": "全职业手柄精调包",
                        "source_type": "direct_url",
                        "url": "https://cdn.example.com/vip_class_pack.zip",
                    }
                }
            }
        )
        self.assertIn("vip_class_pack", merged["addons"])
        self.assertIn("deck_ui_forever", merged["addons"])

    def test_export_support_bundle_redacts_all_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = self._make_paths(root)
            wowf = paths.wine_drive_c / "Program Files (x86)" / "World of Warcraft" / "_forever_"
            (wowf / "Interface" / "AddOns" / "DeckUIForever").mkdir(parents=True)
            (wowf / "WTF").mkdir(parents=True)
            (wowf / "WTF" / "Config.wtf").write_text(
                'SET portal "CN"\n'
                'SET accountName "secret_user@163.com"\n'
                'SET GamePadEnable "1"\n',
                encoding="utf-8",
            )

            save_custom_mirror(
                paths,
                github_prefix="https://vip.example.com/gh/",
                auth_token="TOP_SECRET_VIP_TOKEN",
            )
            state = ToolState(
                mirror_id="vip_custom",
                wow_forever_dir=str(wowf),
                extra={"sgdb_api_key": "SGDB_PRIVATE_KEY_888"},
            )
            save_state(paths, state)
            append_log(paths, "测试请求 Authorization: Bearer LOG_SECRET_ABC")

            bundle = export_support_bundle(paths, state)
            self.assertTrue(bundle.is_file())
            self.assertEqual(bundle.parent, paths.home / "Desktop")

            with tarfile.open(bundle, "r:gz") as tf:
                names = set(tf.getnames())
                self.assertIn("summary.txt", names)
                self.assertIn("diagnostics.json", names)
                self.assertIn("state_sanitized.json", names)
                self.assertIn("custom_mirrors_sanitized.json", names)
                self.assertIn("Config_wtf_sanitized.txt", names)
                self.assertIn("wowdeck.log", names)

                state_text = tf.extractfile("state_sanitized.json").read().decode("utf-8")
                self.assertNotIn("SGDB_PRIVATE_KEY_888", state_text)
                self.assertIn("***REDACTED***", state_text)

                cm_text = tf.extractfile("custom_mirrors_sanitized.json").read().decode("utf-8")
                self.assertNotIn("TOP_SECRET_VIP_TOKEN", cm_text)
                self.assertIn("***REDACTED***", cm_text)

                wtf_text = tf.extractfile("Config_wtf_sanitized.txt").read().decode("utf-8")
                self.assertNotIn("secret_user@163.com", wtf_text)
                self.assertIn('SET GamePadEnable "1"', wtf_text)

                log_text = tf.extractfile("wowdeck.log").read().decode("utf-8")
                self.assertNotIn("LOG_SECRET_ABC", log_text)

    def test_cli_set_mirror_and_export_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            with patch.dict(os.environ, {"WOWDECK_HOME": str(paths.home)}):
                rc1 = cli_main([
                    "--ui", "tui",
                    "--steam-root", str(paths.steam_root),
                    "--game-base", str(paths.game_base_dir),
                    "set-mirror",
                    "--url", "https://cdn.myshop.cn/gh/",
                    "--name", "店主高速源",
                    "--token", "my_token_001",
                ])
                self.assertEqual(rc1, 0)

                out_dir = Path(tmp) / "exported"
                rc2 = cli_main([
                    "--ui", "tui",
                    "--steam-root", str(paths.steam_root),
                    "--game-base", str(paths.game_base_dir),
                    "export-support",
                    "--out-dir", str(out_dir),
                ])
                self.assertEqual(rc2, 0)
                self.assertEqual(len(list(out_dir.glob("wowdeck-support-*.tar.gz"))), 1)


if __name__ == "__main__":
    unittest.main()
