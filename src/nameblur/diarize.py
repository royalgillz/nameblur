"""Speaker diarization (pyannote): who speaks when, fully locally.

The pyannote models are gated on Hugging Face: the user needs a free account,
must accept the model's conditions once on the model page, and supply an
access token. The token is used only to download the model — inference never
leaves the machine. The token lives in the OS keychain (Windows Credential
Manager / macOS Keychain), never in a config file.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

DIARIZATION_MODEL = "pyannote/speaker-diarization-community-1"
KEYRING_SERVICE = "nameblur"
KEYRING_HF_USER = "huggingface-token"


@dataclass
class SpeakerTurn:
    start: float
    end: float
    speaker: str  # "S1", "S2", ... in order of first appearance


def get_hf_token() -> str | None:
    """HF token from the environment (CI/dev) or the OS keychain."""
    import os

    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN")
    if token:
        return token
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, KEYRING_HF_USER)
    except Exception:
        return None


def set_hf_token(token: str | None) -> None:
    """Store (or clear, with None/empty) the HF token in the OS keychain."""
    import keyring

    if token:
        keyring.set_password(KEYRING_SERVICE, KEYRING_HF_USER, token)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, KEYRING_HF_USER)
        except keyring.errors.PasswordDeleteError:
            pass


def diarize(
    wav_path: str | Path,
    token: str,
    device: str = "cpu",
    on_progress: Callable[[str], None] | None = None,
) -> list[SpeakerTurn]:
    """16 kHz mono WAV -> speaker turns. Heavy imports are lazy."""
    import soundfile as sf
    import torch
    from pyannote.audio import Pipeline

    from huggingface_hub.errors import GatedRepoError

    say = on_progress or (lambda _msg: None)
    say("loading the speaker model (first run downloads it)")
    try:
        try:
            pipeline = Pipeline.from_pretrained(DIARIZATION_MODEL, token=token)
        except TypeError:  # older pyannote spells the kwarg differently
            pipeline = Pipeline.from_pretrained(DIARIZATION_MODEL, use_auth_token=token)
    except GatedRepoError as exc:
        raise RuntimeError(
            "the speaker model is gated: open "
            f"https://huggingface.co/{DIARIZATION_MODEL} in a browser, log in "
            "with the token's account and accept the user conditions once, "
            "then analyze again"
        ) from exc
    if pipeline is None:
        raise RuntimeError(
            f"could not load {DIARIZATION_MODEL} — has the model's user agreement "
            "been accepted on huggingface.co with this token's account?"
        )
    pipeline.to(torch.device(device))

    # torchcodec is broken on this stack (missing ffmpeg DLLs), so hand
    # pyannote decoded audio instead of a file path — the documented fallback.
    data, sr = sf.read(str(wav_path), dtype="float32", always_2d=True)
    waveform = torch.from_numpy(data.T).contiguous()
    say("separating speakers")
    output = pipeline({"waveform": waveform, "sample_rate": sr})

    # pyannote 4 pipelines return a result object; "exclusive" mode (one
    # speaker at a time) lines up best with word timestamps. 3.x returns the
    # Annotation directly.
    annotation = (
        getattr(output, "exclusive_speaker_diarization", None)
        or getattr(output, "speaker_diarization", None)
        or output
    )

    turns: list[SpeakerTurn] = []
    ids: dict[str, str] = {}
    for segment, _, label in annotation.itertracks(yield_label=True):
        if label not in ids:
            ids[label] = f"S{len(ids) + 1}"
        turns.append(
            SpeakerTurn(
                start=round(float(segment.start), 3),
                end=round(float(segment.end), 3),
                speaker=ids[label],
            )
        )
    say(f"found {len(ids)} speakers")
    return turns


def assign_speakers(
    segments: list, turns: list[SpeakerTurn]
) -> list[str | None]:
    """Per transcript segment: the speaker with the most overlapping time,
    or None when nothing overlaps (silence, music)."""
    result: list[str | None] = []
    for seg in segments:
        best: str | None = None
        best_overlap = 0.0
        for turn in turns:
            overlap = min(seg.end, turn.end) - max(seg.start, turn.start)
            if overlap > best_overlap:
                best_overlap = overlap
                best = turn.speaker
        result.append(best)
    return result
