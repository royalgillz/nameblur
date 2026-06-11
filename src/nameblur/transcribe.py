"""Transcription with word-level timestamps (whisperx: faster-whisper + forced alignment)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_MODEL = "small"  # dev default for CPU iteration; bump for real runs
DEFAULT_DEVICE = "cpu"
DEFAULT_COMPUTE_TYPE = "int8"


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


def transcribe(
    wav_path: str | Path,
    model_name: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
    compute_type: str = DEFAULT_COMPUTE_TYPE,
    language: str | None = None,
) -> Transcript:
    """Transcribe a WAV file and align words to ~±50 ms with wav2vec2.

    Imports whisperx lazily: it drags in torch, which takes seconds to load
    and isn't needed by the apply stage at all.
    """
    import whisperx

    audio = whisperx.load_audio(str(wav_path))
    model = whisperx.load_model(
        model_name, device=device, compute_type=compute_type, language=language
    )
    result = model.transcribe(audio, batch_size=8)
    lang = result["language"]

    align_model, align_meta = whisperx.load_align_model(language_code=lang, device=device)
    aligned = whisperx.align(
        result["segments"], align_model, align_meta, audio, device, return_char_alignments=False
    )

    segments: list[TranscriptSegment] = []
    words: list[Word] = []
    for seg_id, seg in enumerate(aligned["segments"]):
        segments.append(
            TranscriptSegment(
                id=seg_id,
                text=seg["text"].strip(),
                start=float(seg["start"]),
                end=float(seg["end"]),
            )
        )
        for w in seg.get("words", []):
            # Alignment can fail for isolated words (numbers, noises); those
            # come back without timestamps and are unusable for editing.
            if "start" not in w or "end" not in w:
                continue
            words.append(
                Word(
                    text=w["word"].strip(),
                    start=float(w["start"]),
                    end=float(w["end"]),
                    score=float(w.get("score", 0.0)),
                    segment_id=seg_id,
                )
            )

    return Transcript(language=lang, segments=segments, words=words)
