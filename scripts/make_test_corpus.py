"""Generate test media with exact ground-truth name timestamps.

Each sentence part is synthesized separately and concatenated at known sample
offsets, so the true start/end of every spoken name is known to the sample.
Outputs (under testdata/): base WAV, mp4 (aac), mkv (flac), mov (pcm) with a
test-pattern video track, plus ground_truth.json.

Usage: uv run python scripts/make_test_corpus.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

import truststore

truststore.inject_into_ssl()

from nameblur.media import run_ffmpeg  # noqa: E402
from nameblur.synth import synthesize  # noqa: E402

# synthesize() already trims the TTS's own padding silence, so each part's
# samples start/end at actual speech and the ground-truth spans are tight.

OUT_DIR = Path(__file__).resolve().parents[1] / "testdata"

# (spoken text, name or None)
PARTS = [
    ("Hello everyone, and welcome to the meeting.", None),
    ("My name is", None),
    ("John", "John"),
    ("and I will be presenting our results today.", None),
    ("First, I would like to thank", None),
    ("Mary", "Mary"),
    ("for organizing this whole session.", None),
    ("Earlier this morning,", None),
    ("John", "John"),
    ("spoke with the development team about the schedule.", None),
]

GAP_S = 0.08  # short pause between parts


def main() -> int:
    OUT_DIR.mkdir(exist_ok=True)
    chunks: list[np.ndarray] = []
    names: list[dict] = []
    sr = None
    pos = 0

    for text, name in PARTS:
        samples, sr = synthesize(text)
        if name:
            names.append(
                {"name": name, "start": pos / sr, "end": (pos + len(samples)) / sr}
            )
        chunks.append(samples)
        pos += len(samples)
        silence = np.zeros(int(GAP_S * sr), dtype=np.float32)
        chunks.append(silence)
        pos += len(silence)

    audio = np.concatenate(chunks)
    base_wav = OUT_DIR / "corpus.wav"
    sf.write(base_wav, audio, sr, subtype="PCM_16")
    duration = len(audio) / sr
    print(f"base audio: {duration:.2f}s at {sr} Hz, {len(names)} name spans")

    video_src = f"testsrc2=size=640x360:rate=25:duration={duration:.3f}"
    variants = {
        "corpus.mp4": ["-c:a", "aac", "-b:a", "160k"],
        "corpus.mkv": ["-c:a", "flac"],
        "corpus.mov": ["-c:a", "pcm_s16le"],
    }
    for fname, acodec in variants.items():
        run_ffmpeg(
            [
                "-f", "lavfi", "-i", video_src,
                "-i", str(base_wav),
                "-map", "0:v", "-map", "1:a",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-shortest",
                *acodec,
                str(OUT_DIR / fname),
            ]
        )
        print(f"wrote {OUT_DIR / fname}")

    gt = {"sample_rate": sr, "duration": duration, "names": names}
    (OUT_DIR / "ground_truth.json").write_text(json.dumps(gt, indent=2), encoding="utf-8")
    print(f"wrote {OUT_DIR / 'ground_truth.json'}")
    for n in names:
        print(f"  {n['name']}: {n['start']:.3f}–{n['end']:.3f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
