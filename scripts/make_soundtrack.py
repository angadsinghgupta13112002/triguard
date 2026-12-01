"""Build the attack-story soundtrack: narration, sound effects and a soft background chord.

    .venv/bin/python scripts/make_soundtrack.py CUES.json OUT.wav --duration 68.5

CUES.json is the page's window.AUDIO (scripts/render_animation.py --audio-json): narration lines
with their start times, named sound effects and background chords, all on the animation's clock.
The narration is either pre-rendered lines from scripts/kokoro_lines.py (--voice-dir, a natural
neural voice) or, without --voice-dir, macOS text-to-speech (`say`, voice Samantha). Sound
effects and chords are synthesized here with numpy. The background dips while someone speaks.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SR = 44100
RNG = np.random.default_rng(7)
VOICE, RATE = "Samantha", "165"


def tone(freq, dur, harmonics=(1.0,), decay=None, attack=0.005):
    t = np.arange(int(dur * SR)) / SR
    freq = np.broadcast_to(freq, t.shape) if np.ndim(freq) else np.full(t.shape, float(freq))
    phase = 2 * np.pi * np.cumsum(freq) / SR
    x = sum(a * np.sin((k + 1) * phase) for k, a in enumerate(harmonics))
    env = np.minimum(1.0, t / attack) if attack else np.ones_like(t)
    if decay:
        env = env * np.exp(-t / decay)
    return x * env


def bell(freq, dur=1.2, decay=0.35):
    return tone(freq, dur, harmonics=(1.0, 0.0, 0.25, 0.0, 0.1), decay=decay)


def noise(dur):
    return RNG.standard_normal(int(dur * SR))


def smooth(x, n):
    n = max(1, int(n))
    return np.convolve(x, np.ones(n) / n, mode="same")


def seq(*parts):
    """[(offset seconds, signal), ...] -> one signal."""
    end = max(int(o * SR) + len(s) for o, s in parts)
    out = np.zeros(end)
    for o, s in parts:
        i = int(o * SR)
        out[i:i + len(s)] += s
    return out


def sfx(kind, dur=None):
    if kind == "typing":
        parts, t = [], 0.0
        while t < dur:
            decay = np.exp(-np.arange(int(0.016 * SR)) / (0.003 * SR))
            click = np.diff(noise(0.016), prepend=0) * decay
            parts.append((t, click * RNG.uniform(0.12, 0.2)))
            t += RNG.uniform(0.07, 0.14)
        return seq(*parts)
    if kind == "pop":
        return 0.22 * tone(np.linspace(560, 920, int(0.07 * SR)), 0.07, decay=0.03)
    if kind == "tick":
        return 0.06 * tone(2200, 0.03, decay=0.008)
    if kind == "open":
        click = np.diff(noise(0.03), prepend=0) * np.exp(-np.arange(int(0.03 * SR)) / (0.006 * SR))
        return seq((0, 0.15 * click), (0, 0.14 * tone(210, 0.12, decay=0.05)))
    if kind == "suspense":
        x = tone(82.4, 2.2, harmonics=(1, 0.5, 0.2), attack=0.25, decay=1.2)
        x += tone(87.3, 2.2, harmonics=(1, 0.4), attack=0.25, decay=1.2)
        return 0.22 * x
    if kind == "whoosh":
        n = noise(1.1)
        width = np.linspace(40, 4, len(n))
        out = np.array([0.0] * len(n))
        for i in range(0, len(n), 2048):  # a sweeping low-pass, block by block
            out[i:i + 2048] = smooth(n, width[i])[i:i + 2048]
        return 0.6 * out * np.sin(np.linspace(0, np.pi, len(n))) ** 2
    if kind == "thud":
        return 0.5 * tone(np.linspace(75, 42, int(0.4 * SR)), 0.4, harmonics=(1, 0.3), decay=0.12)
    if kind == "buzz":
        pulse = np.tanh(3 * tone(165, 0.32)) * np.sin(np.linspace(0, np.pi, int(0.32 * SR)))
        return 0.13 * seq((0, pulse), (0.45, pulse))
    if kind == "ding":
        return 0.22 * seq((0, bell(1318.5, 0.9)), (0.14, bell(1046.5, 1.1)))
    if kind == "sad":
        notes = [(0.0, 196.0, 0.42), (0.45, 185.0, 0.42), (0.9, 174.6, 0.42), (1.35, 164.8, 1.4)]
        parts = []
        for o, f, d in notes:
            t = np.arange(int(d * SR)) / SR
            vib = f * (1 + (0.012 * np.sin(2 * np.pi * 5.5 * t) if d > 1 else 0))
            x = tone(vib, d, harmonics=(1, 0.6, 0.45, 0.3, 0.2, 0.12), attack=0.04)
            parts.append((o, x * np.minimum(1, (d - t) / 0.12)))
        return 0.16 * smooth(seq(*parts), 6)
    if kind == "chime":
        return 0.16 * seq((0, bell(1046.5)), (0.13, bell(1568.0)))
    if kind == "scan":
        f = np.linspace(380, 1150, int(dur * SR))
        x = tone(f, dur, attack=0.1) * (0.6 + 0.4 * np.sin(2 * np.pi * 9 * np.arange(len(f)) / SR))
        return 0.12 * x * np.sin(np.linspace(0, np.pi, len(f)))
    if kind == "remove":
        return 0.14 * seq(*[(i * 0.07, bell(f, 1.0, 0.3)) for i, f in
                            enumerate((523.3, 659.3, 784.0, 1046.5))])
    if kind == "block":
        return seq((0, 0.35 * tone(np.linspace(110, 70, int(0.25 * SR)), 0.25, decay=0.08)),
                   (0.05, 0.15 * bell(784.0, 0.8, 0.25)), (0.2, 0.15 * bell(1046.5, 1.0, 0.3)))
    if kind == "safe":
        return 0.2 * seq((0, bell(1046.5, 1.0)), (0.12, bell(1318.5, 1.2)))
    if kind == "end":
        return 0.09 * sum(tone(f, 4.5, harmonics=(1, 0.3), attack=0.7, decay=2.0)
                          for f in (261.6, 329.6, 392.0, 523.3))
    raise ValueError(f"unknown sound effect {kind!r}")


CHORDS = {"C": (130.8, 196.0, 261.6, 329.6), "Am": (110.0, 164.8, 220.0, 261.6),
          "F": (87.3, 174.6, 220.0, 261.6)}


def pad(chord, dur):
    t = np.arange(int(dur * SR)) / SR
    x = sum(tone(f * d, dur, harmonics=(1, 0.25), attack=0)
            for f in CHORDS[chord] for d in (0.998, 1.002))  # two slightly detuned copies
    env = np.minimum(1, t / 1.5) * np.minimum(1, (dur - t) / 1.5)
    return 0.012 * x * env * (0.85 + 0.15 * np.sin(2 * np.pi * 0.18 * t))


def say(text: str, folder: Path, i: int, rendered: Path | None = None) -> np.ndarray:
    path = folder / f"line{i:02d}.wav"
    if rendered:
        path = rendered / f"line{i:02d}.wav"
    else:
        subprocess.run(["say", "-v", VOICE, "-r", RATE, "--file-format=WAVE",
                        "--data-format=LEI16@44100", "-o", str(path), text], check=True)
    with wave.open(str(path)) as w:
        assert w.getframerate() == SR and w.getnchannels() == 1
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16) / 32768.0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cues", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--duration", type=float, required=True)
    p.add_argument("--voice-dir", type=Path, help="lineNN.wav files from kokoro_lines.py")
    args = p.parse_args()
    cues = json.loads(args.cues.read_text())
    n = int(args.duration * SR)
    voice, effects, music = np.zeros(n), np.zeros(n), np.zeros(n)

    def place(track, at, sig):
        i = int(at * SR)
        sig = sig[: max(0, n - i)]
        track[i:i + len(sig)] += sig

    with tempfile.TemporaryDirectory() as tmp:
        lines = cues["voice"]
        for i, (at, text) in enumerate(lines):
            clip = say(text, Path(tmp), i, args.voice_dir)
            end = at + len(clip) / SR
            nxt = lines[i + 1][0] if i + 1 < len(lines) else args.duration
            flag = "" if end <= nxt - 0.1 else "  <-- runs into the next line"
            print(f"{at:5.1f}-{end:5.1f}s  {text}{flag}")
            place(voice, at, clip)
    voice *= 0.9 / np.abs(voice).max()

    for cue in cues["sfx"]:
        kind, at, *rest = cue
        place(effects, at, sfx(kind, rest[0] if rest else None))
    for t0, t1, chord in cues["music"]:
        place(music, t0, pad(chord, t1 - t0))

    # background and effects dip while the narrator speaks
    talking = smooth(np.abs(voice) > 0.02, 0.4 * SR)
    music *= 1 - 0.55 * np.clip(talking * 3, 0, 1)
    mix = voice + 0.75 * effects + music
    fade = np.minimum(1, (n - np.arange(n)) / (1.5 * SR))
    mix *= fade
    mix *= 0.89 / np.abs(mix).max()
    pcm = (np.clip(mix, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(args.out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(np.repeat(pcm, 2).tobytes())
    print(f"wrote {args.out} ({args.duration} s, stereo {SR} Hz)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
