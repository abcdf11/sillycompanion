"""Deterministic UI + real LiteLLM integration against a local OpenAI fixture.

Run with a Python that has Playwright installed. Uses the sidecar venv unless
PHOEBE_SIDECAR_EXECUTABLE selects a frozen binary. Never contacts a paid provider.
"""
from __future__ import annotations

import json
import os
import queue
import secrets
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "sidecar"
REPLY = "A little company, right here on your desktop."


class ModelFixture(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["content-length"])))
        assert payload["stream"] is True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for text in ["[EMO", "TION:HAPPY] ", "[ACTION:WAVE]", REPLY]:
            frame = {"id": "fixture-1", "object": "chat.completion.chunk", "created": 1, "model": "phoebe-test", "choices": [{"index": 0, "delta": {"content": text}, "finish_reason": None}]}
            self.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())
            self.wfile.flush()
            time.sleep(0.04)
        end = {"id": "fixture-1", "object": "chat.completion.chunk", "created": 1, "model": "phoebe-test", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
        self.wfile.write(("data: " + json.dumps(end) + "\n\n").encode())
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True


def main():
    processes = []
    errors = []
    events = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelFixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    screenshots = ROOT / "docs" / "screenshots"
    screenshots.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phoebe-ui-") as temporary:
        try:
            # Avoid accidentally testing a different running app on Vite's fixed port.
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 1420))
            vite_log = open(Path(temporary) / "vite.log", "w", encoding="utf-8")
            vite = subprocess.Popen(["node", str(ROOT / "node_modules" / "vite" / "bin" / "vite.js"), "--host", "127.0.0.1", "--port", "1420", "--strictPort"], cwd=ROOT / "apps" / "desktop", stdout=vite_log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            processes.append(vite)
            token = secrets.token_urlsafe(24)
            frozen = os.environ.get("PHOEBE_SIDECAR_EXECUTABLE")
            command = [frozen] if frozen else [str(SIDECAR / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")), "-m", "phoebe_sidecar"]
            log = open(Path(temporary) / "sidecar.log", "w", encoding="utf-8")
            sidecar = subprocess.Popen([*command, "--port", "0", "--data-dir", temporary], cwd=SIDECAR, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", env={**os.environ, "PHOEBE_SIDECAR_TOKEN": token, "LITELLM_LOCAL_MODEL_COST_MAP": "True"}, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            processes.append(sidecar)
            ready = queue.Queue()
            def read_ready():
                for line in sidecar.stdout:
                    if line.startswith("PHOEBE_SIDECAR_READY "):
                        ready.put(json.loads(line.split(" ", 1)[1])["port"])
                        return
                ready.put(None)
            threading.Thread(target=read_ready, daemon=True).start()
            port = ready.get(timeout=30)
            assert port, (Path(temporary) / "sidecar.log").read_text(encoding="utf-8")
            deadline = time.monotonic() + 20
            while True:
                try:
                    urllib.request.urlopen("http://127.0.0.1:1420", timeout=1).close()
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Vite did not start")
                    time.sleep(0.1)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1180, "height": 820}, accept_downloads=True)
                studio = context.new_page()
                pet = context.new_page()
                for page in (studio, pet):
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    def track_socket(socket):
                        def track_frame(raw):
                            frame = json.loads(raw)
                            if frame["type"] in ("chat.error", "error"):
                                events.append({"type": frame["type"], "message": frame["payload"].get("message")})
                        socket.on("framereceived", track_frame)
                    page.on("websocket", track_socket)
                studio.goto(f"http://127.0.0.1:1420/?window=studio#port={port}&token={token}")
                pet.set_viewport_size({"width": 400, "height": 620})
                pet.goto(f"http://127.0.0.1:1420/?window=pet#port={port}&token={token}")
                expect(studio.get_by_text("Local sidecar connected")).to_be_visible()
                studio.get_by_role("button", name="Desktop companion", exact=True).click()
                expect(studio.get_by_role("button", name="Start live call · share mic")).to_be_disabled()
                studio.get_by_label("Desktop roam", exact=False).click()
                expect(studio.get_by_label("Desktop roam", exact=False)).to_be_checked()
                expect(pet.get_by_role("button", name="Toggle roaming")).to_have_attribute("aria-pressed", "true")
                studio.get_by_label("Desktop roam", exact=False).click()
                expect(studio.get_by_label("Desktop roam", exact=False)).not_to_be_checked()
                studio.screenshot(path=str(screenshots / "companion.png"))
                studio.get_by_role("button", name="Model & prompts").click()
                studio.get_by_label("LiteLLM model ID").fill("openai/phoebe-test")
                studio.get_by_label("API base URL").fill(f"http://127.0.0.1:{server.server_port}/v1")
                studio.get_by_role("button", name="Save changes").click()
                expect(studio.get_by_role("button", name="Save changes")).to_be_disabled()
                studio.get_by_role("button", name="Conversation", exact=True).click()
                studio.get_by_label("Message your companion").fill("Hello from the UI smoke test")
                studio.get_by_role("button", name="Send", exact=False).click()
                expect(studio.get_by_text(REPLY, exact=True)).to_be_visible(timeout=60000)
                expect(pet.get_by_text(REPLY, exact=True)).to_be_visible()
                assert "[EMOTION:" not in studio.locator(".messages").inner_text()
                studio.screenshot(path=str(screenshots / "studio.png"))
                # Canvas alpha must contain both opaque and transparent pixels.
                pet.locator("canvas").wait_for()
                pet.wait_for_function("() => {const c=document.querySelector('canvas');return c && c.getContext('2d').getImageData(0,0,c.width,c.height).data.some((v,i)=>i%4===3 && v>0)}")
                alpha = pet.locator("canvas").evaluate("c => {const d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;return [d.some((v,i)=>i%4===3&&v===0),d.some((v,i)=>i%4===3&&v===255)]}")
                assert alpha == [True, True], alpha
                pet.screenshot(path=str(screenshots / "pet.png"), omit_background=True)
                studio.get_by_role("button", name="Inspect prompt").click()
                dialog = studio.get_by_role("dialog")
                expect(dialog.locator("pre").first).to_contain_text("Hello from the UI smoke test")
                expect(dialog.locator("pre").first).to_contain_text('"model": "openai/phoebe-test"')
                studio.get_by_role("button", name="Close prompt inspector").click()
                # Imported card data is text; it must not execute scripts or HTML.
                card = Path(temporary) / "sample.json"
                card.write_text(json.dumps({"name": "UI Test Companion", "first_mes": "<script>window.cardExecuted=true</script> Hello {{user}}"}), encoding="utf-8")
                studio.get_by_role("button", name="Characters", exact=True).click()
                studio.locator('input[type="file"]').set_input_files(str(card))
                expect(studio.get_by_role("heading", name="UI Test Companion")).to_be_visible()
                imported = studio.locator(".character-card").filter(has=studio.get_by_role("heading", name="UI Test Companion"))
                with studio.expect_download() as download:
                    imported.get_by_role("button", name="PNG ↓").click()
                assert download.value.suggested_filename == "UI Test Companion.png"
                imported.get_by_role("button", name="Choose companion").click()
                studio.get_by_role("button", name="Conversation", exact=True).click()
                expect(studio.locator(".message-text")).to_contain_text("<script>")
                assert studio.evaluate("window.cardExecuted") is None
                expect(pet.locator(".pet-bubble")).to_contain_text("Hello User")
                browser.close()
            assert not errors, errors
            print(json.dumps({"passed": True, "runtime": "frozen" if frozen else "python", "checks": ["real LiteLLM SSE stream", "two-window synchronization", "emotion/action stripping", "alpha canvas", "settings", "prompt inspection", "card import/export", "HTML treated as text"], "screenshots": str(screenshots)}, indent=2))
        except BaseException:
            print(json.dumps({"page_errors": errors, "server_errors": events}, indent=2))
            sidecar_log = Path(temporary) / "sidecar.log"
            if sidecar_log.exists():
                print(sidecar_log.read_text(encoding="utf-8", errors="replace")[-5000:])
            raise
        finally:
            for process in reversed(processes):
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            server.shutdown()
            for variable in ("log", "vite_log"):
                handle = locals().get(variable)
                if handle:
                    handle.close()


if __name__ == "__main__":
    main()
