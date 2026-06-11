"""Small WSOLA time-stretcher for fitting synthesized words into gaps.

Waveform similarity overlap-add: output frames advance by a fixed hop while
input frames are picked near their ideal position, shifted within a small
tolerance to best continue the previous frame's waveform. Pitch is preserved.
Implemented here (mono, compression-oriented) instead of pulling a dependency:
the maintained alternatives are GPL (Rubber Band) or unmaintained.
"""

from __future__ import annotations

import numpy as np

FRAME_S = 0.030
TOLERANCE_S = 0.0075
# Beyond this the squeeze becomes audible on speech; callers should trim the
# remainder instead.
MAX_COMPRESS_RATIO = 1.35


def wsola_to_length(samples: np.ndarray, target_len: int, sr: int) -> np.ndarray:
    """Time-compress/stretch mono float32 samples to exactly target_len."""
    n = len(samples)
    if n == 0 or target_len <= 0:
        return np.zeros(max(0, target_len), dtype=np.float32)
    frame = max(int(FRAME_S * sr), 256)
    if n <= frame or target_len <= frame:
        # Too short for overlap-add; nearest-length copy (pad or cut).
        out = np.zeros(target_len, dtype=np.float32)
        m = min(n, target_len)
        out[:m] = samples[:m]
        return out

    hop_out = frame // 2
    tolerance = max(int(TOLERANCE_S * sr), 32)
    window = np.hanning(frame).astype(np.float32)

    out = np.zeros(target_len + frame, dtype=np.float32)
    norm = np.zeros(target_len + frame, dtype=np.float32)

    n_frames = (target_len - frame) // hop_out + 2
    in_span = n - frame
    out_span = max(1, (n_frames - 1) * hop_out)
    prev_pos = 0
    for k in range(n_frames):
        out_pos = k * hop_out
        ideal = int(round(out_pos * in_span / out_span))
        ideal = max(0, min(in_span, ideal))
        if k == 0:
            pos = 0
        else:
            # The segment that would naturally follow the previous frame.
            natural = prev_pos + hop_out
            lo = max(0, ideal - tolerance)
            hi = min(in_span, ideal + tolerance)
            if hi <= lo or natural + frame > n:
                pos = ideal
            else:
                ref = samples[natural : natural + frame]
                corr = np.correlate(samples[lo : hi + frame], ref)
                pos = lo + int(np.argmax(corr))
        out[out_pos : out_pos + frame] += samples[pos : pos + frame] * window
        norm[out_pos : out_pos + frame] += window
        prev_pos = pos

    out = out[:target_len] / np.maximum(norm[:target_len], 1e-6)
    return out.astype(np.float32)
