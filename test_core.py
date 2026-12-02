import json
import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import Service


@unittest.skipUnless(shutil.which("mihomo"), "requires mihomo on PATH")
class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.svc = Service(folder / "mihomo", port)
        self.addCleanup(self.svc.stop)
        self.sample = folder / "test.yaml"
        self.sample.write_text(json.dumps({"proxies": [
            {"name": n, "type": "http", "server": "127.0.0.1", "port": 9}
            for n in ("Test A", "Test B")
        ]}))

    def test_subscription_switch_restart_and_invalid_replacement(self):
        self.svc.import_subscription(local=self.sample)
        self.assertEqual(self.svc.group()["all"], ["Test A", "Test B"])
        self.svc.select("Test B")
        self.svc.stop()
        self.svc.start()
        self.assertEqual(self.svc.group()["now"], "Test B")
        before = self.svc.config.read_bytes()
        self.sample.write_text("<html>not a subscription</html>")
        with self.assertRaises((RuntimeError, ValueError)):
            self.svc.import_subscription(local=self.sample)
        self.assertEqual(self.svc.config.read_bytes(), before)
        self.assertEqual(self.svc.group()["now"], "Test B")
        self.assertEqual(len(list((self.svc.dir / "providers").glob("tui-*.yaml"))), 1)

    def test_bad_first_import_leaves_no_service(self):
        self.sample.write_text("proxies: []")
        with self.assertRaises((RuntimeError, ValueError)):
            self.svc.import_subscription(local=self.sample)
        self.assertFalse(self.svc.running())
        self.assertFalse(self.svc.config.exists())


class InstallationTests(unittest.TestCase):
    def test_upgrade_keeps_existing_core_and_old_launcher(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"HOME": tmp}):
            home = Path(tmp)
            old_core = home / ".local/share/codex-vpn-tui/bin/mihomo"
            old_core.parent.mkdir(parents=True)
            old_core.touch(mode=0o755)
            old_launcher = home / ".local/bin/codex-vpn-tui"
            old_launcher.parent.mkdir(parents=True)
            old_launcher.write_text("#!/bin/sh\nexit 1\n")
            installer = Path(__file__).resolve().with_name("install.sh")
            for _ in range(2):
                subprocess.run(["bash", str(installer)], check=True, capture_output=True)
            new_launcher = old_launcher.with_name("harness-dock")
            self.assertEqual(old_launcher.resolve(), new_launcher)
            self.assertTrue(os.access(new_launcher, os.X_OK))
            self.assertEqual(Service().binary(), str(old_core))


class LaunchTests(unittest.TestCase):
    def test_only_child_uses_new_proxy_and_bypasses_shared_daemon(self):
        from app import external
        original = os.environ.copy()
        svc = Service()
        with patch("app.shutil.which", return_value="/bin/codex"), patch("app.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0)
            external("启动 Codex", svc)
            args, kwargs = run.call_args
        self.assertEqual(args[0], ["/bin/codex", "--no-daemon"])
        for key in ("http_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            self.assertEqual(kwargs["env"][key], "http://127.0.0.1:7890")
        self.assertEqual(original, os.environ)

    def test_agy_uses_proxy_env_and_handles_missing_binary(self):
        from app import external
        original = os.environ.copy()
        svc = Service()
        with patch("app.shutil.which", return_value="/bin/agy"), patch("app.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(external("启动 Antigravity", svc), "操作已结束")
            args, kwargs = run.call_args
        self.assertEqual(args[0], ["/bin/agy"])
        for key in ("http_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            self.assertEqual(kwargs["env"][key], "http://127.0.0.1:7890")
        self.assertEqual(original, os.environ)
        with patch("app.shutil.which", return_value="/bin/agy"), patch("app.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(external("启动 Antigravity（跳过权限确认）", svc), "操作已结束")
            args, kwargs = run.call_args
        self.assertEqual(args[0], ["/bin/agy", "--dangerously-skip-permissions"])
        for key in ("http_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            self.assertEqual(kwargs["env"][key], "http://127.0.0.1:7890")
        with patch("app.shutil.which", return_value=None):
            self.assertEqual(external("启动 Antigravity", svc), "请先选择「安装或更新 Antigravity」")
            self.assertEqual(external("启动 Antigravity（跳过权限确认）", svc), "请先选择「安装或更新 Antigravity」")

    def test_app_agy_mode_picker_and_cancel(self):
        import curses
        import app as app_mod
        from test_screen import INK, Terminal

        class AppTerminal(Terminal):
            def keypad(self, flag):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            svc = Service(Path(tmp))
            svc.config.write_text("{}")
            with (patch.object(svc, "running", return_value=True),
                  patch.object(svc, "group", return_value={"now": "SG", "all": ["SG"]}),
                  patch.object(app_mod, "styles", return_value=INK),
                  patch.object(app_mod.curses, "curs_set"),
                  patch.object(app_mod.curses, "set_escdelay", create=True)):
                app = app_mod.App(svc)
                cancel_term = AppTerminal([curses.KEY_DOWN, "\r", "\x1b", "q"])
                self.assertIsNone(app.run(cancel_term))
                self.assertEqual(app.agy_mode, 0)
                self.assertTrue(any("跳过权限确认" in line for f in cancel_term.frames for line in f))
                self.assertTrue(any("常用操作" in line for line in cancel_term.frames[-1]))

                app = app_mod.App(svc)
                pick_term = AppTerminal([curses.KEY_DOWN, "\r", curses.KEY_DOWN, "\r"])
                self.assertEqual(app.run(pick_term), "启动 Antigravity（跳过权限确认）")
                self.assertEqual(app.agy_mode, 1)

                remember_term = AppTerminal(["\r", "\r"])
                self.assertEqual(app.run(remember_term), "启动 Antigravity（跳过权限确认）")

    def test_agy_installer_uses_official_script_via_proxy(self):
        from app import external
        svc = Service()
        with patch("app.subprocess.run") as run:
            run.return_value = subprocess.CompletedProcess([], 0)
            self.assertEqual(external("安装或更新 Antigravity", svc), "操作已结束")
            self.assertEqual(run.call_count, 2)
            download_args, download_kwargs = run.call_args_list[0]
            install_args, install_kwargs = run.call_args_list[1]
        self.assertEqual(download_args[0][-1], "https://antigravity.google/cli/install.sh")
        self.assertEqual(install_args[0][0], "bash")
        self.assertEqual(download_kwargs["env"]["HTTPS_PROXY"], "http://127.0.0.1:7890")
        self.assertEqual(install_kwargs["env"]["HTTPS_PROXY"], "http://127.0.0.1:7890")


if __name__ == "__main__":
    unittest.main()
