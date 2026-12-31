import tempfile
import unittest
from pathlib import Path

from wowdeck_cn.vdf import (
    compute_shortcut_appid,
    make_shortcut_entry,
    parse_text_vdf,
    read_shortcuts_vdf,
    set_compat_tool_mapping,
    upsert_shortcut,
    write_shortcuts_vdf,
)


class TestVdfModule(unittest.TestCase):
    def test_shortcut_appid_high_bit_set(self):
        appid = compute_shortcut_appid('"/home/deck/Battle.net.exe"', "国服战网 (Battle.net CN)")
        self.assertGreaterEqual(appid, 0x80000000)
        self.assertLessEqual(appid, 0xFFFFFFFF)

    def test_binary_shortcuts_roundtrip_and_idempotent_upsert(self):
        with tempfile.TemporaryDirectory() as tmp:
            vdf_path = Path(tmp) / "shortcuts.vdf"
            e1 = make_shortcut_entry(
                app_name="国服战网 (Battle.net CN)",
                exe="/home/deck/Games/WoWForeverCN/cache/Battle.net-Setup-CN.exe",
                start_dir="/home/deck/Games/WoWForeverCN/cache",
                launch_options='STEAM_COMPAT_DATA_PATH="/home/deck/pfx" %command% --setregion=CN',
                tags=["魔兽世界", "Battle.net CN"],
            )
            e2 = make_shortcut_entry(
                app_name="魔兽世界：无限 (国服直进)",
                exe="/home/deck/Games/WoWForeverCN/pfx/pfx/drive_c/wowdeck_cn/launch-wowf.bat",
                start_dir="/home/deck/Games/WoWForeverCN/pfx/pfx/drive_c/wowdeck_cn",
                launch_options='STEAM_COMPAT_DATA_PATH="/home/deck/pfx" %command%',
                tags=["魔兽世界"],
            )
            write_shortcuts_vdf(vdf_path, [e1, e2], backup=False)
            loaded = read_shortcuts_vdf(vdf_path)
            self.assertEqual(len(loaded), 2)
            self.assertEqual(loaded[0]["AppName"], "国服战网 (Battle.net CN)")
            self.assertEqual(loaded[0]["appid"], e1["appid"])
            self.assertEqual(loaded[0]["tags"]["0"], "魔兽世界")
            self.assertEqual(loaded[1]["AppName"], "魔兽世界：无限 (国服直进)")

            # 幂等更新同名快捷方式不应产生重复项
            e1_updated = make_shortcut_entry(
                app_name="国服战网 (Battle.net CN)",
                exe="/home/deck/Games/WoWForeverCN/pfx/pfx/drive_c/Program Files (x86)/Battle.net/Battle.net.exe",
                start_dir="/home/deck/Games/WoWForeverCN/pfx/pfx/drive_c/Program Files (x86)/Battle.net",
                launch_options='STEAM_COMPAT_DATA_PATH="/home/deck/pfx" %command% --setregion=CN',
            )
            merged, new_id = upsert_shortcut(loaded, e1_updated)
            self.assertEqual(len(merged), 2)
            self.assertEqual(merged[0]["appid"], new_id)
            self.assertIn("Battle.net.exe", merged[0]["Exe"])

    def test_config_vdf_compat_tool_mapping_preserves_other_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.vdf"
            cfg.write_text(
                '"InstallConfigStore"\n{\n\t"Software"\n\t{\n\t\t"Valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
                '\t\t\t\t"Accounts"\n\t\t\t\t{\n\t\t\t\t\t"demo"\n\t\t\t\t\t{\n\t\t\t\t\t\t"SteamID"\t\t"7656119"\n\t\t\t\t\t}\n\t\t\t\t}\n'
                '\t\t\t}\n\t\t}\n\t}\n}\n',
                encoding="utf-8",
            )
            set_compat_tool_mapping(cfg, 3123456789, "GE-Proton9-27", backup=True)
            parsed = parse_text_vdf(cfg.read_text(encoding="utf-8"))
            steam_node = parsed["InstallConfigStore"]["Software"]["Valve"]["Steam"]
            self.assertEqual(steam_node["Accounts"]["demo"]["SteamID"], "7656119")
            self.assertEqual(steam_node["CompatToolMapping"]["3123456789"]["name"], "GE-Proton9-27")
            self.assertTrue(any(p.name.startswith("config.vdf.bak.") for p in Path(tmp).iterdir()))


if __name__ == "__main__":
    unittest.main()
