"""Transcription with word-level timestamps.

Two engines share one pipeline:
  - whisper (default): whisperx = faster-whisper + wav2vec2 forced alignment.
  - qwen3-asr: Qwen3-ASR text (which accepts a "context" string that biases
    recognition toward expected names — the whole reason it's here), then the
    same wav2vec2 alignment for word timestamps, so the ear-verified boundary
    quality is identical across engines.

Long files are processed in silence-aligned chunks (see chunking.py) so memory
stays bounded; models load once and are reused across chunks. With a Checkpoint
attached, every finished chunk is persisted and an interrupted run resumes.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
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

# model-picker values that select the Qwen3-ASR engine -> HF repo
QWEN_MODELS = {
    "qwen3-asr-0.6b": "Qwen/Qwen3-ASR-0.6B",
    "qwen3-asr-1.7b": "Qwen/Qwen3-ASR-1.7B",
}
# Qwen3-ASR is built for request-sized audio, not hour-long files; keep its
# chunks short enough that one generate() call always covers the speech.
QWEN_MAX_CHUNK_S = 180.0
QWEN_MAX_NEW_TOKENS = 1024

# Qwen3-ASR speaks full language names; whisperx aligners want ISO codes.
_QWEN_LANG_CODES = {
    "chinese": "zh", "english": "en", "arabic": "ar", "german": "de",
    "french": "fr", "spanish": "es", "portuguese": "pt", "indonesian": "id",
    "italian": "it", "korean": "ko", "russian": "ru", "thai": "th",
    "vietnamese": "vi", "japanese": "ja", "turkish": "tr", "hindi": "hi",
    "malay": "ms", "dutch": "nl", "swedish": "sv", "danish": "da",
    "finnish": "fi", "polish": "pl", "czech": "cs", "filipino": "tl",
    "persian": "fa", "greek": "el", "hungarian": "hu", "macedonian": "mk",
    "romanian": "ro", "cantonese": "yue",
}


def is_qwen_model(model_name: str) -> bool:
    return model_name.lower() in QWEN_MODELS


def engine_label(model_name: str) -> str:
    """Human-readable engine name for progress messages."""
    if is_qwen_model(model_name):
        return f"Qwen3-ASR {model_name.lower().removeprefix('qwen3-asr-').upper()}"
    return f"whisper '{model_name}'"


def names_context(names: Iterable[str]) -> str:
    """Biasing context for Qwen3-ASR from the user's expected names."""
    seen: list[str] = []
    for n in names:
        n = n.strip()
        if n and n.lower() not in (s.lower() for s in seen):
            seen.append(n)
    if not seen:
        return ""
    return "Names of people who may be mentioned: " + ", ".join(seen) + "."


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


_SENTENCE_END = re.compile(r"[.?!]['\")”]*$")
_MAX_SENTENCE_WORDS = 60  # safety split so one breathless chunk can't become a mega-segment


def _sentences_from_words(words: list[dict], start: float, end: float) -> list[dict]:
    """Aligned words of one chunk -> sentence-level segment dicts shaped like
    whisperx aligned segments ({"text", "start", "end", "words"}).

    Qwen3-ASR returns one flat text per chunk; sentence segments are rebuilt
    here so NER context, the transcript view and per-segment speaker labels
    keep the granularity the whisper path gets for free.
    """
    groups: list[list[dict]] = []
    current: list[dict] = []
    for w in words:
        current.append(w)
        if _SENTENCE_END.search(w["word"].strip()) or len(current) >= _MAX_SENTENCE_WORDS:
            groups.append(current)
            current = []
    if current:
        groups.append(current)

    segments: list[dict] = []
    prev_end = start
    for group in groups:
        timed = [w for w in group if "start" in w and "end" in w]
        seg_start = float(timed[0]["start"]) if timed else prev_end
        seg_end = float(timed[-1]["end"]) if timed else prev_end
        prev_end = max(prev_end, seg_end)
        segments.append(
            {
                "text": " ".join(w["word"].strip() for w in group),
                "start": seg_start,
                "end": min(seg_end, end) if timed else seg_end,
                "words": group,
            }
        )
    return segments


