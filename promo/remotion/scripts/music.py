"""Original, royalty-free music bed for promo videos, generated here (numpy + ffmpeg). Usage: music.py <out.mp3> [seconds]

A calm, modern lo-fi loop (96 BPM): electric-piano chords (Am9 - Fmaj7 - Cmaj7 - G6), a round bass, a soft kick,
a light clap and hats, with a small room echo. Written from scratch in code, so there is no licence to track.
"""
import subprocess
import sys
import wave

import numpy as np

SR = 44100
BPM = 96
BEAT = 60.0 / BPM


def note(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


def epiano(freq: float, dur: float, vel: float = 0.18) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t / 0.25) + 0.08 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t / 0.12)
    tremolo = 1 + 0.06 * np.sin(2 * np.pi * 4.5 * t)
    return vel * tone * tremolo * env(n, 0.006, 0.9)


def bass(freq: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    return 0.32 * (np.sin(2 * np.pi * freq * t) + 0.15 * np.sin(2 * np.pi * 2 * freq * t)) * env(n, 0.01, 0.45)


def kick() -> np.ndarray:
    n = int(0.32 * SR)
    t = np.arange(n) / SR
    f = 46 + 80 * np.exp(-t / 0.045)
    phase = 2 * np.pi * np.cumsum(f) / SR
    return 0.55 * np.sin(phase) * np.exp(-t / 0.11)


def noise_hit(dur: float, decay: float, amp: float, smooth: int) -> np.ndarray:
    n = int(dur * SR)
    rng = np.random.default_rng(7)
    x = rng.standard_normal(n)
    if smooth > 1:  # crude high-pass: noise minus its moving average
        x = x - np.convolve(x, np.ones(smooth) / smooth, mode="same")
    return amp * x * np.exp(-np.arange(n) / SR / decay)


def add(buf: np.ndarray, sig: np.ndarray, at: float) -> None:
    i = int(at * SR)
    if i >= len(buf):
        return
    j = min(len(buf), i + len(sig))
    buf[i:j] += sig[: j - i]


def render(seconds: float) -> np.ndarray:
    total = int(seconds * SR)
    mix = np.zeros(total)
    # (root midi, chord tones midi) — each chord lasts one bar of 4 beats
    progression = [
        (45, [57, 60, 64, 67, 71]),  # Am9
        (41, [53, 57, 60, 64]),      # Fmaj7
        (48, [55, 59, 64, 67]),      # Cmaj7
        (43, [55, 59, 62, 64]),      # G6
    ]
    bar = 4 * BEAT
    bars = int(seconds / bar) + 1
    for b in range(bars):
        start = b * bar
        root, chord = progression[b % len(progression)]
        # keys: a stab on beat 1 and a softer one on the "and" of 2
        for k, m in enumerate(chord):
            add(mix, epiano(note(m), bar * 0.9, 0.11), start + k * 0.012)
            add(mix, epiano(note(m), bar * 0.45, 0.06), start + 1.5 * BEAT + k * 0.012)
        # bass on 1 and 3 (+ a pickup)
        add(mix, bass(note(root), BEAT * 1.6), start)
        add(mix, bass(note(root), BEAT * 1.2), start + 2 * BEAT)
        add(mix, bass(note(root + 7), BEAT * 0.5), start + 3.5 * BEAT)
        # drums enter after the first bar
        if b >= 1:
            add(mix, kick(), start)
            add(mix, kick(), start + 2.5 * BEAT)
            add(mix, noise_hit(0.18, 0.05, 0.08, 6), start + BEAT)
            add(mix, noise_hit(0.18, 0.05, 0.08, 6), start + 3 * BEAT)
            for h in range(8):
                add(mix, noise_hit(0.05, 0.012, 0.035 if h % 2 else 0.02, 3), start + h * BEAT / 2)
    # small room: two feedback echoes
    for delay, gain in ((0.18, 0.22), (0.31, 0.12)):
        d = int(delay * SR)
        mix[d:] += gain * mix[:-d]
    # gentle fades
    fade_in, fade_out = int(1.2 * SR), int(2.5 * SR)
    mix[:fade_in] *= np.linspace(0, 1, fade_in)
    mix[-fade_out:] *= np.linspace(1, 0, fade_out)
    peak = np.max(np.abs(mix)) or 1.0
    return mix / peak * 0.85


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else "public/music.mp3"
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 48.0
    mono = render(seconds)
    # a touch of stereo width: right channel a few ms late
    shift = int(0.012 * SR)
    right = np.concatenate([np.zeros(shift), mono[:-shift]])
    stereo = np.stack([mono, right], axis=1)
    pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    wav = out.rsplit(".", 1)[0] + ".wav"
    with wave.open(wav, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, "-af", "lowpass=f=9000,loudnorm=I=-18:TP=-2", "-b:a", "160k", out], check=True)
    print("music ok", out, seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
