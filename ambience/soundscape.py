"""Procedural, original rain soundscapes (no samples, no loops of stock audio).

Every render is synthesised from a seed, so two videos never share the same
audio. Output is raw 16-bit stereo PCM written chunk by chunk to a file or to
stdout, so hours of audio need only a few MB of memory.

    python3 ambience/soundscape.py --seconds 60 --seed 7 --preset rain_city out.wav
"""
from __future__ import annotations

import argparse
import sys
import wave

import numpy as np
from scipy import signal

SR = 44100
CHUNK = 10  # seconds per chunk

PRESETS = {
    # bed: level of the hiss; drops: drops per second; rumble: low roof/street
    # body; thunder: expected thunder rolls per hour; gust: slow swell depth.
    "rain_city": dict(bed=0.20, drops=140, rumble=0.10, thunder=4, gust=0.35),
    "rain_heavy": dict(bed=0.30, drops=260, rumble=0.16, thunder=8, gust=0.45),
    "storm": dict(bed=0.28, drops=230, rumble=0.15, thunder=40, gust=0.5),
    "rain_soft": dict(bed=0.12, drops=70, rumble=0.06, thunder=0, gust=0.25),
    # calm: darker and quieter, for sleep/relax; highs rolled off, no thunder
    "rain_calm": dict(bed=0.10, drops=45, rumble=0.07, thunder=0, gust=0.15,
                      hiss_hi=3500, drop_hi=3500, level=1.3),
}


class Filt:
    """Stateful IIR filter so chunk borders are seamless."""

    def __init__(self, sos: np.ndarray, channels: int = 2):
        self.sos = sos
        self.zi = np.zeros((sos.shape[0], 2, channels))

    def __call__(self, x: np.ndarray) -> np.ndarray:
        y, self.zi = signal.sosfilt(self.sos, x, axis=0, zi=self.zi)
        return y


class Rain:
    def __init__(self, preset: str, seed: int, total: float):
        p = PRESETS[preset]
        self.p = p
        self.level = p.get("level", 1.0)
        self.rng = np.random.default_rng(seed)
        self.total = total
        self.t0 = 0
        self.hiss = Filt(signal.butter(4, [400, p.get("hiss_hi", 9000)], "bandpass", fs=SR, output="sos"))
        self.body = Filt(signal.butter(2, 350, "lowpass", fs=SR, output="sos"))
        self.thunder_f = Filt(signal.butter(4, 120, "lowpass", fs=SR, output="sos"))
        self.kernels = self._drop_kernels(24)
        self.gust_phase = self.rng.uniform(0, 2 * np.pi, 3)
        self.gust_rate = self.rng.uniform(1 / 90, 1 / 25, 3)
        n_thunder = self.rng.poisson(p["thunder"] * total / 3600)
        self.thunders = sorted(self.rng.uniform(5, max(6, total - 20), n_thunder))
        self.carry = np.zeros((SR * 2, 2))  # tails that spill into the next chunk

    def _drop_kernels(self, n: int) -> list[np.ndarray]:
        ks = []
        for _ in range(n):
            ln = int(SR * self.rng.uniform(0.004, 0.03))
            env = np.exp(-np.linspace(0, self.rng.uniform(5, 12), ln))
            noise = self.rng.standard_normal(ln)
            fc = self.rng.uniform(1200, self.p.get("drop_hi", 7000))
            sos = signal.butter(2, [fc * 0.6, min(fc * 1.6, 20000)], "bandpass", fs=SR, output="sos")
            k = signal.sosfilt(sos, noise) * env
            ks.append(k / (np.abs(k).max() + 1e-9))
        return ks

    def chunk(self, seconds: float) -> np.ndarray:
        n = int(round(seconds * SR))
        rng, p = self.rng, self.p
        t = (self.t0 + np.arange(n)) / SR

        # slow gusts: sum of three very slow sines -> 0..1 swell
        g = sum(np.sin(2 * np.pi * r * t + ph) for r, ph in zip(self.gust_rate, self.gust_phase)) / 3
        swell = 1 + p["gust"] * g

        white = rng.standard_normal((n, 2))
        out = self.hiss(white) * p["bed"] * swell[:, None]

        # low body (roofs, street wash): low-passed noise
        out += self.body(rng.standard_normal((n, 2))) * p["rumble"] * 2.5 * swell[:, None]

        # individual drops with random pitch, level and stereo position
        buf = np.zeros((n + SR, 2))
        k_drops = rng.poisson(p["drops"] * seconds)
        pos = rng.integers(0, n, k_drops)
        amp = rng.lognormal(-2.2, 0.7, k_drops)
        pan = rng.uniform(0.1, 0.9, k_drops)
        which = rng.integers(0, len(self.kernels), k_drops)
        for i in range(k_drops):
            k = self.kernels[which[i]]
            s = pos[i]
            buf[s:s + len(k), 0] += k * amp[i] * (1 - pan[i])
            buf[s:s + len(k), 1] += k * amp[i] * pan[i]
        out += buf[:n] * swell[:, None] ** 2

        # distant thunder rolls
        tb = np.zeros((n + SR * 2, 2))
        while self.thunders and self.thunders[0] < (self.t0 + n) / SR:
            start = int(self.thunders.pop(0) * SR) - self.t0
            ln = int(SR * rng.uniform(4, 9))
            env = np.minimum(np.linspace(0, 6, ln), 1) * np.exp(-np.linspace(0, 4, ln))
            roll = rng.standard_normal((ln, 2)) * env[:, None] * rng.uniform(1.5, 3)
            s = max(start, 0)
            tb[s:s + ln] += roll[: len(tb) - s]
        th = self.thunder_f(tb)
        out += th[:n]
        # keep tails for the next chunk
        out[: len(self.carry)] += self.carry[:n]
        self.carry = np.concatenate([buf[n:n + SR], np.zeros((SR, 2))]) + th[n:n + SR * 2]

        self.t0 += n
        return out


def render(path: str, seconds: float, seed: int, preset: str) -> None:
    rain = Rain(preset, seed, seconds)
    fade = int(SR * 3)
    done = 0
    total = int(seconds * SR)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        while done < total:
            n = min(CHUNK * SR, total - done)
            x = rain.chunk(n / SR) * rain.level
            idx = done + np.arange(n)
            env = np.clip(np.minimum(idx / fade, (total - idx) / fade), 0, 1)
            x *= env[:, None]
            x = np.tanh(x * 0.9)  # soft limiter
            w.writeframes((x * 0.85 * 32767).astype("<i2").tobytes())
            done += n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--preset", choices=sorted(PRESETS), default="rain_city")
    a = ap.parse_args()
    render(a.out, a.seconds, a.seed, a.preset)
    print(f"wrote {a.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
