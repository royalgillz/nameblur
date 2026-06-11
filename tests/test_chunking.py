"""Chunk planning and checkpoint behavior (pure logic, no ffmpeg/models)."""

from nameblur.chunking import (
    Checkpoint,
    Chunk,
    checkpoint_path_for,
    parse_mean_volume,
    parse_silences,
    plan_chunks,
)

VOLUMEDETECT_LOG = """\
[Parsed_volumedetect_0 @ 0000023] n_samples: 230400
[Parsed_volumedetect_0 @ 0000023] mean_volume: -27.4 dB
[Parsed_volumedetect_0 @ 0000023] max_volume: -5.0 dB
"""

SILENCEDETECT_LOG = """\
[silencedetect @ 0000023] silence_start: 12.5
[silencedetect @ 0000023] silence_end: 13.4 | silence_duration: 0.9
[silencedetect @ 0000023] silence_start: 600.1
[silencedetect @ 0000023] silence_end: 602.3 | silence_duration: 2.2
size=N/A time=00:20:00.00 bitrate=N/A speed= 980x
"""


def test_parse_mean_volume():
    assert parse_mean_volume(VOLUMEDETECT_LOG) == -27.4
    assert parse_mean_volume("no volume here") is None


def test_parse_silences():
    assert parse_silences(SILENCEDETECT_LOG, 1200.0) == [(12.5, 13.4), (600.1, 602.3)]


def test_parse_silences_closes_dangling_start_at_eof():
    log = "[silencedetect @ 0] silence_start: 1190.0\n"
    assert parse_silences(log, 1200.0) == [(1190.0, 1200.0)]


def test_plan_chunks_short_file_is_single_chunk():
    chunks = plan_chunks(120.0, [], target_s=600.0, window_s=90.0)
    assert chunks == [Chunk(0, 0.0, 120.0)]


def test_plan_chunks_prefers_longest_silence_near_target():
    # Two pauses inside the +/-90 s window around t=600: the longer one wins.
    silences = [(550.0, 550.4), (640.0, 642.0)]
    chunks = plan_chunks(1200.0, silences, target_s=600.0, window_s=90.0)
    assert len(chunks) == 2
    assert chunks[0].end == (640.0 + 642.0) / 2.0
    assert chunks[1] == Chunk(1, chunks[0].end, 1200.0)


def test_plan_chunks_hard_cut_without_silence():
    chunks = plan_chunks(2000.0, [], target_s=600.0, window_s=90.0)
    assert [c.start for c in chunks] == [0.0, 600.0, 1200.0, 1800.0]
    assert chunks[-1].end == 2000.0


def test_plan_chunks_cover_everything_contiguously():
    silences = [(i * 100.0, i * 100.0 + 1.0) for i in range(1, 80)]
    chunks = plan_chunks(7777.0, silences, target_s=600.0, window_s=90.0)
    assert chunks[0].start == 0.0
    assert chunks[-1].end == 7777.0
    for prev, cur in zip(chunks, chunks[1:]):
        assert prev.end == cur.start
        assert cur.index == prev.index + 1


def test_checkpoint_roundtrip(tmp_path):
    path = tmp_path / "x.mp4.nameblur-partial.json"
    fp = {"size": 1, "mtime": 2, "model": "small"}

    ck = Checkpoint(path, fp)
    ck.language = "en"
    ck.chunks = [Chunk(0, 0.0, 10.0), Chunk(1, 10.0, 20.0)]
    ck.done[0] = {"segments": [], "words": []}
    ck.save()

    again = Checkpoint(path, fp)
    assert again.language == "en"
    assert again.chunks == ck.chunks
    assert again.done == {0: {"segments": [], "words": []}}


def test_checkpoint_fingerprint_mismatch_starts_fresh(tmp_path):
    path = tmp_path / "x.mp4.nameblur-partial.json"
    ck = Checkpoint(path, {"size": 1})
    ck.chunks = [Chunk(0, 0.0, 10.0)]
    ck.done[0] = {"segments": [], "words": []}
    ck.save()

    other = Checkpoint(path, {"size": 999})
    assert other.chunks is None
    assert other.done == {}


def test_checkpoint_no_resume_ignores_existing(tmp_path):
    path = tmp_path / "x.mp4.nameblur-partial.json"
    ck = Checkpoint(path, {"size": 1})
    ck.done[0] = {"segments": [], "words": []}
    ck.save()

    fresh = Checkpoint(path, {"size": 1}, resume=False)
    assert fresh.done == {}


def test_checkpoint_corrupt_file_starts_fresh(tmp_path):
    path = tmp_path / "x.mp4.nameblur-partial.json"
    path.write_text("{not json", encoding="utf-8")
    ck = Checkpoint(path, {"size": 1})
    assert ck.done == {} and ck.chunks is None


def test_checkpoint_discard(tmp_path):
    path = tmp_path / "x.mp4.nameblur-partial.json"
    ck = Checkpoint(path, {"size": 1})
    ck.save()
    assert path.exists()
    ck.discard()
    assert not path.exists()
    ck.discard()  # idempotent


def test_checkpoint_path_keeps_original_extension():
    # corpus.mp4 and corpus.mkv must not share one checkpoint file
    a = checkpoint_path_for("d/corpus.mp4")
    b = checkpoint_path_for("d/corpus.mkv")
    assert a != b
    assert a.name == "corpus.mp4.nameblur-partial.json"
