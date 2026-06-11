"""Silence-based chunk planning and the analyze checkpoint for long files.

Long recordings are transcribed chunk by chunk so memory stays bounded and an
interrupted run can pick up where it stopped. Cuts are placed in the middle of
detected pauses near the target chunk length, so no word straddles a boundary.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .media import run_ffmpeg

CHECKPOINT_VERSION = 1

# A pause must be at least this long to host a cut.
MIN_SILENCE_S = 0.3
# The silence threshold follows the track's mean volume so quiet recordings
# still produce usable pauses, clamped to sane absolute bounds.
SILENCE_REL_DB = -10.0
SILENCE_MIN_DB = -60.0
SILENCE_MAX_DB = -25.0

_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB")
_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


@dataclass
class Chunk:
    index: int
    start: float  # seconds
    end: float

    @property
    def duration(self) -> float:
        return self.end - self.start


def parse_mean_volume(ffmpeg_stderr: str) -> float | None:
    m = _MEAN_VOLUME_RE.search(ffmpeg_stderr)
    return float(m.group(1)) if m else None


def parse_silences(ffmpeg_stderr: str, duration: float) -> list[tuple[float, float]]:
    """silencedetect log -> [(start, end)]. A silence still open at EOF is
    closed at the track duration."""
    silences: list[tuple[float, float]] = []
    open_start: float | None = None
    for line in ffmpeg_stderr.splitlines():
        if (m := _SILENCE_START_RE.search(line)) is not None:
            open_start = float(m.group(1))
        elif (m := _SILENCE_END_RE.search(line)) is not None and open_start is not None:
            silences.append((max(0.0, open_start), float(m.group(1))))
            open_start = None
    if open_start is not None:
        silences.append((max(0.0, open_start), duration))
    return silences


def detect_silences(wav_path: str | Path, duration: float) -> list[tuple[float, float]]:
    vol = run_ffmpeg(["-i", str(wav_path), "-af", "volumedetect", "-f", "null", "-"])
    mean = parse_mean_volume(vol.stderr)
    threshold = (
        SILENCE_MAX_DB
        if mean is None
        else min(SILENCE_MAX_DB, max(SILENCE_MIN_DB, mean + SILENCE_REL_DB))
    )
    det = run_ffmpeg(
        [
            "-i", str(wav_path),
            "-af", f"silencedetect=noise={threshold:.1f}dB:d={MIN_SILENCE_S}",
            "-f", "null", "-",
        ]
    )
    return parse_silences(det.stderr, duration)


def plan_chunks(
    duration: float,
    silences: list[tuple[float, float]],
    target_s: float,
    window_s: float,
) -> list[Chunk]:
    """Cut points near every multiple of target_s, each at the midpoint of the
    longest pause within +/- window_s; hard cut only if that range has none."""
    chunks: list[Chunk] = []
    cursor = 0.0
    while duration - cursor > target_s + window_s:
        ideal = cursor + target_s
        best: tuple[float, float] | None = None  # (pause length, midpoint)
        for s, e in silences:
            mid = (s + e) / 2.0
            if ideal - window_s <= mid <= ideal + window_s and mid > cursor:
                if best is None or (e - s) > best[0]:
                    best = (e - s, mid)
        cut = best[1] if best else ideal
        chunks.append(Chunk(len(chunks), cursor, cut))
        cursor = cut
    chunks.append(Chunk(len(chunks), cursor, duration))
    return chunks


class Checkpoint:
    """Per-chunk transcription results, persisted next to the input media.

    The fingerprint ties a checkpoint to one (file, settings) combination;
    anything stale is silently ignored and overwritten.
    """

    def __init__(self, path: str | Path, fingerprint: dict, resume: bool = True):
        self.path = Path(path)
        self.fingerprint = fingerprint
        self.language: str | None = None
        self.chunks: list[Chunk] | None = None
        self.done: dict[int, dict] = {}
        if not (resume and self.path.exists()):
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if data.get("version") != CHECKPOINT_VERSION or data.get("fingerprint") != fingerprint:
            return
        self.language = data.get("language")
        self.chunks = [Chunk(**c) for c in data.get("chunks", [])] or None
        self.done = {int(k): v for k, v in data.get("done", {}).items()}

    def save(self) -> None:
        data = {
            "version": CHECKPOINT_VERSION,
            "fingerprint": self.fingerprint,
            "language": self.language,
            "chunks": [asdict(c) for c in (self.chunks or [])],
            "done": {str(k): v for k, v in self.done.items()},
        }
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def discard(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def checkpoint_path_for(input_media: str | Path) -> Path:
    p = Path(input_media)
    return p.with_name(p.name + ".nameblur-partial.json")
