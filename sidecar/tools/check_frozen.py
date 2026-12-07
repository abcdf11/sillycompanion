"""Verify frozen source features and supervised lifecycle without audio/capture."""
from __future__ import annotations
import asyncio
import json
import os
import queue
import secrets
import subprocess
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
        else:
            yield value

def main():
    archive = ZlibArchiveReader(str(ROOT / "build" / "phoebe-sidecar" / "PYZ-00.pyz"))
    companion = archive.extract("phoebe_sidecar.companion")
    app = archive.extract("phoebe_sidecar.app")
    assert "code_tool" in set(c for c in all_constants(companion) if isinstance(c, str)), "Frozen companion predates the code/memory merge; rebuild it."
    assert "/walk" in set(c for c in all_constants(app) if isinstance(c, str)), "Frozen app predates local commands; rebuild it."
    binary = ROOT / "dist" / "phoebe-sidecar" / ("phoebe-sidecar.exe" if os.name == "nt" else "phoebe-sidecar")
    token = secrets.token_urlsafe(24)
    with tempfile.TemporaryDirectory(prefix="phoebe-frozen-") as folder:
        with open(Path(folder) / "sidecar.log", "w", encoding="utf-8") as log:
            process = subprocess.Popen([str(binary), "--port", "0", "--data-dir", folder], cwd=folder, env={**os.environ, "PHOEBE_SIDECAR_TOKEN": token, "PHOEBE_SUPERVISED": "1", "PHOEBE_IMPORT_LEGACY": "0", "LITELLM_LOCAL_MODEL_COST_MAP": "True"}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            ready = queue.Queue()
            def stdout():
                for line in process.stdout:
                    if line.startswith("PHOEBE_SIDECAR_READY "):
                        ready.put(json.loads(line.split(" ", 1)[1])["port"])
                        return
                ready.put(None)
            threading.Thread(target=stdout, daemon=True).start()
            try:
                port = ready.get(timeout=30)
                assert port, (Path(folder) / "sidecar.log").read_text(encoding="utf-8")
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
                process.stdin.close()
                assert process.wait(timeout=15) == 0, "Sidecar did not shut down when the supervisor pipe closed"
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
        logs = (Path(folder) / "sidecar.log").read_text(encoding="utf-8")
        assert token not in logs, "Authentication token leaked into logs"
    print(json.dumps({"passed": True, "checks": ["current frozen merge source", "runtime startup without Python", "default-off devices", "local commands", "parent-pipe shutdown", "redacted auth logs"]}, indent=2))

if __name__ == "__main__":
    main()
