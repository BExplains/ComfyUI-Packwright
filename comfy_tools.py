"""Optional, local Comfy MCP integration. No third-party imports in ComfyUI."""
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

REPO = "https://github.com/Comfy-Org/comfy-mcp.git"
TAG = "v0.12.0"
REVISION = "3859d10874dcfd6512cf55a1d6b3b1ea18177444"
HOME = Path.home() / ".packwright" / "comfy-mcp"
BIN = Path("Scripts" if os.name == "nt" else "bin")
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INSTALL = threading.Lock()
_STATE_LOCK = threading.Lock()
_INSTALL_STATE = {"state": "idle", "step": "", "started": 0.0,
                  "activity": 0.0, "output_bytes": 0, "error": ""}
_INSTALL_THREAD = None


def private_binaries():
    directory = managed_home() / "venv" / BIN
    pair = tuple(shutil.which(name, path=str(directory)) for name in ("comfy-mcp", "comfy"))
    return pair if all(pair) else None


def managed_home():
    # A managed MCP environment belongs to one ComfyUI installation. A venv
    # left by another instance must not silently become available here.
    root = str(workspace_root()).casefold() if os.name == "nt" else str(workspace_root())
    identity = hashlib.sha256(root.encode("utf-8")).hexdigest()[:16]
    return HOME / "instances" / identity


def binaries():
    private = private_binaries()
    if private:
        return private
    directory = Path(sys.executable).parent
    pair = tuple(shutil.which(name, path=str(directory)) for name in ("comfy-mcp", "comfy"))
    if all(pair):
        return pair
    server = shutil.which("comfy-mcp")
    engine = shutil.which(os.getenv("COMFY_BIN") or "comfy")
    if server and not engine and not os.getenv("COMFY_BIN"):
        engine = shutil.which("comfy", path=str(Path(server).parent))
    if server and engine:
        return server, engine
    return None


def run(args, step, timeout=300, progress=None):
    started = time.monotonic()
    output_bytes = 0
    try:
        with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=FLAGS,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "PIP_NO_INPUT": "1"}) as process:
            while True:
                try:
                    output, _ = process.communicate(timeout=1)
                    break
                except subprocess.TimeoutExpired as exc:
                    received = len(exc.output or b"")
                    if progress and received > output_bytes:
                        progress(received)
                    output_bytes = received
                    if time.monotonic() - started >= timeout:
                        process.kill()
                        process.communicate()
                        raise ValueError(step + " Timed out during this step.") from exc
            if progress and len(output) > output_bytes:
                progress(len(output))
            if process.returncode:
                raise ValueError(step)
    except OSError as exc:
        raise ValueError(step) from exc
    return output.decode(errors="replace").strip()


def install(progress=None, force=False):
    def stage(name):
        if progress:
            progress(name, 0)

    def activity(count):
        if progress:
            progress(None, count)

    with INSTALL:
        if binaries() and not force:
            return
        stage("Checking Git")
        git = shutil.which("git")
        if not git:
            raise ValueError("Install Git and restart ComfyUI, then retry.")
        home = managed_home()
        home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=home) as work:
            source = Path(work) / "source"
            stage("Downloading Comfy MCP from GitHub")
            run([git, "clone", "--progress", "--depth", "1", "--branch", TAG, REPO, source],
                "Could not clone Comfy MCP from GitHub. Check Git and your connection.",
                timeout=900, progress=activity)
            stage("Verifying release")
            if run([git, "-C", source, "rev-parse", "HEAD"], "Cannot verify Comfy MCP.",
                   progress=activity) != REVISION:
                raise ValueError("The Comfy MCP release has changed. Installation stopped.")
            venv = home / "venv"
            python = venv / BIN / ("python.exe" if os.name == "nt" else "python")
            create_error = "Could not create the isolated environment. Install uv or Python with venv support."
            uv = shutil.which("uv")
            stage("Creating Python environment")
            if uv:
                if not python.is_file():
                    run([uv, "venv", "--python", sys.executable, venv], create_error,
                        progress=activity)
                pip = [uv, "pip", "install", "--python", python]
            else:
                if not python.is_file():
                    run([sys.executable, "-I", "-m", "venv", venv], create_error,
                        progress=activity)
                else:
                    run([python, "-I", "-m", "ensurepip", "--upgrade"], create_error,
                        progress=activity)
                pip = [python, "-I", "-m", "pip", "install"]
            stage("Reinstalling Python packages" if force else "Installing Python packages")
            reinstall = ["--reinstall"] if uv and force else ["--force-reinstall"] if force else []
            run([*pip, *reinstall, source, "comfy-cli==1.31.0"],
                "Could not install Comfy MCP and comfy-cli. Check Python, disk space and access to PyPI.",
                timeout=3600, progress=activity)
        stage("Checking installed executables")
        if not (private_binaries() if force else binaries()):
            raise ValueError("Installation finished without both executables. Check the Packwright tools folder.")


