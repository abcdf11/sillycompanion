"""Entry point: ``python -m phoebe_sidecar --port 0 --token <secret>``.

Prints one machine-readable line ``PHOEBE_SIDECAR_READY {"port": N}`` on stdout once
the server is listening, which the Tauri supervisor waits for.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn

from .app import create_app
from .store import Store


def default_data_dir() -> Path:
    base = os.environ.get("APPDATA") or (str(Path.home() / "Library" / "Application Support") if sys.platform == "darwin" else os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share"))
    return Path(base) / "PhoebeStudio"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="phoebe_sidecar")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0, help="0 = pick a free port")
    ap.add_argument("--token", default=os.environ.get("PHOEBE_SIDECAR_TOKEN") or "")
    ap.add_argument("--data-dir", default=os.environ.get("PHOEBE_DATA_DIR") or str(default_data_dir()))
    ap.add_argument("--log-level", default="info")
    args = ap.parse_args(argv)
    if args.host != "127.0.0.1":
        ap.error("The desktop sidecar must bind to 127.0.0.1.")

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s [%(levelname)s] %(name)s: %(message)s", stream=sys.stderr)
    token = args.token or secrets.token_urlsafe(24)
    secret_store: list[Store | None] = [None]
    if not args.token:
        print(f"PHOEBE_SIDECAR_TOKEN {token}", flush=True)

    class RedactToken(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            text = record.getMessage().replace(token, "[redacted]")
            if secret_store[0] is not None:
                try:
                    settings = secret_store[0].get_settings({})
                    for key in (
                        "api_key",
                        "gemini_api_key",
                        "openclaw_token",
                        "elevenlabs_api_key",
                        "novelai_api_key",
                        "horde_api_key",
                        "image_api_key",
                        "vision_api_key",
                        "translate_api_key",
                    ):
                        secret = settings.get(key)
                        if isinstance(secret, str) and secret:
                            text = text.replace(secret, "[redacted]")
                    for profile in settings.get("live_profiles", []):
                        if secret := profile.get("api_key"):
                            text = text.replace(secret, "[redacted]")
                except Exception:
                    pass
            record.msg = text
            record.args = ()
            return True

    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactToken())

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))
    port = sock.getsockname()[1]

    store = Store(Path(args.data_dir) / "phoebe.db")
    secret_store[0] = store
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    from .migration import migrate_legacy
    migrate_legacy(store, Path(args.data_dir))
    app = create_app(store, token)
    config = uvicorn.Config(app, log_level=args.log_level, log_config=None, access_log=False, ws_ping_interval=20, ws_ping_timeout=20, ws_max_size=34 * 1024 * 1024)
    server = uvicorn.Server(config)
    if os.environ.get("PHOEBE_SUPERVISED") == "1":
        def watch_supervisor() -> None:
            if sys.platform == "win32":
                import ctypes

                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
                kernel32.OpenProcess.restype = ctypes.c_void_p
                kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
                kernel32.WaitForSingleObject.restype = ctypes.c_uint32
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_int

                SYNCHRONIZE = 0x00100000
                INFINITE = 0xFFFFFFFF
                ERROR_INVALID_PARAMETER = 87

                handle = kernel32.OpenProcess(SYNCHRONIZE, False, os.getppid())
                if handle:
                    try:
                        kernel32.WaitForSingleObject(handle, INFINITE)
                    finally:
                        kernel32.CloseHandle(handle)
                    server.should_exit = True
                    time.sleep(3.0)
                    os._exit(0)
                elif ctypes.get_last_error() == ERROR_INVALID_PARAMETER:
                    server.should_exit = True
                    time.sleep(3.0)
                    os._exit(0)
                return
            while sys.stdin.buffer.read(1):
                pass
            server.should_exit = True
            time.sleep(3.0)
            os._exit(0)
        threading.Thread(target=watch_supervisor, name="PhoebeParentWatch", daemon=True).start()

    async def run() -> None:
        serve = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started and not serve.done():
            await asyncio.sleep(0.05)
        if server.started:
            print("PHOEBE_SIDECAR_READY " + json.dumps({"port": port}), flush=True)
        await serve

    try:
        asyncio.run(run())
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
