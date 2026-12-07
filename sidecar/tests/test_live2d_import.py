"""Tests for Live2D ZIP/folder pack import, path-auth asset serving, and Cubism Core runtime."""

from __future__ import annotations

import base64
import io
import json
import uuid
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.avatars import AvatarPackError, AvatarPackStore
from phoebe_sidecar.store import Store

TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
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
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _valid_model3_json(moc: str = "shizuku.moc3", tex: str = "textures/texture_00.png") -> bytes:
    return json.dumps(
        {
            "Version": 3,
            "FileReferences": {
                "Moc": moc,
                "Textures": [tex],
            },
        }
    ).encode("utf-8")


def test_avatar_pack_store_live2d_zip_strips_root_and_ignores_junk(tmp_path: Path) -> None:
    store = AvatarPackStore(tmp_path / "avatars")
    raw_zip = _make_zip(
        {
            "Shizuku/shizuku.model3.json": _valid_model3_json(),
            "Shizuku/shizuku.moc3": b"MOC3FAKE",
            "Shizuku/textures/texture_00.png": TINY_PNG_BYTES,
            "__MACOSX/Shizuku/._shizuku.model3.json": b"junk",
        }
    )

    saved = store.save_zip_pack({"name": "Shizuku Live2D", "kind": "live2d", "scale": 1.1}, raw_zip)
    assert saved["id"] == "shizuku-live2d"
    assert saved["kind"] == "live2d"
    assert saved["model_url"] == "shizuku.model3.json"

    png_data, ctype = store.read_asset("shizuku-live2d", "textures/texture_00.png")
    assert png_data == TINY_PNG_BYTES
    assert ctype == "image/png"
    assert any(p["id"] == "shizuku-live2d" for p in store.list_packs())

    with pytest.raises(AvatarPackError):
        store.save_pack(
            {"name": "Incomplete", "kind": "live2d"},
            asset_filename="only.model3.json",
            asset_base64=base64.b64encode(_valid_model3_json()).decode("ascii"),
        )


