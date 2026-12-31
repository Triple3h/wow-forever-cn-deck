import tempfile
import unittest
from pathlib import Path

from wowdeck_cn.presets import (
    apply_account_cvars,
    apply_graphics_preset,
    get_first_launch_tips,
    merge_wtf_content,
    parse_wtf_cvars,
)


class TestPresetsModule(unittest.TestCase):
    def test_merge_wtf_is_idempotent_and_preserves_custom_cvars(self):
        existing = (
            'SET portal "CN"\n'
            'SET textLocale "zhCN"\n'
            'SET maxFPS "120"\n'
            'SET Sound_MasterVolume "0.4"\n'
        )
        merged = merge_wtf_content(existing, {"maxFPS": "45", "GamePadEnable": "1"})
        cvars = parse_wtf_cvars(merged)
        self.assertEqual(cvars["portal"], "CN")
        self.assertEqual(cvars["textLocale"], "zhCN")
        self.assertEqual(cvars["Sound_MasterVolume"], "0.4")
        self.assertEqual(cvars["maxFPS"], "45")
        self.assertEqual(cvars["GamePadEnable"], "1")
        # 再次合并结果完全一致
        self.assertEqual(merge_wtf_content(merged, {"maxFPS": "45", "GamePadEnable": "1"}), merged)

    def test_apply_graphics_and_account_cvars(self):
        with tempfile.TemporaryDirectory() as tmp:
            wowf = Path(tmp) / "_forever_"
            (wowf / "WTF" / "Account" / "123456#1").mkdir(parents=True)
            (wowf / "WTF" / "Account" / "SavedVariables").mkdir(parents=True)
            (wowf / "WTF" / "Config.wtf").write_text('SET portal "CN"\n', encoding="utf-8")

            cfg_path, count = apply_graphics_preset(wowf, "battery")
            self.assertGreater(count, 10)
            cvars = parse_wtf_cvars(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(cvars["portal"], "CN")
            self.assertEqual(cvars["maxFPS"], "30")
            self.assertEqual(cvars["GamePadEnable"], "1")

            modified = apply_account_cvars(wowf)
            self.assertEqual(len(modified), 1)
            self.assertEqual(modified[0].parent.name, "123456#1")
            acc_cvars = parse_wtf_cvars(modified[0].read_text(encoding="utf-8"))
            self.assertEqual(acc_cvars["autoLootDefault"], "1")

    def test_first_launch_tips_exist_for_all_profiles(self):
        for pid in ("deckui_lite", "consoleport_pro", "native_clean"):
            self.assertTrue(get_first_launch_tips(pid))


if __name__ == "__main__":
    unittest.main()
