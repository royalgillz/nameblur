import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

import nameblur.splice as splice
from nameblur.server import create_app

TOKEN = "test-token"
AUTH = {"X-NameBlur-Token": TOKEN}


@pytest.fixture()
def client():
    with TestClient(create_app(TOKEN)) as c:
        yield c


def make_wav(tmp_path, duration=4.0, sr=16000, freq=220.0):
    t = np.arange(int(duration * sr)) / sr
    audio = (0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    path = tmp_path / "input.wav"
    sf.write(path, audio, sr)
    return path


def fake_tts(text, target_duration, **kwargs):
    sr = 24000
    n = max(1, int(target_duration * 0.8 * sr))
    t = np.arange(n) / sr
    return (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), sr


def test_token_required(client):
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers=AUTH).status_code == 200
    # query-param form, for <audio>/EventSource which can't set headers
    assert client.get(f"/health?token={TOKEN}").status_code == 200
    assert client.get("/health", headers={"X-NameBlur-Token": "wrong"}).status_code == 401


def test_probe_and_peaks(client, tmp_path):
    wav = make_wav(tmp_path)
    r = client.post("/media/probe", json={"path": str(wav)}, headers=AUTH)
    assert r.status_code == 200
    info = r.json()
    assert info["duration"] == pytest.approx(4.0, abs=0.1)
    assert len(info["audio_streams"]) == 1

    r = client.get("/media/peaks", params={"path": str(wav), "buckets": 100}, headers=AUTH)
    assert r.status_code == 200
    peaks = r.json()
    assert peaks["duration"] == pytest.approx(4.0, abs=0.1)
    assert len(peaks["min"]) == len(peaks["max"])
    assert 90 <= len(peaks["min"]) <= 110
    # a 0.2-amplitude sine should fill the buckets symmetrically
    assert max(peaks["max"]) == pytest.approx(0.2, abs=0.02)
    assert min(peaks["min"]) == pytest.approx(-0.2, abs=0.02)


def test_probe_missing_file(client):
    r = client.post("/media/probe", json={"path": "Z:/nope/missing.mp4"}, headers=AUTH)
    assert r.status_code == 404


def test_detections_roundtrip(client, tmp_path):
    doc = {
        "source": "x.mp4",
        "audio_index": 0,
        "sample_rate": 16000,
        "duration": 4.0,
        "replacements": {"John": "the teacher"},
        "detections": [
            {
                "id": 0, "name": "John", "matched_text": "John's",
                "start": 1.0, "end": 1.4, "confidence": 0.9,
                "context": "told John's story", "apply": False, "source": "ner",
            }
        ],
    }
    out = tmp_path / "x.detections.json"
    r = client.put("/detections", json={"path": str(out), "document": doc}, headers=AUTH)
    assert r.status_code == 200

    r = client.get("/detections", params={"path": str(out)}, headers=AUTH)
    assert r.status_code == 200
    loaded = r.json()
    assert loaded["replacements"] == {"John": "the teacher"}
    assert loaded["detections"][0]["apply"] is False
    assert loaded["detections"][0]["matched_text"] == "John's"


def test_replacement_pool(client):
    r = client.get("/replacement-pool", headers=AUTH)
    assert r.status_code == 200
    assert "the patient" in r.json()["words"]


def test_preview_returns_edited_window(client, tmp_path, monkeypatch):
    monkeypatch.setattr(splice, "synthesize_to_fit", fake_tts)
    wav = make_wav(tmp_path, duration=8.0)
    r = client.post(
        "/preview",
        json={
            "path": str(wav), "name": "John", "replacement": "the teacher",
            "start": 4.0, "end": 4.5,
        },
        headers=AUTH,
    )
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    w0 = float(r.headers["X-Window-Start"])
    w1 = float(r.headers["X-Window-End"])
    assert w0 == pytest.approx(4.0 - 2.5, abs=0.01)
    assert w1 == pytest.approx(4.5 + 2.5, abs=0.01)

    out = tmp_path / "preview.wav"
    out.write_bytes(r.content)
    data, sr = sf.read(out, dtype="float32", always_2d=True)
    assert len(data) / sr == pytest.approx(w1 - w0, abs=0.05)
    # the detection region differs from the original tone
    orig = (0.2 * np.sin(2 * np.pi * 220.0 * (np.arange(int(8.0 * sr)) / sr))).astype(np.float32)
    s = int((4.1 - w0) * sr)
    e = int((4.4 - w0) * sr)
    assert not np.allclose(data[s:e, 0], orig[int(4.1 * sr):int(4.1 * sr) + (e - s)], atol=0.02)


def test_preview_rejects_bad_window(client, tmp_path):
    wav = make_wav(tmp_path)
    r = client.post(
        "/preview",
        json={"path": str(wav), "name": "X", "replacement": "y", "start": 2.0, "end": 1.0},
        headers=AUTH,
    )
    assert r.status_code == 422


def test_names_endpoints(client, tmp_path, monkeypatch):
    import nameblur.namedict as namedict

    monkeypatch.setattr(namedict, "dictionary_path", lambda: tmp_path / "names.json")

    r = client.get("/names", headers=AUTH)
    assert r.json() == {"names": []}

    r = client.post("/names", json={"name": "Priya", "aliases": ["Pri"]}, headers=AUTH)
    assert r.json()["names"] == [{"name": "Priya", "aliases": ["Pri"], "replacement": None}]

    # adding again merges aliases instead of duplicating
    r = client.post("/names", json={"name": "priya", "aliases": ["P"]}, headers=AUTH)
    assert r.json()["names"] == [{"name": "Priya", "aliases": ["Pri", "P"], "replacement": None}]

    # a saved replacement persists; replace=True overwrites the alias list
    r = client.post(
        "/names",
        json={"name": "priya", "aliases": ["Pri"], "replacement": "care coordinator",
              "replace": True},
        headers=AUTH,
    )
    assert r.json()["names"] == [
        {"name": "Priya", "aliases": ["Pri"], "replacement": "care coordinator"}
    ]
    # empty replacement clears it
    r = client.post("/names", json={"name": "priya", "replacement": ""}, headers=AUTH)
    assert r.json()["names"][0]["replacement"] is None

    r = client.delete("/names/PRIYA", headers=AUTH)
    assert r.json() == {"names": []}
    assert client.delete("/names/PRIYA", headers=AUTH).status_code == 404