def test_http_zip_import_and_path_auth_routes(tmp_path: Path) -> None:
    db = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(db, "test-token")) as client:
            raw_zip = _make_zip(
                {
                    "Natori/natori.model3.json": _valid_model3_json("natori.moc3", "textures/tex0.png"),
                    "Natori/natori.moc3": b"MOC3DATA",
                    "Natori/textures/tex0.png": TINY_PNG_BYTES,
                }
            )
            resp = client.post(
                "/avatar-pack/import-zip?token=test-token&name=Natori&kind=live2d&scale=1.0",
                content=raw_zip,
                headers={"Content-Type": "application/zip"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["ok"] is True
            assert body["pack"]["id"] == "natori"
            assert body["pack"]["model_url"] == "natori.model3.json"
            assert body["cubism_core_installed"] is False

            # Path-authenticated URLs allow relative sub-asset fetches without query string
            assert client.get("/avatar-pack-t/wrong-token/natori/natori.model3.json").status_code == 401
            r_json = client.get("/avatar-pack-t/test-token/natori/natori.model3.json")
            assert r_json.status_code == 200
            assert r_json.headers["content-type"].startswith("application/json")

            r_moc = client.get("/avatar-pack-t/test-token/natori/natori.moc3")
            assert r_moc.status_code == 200
            assert r_moc.content == b"MOC3DATA"

            r_tex = client.get("/avatar-pack-t/test-token/natori/textures/tex0.png")
            assert r_tex.status_code == 200
            assert r_tex.content == TINY_PNG_BYTES

            # Reject missing .moc3
            bad_missing_moc = _make_zip({"bad.model3.json": _valid_model3_json("missing.moc3", "tex.png")})
            r_bad1 = client.post(
                "/avatar-pack/import-zip?token=test-token&name=Bad1&kind=live2d",
                content=bad_missing_moc,
                headers={"Content-Type": "application/zip"},
            )
            assert r_bad1.status_code == 400
            assert "Upload the full Live2D folder or .zip archive" in r_bad1.json()["detail"]

            # Reject legacy Cubism 2 (.model.json)
            bad_c2 = _make_zip({"legacy.model.json": b"{}"})
            r_bad2 = client.post(
                "/avatar-pack/import-zip?token=test-token&name=Bad2&kind=live2d",
                content=bad_c2,
                headers={"Content-Type": "application/zip"},
            )
            assert r_bad2.status_code == 400
            assert "Cubism 2" in r_bad2.json()["detail"]

            # Reject zip-slip traversal
            bad_slip = _make_zip({"../escape.model3.json": b"{}"})
            r_bad3 = client.post(
                "/avatar-pack/import-zip?token=test-token&name=Bad3&kind=live2d",
                content=bad_slip,
                headers={"Content-Type": "application/zip"},
            )
            assert r_bad3.status_code == 400
    finally:
        db.close()


def test_ws_multi_file_live2d_and_cubism_core_upload(tmp_path: Path) -> None:
    db = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(db, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = _hello(ws)
                assert snap["cubism_core_installed"] is False

                # Standalone .model3.json without .moc3 fails cleanly with an error event
                _send(
                    ws,
                    "avatar.save_pack",
                    {
                        "manifest": {"name": "Broken", "kind": "live2d"},
                        "asset_filename": "broken.model3.json",
                        "asset_base64": base64.b64encode(_valid_model3_json()).decode("ascii"),
                    },
                )
                err_frame = _until(ws, "error")[-1]
                assert "missing" in err_frame["payload"]["message"].lower()

                # Multi-file Live2D folder payload succeeds
                _send(
                    ws,
                    "avatar.save_pack",
                    {
                        "manifest": {"name": "Koharu Folder", "kind": "live2d"},
                        "assets": [
                            {
                                "path": "Koharu/koharu.model3.json",
                                "data_base64": base64.b64encode(_valid_model3_json("koharu.moc3", "textures/t0.png")).decode("ascii"),
                            },
                            {
                                "path": "Koharu/koharu.moc3",
                                "data_base64": base64.b64encode(b"MOC3KOHARU").decode("ascii"),
                            },
                            {
                                "path": "Koharu/textures/t0.png",
                                "data_base64": base64.b64encode(TINY_PNG_BYTES).decode("ascii"),
                            },
                        ],
                    },
                )
                packs_msg = _until(ws, "avatar.packs")[-1]["payload"]
                assert packs_msg["saved"]["id"] == "koharu-folder"
                assert packs_msg["saved"]["model_url"] == "koharu.model3.json"

                # Invalid Cubism Core script is rejected
                assert client.get("/avatar-runtime/live2dcubismcore.min.js?token=test-token").status_code == 404
                _send(
                    ws,
                    "avatar.upload_cubism_core",
                    {
                        "filename": "random.js",
                        "data_base64": base64.b64encode(b"console.log('not cubism');" * 100).decode("ascii"),
                    },
                )
                _until(ws, "error")

                # Valid Cubism Core script is persisted and served
                fake_core = (b"var Live2DCubismCore={Version:{csmGetVersion:function(){return 4}}};" + b" " * 1200)
                _send(
                    ws,
                    "avatar.upload_cubism_core",
                    {
                        "filename": "live2dcubismcore.min.js",
                        "data_base64": base64.b64encode(fake_core).decode("ascii"),
                    },
                )
                packs_after = _until(ws, "avatar.packs")[-1]["payload"]
                assert packs_after["cubism_core_installed"] is True
                assert all(not p["id"].startswith("_") for p in packs_after["packs"])

                js_resp = client.get("/avatar-runtime/live2dcubismcore.min.js?token=test-token")
                assert js_resp.status_code == 200
                assert "javascript" in js_resp.headers["content-type"]
                assert js_resp.content == fake_core
    finally:
        db.close()
