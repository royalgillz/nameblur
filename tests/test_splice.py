import numpy as np
import soundfile as sf

import nameblur.splice as splice
from nameblur.schema import Detection, DetectionDocument


def fake_tts(text, target_duration, **kwargs):
    # 440 Hz burst at 24 kHz, slightly shorter than the gap
    sr = 24000
    n = max(1, int(target_duration * 0.8 * sr))
    t = np.arange(n) / sr
    return (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), sr


def test_fit_to_gap_exact_length():
    sr = 48000
    for clip_len, gap in [(100, 500), (500, 500), (900, 500)]:
        clip = np.ones(clip_len, dtype=np.float32)
        out, truncated = splice._fit_to_gap(clip, gap, sr)
        assert len(out) == gap
        assert truncated == (clip_len > gap)


def test_snap_finds_zero_crossing():
    sr = 48000
    t = np.arange(sr) / sr
    mono = np.sin(2 * np.pi * 100 * t).astype(np.float32)
    idx = splice._snap_to_zero_crossing(mono, 1000, sr)
    assert abs(float(mono[idx])) < 0.01


def test_splice_preserves_length_and_replaces_region(tmp_path, monkeypatch):
    monkeypatch.setattr(splice, "synthesize_to_fit", fake_tts)
    sr = 48000
    dur = 5.0
    t = np.arange(int(dur * sr)) / sr
    # speech stand-in: 200 Hz tone everywhere
    audio = (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    wav_in = tmp_path / "in.wav"
    sf.write(wav_in, audio, sr)

    doc = DetectionDocument(source="x", audio_index=0, sample_rate=sr, duration=dur)
    doc.detections = [Detection(0, "John", "John", 2.0, 2.5, 0.9, "…")]
    doc.replacements = {"John": "the teacher"}

    wav_out = tmp_path / "out.wav"
    reports = splice.splice_replacements(wav_in, doc, wav_out)

    out, out_sr = sf.read(wav_out, dtype="float32", always_2d=True)
    assert out_sr == sr
    assert out.shape[0] == len(audio)  # length invariant
    assert len(reports) == 1
    # outside the edit region the audio is untouched
    untouched = out[: int(1.5 * sr), 0]
    np.testing.assert_allclose(untouched, audio[: int(1.5 * sr)], atol=2 / 32768)
    # inside, the 200 Hz tone is gone (replaced by the 440 Hz burst)
    mid = out[int(2.15 * sr) : int(2.35 * sr), 0]
    orig_mid = audio[int(2.15 * sr) : int(2.35 * sr)]
    assert not np.allclose(mid, orig_mid, atol=0.01)


def oversized_tts(text, target_duration, **kwargs):
    # 20% longer than the gap even after the synth speed cap
    sr = 24000
    n = int(target_duration * 1.2 * sr)
    t = np.arange(n) / sr
    return (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), sr


def test_oversized_clip_is_squeezed_not_truncated(tmp_path, monkeypatch):
    monkeypatch.setattr(splice, "synthesize_to_fit", oversized_tts)
    sr = 48000
    dur = 5.0
    t = np.arange(int(dur * sr)) / sr
    audio = (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    wav_in = tmp_path / "in.wav"
    sf.write(wav_in, audio, sr)

    doc = DetectionDocument(source="x", audio_index=0, sample_rate=sr, duration=dur)
    doc.detections = [Detection(0, "John", "John", 2.0, 2.5, 0.9, "…")]
    doc.replacements = {"John": "the teacher"}

    reports = splice.splice_replacements(wav_in, doc, tmp_path / "out.wav")
    assert len(reports) == 1
    assert reports[0].squeeze > 1.0
    assert not reports[0].truncated


def test_neighboring_detections_do_not_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(splice, "synthesize_to_fit", fake_tts)
    sr = 48000
    dur = 6.0
    n = int(dur * sr)
    t = np.arange(n) / sr
    audio = (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    # quiet stretch between the two names tempts both expansions
    audio[int(2.5 * sr) : int(2.9 * sr)] *= 0.01
    wav_in = tmp_path / "in.wav"
    sf.write(wav_in, audio, sr)

    doc = DetectionDocument(source="x", audio_index=0, sample_rate=sr, duration=dur)
    doc.detections = [
        Detection(0, "John", "John", 2.0, 2.5, 0.9, "…"),
        Detection(1, "Mary", "Mary", 2.9, 3.4, 0.9, "…"),
    ]
    doc.replacements = {"John": "the teacher", "Mary": "the boss"}

    reports = splice.splice_replacements(wav_in, doc, tmp_path / "out.wav")
    assert len(reports) == 2
    assert reports[0].end_s <= reports[1].start_s + 1e-6


def quiet_tts(text, target_duration, **kwargs):
    sr = 24000
    n = max(1, int(target_duration * 0.8 * sr))
    t = np.arange(n) / sr
    # absurdly quiet insert: unclamped loudness match would need ~+40 dB
    return (0.002 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), sr


def test_gain_is_clamped(tmp_path, monkeypatch):
    monkeypatch.setattr(splice, "synthesize_to_fit", quiet_tts)
    sr = 48000
    dur = 5.0
    t = np.arange(int(dur * sr)) / sr
    audio = (0.6 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    wav_in = tmp_path / "in.wav"
    sf.write(wav_in, audio, sr)

    doc = DetectionDocument(source="x", audio_index=0, sample_rate=sr, duration=dur)
    doc.detections = [Detection(0, "John", "John", 2.0, 2.5, 0.9, "…")]
    doc.replacements = {"John": "the teacher"}

    reports = splice.splice_replacements(wav_in, doc, tmp_path / "out.wav")
    assert abs(reports[0].gain_db) <= splice.MAX_GAIN_DB + 1e-6
