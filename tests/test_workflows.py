import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn.cli import main as cli_main
from wowdeck_cn.env import ToolState, build_deck_paths, find_battlenet_exe, find_wow_forever_dir
from wowdeck_cn.maintenance import backup_wow_data, restore_wow_backup, run_diagnostics, uninstall_toolbox
from wowdeck_cn.steam import (
    SHORTCUT_BNET_NAME,
    SHORTCUT_WOWF_NAME,
    install_controller_template,
    register_battlenet_shortcut,
    register_direct_launch_shortcut,
)
from wowdeck_cn.vdf import read_shortcuts_vdf


class TestEndToEndWorkflows(unittest.TestCase):
    def _make_fake_deck(self, root: Path):
        home = root / "home"
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "1008611" / "config").mkdir(parents=True)
        (steam / "compatibilitytools.d" / "GE-Proton9-27").mkdir(parents=True)
        (steam / "config").mkdir(parents=True)
        game_base = home / "Games" / "WoWForeverCN"

        paths = build_deck_paths(home=home, steam_root=steam, game_base_dir=game_base)

        # 模拟玩家完成阶段一并下载了国服战网和《魔兽世界：无限》
        bnet_exe = paths.wine_drive_c / "Program Files (x86)" / "Battle.net" / "Battle.net.exe"
        bnet_exe.parent.mkdir(parents=True, exist_ok=True)
        bnet_exe.write_bytes(b"MZ_FAKE_BNET")

        wowf = paths.wine_drive_c / "Program Files (x86)" / "World of Warcraft" / "_forever_"
        (wowf / "Interface" / "AddOns" / "ExistingAddon").mkdir(parents=True)
        (wowf / "Interface" / "AddOns" / "ExistingAddon" / "ExistingAddon.toc").write_text("## Title: Old\n", encoding="utf-8")
        (wowf / "WTF").mkdir(parents=True)
        (wowf / "WTF" / "Config.wtf").write_text('SET portal "CN"\n', encoding="utf-8")
        return paths, bnet_exe, wowf

    def test_steam_shortcuts_direct_launch_backup_restore_and_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths, bnet_exe, wowf = self._make_fake_deck(Path(tmp))
            state = ToolState(game_base_dir=str(paths.game_base_dir))

            self.assertEqual(find_battlenet_exe(paths, state), bnet_exe)
            self.assertEqual(find_wow_forever_dir(paths, state), wowf)

            # 注册国服战网 + 直进无限快捷方式 + 手柄模板
            bnet_id = register_battlenet_shortcut(paths, bnet_exe, "GE-Proton9-27")
            wowf_id, launch_bat = register_direct_launch_shortcut(paths, bnet_exe, "GE-Proton9-27")
            self.assertNotEqual(bnet_id, wowf_id)
            self.assertTrue(launch_bat.is_file())
            self.assertIn("--setregion=CN", launch_bat.read_text(encoding="utf-8"))
            self.assertIn("WoWF", launch_bat.read_text(encoding="utf-8"))

            tpls = install_controller_template(paths)
            self.assertEqual(len(tpls), 2)

            shortcuts = read_shortcuts_vdf(paths.shortcuts_vdf)
            names = {s["AppName"] for s in shortcuts}
            self.assertEqual(names, {SHORTCUT_BNET_NAME, SHORTCUT_WOWF_NAME})

            # 诊断自检应识别到战网、无限客户端与快捷方式
            diags = {d.name: d for d in run_diagnostics(paths, state)}
            self.assertTrue(diags["GE-Proton 兼容层"].ok)
            self.assertTrue(diags["国服战网 (Battle.net.exe)"].ok)
            self.assertTrue(diags["《魔兽世界：无限》客户端 (_forever_)"].ok)
            self.assertTrue(diags["Steam 非 Steam 快捷方式"].ok)

            # 备份 -> 删除 AddOns -> 还原验证
            arc = backup_wow_data(paths, wowf)
            self.assertTrue(arc.is_file())
            (wowf / "Interface" / "AddOns" / "ExistingAddon" / "ExistingAddon.toc").unlink()
            restore_wow_backup(arc, wowf)
            self.assertTrue((wowf / "Interface" / "AddOns" / "ExistingAddon" / "ExistingAddon.toc").is_file())

            # 卸载只清快捷方式/模板/脚本，不动游戏本体与备份
            removed = uninstall_toolbox(paths, remove_prefix_and_game=False)
            self.assertTrue(removed)
            self.assertEqual(read_shortcuts_vdf(paths.shortcuts_vdf), [])
            self.assertTrue(wowf.is_dir())
            self.assertTrue(arc.is_file())

    def test_cli_dry_run_and_diagnose(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths, _, wowf = self._make_fake_deck(Path(tmp))
            with patch.dict("os.environ", {"WOWDECK_HOME": str(paths.home)}):
                rc1 = cli_main(["--ui", "tui", "--steam-root", str(paths.steam_root), "--game-base", str(paths.game_base_dir), "diagnose"])
                self.assertEqual(rc1, 0)

                rc2 = cli_main([
                    "--ui", "tui", "--dry-run",
                    "--steam-root", str(paths.steam_root),
                    "--game-base", str(paths.game_base_dir),
                    "phase1",
                ])
                self.assertEqual(rc2, 0)

                rc3 = cli_main([
                    "--ui", "tui", "--dry-run",
                    "--steam-root", str(paths.steam_root),
                    "--game-base", str(paths.game_base_dir),
                    "phase2", "--profile", "deckui_lite", "--preset", "balanced", "--wow-dir", str(wowf),
                ])
                self.assertEqual(rc3, 0)


if __name__ == "__main__":
    unittest.main()
