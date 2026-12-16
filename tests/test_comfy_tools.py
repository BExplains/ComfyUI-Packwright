from pathlib import Path
import json
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import comfy_tools as tools


class ComfyToolsTests(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        (root / "main.py").write_text("")
        (root / "folder_paths.py").write_text("")
        module = SimpleNamespace(__file__=str(root / "folder_paths.py"))
        modules = patch.dict(sys.modules, {"folder_paths": module})
        modules.start()
        self.addCleanup(modules.stop)

    def test_managed_mcp_is_scoped_to_comfyui_workspace(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            with patch.object(tools, "workspace_root", return_value=Path(first)):
                first_home = tools.managed_home()
            with patch.object(tools, "workspace_root", return_value=Path(second)):
                second_home = tools.managed_home()
            self.assertNotEqual(first_home, second_home)

    def test_legacy_shared_venv_is_not_detected_for_this_instance(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(tools, "HOME", Path(directory)):
            old_bin = Path(directory) / "venv" / tools.BIN
            old_bin.mkdir(parents=True)
            for name in ("comfy-mcp", "comfy"):
                (old_bin / (name + (".exe" if sys.platform == "win32" else ""))).write_text("")
            self.assertIsNone(tools.private_binaries())

    def test_workspace_root_comes_from_running_comfyui(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "main.py").write_text("")
            (root / "folder_paths.py").write_text("")
            with patch.dict(sys.modules, {"folder_paths": SimpleNamespace(__file__=str(root / "folder_paths.py"))}):
                self.assertEqual(tools.workspace_root(), root)

    def test_mcp_process_anchors_comfy_cli_to_running_workspace(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(tools, "workspace_root", return_value=Path(directory)), \
                patch.object(tools, "binaries", return_value=("comfy-mcp", "comfy")), \
                patch.object(tools.subprocess, "Popen", side_effect=OSError("stopped")) as process:
            with self.assertRaisesRegex(OSError, "stopped"):
                tools.invoke("http://127.0.0.1:8188", None, {})
            self.assertEqual(process.call_args.kwargs["cwd"], Path(directory))
            self.assertEqual(process.call_args.kwargs["env"]["COMFY_PROJECT"], directory)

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
            private = tools.managed_home() / "venv" / tools.BIN / "comfy-mcp.exe"
            with patch.object(tools, "binaries", return_value=(str(private), "comfy.exe")):
                self.assertEqual(tools.install_status()["source"], "Packwright")
            with patch.object(tools, "binaries", return_value=("C:/other/comfy-mcp.exe", "comfy.exe")):
                self.assertEqual(tools.install_status()["source"], "External")

    def test_status_reports_target_mismatch_and_older_shared_install(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(tools, "HOME", Path(folder)):
            old_bin = Path(folder) / "venv" / tools.BIN
            old_bin.mkdir(parents=True)
            for name in ("comfy-mcp", "comfy"):
                (old_bin / (name + (".exe" if sys.platform == "win32" else ""))).write_text("")
            with patch.object(tools, "binaries", return_value=("external", "cli")), \
                    patch.object(tools, "target_status", return_value={"target": "C:/old/ComfyUI", "target_matches": False}):
                status = tools.install_status()
            self.assertTrue(status["other_install"])
            self.assertFalse(status["target_matches"])
            self.assertEqual(status["target"], "C:/old/ComfyUI")

    def test_target_probe_uses_runtime_workspace(self):
        root = tools.workspace_root()
        report = {"data": {"workspace": {"path": str(root)}}}
        result = SimpleNamespace(returncode=0, stdout=json.dumps(report).encode())
        with patch.object(tools.subprocess, "run", return_value=result) as run:
            self.assertTrue(tools.target_status(("server", "cli"))["target_matches"])
        self.assertEqual(run.call_args.kwargs["cwd"], root)
        self.assertEqual(run.call_args.kwargs["env"]["COMFY_PROJECT"], str(root))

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
            self.assertEqual(list(tools.managed_home().iterdir()), [])
