"""Real Windows console shutdown regression tests; never use the user's server."""
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

import pytest

from auto_clip import launcher

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell launcher")


def await_health(port, process):
    deadline = time.monotonic()+20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            pytest.fail("PowerShell launcher exited before the test server was ready")
        try:
            with urlopen(f"http://127.0.0.1:{port}/_stcore/health", timeout=.3) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.1)
    pytest.fail("Isolated Streamlit server did not become healthy")


def send_console_ctrl_c(process_id):
    # A separate helper attaches to the isolated, hidden test console. It never
    # attaches to or sends keyboard events to the user's terminal.
    code = '''
import ctypes,time,sys
k=ctypes.WinDLL('kernel32',use_last_error=True)
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])): raise ctypes.WinError(ctypes.get_last_error())
k.SetConsoleCtrlHandler(None,True)
if not k.GenerateConsoleCtrlEvent(0,0): raise ctypes.WinError(ctypes.get_last_error())
time.sleep(.2)
k.FreeConsole()
'''
    subprocess.run([sys.executable, "-c", code, str(process_id)], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)


@pytest.mark.parametrize("method", ["ctrl_c", "stop_command"])
def test_powershell_launcher_stops_server_and_child_processes(tmp_path, method):
    root = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    env = {**os.environ, "AUTO_CLIP_RUNTIME_DIR": str(runtime), "OPENAI_API_KEY": ""}
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    with (tmp_path / "launcher.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
            str(root / "start.ps1"), "editor", "--port", str(port)], cwd=root, env=env,
            stdout=log, stderr=log, creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=startup)
        try:
            await_health(port, process)
            record = json.loads((runtime / "editor.json").read_text(encoding="utf-8"))
            assert launcher.process_token(record["server_pid"]) == record["server_token"]
            if method == "ctrl_c":
                send_console_ctrl_c(process.pid)
            else:
                duplicate = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(root / "start.ps1"), "editor", "--port", str(port)], cwd=root, env=env,
                    capture_output=True, text=True, timeout=10)
                assert duplicate.returncode == 1
                assert "already running" in duplicate.stdout
                await_health(port, process)  # The rejected launch's finally must not stop the original.
                stopped = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(root / "start.ps1"), "stop"], cwd=root, env=env, capture_output=True, text=True, timeout=15)
                assert stopped.returncode == 0, stopped.stderr
                assert "stopped" in stopped.stdout
            process.wait(timeout=15)
            assert launcher.process_token(record["server_pid"]) is None
            assert launcher.process_token(record["supervisor_pid"]) is None
            assert not (runtime / "editor.json").exists()
            with socket.socket() as sock:
                sock.settimeout(.2)
                assert sock.connect_ex(("127.0.0.1", port)) != 0
        finally:
            subprocess.run([sys.executable, "-m", "auto_clip.launcher", "stop", "--quiet"], cwd=root, env=env,
                capture_output=True, timeout=15)
            if process.poll() is None:
                launcher.kill_tree(process.pid)
                process.wait(timeout=5)


def test_shutdown_forces_a_child_that_ignores_interrupts(tmp_path):
    marker = tmp_path / "ready"
    code = "import signal,time,sys,os;from pathlib import Path;signal.signal(signal.SIGBREAK,signal.SIG_IGN);Path(sys.argv[1]).write_text(str(os.getpid()));time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", code, str(marker)], creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        deadline = time.monotonic()+5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        assert marker.exists()
        actual_pid = int(marker.read_text())
        launcher.shutdown(child)
        assert child.poll() is not None
        assert launcher.process_token(actual_pid) is None
    finally:
        if child.poll() is None:
            launcher.kill_tree(child.pid)
            child.wait(timeout=5)


def test_stale_record_or_another_launcher_owner_cannot_stop_a_process(tmp_path, monkeypatch):
    record = tmp_path / "editor.json"
    monkeypatch.setattr(launcher, "RUNTIME", tmp_path)
    monkeypatch.setattr(launcher, "RECORD", record)
    owner = "a" * 32
    record.write_text(json.dumps({"owner": owner, "server_pid": os.getpid(), "server_token": 1,
        "supervisor_pid": os.getpid(), "supervisor_token": 1}), encoding="utf-8")
    monkeypatch.setattr(launcher, "kill_tree", lambda _: pytest.fail("Must not target a stale/reused PID"))
    assert launcher.stop(owner="b" * 32, quiet=True) == 0
    assert record.exists()
    assert launcher.stop(quiet=True) == 0
    assert not record.exists()
