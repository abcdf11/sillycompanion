"""Verify frozen source features and supervised lifecycle without audio/capture."""
from __future__ import annotations
import asyncio
import json
import os
import queue
import secrets
import signal
import subprocess
import sys
import time
import tempfile
import threading
import types
from pathlib import Path

from PyInstaller.archive.readers import ZlibArchiveReader
import websockets

ROOT = Path(__file__).resolve().parents[1]

def all_constants(code):
    yield code.co_name
    yield from code.co_names
    for value in code.co_consts:
        if isinstance(value, types.CodeType):
            yield from all_constants(value)
        elif isinstance(value, (tuple, frozenset)):  # `x in ("/a", "/b")` folds to one constant
            yield from value
        else:
            yield value

# Stand-in supervisor: starts the sidecar, reports its port and pid, then exits as soon as
# its own stdin closes, leaving the sidecar to notice on its own.
LAUNCHER = r"""
import json, os, subprocess, sys
child = subprocess.Popen([sys.argv[1], "--port", "0", "--data-dir", sys.argv[2]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
for line in child.stdout:
    if line.startswith("PHOEBE_SIDECAR_READY "):
        info = json.loads(line.split(" ", 1)[1])
        print("PHOEBE_SIDECAR_READY " + json.dumps({"port": info["port"], "pid": child.pid}), flush=True)
        break
sys.stdin.read()
os._exit(0)
"""


def wait_for_exit(pid: int, timeout: float) -> bool:
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return True  # already gone
        try:
            return kernel32.WaitForSingleObject(handle, int(timeout * 1000)) == 0
        finally:
            kernel32.CloseHandle(handle)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def force_kill(pid: int) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def main():
    archive = ZlibArchiveReader(str(ROOT / "build" / "phoebe-sidecar" / "PYZ-00.pyz"))
    companion = archive.extract("phoebe_sidecar.companion")
    commands = archive.extract("phoebe_sidecar.workbench.stscript")  # slash commands live here
    assert "code_tool" in set(c for c in all_constants(companion) if isinstance(c, str)), "Frozen companion predates the code/memory merge; rebuild it."
    assert "/walk" in set(c for c in all_constants(commands) if isinstance(c, str)), "Frozen app predates local commands; rebuild it."
    binary = ROOT / "dist" / "phoebe-sidecar" / ("phoebe-sidecar.exe" if os.name == "nt" else "phoebe-sidecar")
    token = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="phoebe-frozen-") as folder:
        with open(Path(folder) / "sidecar.log", "w", encoding="utf-8") as log:
            # The sidecar runs under a stand-in supervisor. Ending that parent must end the
            # sidecar: on Windows it watches the parent process, elsewhere its stdin pipe.
            launcher = subprocess.Popen([sys.executable, "-I", "-c", LAUNCHER, str(binary), folder], cwd=folder, env={**os.environ, "PHOEBE_SIDECAR_TOKEN": token, "PHOEBE_SUPERVISED": "1", "PHOEBE_IMPORT_LEGACY": "0", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            ready = queue.Queue()
            def stdout():
                for line in launcher.stdout:
                    if line.startswith("PHOEBE_SIDECAR_READY "):
                        ready.put(json.loads(line.split(" ", 1)[1]))
                        return
                ready.put(None)
            threading.Thread(target=stdout, daemon=True).start()
            sidecar_pid = None
            try:
                info = ready.get(timeout=30)
                assert info, (Path(folder) / "sidecar.log").read_text(encoding="utf-8")
                port, sidecar_pid = info["port"], info["pid"]
                async def verify():
                    async with websockets.connect(f"ws://127.0.0.1:{port}/ws?token={token}") as ws:
                        await ws.send(json.dumps({"v": 1, "type": "hello", "id": "frozen-hello", "payload": {"client": "studio"}}))
                        assert json.loads(await ws.recv())["type"] == "hello.ok"
                        snapshot = json.loads(await ws.recv())["payload"]
                        assert all(not snapshot["companion"][key] for key in ("live", "voice", "screen", "pc_audio", "mic"))
                        await ws.send(json.dumps({"v": 1, "type": "chat.send", "id": "frozen-roll", "payload": {"chat_id": snapshot["active_chat"]["id"], "text": "/roll 2d1"}}))
                        frame = json.loads(await ws.recv())
                        assert frame["payload"]["message"]["text"] == "2d1: 2"
                asyncio.run(verify())
                launcher.stdin.close()  # the supervisor exits without touching the sidecar
                launcher.wait(timeout=15)
                assert wait_for_exit(sidecar_pid, 20), "Sidecar kept running after its supervisor exited"
                sidecar_pid = None
            finally:
                if launcher.poll() is None:
                    launcher.kill()
                    launcher.wait(timeout=5)
                if sidecar_pid is not None:
                    force_kill(sidecar_pid)
        logs = (Path(folder) / "sidecar.log").read_text(encoding="utf-8")
        assert token not in logs, "Authentication token leaked into logs"
    print(json.dumps({"passed": True, "checks": ["current frozen merge source", "runtime startup without Python", "default-off devices", "local commands", "exits when its supervisor exits", "redacted auth logs"]}, indent=2))

if __name__ == "__main__":
    main()