def install_status():
    with _STATE_LOCK:
        state = _INSTALL_STATE.copy()
    now = time.monotonic()
    pair = binaries()
    managed = bool(pair and Path(pair[0]).parent.resolve() == (managed_home() / "venv" / BIN).resolve())
    legacy = HOME / "venv" / BIN
    old_pair = tuple(shutil.which(name, path=str(legacy)) for name in ("comfy-mcp", "comfy"))
    result = {"state": state["state"], "installed": bool(pair),
              "source": "Packwright" if managed else "External" if pair else None,
              "workspace": str(workspace_root()),
              "other_install": bool(not managed and all(old_pair))}
    if pair and state["state"] != "running":
        result.update(target_status(pair))
    if state["state"] == "running":
        result.update(step=state["step"], elapsed=int(now - state["started"]),
                      output_bytes=state["output_bytes"],
                      quiet=int(now - state["activity"]))
    elif state["state"] == "failed":
        result["error"] = state["error"]
    return result


def target_status(pair):
    """Check the workspace resolved by the CLI under Packwright's launch context."""
    try:
        root = workspace_root()
        env = {**native_env(), "COMFY_PROJECT": str(root), "PYTHONUTF8": "1"}
        process = subprocess.run([pair[1], "--json", "--where", "local", "env"],
                                 cwd=root, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, timeout=20, creationflags=FLAGS)
        report = json.loads(process.stdout)
        target = report["data"]["workspace"]["path"]
        matches = process.returncode == 0 and Path(target).resolve() == root.resolve()
        return {"target": target, "target_matches": matches}
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
        return {"target": None, "target_matches": False}


def start_install(force=False):
    global _INSTALL_THREAD
    with _STATE_LOCK:
        if _INSTALL_STATE["state"] == "running":
            return {"state": "running", "installed": False}
        if binaries() and not force:
            _INSTALL_STATE.update(state="complete", step="", error="")
            return {"state": "complete", "installed": True}
        now = time.monotonic()
        _INSTALL_STATE.update(state="running", step="Starting reinstall" if force else "Starting installer", started=now,
                              activity=now, output_bytes=0, error="")
        _INSTALL_THREAD = threading.Thread(target=_install_worker, args=(force,), daemon=True)
        _INSTALL_THREAD.start()
        return {"state": "running", "installed": False}


def _install_worker(force=False):
    def progress(step, count):
        with _STATE_LOCK:
            if step is not None:
                _INSTALL_STATE.update(step=step, output_bytes=0, activity=time.monotonic())
            elif count > _INSTALL_STATE["output_bytes"]:
                _INSTALL_STATE.update(output_bytes=count, activity=time.monotonic())

    try:
        install(progress, force=force)
        with _STATE_LOCK:
            _INSTALL_STATE.update(state="complete", step="", error="")
    except ValueError as exc:
        with _STATE_LOCK:
            _INSTALL_STATE.update(state="failed", error=str(exc))
    except Exception:
        with _STATE_LOCK:
            _INSTALL_STATE.update(state="failed", error="Installer stopped unexpectedly. Check the ComfyUI log.")


def native_config(origin):
    server, engine = binaries()
    return server, {"COMFY_BIN": engine, "COMFY_LOCAL_URL": origin, "PYTHONUTF8": "1",
                    "COMFY_PROJECT": str(workspace_root())}


def workspace_root():
    # comfy-cli resolves its workspace from cwd. The ComfyUI process can be
    # launched from anywhere, so anchor MCP to the code directory actually
    # running this extension rather than comfy-cli's unrelated default.
    import folder_paths
    root = Path(folder_paths.__file__).resolve().parent
    if not (root / "main.py").is_file():
        raise ValueError("Cannot locate the running ComfyUI workspace.")
    return root


def native_env():
    env = os.environ.copy()
    for key in ("COMFYUI_URL", "COMFYUI_HOST", "COMFYUI_PORT", "PYTHONPATH", "PYTHONHOME"):
        env.pop(key, None)
    return env


