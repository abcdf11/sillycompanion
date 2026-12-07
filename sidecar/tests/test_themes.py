"""Tests for direct SillyTavern JSON theme normalization, CSS sanitization, SQLite storage, and WS handlers."""

from __future__ import annotations

import base64
import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store
from phoebe_sidecar.themes import (
    DEFAULT_THEME_DATA,
    DEFAULT_THEME_ID,
    export_st_theme,
    normalize_st_theme,
    sanitize_css_color,
    sanitize_custom_css,
)


def _send(ws, type_: str, payload: dict | None = None) -> str:
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    ws.send_json(frame)
    return frame["id"]


def _hello(ws) -> dict:
    _send(ws, "hello", {"client": "studio"})
    assert ws.receive_json()["type"] == "hello.ok"
    snap = ws.receive_json()
    assert snap["type"] == "state.snapshot"
    return snap["payload"]


def _until(ws, type_: str) -> list[dict]:
    frames = []
    for _ in range(30):
        frame = ws.receive_json()
        frames.append(frame)
        if frame["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_normalize_st_theme_handles_dark_lite_and_unknown_fields() -> None:
    raw = {
        "name": "Dark Lite",
        "blur_strength": 10,
        "main_text_color": "rgba(220, 220, 210, 1)",
        "italics_text_color": "rgba(145, 145, 145, 1)",
        "underline_text_color": "rgba(188, 231, 207, 1)",
        "quote_text_color": "rgba(225, 138, 36, 1)",
        "blur_tint_color": "rgba(23, 23, 23, 1)",
        "chat_tint_color": "rgba(23, 23, 23, 1)",
        "user_mes_blur_tint_color": "rgba(30, 30, 30, 0.9)",
        "bot_mes_blur_tint_color": "rgba(30, 30, 30, 0.9)",
        "shadow_color": "rgba(0, 0, 0, 1)",
        "shadow_width": 99,
        "border_color": "red; background: url(https://evil.test)",
        "font_scale": 5.0,
        "fast_ui_mode": True,
        "waifuMode": False,
        "avatar_style": 0,
        "chat_display": 1,
        "noShadows": True,
        "chat_width": 10,
        "enableZenSliders": "",
        "bogus_folders": True,
        "custom_vendor_flag": "keep-me",
    }
    normalized, warnings = normalize_st_theme(raw)
    assert normalized["name"] == "Dark Lite"
    assert normalized["main_text_color"] == "rgba(220, 220, 210, 1)"
    assert normalized["border_color"] == DEFAULT_THEME_DATA["border_color"]
    assert normalized["shadow_width"] == 20
    assert normalized["font_scale"] == 2.0
    assert normalized["chat_width"] == 25
    assert normalized["chat_display"] == 1
    assert normalized["noShadows"] is True
    assert normalized["enableZenSliders"] == ""
    assert normalized["bogus_folders"] is True
    assert normalized["custom_vendor_flag"] == "keep-me"
    assert warnings == []

    exported = export_st_theme(normalized, name="Dark Lite Copy")
    assert exported["name"] == "Dark Lite Copy"
    assert exported["custom_vendor_flag"] == "keep-me"


def test_sanitize_css_color_and_custom_css() -> None:
    assert sanitize_css_color("#aabbcc", "#000000") == "#aabbcc"
    assert sanitize_css_color("rgba(10, 20, 30, 0.5)", "#000") == "rgba(10, 20, 30, 0.5)"
    assert sanitize_css_color("red; } body { display:none", "#123456") == "#123456"

    dirty = """
    @import url('https://evil.example/leak.css');
    .mes[is_user="false"] .mes_block {
        border-left: 3px solid var(--SmartThemeQuoteColor);
        background-image: url("https://tracker.example/pixel.png");
    }
    .ok-local { background-image: url("http://127.0.0.1:8123/bg.png"); }
    .ok-data { background-image: url("data:image/png;base64,iVBORw0KGgo="); }
    .bad-svg { background-image: url("data:image/svg+xml;base64,PHN2Zz4="); }
    .bad-expr { width: expression(alert(1)); -moz-binding: url(http://x/y); }
    </style><script>alert(1)</script>
    """
    clean, warnings = sanitize_custom_css(dirty)
    assert "@import" not in clean.lower()
    assert "https://tracker.example" not in clean
    assert "data:image/svg+xml" not in clean
    assert "expression(" not in clean.lower()
    assert "-moz-binding" not in clean.lower()
    assert "</style" not in clean.lower()
    assert '--SmartThemeQuoteColor' in clean
    assert '.mes[is_user="false"] .mes_block' in clean
    assert "http://127.0.0.1:8123/bg.png" in clean
    assert "data:image/png;base64,iVBORw0KGgo=" in clean
    assert len(warnings) >= 4


def test_store_themes_crud(tmp_path: Path) -> None:
    db = Store(tmp_path / "themes.db")
    try:
        tid = db.save_theme(name="Twilight", data={"name": "Twilight", "chat_width": 60})
        listed = db.list_themes()
        assert len(listed) == 1
        assert listed[0]["id"] == tid
        assert listed[0]["builtin"] is False
        loaded = db.get_theme(tid)
        assert loaded is not None and loaded["data"]["chat_width"] == 60

        db.save_theme(name="Twilight v2", data={"name": "Twilight v2", "chat_width": 70}, theme_id=tid)
        updated = db.get_theme(tid)
        assert updated is not None and updated["name"] == "Twilight v2"

        db.delete_theme(tid)
        assert db.get_theme(tid) is None
    finally:
        db.close()


def test_ws_theme_import_apply_export_delete_and_reset(tmp_path: Path) -> None:
    store = Store(tmp_path / "app.db")
    app = create_app(store, token="test-token")
    client = TestClient(app)

    try:
        with client.websocket_connect("/ws?token=test-token") as ws:
            snap = _hello(ws)
            themes = snap["workbench"]["themes"]
            assert any(t["id"] == DEFAULT_THEME_ID and t["builtin"] for t in themes)
            assert snap["settings"]["active_theme_id"] == DEFAULT_THEME_ID

            # Import SillyTavern theme JSON
            _send(
                ws,
                "theme.import",
                {
                    "filename": "Neon Night.json",
                    "theme": {
                        "name": "Neon Night",
                        "main_text_color": "rgba(240, 248, 255, 1)",
                        "chat_tint_color": "rgba(12, 16, 30, 1)",
                        "chat_display": 1,
                        "custom_css": ".mes_block { border-radius: 14px; }",
                    },
                },
            )
            frames = _until(ws, "settings.changed")
            wb = next(f["payload"] for f in frames if f["type"] == "workbench.state")
            imported = next(t for t in wb["themes"] if t["name"] == "Neon Night")
            assert imported["builtin"] is False
            settings_frame = next(f["payload"]["settings"] for f in frames if f["type"] == "settings.changed")
            assert settings_frame["active_theme_id"] == imported["id"]

            # Export imported theme
            _send(ws, "theme.export", {"theme_id": imported["id"]})
            exp_frames = _until(ws, "theme.exported")
            exp = exp_frames[-1]["payload"]
            assert exp["filename"].endswith(".st-theme.json")
            decoded = json.loads(base64.b64decode(exp["data_base64"]).decode("utf-8"))
            assert decoded["name"] == "Neon Night"
            assert decoded["chat_display"] == 1
            assert ".mes_block" in decoded["custom_css"]

            # Switch to built-in theme and reset
            _send(ws, "theme.apply", {"theme_id": "builtin-dark-lite"})
            applied = _until(ws, "settings.changed")[-1]["payload"]["settings"]
            assert applied["active_theme_id"] == "builtin-dark-lite"

            _send(ws, "theme.reset", {})
            reset = _until(ws, "settings.changed")[-1]["payload"]["settings"]
            assert reset["active_theme_id"] == DEFAULT_THEME_ID

            # Cannot delete built-in theme
            _send(ws, "theme.delete", {"theme_id": DEFAULT_THEME_ID})
            err = _until(ws, "error")[-1]["payload"]["message"]
            assert "cannot be deleted" in err.lower()

            # Delete imported theme
            _send(ws, "theme.delete", {"theme_id": imported["id"]})
            wb_after = _until(ws, "workbench.state")[-1]["payload"]
            assert all(t["id"] != imported["id"] for t in wb_after["themes"])
    finally:
        store.close()
