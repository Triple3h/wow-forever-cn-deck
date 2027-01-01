from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

from wowdeck_cn import __version__
from wowdeck_cn.env import ToolState, build_deck_paths, save_state
from wowdeck_cn.net import MirrorConfig
from wowdeck_cn.updater import RemoteVersionInfo
from wowdeck_cn.webui import create_webui_server, dispatch_action


class TestWebUI(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        home = root / "home"
        (home / "Desktop").mkdir(parents=True)
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "1001" / "config").mkdir(parents=True)
        self.paths = build_deck_paths(
            home=home,
            steam_root=steam,
            game_base_dir=home / "Games" / "WoWForeverCN",
        )
        self.paths.config_dir = home / ".config" / "wow-forever-cn-deck"
        self.token = "test_secret_token_wowdeck_12345"
        self.server = create_webui_server(
            self.paths,
            port=0,
            keep_alive=True,
            session_token=self.token,
        )
        self.port = self.server.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server._stop_event.set()
        self.server.shutdown()
        self.server.server_close()
        self._tmp.cleanup()

    def _req(self, path: str, *, method: str = "GET", headers: dict | None = None, body: dict | None = None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=hdrs, method=method)
        return urllib.request.urlopen(req, timeout=5)

    def test_token_and_origin_security(self):
        # 无 Token 访问首页或 API 必须返回 403
        with self.assertRaises(urllib.error.HTTPError) as ctx1:
            self._req("/")
        self.assertEqual(ctx1.exception.code, 403)
        ctx1.exception.close()

        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._req("/api/state")
        self.assertEqual(ctx2.exception.code, 403)
        ctx2.exception.close()

        # 跨站 Origin 访问 POST 接口必须返回 403
        with self.assertRaises(urllib.error.HTTPError) as ctx3:
            self._req(
                "/api/heartbeat",
                method="POST",
                headers={"X-WowDeck-Token": self.token, "Origin": "https://evil.example"},
                body={},
            )
        self.assertEqual(ctx3.exception.code, 403)
        ctx3.exception.close()

        # 带正确 Token 可正常获取首页、图标与状态
        with self._req(f"/?token={self.token}") as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn(self.token, html)
            self.assertIn("魔兽世界：无限", html)

        with self._req("/assets/icon.svg") as resp:
            svg = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("<svg", svg)

        with self._req("/assets/hero") as resp:
            hero_bytes = resp.read()
            self.assertEqual(resp.status, 200)
            self.assertGreater(len(hero_bytes), 4000)

    def test_startup_update_is_authenticated_read_only_and_uses_preferred_mirror(self):
        save_state(self.paths, ToolState(mirror_id="chosen"))
        before = self.paths.state_file.read_bytes()
        mirrors = [MirrorConfig("direct", "GitHub", ""),
                   MirrorConfig("chosen", "镜像", "https://mirror.invalid/", auth_token="private")]
        with patch("wowdeck_cn.webui.get_repo_root", return_value=self.paths.home), \
             patch("wowdeck_cn.webui.load_effective_mirrors", return_value=(mirrors, "", 6)), \
             patch("wowdeck_cn.updater.fetch_json", return_value={
                 "version": "9.0.0", "notes": "新版说明", "archive_url": "https://example.invalid/",
             }) as fetch, patch("wowdeck_cn.webui.perform_self_update") as install:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._req("/api/startup-update")
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()
            fetch.assert_not_called()
            with self._req("/api/startup-update", headers={"X-WowDeck-Token": self.token}) as resp:
                self.assertEqual(json.load(resp), {"update": {"version": "9.0.0", "notes": "新版说明"}})
            fetch.assert_called_once()
            self.assertTrue(fetch.call_args.args[0].startswith("https://mirror.invalid/https://raw."))
            self.assertEqual(fetch.call_args.kwargs["headers"]["Authorization"], "Bearer private")
            install.assert_not_called()
            self.assertFalse(self.server.jobs.status()["running"])
            self.assertEqual(self.paths.state_file.read_bytes(), before)

    def test_startup_update_silent_when_offline_current_older_or_invalid(self):
        with patch("wowdeck_cn.webui.get_repo_root", return_value=self.paths.home), \
             patch("wowdeck_cn.webui.check_remote_version") as check:
            check.side_effect = [RuntimeError("offline")] + [
                RemoteVersionInfo(version, "example/tool", "main")
                for version in (__version__, "0.0.1", "broken99")
            ]
            for _ in range(4):
                with self._req("/api/startup-update", headers={"X-WowDeck-Token": self.token}) as resp:
                    self.assertIsNone(json.load(resp)["update"])
            self.assertEqual(check.call_count, 4)

    def test_startup_update_skips_git_checkout_and_dry_run(self):
        (self.paths.home / ".git").mkdir()
        with patch("wowdeck_cn.webui.get_repo_root", return_value=self.paths.home), \
             patch("wowdeck_cn.webui.check_remote_version") as check:
            for dry_run in (False, True):
                self.server.dry_run = dry_run
                with self._req("/api/startup-update", headers={"X-WowDeck-Token": self.token}) as resp:
                    self.assertIsNone(json.load(resp)["update"])
                if not dry_run:
                    (self.paths.home / ".git").rmdir()
            check.assert_not_called()

    def test_slow_update_check_does_not_block_state_or_other_actions(self):
        started, release = threading.Event(), threading.Event()
        headers = {"X-WowDeck-Token": self.token}
        def slow_check(paths):
            started.set()
            release.wait(timeout=5)

        def request_update():
            with self._req("/api/startup-update", headers=headers) as resp:
                resp.read()

        with patch("wowdeck_cn.webui.startup_update", side_effect=slow_check):
            worker = threading.Thread(target=request_update)
            worker.start()
            try:
                self.assertTrue(started.wait(timeout=2))
                with self._req("/api/state", headers=headers) as resp:
                    self.assertFalse(json.load(resp)["job"]["running"])
                with self._req("/api/action", method="POST", headers=headers,
                               body={"action": "self_update", "dry_run": True}) as resp:
                    self.assertEqual(resp.status, 202)
                self.assertTrue(worker.is_alive())
            finally:
                release.set()
                worker.join(timeout=3)

    def test_one_click_update_only_installs_the_confirmed_version(self):
        info = RemoteVersionInfo("9.0.0", "example/tool", "main")
        with patch("wowdeck_cn.webui.resolve_ordered_mirrors", return_value=[]), \
             patch("wowdeck_cn.webui.check_remote_version", return_value=info), \
             patch("wowdeck_cn.webui.perform_self_update", return_value={"message": "已更新"}) as install:
            dispatch_action(self.paths, "self_update", {"expected_version": "9.0.0"}, True, Mock())
            with self.assertRaisesRegex(ValueError, "版本已变化"):
                dispatch_action(self.paths, "self_update", {"expected_version": "8.0.0"}, False, Mock())
            install.assert_not_called()
            result = dispatch_action(self.paths, "self_update", {"expected_version": "9.0.0"}, False, Mock())
            install.assert_called_once_with(self.paths, [], remote_info=info)
            self.assertEqual(result["summary"], "已更新")

    def test_game_detection_waits_for_forever_and_respects_environment(self):
        def detect():
            with self._req("/api/game-detection", headers={"X-WowDeck-Token": self.token}) as resp:
                return json.load(resp)["status"]

        with self.assertRaises(urllib.error.HTTPError) as denied:
            self._req("/api/game-detection")
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()

        root = self.paths.wine_drive_c / "Program Files (x86)/World of Warcraft"
        game = root / "_forever_"
        game.mkdir(parents=True)
        (root / "_retail_").mkdir()
        (root / "_retail_/Wow.exe").touch()
        with patch("wowdeck_cn.webui.run_diagnostics", side_effect=AssertionError("不应运行完整体检")):
            self.assertEqual(detect(), "waiting")
            (game / "WoWF.exe").touch()
            self.assertEqual(detect(), "unknown")
            self.assertFalse(self.paths.state_file.exists())
            self.assertFalse((game / "Interface").exists())

            other = self.paths.home / "Games/_forever_"
            other.mkdir(parents=True)
            (other / "Wow.exe").touch()
            self.assertEqual(detect(), "choose")
            save_state(self.paths, ToolState(wow_forever_dir=str(game)))
            self.assertEqual(detect(), "unknown")
            (game / "WoWF.exe").unlink()
            self.assertEqual(detect(), "choose")
            save_state(self.paths, ToolState(extra={"environment_mode": "isolated"}))
            self.assertEqual(detect(), "waiting")

    def test_download_progress_before_client_appears_and_after_pause(self):
        from test_battlenet import field, record

        def get(path):
            with self._req(path, headers={"X-WowDeck-Token": self.token}) as resp:
                return json.load(resp)

        exe = self.paths.wine_drive_c / "Battle.net/Battle.net.exe"
        exe.parent.mkdir(parents=True)
        exe.touch()
        db = self.paths.wine_drive_c / "ProgramData/Battle.net/Agent/product.db"
        db.parent.mkdir(parents=True)
        db.write_bytes(record(update=field(4, 10_000_000_000) + field(5, 2_500_000_000)))
        probe = get("/api/game-detection")
        self.assertEqual(probe["status"], "incomplete")
        self.assertEqual(probe["wow_forever_dir"], "")
        self.assertEqual(probe["download_progress"], {
            "fraction": 0.75, "remaining_bytes": 2_500_000_000, "backfill": False,
        })
        self.assertEqual(get("/api/state")["detected"]["download_progress"], probe["download_progress"])
        db.write_bytes(record())
        self.assertEqual(get("/api/game-detection")["status"], "waiting")

        game = self.paths.wine_drive_c / "Program Files (x86)/World of Warcraft/_forever_"
        game.mkdir(parents=True)
        (game / "Wow.exe").write_bytes(b"MZ")
        db.write_bytes(record(backfill=field(1, 0.5) + field(3, 1) + field(5, 1024)))
        detected = get("/api/state")["detected"]
        self.assertEqual(detected["game_status"], "paused")
        self.assertEqual(detected["download_progress"], {
            "fraction": 0.5, "remaining_bytes": 1024, "backfill": True,
        })
        db.write_bytes(record())
        self.assertIsNone(get("/api/game-detection")["download_progress"])

    def test_download_status_follows_agent_and_guards_configuration(self):
        from test_battlenet import field, record

        def get(path):
            with self._req(path, headers={"X-WowDeck-Token": self.token}) as resp:
                return json.load(resp)

        game = self.paths.wine_drive_c / "Program Files (x86)/World of Warcraft/_forever_"
        game.mkdir(parents=True)
        (game / "Wow.exe").write_bytes(b"MZ")
        db = self.paths.wine_drive_c / "ProgramData/Battle.net/Agent/product.db"
        db.parent.mkdir(parents=True)
        for data, status in [(record(update=field(5, 42)), "incomplete"),
                             (record(backfill=field(3, 1)), "paused"),
                             (record()[:-1], "unknown"), (record(), "complete")]:
            db.write_bytes(data)
            self.assertEqual(get("/api/game-detection")["status"], status)
            self.assertEqual(get("/api/state")["detected"]["game_status"], status)
            with patch("wowdeck_cn.webui.run_phase2_setup_forever") as setup:
                params = {"wow_dir": str(game)}
                if status in ("incomplete", "paused"):
                    with self.assertRaisesRegex(ValueError, "尚未完成"):
                        dispatch_action(self.paths, "phase2", dict(params, download_confirmed=True), False, Mock())
                    setup.assert_not_called()
                else:
                    if status == "unknown":
                        with self.assertRaisesRegex(ValueError, "无法确认"):
                            dispatch_action(self.paths, "phase2", params, False, Mock())
                        params["download_confirmed"] = True
                    dispatch_action(self.paths, "phase2", params, False, Mock())
                    setup.assert_called_once()

        other = self.paths.home / "Games/_forever_"
        other.mkdir(parents=True)
        (other / "Wow.exe").write_bytes(b"MZ")
        self.assertEqual(get("/api/game-detection")["status"], "choose")
        self.assertEqual(get("/api/game-detection?wow_dir=" + urllib.parse.quote(str(other)))["status"], "unknown")
        self.assertEqual(get("/api/game-detection?wow_dir=" + urllib.parse.quote(str(game)))["status"], "complete")
        self.assertFalse(self.paths.state_file.exists())
        self.assertFalse((game / "Interface").exists())

    def test_only_selected_agent_can_confirm_download(self):
        from test_battlenet import field, record

        game = self.paths.wine_drive_c / "Program Files (x86)/World of Warcraft/_forever_"
        game.mkdir(parents=True)
        (game / "Wow.exe").write_bytes(b"MZ")
        agent = Path("ProgramData/Battle.net/Agent/product.db")
        old = self.paths.wine_drive_c / agent
        old.parent.mkdir(parents=True)
        old.write_bytes(record())

        def detect(exe):
            exe.parent.mkdir(parents=True, exist_ok=True)
            exe.touch()
            save_state(self.paths, ToolState(battlenet_exe=str(exe)))
            with self._req("/api/game-detection", headers={"X-WowDeck-Token": self.token}) as resp:
                return json.load(resp)["status"]

        self.assertEqual(detect(self.paths.home / "external/Battle.net.exe"), "unknown")
        drive = self.paths.home / "other/pfx/drive_c"
        exe = drive / "Battle.net/Battle.net.exe"
        db = drive / agent
        db.parent.mkdir(parents=True)
        external = ("Z:" + str(game.parent.resolve()).replace("/", "\\")).encode()
        db.write_bytes(record(path=external, update=field(5, 42)))
        self.assertEqual(detect(exe), "incomplete")
        db.write_bytes(record(path=external))
        self.assertEqual(detect(exe), "complete")

    def test_lgc_progress_uses_original_steam_container_without_changing_shortcuts(self):
        from test_battlenet import field, record
        from wowdeck_cn.vdf import make_shortcut_entry, write_shortcuts_vdf

        drive = self.paths.wine_drive_c
        alias = self.paths.home / "BitOfJoy/BattleNet_drive_c"
        alias.parent.mkdir()
        alias.symlink_to(drive, target_is_directory=True)
        game = drive / "Program Files (x86)/World of Warcraft/_forever_"
        game.mkdir(parents=True)
        (game / "Wow.exe").write_bytes(b"MZ")
        exe = alias / "Program Files (x86)/Battle.net/Battle.net.exe"
        exe.parent.mkdir()
        exe.touch()
        save_state(self.paths, ToolState(battlenet_exe=str(exe), wow_forever_dir=str(game)))

        def shortcut(name, options=""):
            return make_shortcut_entry(app_name=name, exe=str(exe), start_dir=str(exe.parent), launch_options=options)

        original = shortcut("BattleNet")
        direct = shortcut("直进", f'STEAM_COMPAT_DATA_PATH="{self.paths.prefix_dir}" %command% --exec="launch WoWF"')
        vdf = self.paths.shortcuts_vdf
        write_shortcuts_vdf(vdf, [direct, original])
        before = vdf.read_bytes()
        agent = Path("ProgramData/Battle.net/Agent/product.db")
        (drive / agent).parent.mkdir(parents=True)
        (drive / agent).write_bytes(record())
        prefix = self.paths.steam_root / "steamapps/compatdata" / str(original["appid"])
        db = prefix / "pfx/drive_c" / agent
        db.parent.mkdir(parents=True)
        external = ("Z:" + str(game.parent.resolve()).replace("/", "\\")).encode()
        db.write_bytes(record(path=external, update=field(4, 1000) + field(5, 250)))

        def detect():
            with self._req("/api/game-detection", headers={"X-WowDeck-Token": self.token}) as resp:
                return json.load(resp)

        probe = detect()
        self.assertEqual(probe["status"], "incomplete")
        self.assertEqual(probe["download_progress"]["fraction"], 0.75)
        self.assertEqual(vdf.read_bytes(), before)
        # 两个普通战网入口指向不同容器时，不能用其中任意一个的记录。
        duplicate = shortcut("另一个战网", f'STEAM_COMPAT_DATA_PATH="{self.paths.prefix_dir}" %command%')
        write_shortcuts_vdf(vdf, [direct, original, duplicate])
        probe = detect()
        self.assertEqual(probe["status"], "unknown")
        self.assertIsNone(probe["download_progress"])

    def test_state_snapshot_and_dry_run_actions(self):
        with self._req("/api/state", headers={"X-WowDeck-Token": self.token}) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertIn("diagnostics", data)
        self.assertEqual(len(data["profiles"]), 3)
        self.assertEqual(len(data["presets"]), 3)
        self.assertTrue(any(v["name"] == "GE-Proton" for v in data["versions"]["items"]))

        # 订阅 SSE 并触发 phase1 dry-run，验证事件流收到 job_start 与 job_done
        sub_q = self.server.bus.subscribe()
        try:
            with self._req(
                "/api/action",
                method="POST",
                headers={"X-WowDeck-Token": self.token},
                body={"action": "phase1", "params": {}, "dry_run": True},
            ) as resp:
                self.assertEqual(resp.status, 202)

            events = []
            deadline = time.time() + 4.0
            while time.time() < deadline:
                try:
                    ev_name, payload = sub_q.get(timeout=0.3)
                    events.append((ev_name, payload))
                    if ev_name in ("job_done", "job_error"):
                        break
                except Exception:
                    continue

            names = [e[0] for e in events]
            self.assertIn("job_start", names)
            self.assertIn("job_done", names)
        finally:
            self.server.bus.unsubscribe(sub_q)

    def test_set_and_remove_custom_mirror_via_api(self):
        sub_q = self.server.bus.subscribe()
        try:
            with self._req(
                "/api/action",
                method="POST",
                headers={"X-WowDeck-Token": self.token},
                body={
                    "action": "set_mirror",
                    "params": {"url": "https://cdn.example.invalid/gh/", "name": "测试源", "token": "tok_abc"},
                    "dry_run": False,
                },
            ) as resp:
                self.assertEqual(resp.status, 202)

            deadline = time.time() + 3.0
            while time.time() < deadline:
                ev, _ = sub_q.get(timeout=2.0)
                if ev == "job_done":
                    break

            with self._req("/api/state", headers={"X-WowDeck-Token": self.token}) as resp:
                st = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(st["state"]["mirror_id"], "custom")
            self.assertTrue(any(m["id"] == "custom" and m["has_token"] for m in st["mirrors"]))
        finally:
            self.server.bus.unsubscribe(sub_q)


if __name__ == "__main__":
    unittest.main()
