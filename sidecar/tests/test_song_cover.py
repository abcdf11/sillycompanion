"""Tests for mason369/AI-RVC song cover integration, Pet Karaoke playback, and explicit call-type selection."""

from __future__ import annotations

import io
import json
import struct
import sys
import uuid
import wave
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from phoebe_sidecar.app import create_app
from phoebe_sidecar.store import Store
from phoebe_sidecar.voice.song_cover import (
    SongCoverError,
    SongCoverStore,
    compute_wav_envelope,
    detect_cover_engine,
    parse_cover_command,
    ping_ai_rvc,
)


def _make_wav_bytes(samples: int = 2400, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(struct.pack("<" + "h" * samples, *([3000] * samples)))
    return buf.getvalue()


def test_song_cover_engine_detection_and_command_safety(tmp_path: Path) -> None:
    assert detect_cover_engine([], name="Phoebe", api_url="http://127.0.0.1:7860") == "ai_rvc"
    assert detect_cover_engine(["voice.pth", "added.index"]) == "rvc_v2"
    assert detect_cover_engine(["G_1000.pth", "config.json"]) == "sovits_svc"
    assert detect_cover_engine(["ref_singer.wav"]) == "seed_vc"
    assert detect_cover_engine([], name="Custom", api_url="http://127.0.0.1:6969") == "rvc_api"

    with pytest.raises(SongCoverError):
        detect_cover_engine(["readme.txt"])

    argv = parse_cover_command(
        'python run.py -m "{model_path}" -i "{input_song}" -o "{output_song}" --pitch {pitch}',
        {
            "model_path": r"C:\Voices\Phoebe RVC.pth",
            "input_song": "/tmp/in.wav",
            "output_song": "/tmp/out.wav",
            "pitch": "4",
        },
    )
    assert argv == ["python", "run.py", "-m", r"C:\Voices\Phoebe RVC.pth", "-i", "/tmp/in.wav", "-o", "/tmp/out.wav", "--pitch", "4"]

    with pytest.raises(SongCoverError):
        parse_cover_command("python run.py && calc", {})

    wav_path = tmp_path / "tone.wav"
    wav_path.write_bytes(_make_wav_bytes(samples=4800, rate=24000))
    env = compute_wav_envelope(wav_path, fps=60)
    assert len(env) >= 10
    assert all(0.0 <= v <= 1.0 for v in env)


def test_song_cover_store_zip_import_cli_cover_and_tracks(tmp_path: Path) -> None:
    store = SongCoverStore(tmp_path / "song_covers")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("phoebe.pth", b"RVC-WEIGHTS")
        zf.writestr("added_phoebe.index", b"FAISS-INDEX")

    # No ';' in the inline script: command templates reject shell metacharacters.
    copy_script = "__import__('shutil').copyfile(*__import__('sys').argv[1:3])"
    cmd = f'"{sys.executable}" -c "{copy_script}" "{{input_song}}" "{{output_song}}"'
    model = store.import_model_zip(
        zbuf.getvalue(),
        name="Phoebe RVC",
        command_template=cmd,
        default_pitch=2,
        f0_method="rmvpe",
    )
    assert model["engine"] == "rvc_v2"
    assert model["model_path"].endswith("phoebe.pth")
    assert model["index_path"].endswith("added_phoebe.index")

    raw_song = _make_wav_bytes()
    track = store.generate_cover(
        "karaoke_song.wav",
        raw_song,
        model_id=model["id"],
        title="Phoebe Cover Song",
        pitch_shift=3,
    )
    assert track["title"] == "Phoebe Cover Song"
    assert track["model_name"] == "Phoebe RVC"
    assert store.resolve_track_path(track["filename"]).is_file()

    assert store.delete_track(track["id"]) is True
    assert store.list_tracks() == []
    assert store.delete_model(model["id"]) is True
    assert store.list_models() == []


def test_song_cover_http_ws_and_call_type_selection(tmp_path: Path) -> None:
    db_store = Store(tmp_path / "sc_ws.db")
    db_store.update_settings({"model": "openai/gpt-4o"})
    with TestClient(create_app(db_store, "test-token")) as client:
        # 1. Import finished track over HTTP and stream it with valid token only
        wav_bytes = _make_wav_bytes()
        resp = client.post(
            "/song-cover/track/import?token=test-token&filename=demo.wav&title=My+Song+Cover",
            content=wav_bytes,
        )
        assert resp.status_code == 200
        track = resp.json()["track"]
        assert track["title"] == "My Song Cover"

        assert client.get(f"/song-covers/{track['filename']}?token=wrong").status_code == 401
        ok_audio = client.get(f"/song-covers/{track['filename']}?token=test-token")
        assert ok_audio.status_code == 200
        assert ok_audio.content == wav_bytes

        # 2. Import RVC model archive over HTTP
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("idol.pth", b"WEIGHTS")
        m_resp = client.post(
            "/song-cover/model/import?token=test-token&filename=idol.zip&name=Idol&engine=ai_rvc&api_url=http%3A%2F%2F127.0.0.1%3A7860",
            content=zbuf.getvalue(),
        )
        assert m_resp.status_code == 200
        assert m_resp.json()["model"]["engine"] == "ai_rvc"

        # 3. WebSocket register, ping, delete, and call-type selection ("chat")
        with client.websocket_connect("/ws?token=test-token") as ws:
            def send(kind: str, **payload: Any) -> None:
                ws.send_json({"v": 1, "type": kind, "id": uuid.uuid4().hex, "payload": payload})

            send("hello", client="studio")
            assert ws.receive_json()["type"] == "hello.ok"
            snap = ws.receive_json()["payload"]
            assert len(snap["workbench"]["song_cover_tracks"]) == 1
            assert len(snap["workbench"]["song_cover_models"]) == 1

            send("song_cover.register_model", name="AI-RVC Server", engine="ai_rvc", api_url="http://127.0.0.1:7860")
            wb_ev = ws.receive_json()
            assert wb_ev["type"] == "workbench.state"
            assert len(wb_ev["payload"]["song_cover_models"]) == 2

            with patch("phoebe_sidecar.app.ping_ai_rvc", return_value={"reachable": True, "url": "http://127.0.0.1:7860", "gradio": True, "endpoints": ["/predict"], "error": None}):
                send("song_cover.ping", api_url="http://127.0.0.1:7860")
                ping_ev = ws.receive_json()
                assert ping_ev["type"] == "song_cover.status"
                assert ping_ev["payload"]["reachable"] is True

            # Verify companion.control start_live with explicit text="chat" selects chat voice mode
            cid = snap["active_character_id"]
            chat_id = snap["active_chat"]["id"]
            send("companion.control", action="start_live", text="chat", chat_id=chat_id)
            saw_chat_select = False
            for _ in range(10):
                ev = ws.receive_json()
                if ev["type"] == "settings.changed" and ev["payload"]["settings"]["live_profile_id"] == "chat":
                    saw_chat_select = True
                    break
            assert saw_chat_select is True
            assert cid is not None

            send("song_cover.delete_track", track_id=track["id"])
            wb_after = None
            for _ in range(10):
                ev = ws.receive_json()
                if ev["type"] == "workbench.state":
                    wb_after = ev["payload"]
                    break
            assert wb_after is not None
            assert wb_after["song_cover_tracks"] == []

    # Check unreachable ping_ai_rvc returns structured offline dict cleanly
    offline = ping_ai_rvc("not-http://bad")
    assert offline["reachable"] is False
    db_store.close()