def native_run(cmd, work, prompt, stop, progress=None):
    # The agent owns its stdio server for the entire conversation turn.
    with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=native_env(), creationflags=FLAGS) as process:
        if progress:
            def read_events():
                for line in process.stdout:
                    if line.strip():
                        progress(line.decode("utf-8", errors="replace").strip())
            reader = threading.Thread(target=read_events, daemon=True)
            reader.start()
            process.stdin.write(prompt.encode())
            process.stdin.close()
            while process.poll() is None:
                if stop.is_set():
                    process.terminate()
                    break
                time.sleep(0.2)
            process.wait()
            reader.join(timeout=3)
            return subprocess.CompletedProcess(cmd, process.returncode, b"")
        payload = prompt.encode()
        while True:
            if stop.is_set():
                process.terminate()
                process.wait()
                return subprocess.CompletedProcess(cmd, process.returncode, b"")
            try:
                output, _ = process.communicate(payload, timeout=1)
                return subprocess.CompletedProcess(cmd, process.returncode, output)
            except subprocess.TimeoutExpired:
                payload = None


def discover(origin):
    pair = binaries()
    if not pair:
        raise ValueError("Comfy MCP is unavailable.")
    return _catalog(origin, tuple((path, os.stat(path).st_mtime_ns) for path in pair))


@lru_cache(maxsize=4)
def _catalog(origin, executables):
    return invoke(origin, None, {})


def invoke(origin, tool, params, *, full=False):
    pair = binaries()
    if not pair:
        raise ValueError("Comfy MCP is unavailable.")
    server, settings = native_config(origin)
    env = {**native_env(), **settings}
    # The transport only issues MCP initialization, discovery and tool calls.
    with subprocess.Popen([server], cwd=workspace_root(), stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env=env, creationflags=FLAGS) as process:
        timeout = params.get("timeout_seconds")
        seconds = 600 if full or tool == "install_node" else 100
        if full and isinstance(timeout, (int, float)) and 0 < timeout < threading.TIMEOUT_MAX - 60:
            seconds = max(seconds, timeout + 60)
        timer = threading.Timer(seconds, process.kill)
        timer.start()
        try:
            def rpc(method, data, ident=None):
                msg = {"jsonrpc": "2.0", "method": method, "params": data}
                if ident is not None:
                    msg["id"] = ident
                process.stdin.write(json.dumps(msg).encode() + b"\n")
                process.stdin.flush()
                if ident is not None:
                    for line in process.stdout:
                        response = json.loads(line)
                        if "method" in response:
                            if "id" in response:
                                # No interactive client capabilities were advertised.
                                reply = {"jsonrpc": "2.0", "id": response["id"]}
                                if response["method"] == "ping":
                                    reply["result"] = {}
                                else:
                                    reply["error"] = {"code": -32601, "message": "Unsupported client request"}
                                process.stdin.write(json.dumps(reply).encode() + b"\n")
                                process.stdin.flush()
                            continue
                        if response.get("id") == ident:
                            if "error" in response:
                                raise ValueError(json.dumps(response["error"], ensure_ascii=False))
                            return response["result"]
                    raise ValueError("Comfy MCP did not respond. Check the installation.")

            rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
                               "clientInfo": {"name": "Packwright", "version": "1"}}, 1)
            rpc("notifications/initialized", {})
            if tool is None:
                catalog, cursors = {}, set()
                page = {}
                while True:
                    result = rpc("tools/list", page, 2 + len(cursors))
                    for spec in result["tools"]:
                        catalog[spec["name"]] = spec
                    cursor = result.get("nextCursor")
                    if not cursor:
                        if not catalog:
                            raise ValueError("No tools advertised by Comfy MCP.")
                        return catalog
                    if cursor in cursors:
                        raise ValueError("Comfy MCP repeated a discovery page.")
                    cursors.add(cursor)
                    page = {"cursor": cursor}
            result = rpc("tools/call", {"name": tool, "arguments": params}, 2)
            text = "\n".join(item["text"] for item in result["content"] if item["type"] == "text")
            if full and not text and "structuredContent" in result:
                text = json.dumps(result["structuredContent"], ensure_ascii=False)
            if full and not text and not result.get("isError"):
                text = json.dumps([{"type": item["type"], "mimeType": item.get("mimeType")}
                                   for item in result["content"]])
            if result.get("isError") or not text:
                raise ValueError(text or json.dumps(result, ensure_ascii=False))
            return text if full else text[:12000]
        finally:
            timer.cancel()
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