def _qwen_language_code(merged: str) -> str:
    """"English" / "English,Chinese" -> "en"; raise when unalignable."""
    first = merged.split(",")[0].strip().lower()
    code = _QWEN_LANG_CODES.get(first)
    if code is None:
        raise ValueError(
            f"Qwen3-ASR detected language {merged!r}, which has no wav2vec2 "
            "alignment model — transcribe with a whisper model instead"
        )
    return code


def transcribe(
    wav_path: str | Path,
    model_name: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
    compute_type: str = DEFAULT_COMPUTE_TYPE,
    language: str | None = None,
    chunk_target_s: float = DEFAULT_CHUNK_TARGET_S,
    checkpoint: Checkpoint | None = None,
    context: str = "",
    on_progress: Callable[[str], None] | None = None,
    on_fraction: Callable[[float], None] | None = None,
    check_cancel: Callable[[], None] | None = None,
) -> Transcript:
    """Transcribe a 16 kHz mono WAV and align words to ~±50 ms with wav2vec2.

    `context` is free text that biases Qwen3-ASR toward expected names and
    terms (see names_context()); the whisper engine ignores it.

    Imports whisperx/qwen_asr lazily: they drag in torch, which takes seconds
    to load and isn't needed by the apply stage at all — nor by a fully
    checkpointed resume.
    """
    import soundfile as sf

    say = on_progress or (lambda _msg: None)

    qwen = is_qwen_model(model_name)
    if qwen:
        chunk_target_s = min(chunk_target_s, QWEN_MAX_CHUNK_S)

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
    qwen_model = None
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
        if whisperx is None:
            import whisperx as _whisperx

            whisperx = _whisperx
        audio, _sr = sf.read(
            str(wav_path),
            dtype="float32",
            start=int(chunk.start * SAMPLE_RATE),
            stop=int(chunk.end * SAMPLE_RATE),
        )

        if qwen:
            if qwen_model is None:
                import torch
                from qwen_asr import Qwen3ASRModel

                say(f"loading {engine_label(model_name)} (first run downloads it)")
                qwen_model = Qwen3ASRModel.from_pretrained(
                    QWEN_MODELS[model_name.lower()],
                    dtype=torch.float32 if device == "cpu" else torch.bfloat16,
                    device_map=device,
                    max_inference_batch_size=1,
                    max_new_tokens=QWEN_MAX_NEW_TOKENS,
                )
            # forcing a language expects the full name ("English"), not a code
            force = None
            if language:
                force = next(
                    (n.capitalize() for n, c in _QWEN_LANG_CODES.items() if c == language),
                    None,
                )
            result = qwen_model.transcribe(
                (audio, SAMPLE_RATE), context=context, language=force
            )[0]
            if check_cancel is not None:
                check_cancel()
            text = result.text.strip()
            if not text:
                payload = {"segments": [], "words": []}
            else:
                language = language or _qwen_language_code(result.language)
                if align_model is None:
                    align_model, align_meta = whisperx.load_align_model(
                        language_code=language, device=device
                    )
                aligned = whisperx.align(
                    [{"text": text, "start": 0.0, "end": chunk.duration}],
                    align_model, align_meta, audio, device,
                    return_char_alignments=False,
                )
                flat = [w for seg in aligned["segments"] for w in seg.get("words", [])]
                payload = _chunk_payload(
                    _sentences_from_words(flat, 0.0, chunk.duration), chunk.start
                )
        else:
            if model is None:
                model = whisperx.load_model(
                    model_name, device=device, compute_type=compute_type, language=language
                )
            result = model.transcribe(audio, batch_size=8, language=language)
            if check_cancel is not None:
                check_cancel()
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
