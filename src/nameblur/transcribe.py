"""Transcription with word-level timestamps (whisperx: faster-whisper + forced alignment).

Long files are processed in silence-aligned chunks (see chunking.py) so memory
stays bounded; models load once and are reused across chunks. With a Checkpoint
attached, every finished chunk is persisted and an interrupted run resumes.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .chunking import Checkpoint, Chunk, detect_silences, plan_chunks

DEFAULT_MODEL = "small"  # dev default for CPU iteration; bump for real runs
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE_TYPE = "int8"

# whisper and wav2vec2 both consume 16 kHz mono; analysis WAVs are extracted
# at this rate so chunks can be read straight off disk and fed to both.
SAMPLE_RATE = 16000

DEFAULT_CHUNK_TARGET_S = 600.0
MAX_CHUNK_WINDOW_S = 90.0


def _chunk_window(target_s: float) -> float:
    """How far from the ideal cut a silence may be. Scales with the chunk
    length (so tiny test chunks work) and caps at 90 s."""
    return min(MAX_CHUNK_WINDOW_S, 0.15 * target_s)


@dataclass
class Word:
    text: str
    start: float
    end: float
    score: float
    segment_id: int


@dataclass
class TranscriptSegment:
    id: int
    text: str
    start: float
    end: float


@dataclass
class Transcript:
    language: str
    segments: list[TranscriptSegment]
    words: list[Word]


def _fmt_time(seconds: float) -> str:
    s = int(round(seconds))
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def _chunk_payload(aligned_segments: list[dict], offset: float) -> dict:
    """Aligned whisperx output -> JSON-safe chunk record. Times are absolute
    (chunk offset applied); segment ids are local to the chunk."""
    segments: list[dict] = []
    words: list[dict] = []
    for local_id, seg in enumerate(aligned_segments):
        segments.append(
            {
                "text": seg["text"].strip(),
                "start": float(seg["start"]) + offset,
                "end": float(seg["end"]) + offset,
            }
        )
        for w in seg.get("words", []):
            # Alignment can fail for isolated words (numbers, noises); those
            # come back without timestamps and are unusable for editing.
            if "start" not in w or "end" not in w:
                continue
            words.append(
                {
                    "text": w["word"].strip(),
                    "start": float(w["start"]) + offset,
                    "end": float(w["end"]) + offset,
                    "score": float(w.get("score", 0.0)),
                    "segment": local_id,
                }
            )
    return {"segments": segments, "words": words}


def _merge_payload(
    payload: dict, segments: list[TranscriptSegment], words: list[Word]
) -> None:
    base = len(segments)
    for i, seg in enumerate(payload["segments"]):
        segments.append(
            TranscriptSegment(id=base + i, text=seg["text"], start=seg["start"], end=seg["end"])
        )
    for w in payload["words"]:
        words.append(
            Word(
                text=w["text"],
                start=w["start"],
                end=w["end"],
                score=w["score"],
                segment_id=base + w["segment"],
            )
        )


def transcribe(
    wav_path: str | Path,
    model_name: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
    compute_type: str = DEFAULT_COMPUTE_TYPE,
    language: str | None = None,
    chunk_target_s: float = DEFAULT_CHUNK_TARGET_S,
    checkpoint: Checkpoint | None = None,
    on_progress: Callable[[str], None] | None = None,
    on_fraction: Callable[[float], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> Transcript:
    """Transcribe a 16 kHz mono WAV and align words to ~±50 ms with wav2vec2.

    Imports whisperx lazily: it drags in torch, which takes seconds to load
    and isn't needed by the apply stage at all — nor by a fully checkpointed
    resume.
    """
    import soundfile as sf

    say = on_progress or (lambda _msg: None)

    info = sf.info(str(wav_path))
    if info.samplerate != SAMPLE_RATE or info.channels != 1:
        raise ValueError(
            f"transcription expects {SAMPLE_RATE} Hz mono WAV, got "
            f"{info.samplerate} Hz x{info.channels} — extract with "
            f"sample_rate={SAMPLE_RATE}, channels=1"
        )
    duration = info.frames / info.samplerate

    window_s = _chunk_window(chunk_target_s)
    if checkpoint is not None and checkpoint.chunks:
        chunks = checkpoint.chunks
        language = language or checkpoint.language
    elif duration > chunk_target_s + window_s:
        silences = detect_silences(wav_path, duration)
        chunks = plan_chunks(duration, silences, chunk_target_s, window_s)
    else:
        chunks = [Chunk(0, 0.0, duration)]
    if checkpoint is not None:
        checkpoint.chunks = chunks

    if len(chunks) > 1:
        say(
            f"audio {_fmt_time(duration)} -> {len(chunks)} chunks "
            f"(cut at silence near every {_fmt_time(chunk_target_s)})"
        )
    already_done = len(checkpoint.done) if checkpoint is not None else 0
    if already_done:
        say(f"resuming: {already_done}/{len(chunks)} chunks already transcribed")

    model = None
    align_model = align_meta = None
    whisperx = None
    segments: list[TranscriptSegment] = []
    words: list[Word] = []
    proc_seconds = 0.0
    proc_audio = 0.0

    done_audio = 0.0
    for chunk in chunks:
        if check_cancel is not None:
            check_cancel()  # raises at the caller's discretion
        stored = checkpoint.done.get(chunk.index) if checkpoint is not None else None
        if stored is not None:
            _merge_payload(stored, segments, words)
            done_audio += chunk.duration
            if on_fraction is not None and duration > 0:
                on_fraction(done_audio / duration)
            continue

        t0 = time.monotonic()
        if model is None:
            import whisperx as _whisperx

            whisperx = _whisperx
            model = whisperx.load_model(
                model_name, device=device, compute_type=compute_type, language=language
            )
        audio, _sr = sf.read(
            str(wav_path),
            dtype="float32",
            start=int(chunk.start * SAMPLE_RATE),
            stop=int(chunk.end * SAMPLE_RATE),
        )
        result = model.transcribe(audio, batch_size=8, language=language)
        language = language or result["language"]
        if align_model is None:
            align_model, align_meta = whisperx.load_align_model(
                language_code=language, device=device
            )
        aligned = whisperx.align(
            result["segments"], align_model, align_meta, audio, device,
            return_char_alignments=False,
        )
        payload = _chunk_payload(aligned["segments"], chunk.start)
        _merge_payload(payload, segments, words)

        if checkpoint is not None:
            checkpoint.language = language
            checkpoint.done[chunk.index] = payload
            checkpoint.save()

        proc_seconds += time.monotonic() - t0
        proc_audio += chunk.duration
        done_audio += chunk.duration
        if on_fraction is not None and duration > 0:
            on_fraction(done_audio / duration)
        if len(chunks) > 1:
            speed = proc_audio / proc_seconds if proc_seconds > 0 else 0.0
            remaining = sum(
                c.duration
                for c in chunks
                if c.index > chunk.index
                and (checkpoint is None or c.index not in checkpoint.done)
            )
            eta = f", ~{_fmt_time(remaining / speed)} left" if speed > 0 and remaining else ""
            say(
                f"chunk {chunk.index + 1}/{len(chunks)} "
                f"[{_fmt_time(chunk.start)}-{_fmt_time(chunk.end)}]: "
                f"{len(payload['words'])} words ({speed:.1f}x realtime{eta})"
            )

    # The checkpoint is deliberately NOT discarded here: the caller keeps it
    # until the whole analyze run has produced its output, so a crash in a
    # later stage doesn't throw away hours of transcription.
    return Transcript(language=language or "", segments=segments, words=words)
