from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from wowdeck_cn.env import build_deck_paths
from wowdeck_cn.webui import create_webui_server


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

        with self.assertRaises(urllib.error.HTTPError) as ctx2:
            self._req("/api/state")
        self.assertEqual(ctx2.exception.code, 403)

        # 跨站 Origin 访问 POST 接口必须返回 403
        with self.assertRaises(urllib.error.HTTPError) as ctx3:
            self._req(
                "/api/heartbeat",
                method="POST",
                headers={"X-WowDeck-Token": self.token, "Origin": "https://evil.example"},
                body={},
            )
        self.assertEqual(ctx3.exception.code, 403)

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
