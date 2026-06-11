"""Export must preserve stream layout, languages, subtitles and chapters.

These tests build small real media files with ffmpeg; they skip if no ffmpeg
binary is available.
"""

import json
import subprocess

import numpy as np
import pytest
import soundfile as sf

from nameblur.export import export
from nameblur.media import MediaError, probe, run_ffmpeg

try:
    from nameblur.media import ffmpeg_path

    ffmpeg_path()
except MediaError:
    pytest.skip("ffmpeg not available", allow_module_level=True)

DURATION = 3.0

FFMETADATA = """\
;FFMETADATA1
title=multitrack test

[CHAPTER]
TIMEBASE=1/1000
START=0
END=1500
title=First half

[CHAPTER]
TIMEBASE=1/1000
START=1500
END=3000
title=Second half
"""

SRT = """\
1
00:00:00,500 --> 00:00:01,500
hello there

2
00:00:02,000 --> 00:00:02,800
goodbye
"""


def build_multitrack(tmp_path, container: str):
    """video + eng audio (default) + spa audio + subtitles + chapters."""
    meta = tmp_path / "meta.txt"
    meta.write_text(FFMETADATA, encoding="utf-8")
    srt = tmp_path / "subs.srt"
    srt.write_text(SRT, encoding="utf-8")
    out = tmp_path / f"multi.{container}"

    sub_codec = ["-c:s", "mov_text"] if container == "mp4" else ["-c:s", "srt"]
    audio_codec = ["-c:a", "aac", "-b:a", "128k"] if container == "mp4" else ["-c:a", "flac"]
    run_ffmpeg(
        [
            "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate=25:duration={DURATION}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={DURATION}",
            "-f", "lavfi", "-i", f"sine=frequency=880:duration={DURATION}",
            "-i", str(srt),
            "-f", "ffmetadata", "-i", str(meta),
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
            "-map_metadata", "4", "-map_chapters", "4",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
            *audio_codec, *sub_codec,
            "-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=Main",
            "-metadata:s:a:1", "language=spa",
            "-metadata:s:s:0", "language=eng",
            "-disposition:a:0", "default",
            str(out),
        ]
    )
    return out


def make_edited_wav(tmp_path, sr=48000):
    t = np.arange(int(DURATION * sr)) / sr
    wav = tmp_path / "edited.wav"
    sf.write(wav, (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), sr, subtype="PCM_16")
    return wav


def probe_raw(path) -> dict:
    from nameblur.media import ffprobe_path

    proc = subprocess.run(
        [ffprobe_path(), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", "-show_chapters", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize("container", ["mkv", "mp4"])
def test_layout_languages_chapters_preserved(tmp_path, container):
    src = build_multitrack(tmp_path, container)
    edited = make_edited_wav(tmp_path)
    out = tmp_path / f"out.{container}"
    export(probe(src), edited, out, audio_index=0)

    before = probe_raw(src)
    after = probe_raw(out)

    # identical stream order and types
    assert [s["codec_type"] for s in after["streams"]] == \
        [s["codec_type"] for s in before["streams"]]

    a_before = [s for s in before["streams"] if s["codec_type"] == "audio"]
    a_after = [s for s in after["streams"] if s["codec_type"] == "audio"]
    assert len(a_after) == 2
    # the replaced track keeps position, language and default flag
    assert a_after[0].get("tags", {}).get("language") == "eng"
    assert a_after[0]["disposition"]["default"] == 1
    # the untouched track is codec-copied, language intact
    assert a_after[1].get("tags", {}).get("language") == "spa"
    assert a_after[1]["codec_name"] == a_before[1]["codec_name"]

    subs = [s for s in after["streams"] if s["codec_type"] == "subtitle"]
    assert len(subs) == 1

    assert len(after.get("chapters", [])) == 2
    titles = [c.get("tags", {}).get("title") for c in after["chapters"]]
    assert titles == ["First half", "Second half"]


def test_mp4_video_track_timescale_preserved(tmp_path):
    src = build_multitrack(tmp_path, "mp4")
    edited = make_edited_wav(tmp_path)
    out = tmp_path / "out.mp4"
    export(probe(src), edited, out, audio_index=0)

    def video_time_base(path):
        data = probe_raw(path)
        return next(s["time_base"] for s in data["streams"] if s["codec_type"] == "video")

    assert video_time_base(out) == video_time_base(src)


def test_replacing_second_track_leaves_first_untouched(tmp_path):
    src = build_multitrack(tmp_path, "mkv")
    edited = make_edited_wav(tmp_path)
    out = tmp_path / "out.mkv"
    export(probe(src), edited, out, audio_index=1)

    after = probe_raw(out)
    a_after = [s for s in after["streams"] if s["codec_type"] == "audio"]
    assert a_after[0].get("tags", {}).get("language") == "eng"
    assert a_after[0]["codec_name"] == "flac"  # untouched original
    assert a_after[1].get("tags", {}).get("language") == "spa"
