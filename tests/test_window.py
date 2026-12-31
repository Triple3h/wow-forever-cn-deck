import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from wowdeck_cn import webui
from wowdeck_cn.cli import main
from wowdeck_cn.env import build_deck_paths


class TestEmbeddedWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.paths = build_deck_paths(home=home, steam_root=home / "Steam")

    def test_system_window_receives_url_privately(self):
        url = "http://127.0.0.1:51813/?token=test-secret"
        for platform, executable, component in (
            ("linux", "/usr/lib/qt6/bin/qml", "WebEngineView"),
            ("darwin", "/usr/bin/osascript", "WKWebView"),
        ):
            with self.subTest(platform=platform):
                def start(command, *, stdin, **kwargs):
                    self.assertEqual(command[0], executable)
                    self.assertNotIn("test-secret", " ".join(command))
                    source = stdin.read().decode()
                    self.assertIn(component, source)
                    self.assertIn(url, source)
                    self.assertNotIn("__WOWDECK_URL__", source)

                with patch.object(webui.sys, "platform", platform), \
                     patch.object(webui.shutil, "which", return_value=executable), \
                     patch.object(webui.subprocess, "Popen", side_effect=start) as popen:
                    webui.launch_app_window(url)
                    popen.assert_called_once()

    def test_auto_falls_back_to_zenity_without_browser(self):
        with patch("wowdeck_cn.cli.build_deck_paths", return_value=self.paths), \
             patch("wowdeck_cn.cli.has_desktop_session", return_value=True), \
             patch("wowdeck_cn.cli.sync_steam_artwork"), \
             patch("wowdeck_cn.ui.has_zenity", return_value=True), \
             patch.object(webui.sys, "platform", "linux"), \
             patch.object(webui.shutil, "which", return_value=None), \
             patch("wowdeck_cn.cli.run_interactive_main") as menu, \
             patch("webbrowser.open") as browser, \
             patch.object(webui.subprocess, "Popen") as popen:
            self.assertEqual(main([]), 0)
            self.assertEqual(menu.call_args.args[2].mode_name, "zenity")
            self.assertEqual(main(["--ui", "web"]), 1)
            menu.assert_called_once()
            browser.assert_not_called()
            popen.assert_not_called()

    def run_session(self, window, requests, *, job_states=None, **options):
        server = webui.create_webui_server(self.paths)
        self.addCleanup(server.server_close)
        server.handle_request = Mock(side_effect=requests)
        if job_states:
            server.bus.subscribe()
            server.jobs.status = Mock(side_effect=[{"running": busy} for busy in job_states])
        with patch.object(webui, "create_webui_server", return_value=server), \
             patch.object(webui, "launch_app_window", return_value=window) as launch, \
             patch("builtins.print"):
            try:
                return webui.run_web_ui(self.paths, **options)
            finally:
                self.assertEqual(server.fileno(), -1)
                self.assertEqual(server.handle_request.call_count, len(requests))
                if not options.get("open_window", True):
                    launch.assert_not_called()

    def test_close_waits_for_running_job_and_ignores_stale_connections(self):
        window = Mock()
        window.poll.return_value = 0
        result = self.run_session(window, [None, None], job_states=[True, False])
        self.assertEqual(result, 0)
        window.terminate.assert_not_called()

    def test_module_failure_and_startup_timeout_release_server(self):
        window = Mock()
        window.poll.return_value = 2
        with self.assertRaisesRegex(webui.WindowUnavailable, "退出码 2"):
            self.run_session(window, [None])
        window.poll.return_value = None
        with patch.object(webui, "WINDOW_START_TIMEOUT", 0), \
             self.assertRaisesRegex(webui.WindowUnavailable, "未能及时加载"):
            self.run_session(window, [None])
        window.terminate.assert_called_once()
        window.wait.assert_called_once()

    def test_debug_modes(self):
        self.assertEqual(self.run_session(None, [KeyboardInterrupt], open_window=False), 0)
        window = Mock()
        window.poll.return_value = 0
        self.assertEqual(self.run_session(window, [None, KeyboardInterrupt], keep_alive=True), 0)
