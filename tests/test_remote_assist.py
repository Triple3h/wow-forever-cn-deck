import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wowdeck_cn.env import build_deck_paths
from wowdeck_cn.remote_assist import (
    RemoteAssistConfig,
    build_operator_connect_hint,
    build_reverse_ssh_command,
    get_assist_status,
    load_assist_state,
    start_remote_assist,
    stop_remote_assist,
)


class TestRemoteAssist(unittest.TestCase):
    def _make_paths(self, root: Path):
        home = root / "home"
        steam = home / ".local" / "share" / "Steam"
        (steam / "userdata" / "10001" / "config").mkdir(parents=True)
        return build_deck_paths(home=home, steam_root=steam, game_base_dir=home / "Games" / "WoWForeverCN")

    def test_build_reverse_ssh_command_binds_loopback_only(self):
        cfg = RemoteAssistConfig(
            relay_host="1.2.3.4",
            relay_ssh_port=22,
            relay_user="wowassist",
            remote_port=10022,
            local_ssh_port=22,
            local_mirror_port=18080,
            remote_mirror_port=18080,
            identity_file=Path("/tmp/temp_assist_key"),
        )
        cmd = build_reverse_ssh_command(cfg)
        self.assertIn("127.0.0.1:10022:127.0.0.1:22", cmd)
        self.assertIn("127.0.0.1:18080:127.0.0.1:18080", cmd)
        self.assertIn("-N", cmd)
        self.assertIn("-T", cmd)
        self.assertIn("ExitOnForwardFailure=yes", cmd)
        self.assertEqual(cmd[-1], "wowassist@1.2.3.4")

        hint = build_operator_connect_hint(cfg)
        self.assertIn("ssh -J root@1.2.3.4:22 -p 10022 deck@127.0.0.1", hint)
        self.assertIn("http://127.0.0.1:18080/gh/", hint)

    def test_validation_rejects_bad_host_and_privileged_port(self):
        with self.assertRaises(ValueError):
            build_reverse_ssh_command(RemoteAssistConfig(relay_host="bad host; rm -rf /"))
        with self.assertRaises(ValueError):
            build_reverse_ssh_command(RemoteAssistConfig(relay_host="1.2.3.4", remote_port=80))
        with self.assertRaises(ValueError):
            build_reverse_ssh_command(RemoteAssistConfig(relay_host="1.2.3.4", relay_user="bad user"))

    def test_background_start_status_and_stop_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            cfg = RemoteAssistConfig(relay_host="1.2.3.4", remote_port=10033)

            class FakeProc:
                pid = 424242

            with (
                patch("wowdeck_cn.remote_assist.shutil.which", return_value="/usr/bin/ssh"),
                patch("wowdeck_cn.remote_assist.subprocess.Popen", return_value=FakeProc()),
                patch("wowdeck_cn.remote_assist._is_pid_running", side_effect=[True, True, False, False]),
                patch("wowdeck_cn.remote_assist.os.kill") as mock_kill,
            ):
                res = start_remote_assist(paths, cfg, background=True)
                self.assertTrue(res["active"])
                self.assertEqual(res["pid"], 424242)
                self.assertIsNotNone(load_assist_state(paths))

                status = get_assist_status(paths)
                self.assertTrue(status["active"])
                self.assertEqual(status["remote_port"], 10033)

                stop_res = stop_remote_assist(paths)
                self.assertTrue(stop_res["stopped"])
                mock_kill.assert_called()
                self.assertIsNone(load_assist_state(paths))

    def test_stale_pid_auto_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(Path(tmp))
            sf = paths.config_dir / "remote_assist_state.json"
            sf.parent.mkdir(parents=True, exist_ok=True)
            sf.write_text('{"pid": 999999, "relay_host": "1.2.3.4", "remote_port": 10022}', encoding="utf-8")

            with patch("wowdeck_cn.remote_assist._is_pid_running", return_value=False):
                status = get_assist_status(paths)
                self.assertFalse(status["active"])
                self.assertTrue(status.get("stale_cleaned"))
                self.assertFalse(sf.exists())


if __name__ == "__main__":
    unittest.main()
