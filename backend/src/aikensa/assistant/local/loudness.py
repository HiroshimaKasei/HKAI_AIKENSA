"""How loud あい-ちゃん speaks: each sentence evened out, then this PC's volume (設定 → アシスタント).

The voices come out of their programs at their own level (VOICEVOX quieter than the OK / NG sounds, Supertonic
another level again). Each sentence is measured over the parts where she speaks, brought to ``TARGET_DB``
(about as loud as the OK / NG sounds of config/sounds), multiplied by the volume, and its peaks are rounded
off below full scale, so a high volume never crackles. Nothing is stored.
"""

from __future__ import annotations

import io
import wave

import numpy as np

TARGET_DB = -18.0  # loudness (RMS while speaking) at 100 %, dBFS
MOST_GAIN_DB = 24.0  # a nearly silent sentence is not blown up into noise
KNEE = 0.7  # above this the peaks are rounded off (soft limiter), never over 1.0
_WINDOW_S = 0.02  # windows of 20 ms; the ones over _GATE_DB count as speech
_GATE_DB = -45.0


def speech_db(x: np.ndarray, rate: int) -> float | None:
    """Loudness in dBFS of the windows that are speech, or None for silence."""
    n = max(1, int(rate * _WINDOW_S))
    usable = len(x) // n * n
    if usable == 0:
        return None
    power = (x[:usable].reshape(-1, n) ** 2).mean(axis=1)
    loud = power[power > 10 ** (_GATE_DB / 10)]
    if loud.size == 0:
        return None
    return float(10 * np.log10(loud.mean()))


def limit(x: np.ndarray) -> np.ndarray:
    """Round off what goes over KNEE: below it nothing changes, the result stays under 1.0."""
    a = np.abs(x)
    over = a > KNEE
    out = x.copy()
    out[over] = np.sign(x[over]) * (KNEE + (1 - KNEE) * np.tanh((a[over] - KNEE) / (1 - KNEE)))
    return out


def adjust(wav: bytes, volume: int) -> bytes:
    """The sentence evened out, times ``volume`` %. A WAV it cannot read stays as it is."""
    try:
        with wave.open(io.BytesIO(wav)) as w:
            rate, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            frames = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return wav
    if width != 2:
        return wav
    x = np.frombuffer(frames, "<i2").astype(np.float64) / 32768
    level = speech_db(x.reshape(-1, channels).mean(axis=1) if channels > 1 else x, rate)
    gain_db = 0.0 if level is None else min(TARGET_DB - level, MOST_GAIN_DB)
    gain = 10 ** (gain_db / 20) * volume / 100
    y = limit(x * gain)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.round(y * 32767).astype("<i2").tobytes())
    return out.getvalue()
