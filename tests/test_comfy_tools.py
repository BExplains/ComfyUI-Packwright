from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import comfy_tools as tools


class ComfyToolsTests(unittest.TestCase):
    def test_native_process_reports_json_lines_before_completion(self):
        seen, first = [], threading.Event()
        result = []
        def report(line):
            seen.append(line)
            first.set()
        def run():
            with tempfile.TemporaryDirectory() as folder:
                result.append(tools.native_run(
                    [sys.executable, "-u", "-c",
                     "import sys,time; sys.stdin.read(); print('first',flush=True); time.sleep(2); print('second',flush=True)"],
                    folder, "input", threading.Event(), report))
        worker = threading.Thread(target=run)
        worker.start()
        self.assertTrue(first.wait(1.8))
        self.assertTrue(worker.is_alive())
        worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(seen, ["first", "second"])
        self.assertEqual(result[0].returncode, 0)

    def test_native_process_stops_on_cancellation(self):
        started, stop = threading.Event(), threading.Event()
        result = []
        def run():
            with tempfile.TemporaryDirectory() as folder:
                result.append(tools.native_run(
                    [sys.executable, "-u", "-c",
                     "import sys,time; sys.stdin.read(); print('ready',flush=True); time.sleep(30)"],
                    folder, "input", stop, lambda line: started.set()))
        worker = threading.Thread(target=run)
        worker.start()
        self.assertTrue(started.wait(3))
        stop.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertNotEqual(result[0].returncode, 0)

    def test_installer_reports_real_process_activity(self):
        seen = []
        result = tools.run([sys.executable, "-c", "import time; print('working', flush=True); time.sleep(1.2)"],
                           "Test process failed.", progress=seen.append)
        self.assertEqual(result, "working")
        self.assertTrue(any(count >= len("working") for count in seen))

    def test_background_install_reports_progress_and_reuses_running_job(self):
        started, release = threading.Event(), threading.Event()
        calls = []

        def fake_install(progress, force=False):
            calls.append(1)
            progress("Installing Python packages", 0)
            progress(None, 2048)
            started.set()
            self.assertTrue(release.wait(3))

        previous = tools._INSTALL_STATE.copy()
        self.addCleanup(lambda: tools._INSTALL_STATE.update(previous))
        with patch.object(tools, "binaries", return_value=None), patch.object(tools, "install", fake_install):
            self.assertEqual(tools.start_install()["state"], "running")
            self.assertTrue(started.wait(3))
            progress = tools.install_status()
            self.assertEqual(progress["step"], "Installing Python packages")
            self.assertEqual(progress["output_bytes"], 2048)
            self.assertEqual(tools.start_install()["state"], "running")
            self.assertEqual(len(calls), 1)
            release.set()
            tools._INSTALL_THREAD.join(3)
            self.assertEqual(tools.install_status()["state"], "complete")

    def test_background_install_preserves_failure(self):
        previous = tools._INSTALL_STATE.copy()
        self.addCleanup(lambda: tools._INSTALL_STATE.update(previous))
        with patch.object(tools, "binaries", return_value=None), \
                patch.object(tools, "install", side_effect=ValueError("Package installation failed.")):
            tools.start_install()
            tools._INSTALL_THREAD.join(3)
            status = tools.install_status()
            self.assertEqual(status["state"], "failed")
            self.assertEqual(status["error"], "Package installation failed.")

    def test_reinstall_runs_even_when_external_tools_exist(self):
        completed = threading.Event()
        previous = tools._INSTALL_STATE.copy()
        self.addCleanup(lambda: tools._INSTALL_STATE.update(previous))

        def fake_install(progress, force=False):
            self.assertTrue(force)
            completed.set()

        with patch.object(tools, "binaries", return_value=("external-server", "external-cli")), \
                patch.object(tools, "install", fake_install):
            self.assertEqual(tools.start_install(force=True)["state"], "running")
            self.assertTrue(completed.wait(3))
            tools._INSTALL_THREAD.join(3)
            self.assertEqual(tools.install_status()["state"], "complete")

    def test_reinstall_uses_uv_reinstall_flag(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tools, "HOME", Path(folder)), \
                patch.object(tools, "binaries", return_value=("external", "cli")), \
                patch.object(tools, "private_binaries", return_value=("managed", "cli")), \
                patch.object(tools.shutil, "which", side_effect=lambda name, **kw: name), \
                patch.object(tools, "run", side_effect=["", tools.REVISION, "", ""]) as run:
            tools.install(force=True)
            self.assertIn("--reinstall", run.call_args_list[-1].args[0])

    def test_status_identifies_managed_and_external_installs(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tools, "HOME", Path(folder)):
            private = Path(folder) / "venv" / tools.BIN / "comfy-mcp.exe"
            with patch.object(tools, "binaries", return_value=(str(private), "comfy.exe")):
                self.assertEqual(tools.install_status()["source"], "Packwright")
            with patch.object(tools, "binaries", return_value=("C:/other/comfy-mcp.exe", "comfy.exe")):
                self.assertEqual(tools.install_status()["source"], "External")

    def test_no_tools_is_optional_and_does_not_run_installer(self):
        with patch.object(tools.shutil, "which", return_value=None), patch.object(tools, "run") as run:
            self.assertIsNone(tools.binaries())
            with self.assertRaisesRegex(ValueError, "Git"):
                tools.install()
            run.assert_not_called()

    def test_existing_install_does_not_clone(self):
        with patch.object(tools, "binaries", return_value=("server", "engine")), patch.object(tools, "run") as run:
            tools.install()
            run.assert_not_called()

    def test_wrong_revision_stops_before_package_install(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tools, "HOME", Path(folder)), \
                patch.object(tools, "binaries", return_value=None), patch.object(tools.shutil, "which", return_value="git"), \
                patch.object(tools, "run", side_effect=["", "wrong"]) as run:
            with self.assertRaisesRegex(ValueError, "release has changed"):
                tools.install()
            self.assertIn(tools.REPO, run.call_args_list[0].args[0])
            self.assertEqual(run.call_count, 2)
            self.assertEqual(list(Path(folder).iterdir()), [])
