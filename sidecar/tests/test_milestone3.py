import base64
import uuid

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.avatars import BUILTIN_PACK_ID, MAX_ASSET_BYTES, AvatarPackError, AvatarPackStore, safe_asset_path
from phoebe_sidecar.store import Store

TINY_PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
).decode("ascii")


def send(ws, type_, payload=None):
    frame = {"v": 1, "type": type_, "id": uuid.uuid4().hex, "payload": payload or {}}
    ws.send_json(frame)
    return frame["id"]


def hello(ws):
    send(ws, "hello", {"client": "studio"})
    assert ws.receive_json()["type"] == "hello.ok"
    snap = ws.receive_json()
    assert snap["type"] == "state.snapshot"
    return snap["payload"]


def until(ws, type_):
    frames = []
    for _ in range(30):
        f = ws.receive_json()
        frames.append(f)
        if f["type"] == type_:
            return frames
    raise AssertionError(f"Missing {type_}: {frames}")


def test_avatar_pack_manifest_validation_and_traversal(tmp_path):
    store = AvatarPackStore(tmp_path / "avatars")
    packs = store.list_packs()
    assert packs[0]["id"] == BUILTIN_PACK_ID
    assert packs[0]["builtin"] is True

    saved = store.save_pack(
        {
            "name": "Cozy Sprite",
            "kind": "sprite",
            "columns": 2,
            "rows": 2,
            "animations": {"IDLE": {"frames": [0, 1], "fps": 4, "loop": True}},
        },
        asset_filename="sheet.png",
        asset_base64=TINY_PNG,
    )
    assert saved["id"] == "cozy-sprite"
    assert saved["source"] == "sheet.png"

    for bad in (
        {"name": "Bad Kind", "kind": "unknown"},
        {"name": "Bad Grid", "kind": "sprite", "columns": 0},
        {"name": "Bad Clip", "kind": "sprite", "animations": {"IDLE": {"frames": [0], "fps": 0}}},
    ):
        with pytest.raises(AvatarPackError):
            store.save_pack(bad)

    with pytest.raises(AvatarPackError):
        safe_asset_path(tmp_path / "avatars" / "cozy-sprite", "../escape.png")

    huge = base64.b64encode(b"A" * (MAX_ASSET_BYTES + 16)).decode("ascii")
    with pytest.raises(AvatarPackError):
        store.save_pack({"name": "Too Big", "kind": "vrm"}, asset_filename="big.vrm", asset_base64=huge)

    with pytest.raises(AvatarPackError):
        store.delete_pack(BUILTIN_PACK_ID)


def test_avatar_packs_ws_rest_and_perch_settings(tmp_path):
    db = Store(tmp_path / "phoebe.db")
    try:
        with TestClient(create_app(db, "test-token")) as client:
            with client.websocket_connect("/ws?token=test-token") as ws:
                snap = hello(ws)
                assert snap["settings"]["avatar_pack_id"] == BUILTIN_PACK_ID
                assert snap["settings"]["pet_perch"] is False
                assert snap["settings"]["pet_reduced_motion"] is False
                assert any(p["id"] == BUILTIN_PACK_ID for p in snap["avatar_packs"])

                send(
                    ws,
                    "avatar.save_pack",
                    {
                        "manifest": {
                            "name": "Pixel Pet",
                            "kind": "sprite",
                            "columns": 2,
                            "rows": 1,
                            "animations": {"IDLE": {"frames": [0], "fps": 4, "loop": True}},
                        },
                        "asset_filename": "pet.png",
                        "asset_base64": TINY_PNG,
                    },
                )
                saved = until(ws, "avatar.packs")[-1]["payload"]["saved"]
                pid = saved["id"]

                assert client.get(f"/avatar-pack/{pid}/pet.png").status_code == 401
                ok_resp = client.get(f"/avatar-pack/{pid}/pet.png?token=test-token")
                assert ok_resp.status_code == 200
                assert ok_resp.headers["content-type"].startswith("image/png")

                send(
                    ws,
                    "settings.update",
                    {"patch": {"pet_perch": True, "pet_reduced_motion": True, "avatar_pack_id": pid}},
                )
                s_changed = until(ws, "settings.changed")[-1]["payload"]["settings"]
                assert s_changed["pet_perch"] is True
                assert s_changed["pet_reduced_motion"] is True
                assert s_changed["avatar_pack_id"] == pid

                send(ws, "avatar.delete_pack", {"pack_id": pid})
                frames = until(ws, "avatar.packs")
                assert any(f["type"] == "settings.changed" and f["payload"]["settings"]["avatar_pack_id"] == BUILTIN_PACK_ID for f in frames)
                assert all(p["id"] != pid for p in frames[-1]["payload"]["packs"])
    finally:
        db.close()
