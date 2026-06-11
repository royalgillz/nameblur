"""WAV-domain splicing: drop synthesized words into name gaps.

Invariants:
- The edited track has exactly the same sample count as the original, so
  A/V sync and downstream mux timing cannot drift.
- All edits happen in PCM; the track is re-encoded once at export.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf
from scipy.signal import resample_poly

from .schema import DetectionDocument
from .synth import synthesize_to_fit
from .wsola import MAX_COMPRESS_RATIO, wsola_to_length

CROSSFADE_S = 0.010
ZERO_CROSS_SEARCH_S = 0.010
LOUDNESS_CONTEXT_S = 3.0
# Below this, the surroundings are effectively silence (the BS.1770 gate
# floor is -70 LUFS); matching loudness there would blast the inserted word.
SILENCE_FLOOR_LUFS = -55.0
FALLBACK_INSERT_LUFS = -30.0
PEAK_CEILING = 0.84  # ≈ -1.5 dBFS
# Cap on loudness matching: a measurement gone wrong must not blast or bury
# the inserted word.
MAX_GAIN_DB = 18.0
MAX_EXPAND_S = 0.35


@dataclass
class SpliceReport:
    detection_id: int
    name: str
    replacement: str
    start_s: float
    end_s: float
    gain_db: float
    tts_fit: float  # tts duration / gap duration after speed fitting
    squeeze: float  # extra WSOLA compression applied on top (1.0 = none)
    truncated: bool


def _expand_into_quiet(
    mono: np.ndarray,
    s: int,
    e: int,
    sr: int,
    lo_limit: int = 0,
    hi_limit: int | None = None,
    max_expand_s: float = MAX_EXPAND_S,
) -> tuple[int, int]:
    """Grow the splice region over adjacent near-silence, giving the inserted
    word more room before any squeeze or truncation is needed. lo_limit /
    hi_limit fence the expansion off from neighboring splice regions."""
    if hi_limit is None:
        hi_limit = len(mono)
    win = max(1, int(0.010 * sr))
    ctx_lo, ctx_hi = max(0, s - sr), min(len(mono), e + sr)
    ctx_rms = float(np.sqrt(np.mean(mono[ctx_lo:ctx_hi] ** 2))) or 1.0
    quiet = 0.2 * ctx_rms
    limit = int(max_expand_s * sr)

    grown = 0
    while grown < limit and s - win >= lo_limit:
        if np.sqrt(np.mean(mono[s - win : s] ** 2)) >= quiet:
            break
        s -= win
        grown += win
    grown = 0
    while grown < limit and e + win <= hi_limit:
        if np.sqrt(np.mean(mono[e : e + win] ** 2)) >= quiet:
            break
        e += win
        grown += win
    return s, e


def _snap_to_zero_crossing(mono: np.ndarray, idx: int, sr: int) -> int:
    """Move idx to the nearest sign change within a small window."""
    span = int(ZERO_CROSS_SEARCH_S * sr)
    lo, hi = max(1, idx - span), min(len(mono) - 1, idx + span)
    if hi <= lo:
        return idx
    window = mono[lo:hi]
    signs = np.signbit(window)
    crossings = np.nonzero(signs[:-1] != signs[1:])[0]
    if len(crossings) == 0:
        return idx
    return lo + int(crossings[np.argmin(np.abs(crossings + lo - idx))])


def _integrated_loudness(meter: pyloudnorm.Meter, data: np.ndarray, sr: int) -> float:
    min_len = int(0.5 * sr)
    if len(data) < min_len:
        pad = np.zeros((min_len - len(data),) + data.shape[1:], dtype=data.dtype)
        data = np.concatenate([data, pad])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return float(meter.integrated_loudness(data))


def _fit_to_gap(clip: np.ndarray, gap: int, sr: int) -> tuple[np.ndarray, bool]:
    """Return exactly `gap` samples: center-pad short clips, fade-trim long ones."""
    truncated = False
    if len(clip) > gap:
        clip = clip[:gap].copy()
        fade = min(int(0.02 * sr), gap)
        if fade > 0:
            clip[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
        truncated = True
    lead = (gap - len(clip)) // 2
    out = np.zeros(gap, dtype=np.float32)
    out[lead : lead + len(clip)] = clip
    return out, truncated


def splice_replacements(
    wav_in: str | Path,
    doc: DetectionDocument,
    wav_out: str | Path,
    voice: str | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[SpliceReport]:
    audio, sr = sf.read(str(wav_in), dtype="float32", always_2d=True)
    n_samples, n_channels = audio.shape
    mono = audio.mean(axis=1)
    meter = pyloudnorm.Meter(sr)

    reports: list[SpliceReport] = []
    active = sorted(
        (d for d in doc.detections if d.apply), key=lambda d: d.start
    )
    fade = int(CROSSFADE_S * sr)

    last_insert_end = 0
    for i, det in enumerate(active):
        if on_progress is not None:
            on_progress(i, len(active))
        replacement = doc.replacements.get(det.name, "the person")
        # Fence the expansion: never grow into the previous insert or the
        # next detection's own region.
        hi_limit = int(active[i + 1].start * sr) if i + 1 < len(active) else n_samples
        s, e = _expand_into_quiet(
            mono, int(det.start * sr), int(det.end * sr), sr,
            lo_limit=last_insert_end, hi_limit=min(hi_limit, n_samples),
        )
        s = _snap_to_zero_crossing(mono, s, sr)
        e = _snap_to_zero_crossing(mono, e, sr)
        if e <= s or s < 0 or e > n_samples:
            continue
        gap = e - s
        gap_s = gap / sr

        synth_kwargs = {"voice": voice} if voice else {}
        clip, tts_sr = synthesize_to_fit(replacement, gap_s, **synth_kwargs)
        if tts_sr != sr:
            clip = resample_poly(clip, sr, tts_sr).astype(np.float32)
        tts_fit = (len(clip) / sr) / gap_s if gap_s > 0 else 0.0

        # Whatever still doesn't fit after the TTS speed cap gets squeezed
        # with WSOLA (pitch-preserving), so words keep their endings instead
        # of being fade-trimmed.
        squeeze = 1.0
        if len(clip) > gap:
            ratio = len(clip) / gap
            if ratio <= MAX_COMPRESS_RATIO:
                clip = wsola_to_length(clip, gap, sr)
            else:
                ratio = MAX_COMPRESS_RATIO
                clip = wsola_to_length(clip, int(len(clip) / MAX_COMPRESS_RATIO), sr)
            squeeze = ratio

        # Match the insert's loudness to its surroundings.
        ctx = int(LOUDNESS_CONTEXT_S * sr)
        context = np.concatenate([audio[max(0, s - ctx) : s], audio[e : min(n_samples, e + ctx)]])
        ctx_lufs = _integrated_loudness(meter, context, sr) if len(context) else -np.inf
        clip_lufs = _integrated_loudness(meter, clip, sr)
        if not np.isfinite(clip_lufs):
            gain_db = 0.0
        elif np.isfinite(ctx_lufs) and ctx_lufs > SILENCE_FLOOR_LUFS:
            gain_db = ctx_lufs - clip_lufs
        else:
            gain_db = FALLBACK_INSERT_LUFS - clip_lufs
        gain_db = float(np.clip(gain_db, -MAX_GAIN_DB, MAX_GAIN_DB))
        clip = clip * (10.0 ** (gain_db / 20.0))
        peak = float(np.max(np.abs(clip))) if len(clip) else 0.0
        if peak > PEAK_CEILING:
            clip *= PEAK_CEILING / peak

        fitted, truncated = _fit_to_gap(clip, gap, sr)
        insert = np.repeat(fitted[:, None], n_channels, axis=1)

        # Crossfade with the original at both edges of the region.
        f = min(fade, gap // 2)
        if f > 0:
            ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)[:, None]
            insert[:f] = audio[s : s + f] * (1.0 - ramp) + insert[:f] * ramp
            insert[-f:] = audio[e - f : e] * ramp[::-1] + insert[-f:] * (1.0 - ramp[::-1])
        audio[s:e] = insert
        last_insert_end = e

        reports.append(
            SpliceReport(
                detection_id=det.id,
                name=det.name,
                replacement=replacement,
                start_s=s / sr,
                end_s=e / sr,
                gain_db=round(gain_db, 2),
                tts_fit=round(tts_fit, 3),
                squeeze=round(squeeze, 3),
                truncated=truncated,
            )
        )

    assert audio.shape[0] == n_samples, "splice must never change track length"
    Path(wav_out).parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(wav_out), audio, sr, subtype="PCM_16")
    return reports
