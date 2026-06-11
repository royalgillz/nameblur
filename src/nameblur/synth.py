"""Replacement-word synthesis (Kokoro TTS via onnxruntime).

Model + voices are fetched once into models/kokoro/. Kokoro replaced Piper
in this project because Piper's actively maintained fork is GPL-3.0.
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
KOKORO_DIR = PROJECT_ROOT / "models" / "kokoro"

# Release assets from github.com/thewh1teagle/kokoro-onnx (model: Apache 2.0)
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
VOICES_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"

DEFAULT_VOICE = "af_sarah"

_kokoro = None


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"downloading {url} -> {dest}")
    urllib.request.urlretrieve(url, tmp)  # noqa: S310 - fixed https URLs
    tmp.rename(dest)


def ensure_model() -> tuple[Path, Path]:
    model = KOKORO_DIR / "kokoro-v1.0.onnx"
    voices = KOKORO_DIR / "voices-v1.0.bin"
    if not model.exists():
        _download(MODEL_URL, model)
    if not voices.exists():
        _download(VOICES_URL, voices)
    return model, voices


def _trim_silence(samples: np.ndarray, sr: int, threshold: float = 0.006) -> np.ndarray:
    """Cut leading/trailing silence the TTS pads around the word; keep a 10 ms edge."""
    loud = np.nonzero(np.abs(samples) > threshold)[0]
    if len(loud) == 0:
        return samples
    margin = int(0.010 * sr)
    lo = max(0, int(loud[0]) - margin)
    hi = min(len(samples), int(loud[-1]) + margin)
    return samples[lo:hi]


def synthesize(
    text: str,
    voice: str = DEFAULT_VOICE,
    speed: float = 1.0,
) -> tuple[np.ndarray, int]:
    """Render text to mono float32 samples. Returns (samples, sample_rate)."""
    global _kokoro
    if _kokoro is None:
        from kokoro_onnx import Kokoro

        model, voices = ensure_model()
        _kokoro = Kokoro(str(model), str(voices))
    samples, sample_rate = _kokoro.create(text, voice=voice, speed=speed)
    samples = _trim_silence(np.asarray(samples, dtype=np.float32), int(sample_rate))
    return samples, int(sample_rate)


def synthesize_to_fit(
    text: str,
    target_duration: float,
    voice: str = DEFAULT_VOICE,
    min_speed: float = 0.8,
    max_speed: float = 1.5,
) -> tuple[np.ndarray, int]:
    """Synthesize text aiming for target_duration seconds.

    One pass at normal speed, then a second pass with the speed adjusted
    toward the target. Kokoro's speed knob changes prosody slightly, so we
    only re-render when the mismatch is worth it; final exact fit (padding)
    happens in the splice engine.
    """
    samples, sr = synthesize(text, voice=voice, speed=1.0)
    actual = len(samples) / sr
    if actual <= 0 or target_duration <= 0:
        return samples, sr
    ratio = actual / target_duration
    if 0.9 <= ratio <= 1.1:
        return samples, sr
    speed = float(np.clip(ratio, min_speed, max_speed))
    return synthesize(text, voice=voice, speed=speed)
