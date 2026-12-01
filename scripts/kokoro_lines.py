"""Render the attack-story narration with Kokoro, a free open-source neural voice.

    TTS_PYTHON scripts/kokoro_lines.py CUES.json OUT_DIR [--voice af_heart] [--speed 1.08]

Writes OUT_DIR/line00.wav, line01.wav, ... (mono, 16-bit, 44.1 kHz), one per narration line in
CUES.json (the page's window.AUDIO). Then build the soundtrack with those lines:

    .venv/bin/python scripts/make_soundtrack.py CUES.json OUT.wav --duration 68.5 \
        --voice-dir OUT_DIR

Kokoro is kept out of the project's .venv on purpose. Set it up once in its own environment:

    uv venv ttsenv --python 3.11
    uv pip install --python ttsenv/bin/python kokoro soundfile \
        "en_core_web_sm@https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"

The model (hexgrad/Kokoro-82M, Apache-2.0, about 330 MB) downloads from Hugging Face on the first
run and then works offline. espeak-ng, which Kokoro uses for rare words, can't open its data from
a long folder path, so its data is copied once to ~/.cache/triguard-tts.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import wave
from pathlib import Path

import numpy as np

SR_IN, SR_OUT = 24000, 44100
SHORT_DATA = Path.home() / ".cache" / "triguard-tts" / "espeak-ng-data"


def setup_espeak() -> None:
    import espeakng_loader
    import misaki.espeak  # noqa: F401  (sets espeak's library and its long data path)
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    if not SHORT_DATA.is_dir():
        shutil.copytree(espeakng_loader.get_data_path(), SHORT_DATA)
    EspeakWrapper.set_data_path(str(SHORT_DATA))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cues", type=Path)
    p.add_argument("out_dir", type=Path)
    p.add_argument("--voice", default="af_heart")
    p.add_argument("--speed", type=float, default=1.08)
    args = p.parse_args()

    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    setup_espeak()
    from kokoro import KPipeline

    pipe = KPipeline(lang_code=args.voice[0], repo_id="hexgrad/Kokoro-82M")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for i, (at, text) in enumerate(json.loads(args.cues.read_text())["voice"]):
        audio = np.concatenate([a.numpy() for _, _, a in pipe(text, voice=args.voice,
                                                             speed=args.speed)])
        loud = np.flatnonzero(np.abs(audio) > 0.02 * np.abs(audio).max())
        pad = int(0.04 * SR_IN)  # trim silence at both ends, keep 40 ms
        audio = audio[max(0, loud[0] - pad): loud[-1] + pad]
        t_out = np.arange(int(len(audio) * SR_OUT / SR_IN)) / SR_OUT
        audio = np.interp(t_out, np.arange(len(audio)) / SR_IN, audio)
        pcm = (np.clip(audio / max(1e-6, np.abs(audio).max()) * 0.9, -1, 1) * 32767)
        with wave.open(str(args.out_dir / f"line{i:02d}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR_OUT)
            w.writeframes(pcm.astype(np.int16).tobytes())
        print(f"{at:5.1f}s  {len(t_out) / SR_OUT:4.1f}s  {text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
