"""Procedural, original nature soundscapes for the long videos (no samples).

    python3 ambience/nature.py --seconds 3600 --seed 7 --preset fire out.wav

Presets: stream (flowing water), water (lapping canal water), fire (crackling
fireplace), birds (birdsong), waves (sea waves), wind. Rain and thunderstorm
come from soundscape.py. Everything is synthesised from a seed in 10 s chunks
with stateful filters and an event carry-over buffer, so chunk borders are
seamless and an hour needs only a few MB of memory.
"""
from __future__ import annotations

import argparse
import wave

import numpy as np
from scipy import signal

SR = 44100
CHUNK = 10
TAIL = 4  # seconds of event tail carried into the next chunk
PRESETS = ["stream", "water", "fire", "birds", "waves", "wind"]


class Filt:
    def __init__(self, sos, channels=2):
        self.sos = sos
        self.zi = np.zeros((sos.shape[0], 2, channels))

    def __call__(self, x):
        y, self.zi = signal.sosfilt(self.sos, x, axis=0, zi=self.zi)
        return y


def bp(lo, hi, order=2):
    return Filt(signal.butter(order, [lo, hi], "bandpass", fs=SR, output="sos"))


def lp(f, order=4):
    return Filt(signal.butter(order, f, "lowpass", fs=SR, output="sos"))


class Slow:
    """Smooth random control signal (mean-reverting walk), continuous across chunks."""

    def __init__(self, rng, rate=0.5, depth=1.0):
        self.rng, self.rate, self.depth, self.v = rng, rate, depth, 0.0

    def __call__(self, n):
        k = int(n / SR * 20) + 2
        pts = np.empty(k)
        for i in range(k):
            pts[i] = self.v
            self.v += -self.v * self.rate / 20 + self.rng.normal(0, self.depth * np.sqrt(self.rate / 20))
        self.v = pts[-2]  # next chunk starts where this one ends
        return np.interp(np.arange(n) / SR * 20, np.arange(k), pts)


def pan(x, p):
    return np.stack([x * np.sqrt(1 - p), x * np.sqrt(p)], axis=1)


