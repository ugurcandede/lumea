"""Deterministic synthetic audio for the Music tests: a small drum-and-bass song,
its parts, and noise. Every generator takes its own seed, so a test sees the same
samples on every run."""

import numpy as np

RATE = 48000


def _t(dur, rate=RATE):
    return np.arange(int(dur * rate)) / rate


def kick(dur, bpm=120, rate=RATE, amp=0.8):
    t = _t(dur, rate)
    out = np.zeros_like(t)
    for start in np.arange(0, dur, 60 / bpm):
        i = int(start * rate)
        tt = np.arange(min(int(0.3 * rate), len(t) - i)) / rate
        f = 50 + 70 * np.exp(-tt / 0.03)                     # a pitch drop, like a kick
        out[i:i + len(tt)] += amp * np.sin(2 * np.pi * np.cumsum(f) / rate) * np.exp(-tt / 0.12)
    return out


def hats(dur, bpm=120, rate=RATE, amp=0.15, seed=1):
    t = _t(dur, rate)
    noise = np.diff(np.diff(np.random.default_rng(seed).standard_normal(len(t)), prepend=0), prepend=0) / 4
    env = np.zeros_like(t)
    for start in np.arange(30 / bpm, dur, 30 / bpm):
        i = int(start * rate)
        tt = np.arange(min(int(0.08 * rate), len(t) - i)) / rate
        env[i:i + len(tt)] += np.exp(-tt / 0.02)
    return amp * noise * env


def snare(dur, bpm=120, rate=RATE, amp=0.4, seed=2):
    t = _t(dur, rate)
    rng = np.random.default_rng(seed)
    out = np.zeros_like(t)
    for start in np.arange(60 / bpm, dur, 120 / bpm):
        i = int(start * rate)
        tt = np.arange(min(int(0.2 * rate), len(t) - i)) / rate
        out[i:i + len(tt)] += amp * (0.5 * rng.standard_normal(len(tt)) + np.sin(2 * np.pi * 200 * tt)) * np.exp(-tt / 0.05)
    return out


def bassline(dur, bpm=120, rate=RATE, amp=0.35):
    t = _t(dur, rate)
    period = 60 / bpm
    f = np.array([55, 55, 65.4, 49])[(t / period).astype(int) % 4]
    ph = 2 * np.pi * np.cumsum(f) / rate
    s = np.sin(ph) + 0.3 * np.sin(2 * ph) + 0.15 * np.sin(3 * ph)
    return amp * s * np.exp(-(t % period) / 0.25)


def pad(dur, rate=RATE, amp=0.15, seed=3):
    t = _t(dur, rate)
    phases = np.random.default_rng(seed).uniform(0, 6, 6)
    return amp * sum(np.sin(2 * np.pi * f * t + p) for f, p in zip((261.6, 329.6, 392, 523.3, 659.3, 784), phases)) / 3


def vocal(dur, rate=RATE, amp=0.25):
    t = _t(dur, rate)
    f0 = 220 * (1 + 0.02 * np.sin(2 * np.pi * 5.5 * t)) * np.array([1, 1.12, 1.26, 1.12])[(t / 0.5).astype(int) % 4]
    ph = 2 * np.pi * np.cumsum(f0) / rate
    s = sum((1 / k) * np.sin(k * ph) * (np.exp(-((k * 220 - 700) / 300) ** 2) + 0.6 * np.exp(-((k * 220 - 1200) / 400) ** 2))
            for k in range(1, 20))
    return amp * s * (0.4 + 0.6 * np.sin(np.pi * 4 * t) ** 2) / np.max(np.abs(s))


def song(dur=20, bpm=120, gain_db=0, rate=RATE):
    """A mastered-ish mix: kick, hats, snare, bass, pad and a vocal."""
    if rate != RATE:
        x = song(dur, bpm, gain_db)
        return np.interp(np.arange(int(len(x) * rate / RATE)) * RATE / rate, np.arange(len(x)), x)
    s = kick(dur, bpm) + hats(dur, bpm) + snare(dur, bpm) + bassline(dur, bpm) + pad(dur) + vocal(dur)
    return np.tanh(1.5 * s) / 1.5 * 10 ** (gain_db / 20)


def pink(dur, db=-40, seed=4):
    n = np.random.default_rng(seed).standard_normal(int(dur * RATE))
    f = np.fft.rfft(n)
    fr = np.fft.rfftfreq(len(n), 1 / RATE)
    f[1:] /= np.sqrt(fr[1:])
    f[0] = 0
    x = np.fft.irfft(f, len(n))
    return 10 ** (db / 20) * x / np.sqrt(np.mean(x ** 2))


def white(dur, db=-50, seed=5):
    return 10 ** (db / 20) * np.random.default_rng(seed).standard_normal(int(dur * RATE))


def tone(dur, freq, db=-6, rate=RATE):
    return 10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * freq * _t(dur, rate))
