from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from wowdeck_cn import get_repo_root
from wowdeck_cn.addons import install_addon_zip
from wowdeck_cn.cli import main as cli_main
from wowdeck_cn.discovery import choose_environment, for_exe, mode_paths, scan, target_game
from wowdeck_cn.env import ToolState, build_deck_paths, find_battlenet_exe, find_wow_forever_dir, load_state
from wowdeck_cn.heybox import find_heybox_exe
from wowdeck_cn.maintenance import list_backups, run_diagnostics, uninstall_toolbox
from wowdeck_cn.steam import SHORTCUT_BNET_NAME, register_battlenet_shortcut, register_direct_launch_shortcut
from wowdeck_cn.vdf import make_shortcut_entry, read_shortcuts_vdf, set_compat_tool_mapping, write_shortcuts_vdf
from wowdeck_cn.webui import build_state_snapshot, dispatch_action
from wowdeck_cn.workflows import mount_heybox, run_phase1_prepare_battlenet, run_phase2_setup_forever


class TestExistingEnvironment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.paths = build_deck_paths(home=self.home, steam_root=self.home / "Steam", steam_user_id="111")
        self.paths.config_dir = self.home / "config"
        self.ui = Mock(mode_name="web")
        library = self.home / "SD Card"
        self.prefix = library / "steamapps/compatdata/123"
        self.touch(self.paths.steam_root / "steamapps/libraryfolders.vdf",
                   f'"libraryfolders" {{ "1" {{ "path" "{library}" }} }}')
        self.base = self.prefix / "pfx/drive_c/Program Files (x86)"
        self.bnet = self.touch(self.base / "Battle.net/Battle.net.exe")
        self.wow = self.touch(self.base / "World of Warcraft/_forever_/Wow.exe").parent
        self.hb = self.touch(self.base / "heyboxwow/heyboxwow.exe")
        self.state = ToolState()

    def touch(self, path, text=""):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def shortcut(self, exe, name="我的入口", options=""):
        return make_shortcut_entry(app_name=name, exe=str(exe), start_dir=str(exe.parent), launch_options=options)

    def assert_covers(self, appid, theme):
        originals = get_repo_root() / "assets/steam" / theme
        for suffix, name in (("p.png", "capsule.png"), (".png", "wide.png"),
                             ("_hero.jpg", "hero.jpg"), ("_logo.png", "logo.png")):
            self.assertEqual((self.paths.grid_dir / f"{appid}{suffix}").read_bytes(),
                             (originals / name).read_bytes())

    def test_existing_artwork_on_launch_and_selection(self):
        direct = self.shortcut(self.bnet, "无限", '--exec="launch WoWF"')
        entries = [self.shortcut(self.bnet), direct,
                   self.shortcut(self.bnet, "正式服", '--exec="launch WoW"'),
                   self.shortcut(self.touch(self.wow.parent / "_retail_/Wow.exe"), "另一个版本"),
                   self.shortcut(self.hb, "战网")]
        write_shortcuts_vdf(self.paths.shortcuts_vdf, entries)
        before = self.paths.shortcuts_vdf.read_bytes()
        with patch("wowdeck_cn.cli.build_deck_paths", return_value=self.paths), \
             patch("wowdeck_cn.cli.run_web_ui", return_value=0), \
             patch("wowdeck_cn.cli.sys.platform", "linux"), \
             patch("wowdeck_cn.artwork._sgdb_get", side_effect=AssertionError):
            cli_main(["--ui", "web", "--dry-run"])
            dispatch_action(self.paths, "environment", {"mode": "reuse"}, True, self.ui)
            self.assertFalse(self.paths.grid_dir.exists())
            cli_main(["--ui", "web"])
        self.assert_covers(entries[0]["appid"], "battlenet")
        self.assert_covers(direct["appid"], "wow_forever")
        self.assertEqual(len(list(self.paths.grid_dir.iterdir())), 8)
        self.assertFalse(self.paths.state_file.exists())
        (self.paths.grid_dir / f'{direct["appid"]}p.png').unlink()
        dispatch_action(self.paths, "environment", {"mode": "reuse"}, False, self.ui)
        self.assert_covers(direct["appid"], "wow_forever")
        self.assertNotIn("wowf_appid", load_state(self.paths).extra)
        self.assertEqual(self.paths.shortcuts_vdf.read_bytes(), before)
        self.assertFalse(self.paths.steam_config_vdf.exists())

    def test_repair_preserves_existing_images_and_restores_missing(self):
        bnet = self.shortcut(self.bnet)
        wow = self.shortcut(self.wow / "Wow.exe")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [bnet, wow])
        grid = self.paths.grid_dir
        custom = self.touch(grid / f'{bnet["appid"]}p.JPG', "mine")
        logo = self.touch(grid / f'{wow["appid"]}_logo.png', "my logo")
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            dispatch_action(self.paths, "repair", {}, False, self.ui)
            self.assertFalse((grid / f'{bnet["appid"]}p.png').exists())
            self.assertEqual(custom.read_text(), "mine")
            self.assertEqual(logo.read_text(), "my logo")
            before = {p: p.stat().st_mtime_ns for p in grid.iterdir()}
            self.assertEqual(len(before), 8)
            wide = grid / f'{wow["appid"]}.png'
            wide.unlink()
            before.pop(wide)
            dispatch_action(self.paths, "repair", {}, False, self.ui)
            self.assertTrue(wide.is_file())
            self.assertEqual(before, {p: p.stat().st_mtime_ns for p in before})

    def test_selected_game_without_battlenet(self):
        self.bnet.unlink()
        wow = self.shortcut(self.wow / "Wow.exe")
        other = self.shortcut(self.touch(self.home / "Games/_forever_/Wow.exe"))
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [wow, other])
        dispatch_action(self.paths, "environment", {"mode": "addons", "wow": str(self.wow)}, False, self.ui)
        self.assert_covers(wow["appid"], "wow_forever")
        self.assertEqual(len(list(self.paths.grid_dir.iterdir())), 4)
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [wow, other])

    def configure(self, state, **kwargs):
        with patch("wowdeck_cn.workflows.resolve_ordered_mirrors", return_value=[]), \
             patch("wowdeck_cn.addons.download_file", side_effect=AssertionError("不应联网")):
            return run_phase2_setup_forever(self.paths, state, self.ui, profile_id="native_clean",
                                            graphics_preset="balanced", install_decky_input=False, **kwargs)

    def test_scan_readonly_other_versions_and_stale_installer(self):
        retail = self.touch(self.wow.parent / "_retail_/Wow.exe").parent
        classic = self.touch(self.wow.parent / "_classic_/Wow.exe").parent
        self.state.extra["heybox_exe"] = str(self.touch(self.home / "Setup.exe"))
        before = set(self.home.rglob("*"))
        inventory = scan(self.paths, self.state)
        self.assertEqual(inventory.bnet, [self.bnet])
        self.assertEqual(inventory.wow, [self.wow])
        self.assertEqual(set(inventory.other), {classic, retail})
        self.assertEqual(find_heybox_exe(self.paths, self.state), self.hb)
        self.assertEqual(set(self.home.rglob("*")), before)
        (self.wow / "Wow.exe").unlink()
        self.assertIsNone(find_wow_forever_dir(self.paths))
        for path in (retail, classic, self.wow, self.home):
            with self.assertRaises(ValueError):
                self.configure(self.state, wow_dir_override=path)
        self.assertFalse(self.paths.backup_dir.exists())

    def test_multiple_and_unmounted_do_not_fall_back(self):
        self.touch(self.paths.wine_drive_c / "Battle.net/Battle.net.exe")
        self.touch(self.paths.wine_drive_c / "World of Warcraft/_forever_/Wow.exe")
        self.assertIsNone(find_battlenet_exe(self.paths))
        with self.assertRaises(ValueError):
            run_phase1_prepare_battlenet(self.paths, self.state, self.ui)
        with self.assertRaises(ValueError):
            self.configure(self.state)
        selected = choose_environment(self.paths, self.state, "reuse", bnet=self.bnet, wow=self.wow.parent)
        self.assertEqual(target_game(self.paths, selected), self.wow)
        self.prefix.rename(self.prefix.with_name("unmounted"))
        with self.assertRaises(ValueError):
            self.configure(selected)
        with self.assertRaises(ValueError):
            run_phase1_prepare_battlenet(self.paths, selected, self.ui)
        self.assertFalse(self.paths.shortcuts_vdf.exists())

    def test_reuse_no_download_no_rebinding_and_repeat(self):
        existing = self.shortcut(self.bnet, options="MY_SETTING=1 %command%")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [existing])
        set_compat_tool_mapping(self.paths.steam_config_vdf, existing["appid"], "Original-Proton")
        before = self.paths.steam_config_vdf.read_bytes()
        with patch("wowdeck_cn.workflows.resolve_ordered_mirrors", side_effect=AssertionError), \
             patch("wowdeck_cn.workflows.download_battlenet_cn_installer", side_effect=AssertionError), \
             patch("wowdeck_cn.artwork.download_file", side_effect=AssertionError):
            result = run_phase1_prepare_battlenet(self.paths, self.state, self.ui)
        self.assert_covers(existing["appid"], "battlenet")
        self.assertEqual(result["proton_name"], "Original-Proton")
        self.assertEqual(self.paths.steam_config_vdf.read_bytes(), before)
        self.assertFalse(self.paths.prefix_dir.exists())
        self.touch(self.wow / "Interface/AddOns/DeckForeverAddon/user.lua", "custom")
        first = self.configure(self.state)
        self.assertFalse(first["failed_addons"])
        self.assert_covers(first["direct_appid"], "wow_forever")
        second = self.configure(self.state)
        self.assertEqual(first["direct_appid"], second["direct_appid"])
        original, direct = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual(original, existing)
        self.assertIn(str(self.prefix), direct["LaunchOptions"])
        self.assertEqual(self.paths.steam_config_vdf.read_text().count("Original-Proton"), 2)
        self.assertFalse((self.prefix / "pfx/drive_c/wowdeck_cn").exists())
        uninstall_toolbox(self.paths, remove_prefix_and_game=True)
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [existing])
        self.assertTrue(self.bnet.exists())

    def test_custom_target_and_prefix_from_shortcut(self):
        custom = self.touch(self.home / "Custom/Battle.net.exe")
        custom_prefix = self.home / "Other Prefix"
        (custom_prefix / "pfx/drive_c").mkdir(parents=True)
        old = self.shortcut(custom, options=f'STEAM_COMPAT_DATA_PATH="{custom_prefix}" %command%')
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [old])
        self.assertIn(custom, scan(self.paths).bnet)
        self.assertEqual(for_exe(self.paths, custom).prefix_dir, custom_prefix)

    def test_existing_container_without_steam_launcher_adds_only_wow(self):
        self.state.extra["bnet_appid"] = 999
        result = run_phase1_prepare_battlenet(self.paths, self.state, self.ui)
        self.assertIsNone(result["appid"])
        self.assertNotIn("bnet_appid", self.state.extra)
        self.assertFalse(self.paths.shortcuts_vdf.exists())
        self.assertFalse(self.paths.steam_config_vdf.exists())
        first = self.configure(self.state)
        self.assertTrue(first["direct_appid"])
        self.assertEqual(self.configure(self.state)["direct_appid"], first["direct_appid"])
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            dispatch_action(self.paths, "repair", {}, False, self.ui)
        direct, = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual(direct["appid"], first["direct_appid"])
        self.assertIn("launch-wowf.bat", direct["Exe"])
        self.assertIn(str(self.prefix), direct["LaunchOptions"])
        self.assertNotIn("bnet_appid", load_state(self.paths).extra)
        self.assert_covers(direct["appid"], "wow_forever")
        checks = {item.name: item for item in run_diagnostics(self.paths, self.state)}
        shortcuts = checks["Steam 非 Steam 快捷方式"]
        self.assertTrue(shortcuts.ok)
        self.assertIn("沿用原启动方式", shortcuts.detail)

    def test_repair_existing_container_does_not_add_bnet_even_without_game(self):
        other = self.shortcut(self.touch(self.home / "BitOfJoy/start.sh"), "BattleNet")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [other])
        (self.wow / "Wow.exe").unlink()
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            dispatch_action(self.paths, "repair", {}, False, self.ui)
            self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [other])
            self.touch(self.wow / "Wow.exe")
            dispatch_action(self.paths, "repair", {}, False, self.ui)
        original, direct = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual(original, other)
        self.assertIn("launch-wowf.bat", direct["Exe"])
        self.assertNotIn("bnet_appid", load_state(self.paths).extra)

    def test_lgc_original_appid_wins_over_exe_location_and_other_products(self):
        drive = self.home / "BitOfJoy/BattleNet_drive_c"
        drive.parent.mkdir()
        drive.symlink_to(self.prefix / "pfx/drive_c", target_is_directory=True)
        alias = drive / self.bnet.relative_to(self.prefix / "pfx/drive_c")
        original = self.shortcut(alias, "BattleNet")
        other = self.shortcut(alias, "其他游戏", f'STEAM_COMPAT_DATA_PATH="{self.prefix}" %command% --exec="launch WoW"')
        active = self.paths.steam_root / "steamapps/compatdata" / str(original["appid"])
        (active / "pfx/drive_c").mkdir(parents=True)
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [other, original])
        set_compat_tool_mapping(self.paths.steam_config_vdf, original["appid"], "LGC-Proton")
        state = choose_environment(self.paths, self.state, "reuse", bnet=alias, wow=self.wow)
        self.assertEqual(for_exe(self.paths, Path(state.battlenet_exe)).prefix_dir, active)
        self.configure(state)
        first, second, direct = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual([first, second], [other, original])
        self.assertEqual(state.extra["bnet_appid"], original["appid"])
        self.assertIn(f'STEAM_COMPAT_DATA_PATH="{active}"', direct["LaunchOptions"])
        self.assertEqual(self.paths.steam_config_vdf.read_text().count("LGC-Proton"), 2)

    def test_lgc_drive_alias_without_appid_folder(self):
        drive = self.home / "BitOfJoy/BattleNet_drive_c"
        drive.parent.mkdir()
        drive.symlink_to(self.prefix / "pfx/drive_c", target_is_directory=True)
        alias = drive / self.bnet.relative_to(self.prefix / "pfx/drive_c")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [self.shortcut(alias, "BattleNet")])
        self.assertEqual(for_exe(self.paths, alias).prefix_dir, self.prefix)
        self.configure(self.state)
        original, direct = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertIn(str(self.prefix), direct["LaunchOptions"])
        self.assertIn(r'C:\Program Files (x86)\Battle.net\Battle.net.exe',
                      Path(direct["Exe"].strip('"')).read_text())
        self.assertFalse(self.paths.prefix_dir.exists())

    def test_lgc_unresolved_drive_keeps_original_only(self):
        base = self.home / "BitOfJoy/BattleNet_drive_c/Program Files (x86)"
        exe = self.touch(base / "Battle.net/Battle.net.exe")
        game = self.touch(base / "World of Warcraft/_forever_/WowF.exe").parent
        old = self.shortcut(exe, "BattleNet")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [old])
        self.assertIn(game, scan(self.paths).wow)
        state = choose_environment(self.paths, self.state, "reuse", bnet=exe, wow=game)
        self.assertIsNone(self.configure(state)["direct_appid"])
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            dispatch_action(self.paths, "repair", {}, False, self.ui)
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [old])
        self.assertFalse(self.paths.prefix_dir.exists())
        self.assertNotIn("wowf_appid", load_state(self.paths).extra)

    def test_repair_retargets_only_unchanged_toolbox_direct_entry(self):
        old_id, old_script = register_direct_launch_shortcut(self.paths, self.bnet, "GE-Proton", game=self.wow)
        direct, = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        direct = {key.lower(): value for key, value in direct.items()}
        drive = self.home / "BitOfJoy/BattleNet_drive_c"
        drive.parent.mkdir()
        drive.symlink_to(self.prefix / "pfx/drive_c", target_is_directory=True)
        alias = drive / self.bnet.relative_to(self.prefix / "pfx/drive_c")
        original = self.shortcut(alias, "BattleNet")
        active = self.paths.steam_root / "steamapps/compatdata" / str(original["appid"])
        (active / "pfx/drive_c").mkdir(parents=True)
        cover = self.touch(self.paths.grid_dir / f"{old_id}p.png", "my cover")
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [original, direct])
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            for _ in range(2):
                dispatch_action(self.paths, "repair", {}, False, self.ui)
                kept, repaired = read_shortcuts_vdf(self.paths.shortcuts_vdf)
                self.assertEqual(kept, original)
                self.assertEqual(repaired["appid"], old_id)
                self.assertIn(str(active), repaired["launchoptions"])
                self.assertNotIn(str(old_script), repaired["exe"])
                self.assertTrue(Path(repaired["exe"].strip('"')).is_file())
                self.assertNotIn("Exe", repaired)
                self.assertEqual(cover.read_text(), "my cover")
        uninstall_toolbox(self.paths)
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [original])

    def test_conflicting_or_unmounted_launcher_prefix_does_not_guess(self):
        first = self.shortcut(self.bnet, "BattleNet")
        another = self.home / "Another Prefix"
        second = self.shortcut(self.bnet, "第二入口", f'STEAM_COMPAT_DATA_PATH="{another}" %command%')
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [second])
        self.assertIsNone(for_exe(self.paths, self.bnet).compat_data)
        (another / "pfx/drive_c").mkdir(parents=True)
        for entries in ([first, second], [second, first]):
            write_shortcuts_vdf(self.paths.shortcuts_vdf, entries)
            self.assertIsNone(for_exe(self.paths, self.bnet).compat_data)
            self.assertIsNone(self.configure(self.state)["direct_appid"])
            self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), entries)

    def test_repair_preserves_custom_direct_options(self):
        register_direct_launch_shortcut(self.paths, self.bnet, "GE-Proton", game=self.wow)
        custom, = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        custom["LaunchOptions"] += " --custom"
        original = self.shortcut(self.bnet, "BattleNet")
        active = self.paths.steam_root / "steamapps/compatdata" / str(original["appid"])
        (active / "pfx/drive_c").mkdir(parents=True)
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [original, custom])
        with patch("wowdeck_cn.workflows.ensure_desktop_shortcuts"):
            dispatch_action(self.paths, "repair", {}, False, self.ui)
        kept, unchanged, new = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual([kept, unchanged], [original, custom])
        self.assertIn(str(active), new["LaunchOptions"])

    def test_same_name_different_target_survives_uninstall(self):
        old = self.shortcut(self.home / "user.exe", SHORTCUT_BNET_NAME)
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [old])
        register_battlenet_shortcut(self.paths, self.bnet, "GE-Proton")
        self.assertEqual(len(read_shortcuts_vdf(self.paths.shortcuts_vdf)), 2)
        uninstall_toolbox(self.paths)
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [old])

    def test_addons_only_preserves_existing_data(self):
        config = self.touch(self.wow / "WTF/Config.wtf", 'SET GamePadEnable "0"')
        account = self.touch(self.wow / "WTF/Account/1/config-cache.wtf", "mine")
        addon = self.touch(self.wow / "Interface/AddOns/DeckForeverAddon/user.lua", "mine")
        state = choose_environment(self.paths, self.state, "addons")
        with patch("wowdeck_cn.workflows.install_wowdeck_input") as decky:
            result = self.configure(state)
            decky.assert_not_called()
        self.assertFalse(result["applied_preset"])
        self.assertEqual(result["skipped_folders"], ["DeckForeverAddon"])
        self.assertEqual(config.read_text(), 'SET GamePadEnable "0"')
        self.assertEqual((account.read_text(), addon.read_text()), ("mine", "mine"))
        self.assertTrue(list_backups(self.paths))
        self.assertFalse(self.paths.shortcuts_vdf.exists())
        self.assertFalse(self.paths.steam_config_vdf.exists())
        self.assertFalse(self.paths.prefix_dir.exists())

    def test_multi_folder_addon_skips_collision(self):
        archive = self.home / "Addon.zip"
        target = self.touch(self.wow / "Interface/AddOns/Old/Old.toc", "mine")
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("Old/Old.toc", "new")
            zf.writestr("Extra/Extra.toc", "new")
        self.assertEqual(install_addon_zip(archive, self.wow, preserve_existing=True), ["Extra"])
        self.assertEqual(target.read_text(), "mine")

    def test_isolation_and_web_selection(self):
        snapshot = build_state_snapshot(self.paths, Mock())
        self.assertEqual(snapshot["environment"]["candidates"]["wow"], [str(self.wow)])
        dispatch_action(self.paths, "environment", {"mode": "addons"}, True, self.ui)
        self.assertFalse(self.paths.state_file.exists())
        dispatch_action(self.paths, "environment", {"mode": "isolated"}, False, self.ui)
        state = load_state(self.paths)
        self.assertFalse(scan(self.paths, state).bnet)
        self.assertIsNone(find_wow_forever_dir(self.paths, state))
        self.assertIsNone(find_heybox_exe(self.paths, state))
        self.assertNotEqual(mode_paths(self.paths, state).prefix_dir, self.prefix)
        with self.assertRaises(ValueError):
            self.configure(state, wow_dir_override=self.wow)
        with self.assertRaises(ValueError):
            dispatch_action(self.paths, "environment", {"mode": "reuse", "wow": str(self.home)}, False, self.ui)
        self.assertEqual(load_state(self.paths).extra["environment_mode"], "isolated")
        self.assertFalse(self.paths.shortcuts_vdf.exists())

    def test_isolated_installer_transitions_without_touching_external_install(self):
        old = self.shortcut(self.bnet, SHORTCUT_BNET_NAME)
        write_shortcuts_vdf(self.paths.shortcuts_vdf, [old])
        (self.paths.compat_tools_dir / "GE-Proton9-27").mkdir(parents=True)
        setup = self.touch(self.paths.cache_dir / "Battle.net-Setup-CN.exe")
        state = choose_environment(self.paths, self.state, "isolated")
        independent = mode_paths(self.paths, state)
        with patch("wowdeck_cn.workflows.download_battlenet_cn_installer", return_value=setup) as download:
            run_phase1_prepare_battlenet(self.paths, state, self.ui)
            self.assertEqual(download.call_count, 1)
            self.assert_covers(state.extra["bnet_appid"], "battlenet")
            bnet = self.touch(independent.wine_drive_c / "Battle.net/Battle.net.exe")
            run_phase1_prepare_battlenet(self.paths, state, self.ui)
            self.assertEqual(download.call_count, 1)
        first, second = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertEqual(first, old)
        self.assert_covers(second["appid"], "battlenet")
        self.assertFalse((self.paths.grid_dir / f'{old["appid"]}p.png').exists())
        self.assertIn(str(bnet), second["Exe"])
        self.assertIn(str(independent.prefix_dir), second["LaunchOptions"])
        uninstall_toolbox(independent, remove_prefix_and_game=True)
        self.assertFalse(independent.prefix_dir.exists())
        self.assertTrue(self.bnet.exists())
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), [old])

    def test_existing_direct_and_launcher_alias(self):
        launcher = self.touch(self.bnet.with_name("Battle.net Launcher.exe"))
        existing = [self.shortcut(launcher), self.shortcut(self.wow / "Wow.exe", "我的无限")]
        write_shortcuts_vdf(self.paths.shortcuts_vdf, existing)
        self.touch(self.wow / "Interface/AddOns/DeckForeverAddon/custom.lua")
        self.assertEqual(len(scan(self.paths).bnet), 1)
        self.configure(self.state)
        self.assert_covers(existing[0]["appid"], "battlenet")
        self.assert_covers(existing[1]["appid"], "wow_forever")
        self.assertEqual(read_shortcuts_vdf(self.paths.shortcuts_vdf), existing)
        self.assertFalse(self.paths.steam_config_vdf.exists())

    def test_heybox_existing_and_installer_transition(self):
        self.hb.unlink()
        setup = self.touch(self.home / "HeyboxSetup.exe")
        with patch("wowdeck_cn.heybox.install_cjk_fonts_to_prefix", return_value=[]):
            mount_heybox(self.paths, self.state, self.ui, setup)
            self.touch(self.hb)
            mount_heybox(self.paths, self.state, self.ui)
            mount_heybox(self.paths, self.state, self.ui)
        entry, = read_shortcuts_vdf(self.paths.shortcuts_vdf)
        self.assertIn(str(self.hb), entry["Exe"])
        self.assertIn(str(self.prefix), entry["LaunchOptions"])