class Gen:
    def __init__(self, preset, seed):
        self.p = preset
        self.rng = np.random.default_rng(seed)
        r = self.rng
        self.carry = np.zeros((TAIL * SR, 2))
        self.t = 0.0
        if preset == "stream":
            self.bed, self.low = bp(250, 2600), lp(300)
            self.mod = Slow(r, 0.3, 0.25)
        elif preset == "water":
            self.bed, self.low = bp(150, 1100), lp(400)
            self.mod = Slow(r, 0.2, 0.3)
            self.slap = lp(700, 2)
        elif preset == "fire":
            self.roar, self.hiss = lp(160), bp(1800, 6000)
            self.flick, self.flick2 = Slow(r, 1.5, 0.5), Slow(r, 0.3, 0.4)
        elif preset == "birds":
            self.bed, self.air = bp(150, 900), bp(2000, 7000)
            self.mod = Slow(r, 0.1, 0.4)
            self.species = [self._species() for _ in range(6)]
        elif preset == "waves":
            self.body, self.crash, self.sub = lp(700), bp(1200, 7000), lp(90)
            self.next_wave = 0.0
            self.waves = []
        elif preset == "wind":
            self.lo_b, self.hi_b, self.rumble = bp(250, 700), bp(700, 2200), lp(110)
            self.g1, self.g2 = Slow(r, 0.08, 0.6), Slow(r, 0.25, 0.4)

    # ---- helpers
    def noise(self, n):
        return self.rng.normal(0, 1, (n, 2))

    def add(self, buf, start, sig, p):
        i = int(start * SR)
        st = pan(sig, p)
        j = min(i + len(st), len(buf))
        if i < len(buf):
            buf[i:j] += st[: j - i]

    def _species(self):
        r = self.rng
        kind = r.choice(["whistle", "sweep", "trill", "twotone"])
        return dict(kind=kind, f=r.uniform(2400, 5200), notes=int(r.integers(2, 7)),
                    dur=r.uniform(0.06, 0.18), gap=r.uniform(0.03, 0.1),
                    dist=r.uniform(0.25, 1.0), pan=r.uniform(0.1, 0.9))

    def tone(self, f0, f1, dur, vib=0.0):
        n = max(int(dur * SR), 16)
        tt = np.arange(n) / SR
        f = np.linspace(f0, f1, n) * (1 + vib * np.sin(2 * np.pi * 28 * tt))
        ph = 2 * np.pi * np.cumsum(f) / SR
        env = np.hanning(n)
        return (np.sin(ph) + 0.18 * np.sin(2 * ph)) * env

    def bird_call(self, s):
        out, f = [], s["f"] * self.rng.uniform(0.95, 1.05)
        for k in range(s["notes"]):
            if s["kind"] == "whistle":
                note = self.tone(f, f * self.rng.uniform(0.97, 1.03), s["dur"], 0.01)
            elif s["kind"] == "sweep":
                note = self.tone(f * 1.5, f * 0.75, s["dur"] * 0.6)
            elif s["kind"] == "trill":
                n = self.tone(f, f, s["dur"] * 3)
                note = n * (0.5 + 0.5 * np.sin(2 * np.pi * 32 * np.arange(len(n)) / SR))
            else:
                note = self.tone(f if k % 2 == 0 else f * 0.78, f if k % 2 == 0 else f * 0.76, s["dur"] * 1.4)
            out.append(note)
            out.append(np.zeros(int(s["gap"] * SR)))
        return np.concatenate(out)

    # ---- one chunk
    def chunk(self, secs):
        n = int(secs * SR)
        r = self.rng
        buf = np.zeros((n + TAIL * SR, 2))
        buf[: TAIL * SR] += self.carry
        p = self.p
        if p in ("stream", "water"):
            m = (1 + self.mod(n))[:, None]
            buf[:n] += self.bed(self.noise(n)) * (0.16 if p == "stream" else 0.05) * m
            buf[:n] += self.low(self.noise(n)) * (0.25 if p == "stream" else 0.18)
            rate = 55 if p == "stream" else 7
            for _ in range(r.poisson(rate * secs)):
                d = r.uniform(0.008, 0.035)
                f0 = r.uniform(350, 1500 if p == "stream" else 900)
                nn = int(d * SR)
                tt = np.arange(nn) / SR
                b = np.sin(2 * np.pi * np.cumsum(f0 * (1 + 1.4 * tt / d)) / SR) * np.exp(-tt / (d / 3))
                self.add(buf, r.uniform(0, secs), b * r.uniform(0.02, 0.1), r.uniform(0.15, 0.85))
            if p == "water":
                for _ in range(r.poisson(1.3 * secs)):
                    d = r.uniform(0.15, 0.4)
                    nn = int(d * SR)
                    env = np.sin(np.pi * np.arange(nn) / nn) ** 2
                    s = self.slap(self.noise(nn))[:, 0] * env * r.uniform(0.15, 0.4)
                    self.add(buf, r.uniform(0, secs), s, r.uniform(0.2, 0.8))
        elif p == "fire":
            fl = np.clip(1 + self.flick(n) + 0.5 * self.flick2(n), 0.2, 2.5)[:, None]
            buf[:n] += self.roar(self.noise(n)) * 0.9 * fl
            buf[:n] += self.hiss(self.noise(n)) * 0.012 * fl
            for _ in range(r.poisson(9 * secs)):
                st = r.uniform(0, secs)
                a = r.pareto(3.0) * 0.06 + 0.02
                for _k in range(int(r.integers(1, 5))):
                    nn = int(r.uniform(0.001, 0.004) * SR)
                    c = r.normal(0, 1, nn) * np.exp(-np.arange(nn) / (nn / 4))
                    c = np.diff(c, prepend=0)
                    self.add(buf, st, c * min(a, 0.9), r.uniform(0.25, 0.75))
                    st += r.uniform(0.004, 0.03)
        elif p == "birds":
            m = (1 + 0.5 * self.mod(n))[:, None]
            buf[:n] += self.bed(self.noise(n)) * 0.03 * m
            buf[:n] += self.air(self.noise(n)) * 0.003
            for _ in range(r.poisson(0.9 * secs)):
                s = self.species[int(r.integers(0, len(self.species)))]
                call = self.bird_call(s) * 0.22 * s["dist"]
                self.add(buf, r.uniform(0, secs), call, s["pan"])
        elif p == "waves":
            tt = self.t + np.arange(n) / SR
            while self.next_wave < self.t + secs + 15:
                per = r.uniform(7, 12)
                self.waves.append((self.next_wave, per, r.uniform(0.6, 1.0)))
                self.next_wave += per
            env_b = np.zeros(n)
            env_c = np.zeros(n)
            for w0, per, a in self.waves:
                x = (tt - w0) / per
                inside = (x >= 0) & (x < 1.6)
                xi = x[inside]
                rise = np.where(xi < 0.7, (xi / 0.7) ** 2, np.exp(-(xi - 0.7) * 3))
                env_b[inside] += a * rise
                ramp = np.clip((xi - 0.5) / 0.25, 0, 1)
                ramp = ramp * ramp * (3 - 2 * ramp)
                env_c[inside] += a * ramp * np.exp(-np.clip(xi - 0.75, 0, None) * 4)
            self.waves = [w for w in self.waves if w[0] + w[1] * 1.6 > self.t + secs]
            buf[:n] += self.body(self.noise(n)) * 0.25 * env_b[:, None]
            buf[:n] += self.crash(self.noise(n)) * 0.05 * env_c[:, None]
            buf[:n] += self.sub(self.noise(n)) * 0.4
            buf[:n] += self.body(self.noise(n)) * 0.04
        elif p == "wind":
            g1 = np.clip(0.6 + self.g1(n), 0.05, 2.0)[:, None]
            g2 = np.clip(0.4 + self.g2(n) + 0.3 * (g1[:, 0] - 0.6), 0.0, 1.6)[:, None]
            buf[:n] += self.lo_b(self.noise(n)) * 0.12 * g1
            buf[:n] += self.hi_b(self.noise(n)) * 0.04 * g2
            buf[:n] += self.rumble(self.noise(n)) * 0.6 * g1
        self.carry = buf[n:].copy()
        self.t += secs
        return buf[:n]


def render(path, seconds, seed, preset, target=0.07):
    g = Gen(preset, seed)
    gain = None
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        done = 0.0
        while done < seconds:
            secs = min(CHUNK, seconds - done)
            x = g.chunk(secs)
            if gain is None:
                rms = np.sqrt(np.mean(x ** 2)) or 1.0
                gain = target / rms
            y = np.tanh(x * gain * 1.2) / 1.2
            if done == 0:
                fi = min(len(y), SR * 2)
                y[:fi] *= np.linspace(0, 1, fi)[:, None]
            w.writeframes((y * 32767).astype("<i2").tobytes())
            done += secs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--preset", choices=PRESETS, required=True)
    ap.add_argument("out")
    a = ap.parse_args()
    render(a.out, a.seconds, a.seed, a.preset)


if __name__ == "__main__":
    main()
