"""WSOLA time compression: exact lengths, pitch preservation, edge cases."""

import numpy as np

from nameblur.wsola import wsola_to_length

SR = 24000


def tone(freq: float, duration: float, sr: int = SR) -> np.ndarray:
    t = np.arange(int(duration * sr)) / sr
    return (0.5 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def dominant_freq(x: np.ndarray, sr: int = SR) -> float:
    spectrum = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    return float(np.fft.rfftfreq(len(x), 1 / sr)[np.argmax(spectrum)])


def test_output_length_exact():
    x = tone(220, 0.6)
    for target_s in (0.5, 0.55, 0.45):
        out = wsola_to_length(x, int(target_s * SR), SR)
        assert len(out) == int(target_s * SR)
        assert out.dtype == np.float32


def test_compression_preserves_pitch():
    # Naive resampling to 75% length would shift 220 Hz to ~293 Hz.
    x = tone(220, 0.8)
    out = wsola_to_length(x, int(0.6 * SR), SR)
    assert abs(dominant_freq(out) - 220) < 8


def test_no_clipping_or_nan():
    x = tone(180, 0.7)
    out = wsola_to_length(x, int(0.52 * SR), SR)
    assert np.all(np.isfinite(out))
    assert np.max(np.abs(out)) <= 1.1 * np.max(np.abs(x))


def test_mild_stretch_also_works():
    x = tone(220, 0.5)
    out = wsola_to_length(x, int(0.55 * SR), SR)
    assert len(out) == int(0.55 * SR)
    assert abs(dominant_freq(out) - 220) < 8


def test_degenerate_inputs():
    assert len(wsola_to_length(np.zeros(0, dtype=np.float32), 100, SR)) == 100
    assert len(wsola_to_length(tone(220, 0.5), 0, SR)) == 0
    # shorter than one frame: plain copy/pad
    tiny = tone(220, 0.005)
    out = wsola_to_length(tiny, 300, SR)
    assert len(out) == 300
