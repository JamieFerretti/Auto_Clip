"""Foreground Streamlit supervisor with bounded shutdown and an explicit stop command."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.getenv("AUTO_CLIP_RUNTIME_DIR", str(ROOT / ".runtime"))).resolve()
RECORD = RUNTIME / "editor.json"


def process_token(pid):
    """Windows creation time prevents a stale PID file targeting a reused PID."""
    if os.name != "nt":
        return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def read_record():
    try:
        value = json.loads(RECORD.read_text(encoding="utf-8"))
        if (not isinstance(value, dict) or type(value.get("server_pid")) is not int
                or not isinstance(value.get("owner"), str) or len(value["owner"]) != 32
                or any(character not in "0123456789abcdef" for character in value["owner"])):
            return None
        return value
    except (OSError, ValueError):
        return None


def matches(record, kind):
    token = record.get(f"{kind}_token")
    pid = record.get(f"{kind}_pid")
    return type(pid) is int and pid > 0 and token is not None and process_token(pid) == token


def kill_tree(pid):
    if os.name == "nt":
        result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=8)
        return result.returncode == 0
    os.killpg(pid, signal.SIGKILL)
    return True


def shutdown(child):
    if child.poll() is not None:
        return
    try:
        if os.name == "nt":
            child.send_signal(signal.CTRL_BREAK_EVENT)
        else:
            os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=2)
        return
    except (OSError, subprocess.TimeoutExpired):
        pass
    if not kill_tree(child.pid) and child.poll() is None:
        raise ValueError("Windows refused to terminate the Auto_Clip process tree")
    child.wait(timeout=5)


def clear_record(owner):
    current = read_record()
    if current and current["owner"] == owner:
        RECORD.unlink(missing_ok=True)
    (RUNTIME / f"stop-{owner}").unlink(missing_ok=True)


def start(port=8501, owner=None):
    owner = owner or uuid4().hex
    if len(owner) != 32 or any(character not in "0123456789abcdef" for character in owner):
        raise ValueError("Invalid launcher identity")
    previous = read_record()
    if previous and (matches(previous, "server") or matches(previous, "supervisor")):
        print("Auto_Clip is already running. Use .\\start.ps1 stop before starting it again.", flush=True)
        return 1
    RUNTIME.mkdir(parents=True, exist_ok=True)
    stopping = threading.Event()
    def request_stop(*_):
        stopping.set()
    signals = [signal.SIGINT, signal.SIGTERM]
    if os.name == "nt":
        signals.append(signal.SIGBREAK)
    previous_handlers = {value: signal.signal(value, request_stop) for value in signals}
    child = None
    try:
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
        child = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
            "--server.address", "127.0.0.1", "--server.port", str(port)], cwd=ROOT, **flags)
        record = {"owner": owner, "server_pid": child.pid, "server_token": process_token(child.pid),
                  "supervisor_pid": os.getpid(), "supervisor_token": process_token(os.getpid()), "port": port}
        temporary = RUNTIME / f"editor-{owner}.tmp"
        temporary.write_text(json.dumps(record), encoding="utf-8")
        temporary.replace(RECORD)
        print("Auto_Clip: Ctrl+C stops the app. Fallback from another terminal: .\\start.ps1 stop", flush=True)
        stop_file = RUNTIME / f"stop-{owner}"
        while child.poll() is None and not stopping.wait(0.2) and not stop_file.exists():
            pass
        requested = stopping.is_set() or stop_file.exists()
        return 130 if requested else child.returncode
    finally:
        try:
            # Repeated Ctrl+C must not interrupt cleanup halfway through.
            for value in signals:
                signal.signal(value, signal.SIG_IGN)
            if child is not None:
                shutdown(child)
        finally:
            if child is None or child.poll() is not None:
                clear_record(owner)
            for value, handler in previous_handlers.items():
                signal.signal(value, handler)


def stop(owner=None, quiet=False):
    record = read_record()
    if not record or (owner and record["owner"] != owner):
        if not quiet:
            print("No Auto_Clip server is managed by this launcher.")
        return 0
    if os.name != "nt":
        raise ValueError("Use Ctrl+C in the launching terminal on this platform")
    stop_file = RUNTIME / f"stop-{record['owner']}"
    stop_file.touch()
    deadline = time.monotonic()+4
    while matches(record, "server") and matches(record, "supervisor") and time.monotonic() < deadline:
        time.sleep(0.1)
    if matches(record, "server"):
        if not kill_tree(record["server_pid"]):
            raise ValueError("Windows refused to stop Auto_Clip. Run the stop command from the same Windows account/permission level as the app")
    clear_record(record["owner"])
    if not quiet:
        print("Auto_Clip stopped.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start or stop the local Auto_Clip editor")
    parser.add_argument("command", choices=["start", "stop"])
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--owner-token")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.port <= 65535:
            raise ValueError("Choose a valid server port")
        return start(args.port, args.owner_token) if args.command == "start" else stop(args.owner_token, args.quiet)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Auto_Clip launcher: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
