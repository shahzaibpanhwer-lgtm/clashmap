"""Speak the demo narration with Kokoro-82M (Apache-2.0), offline.

    pip install kokoro-onnx soundfile
    python scripts/demo/narrate.py MODEL.onnx VOICES.bin OUT_DIR [SPEC.json]

Writes one WAV per scene to OUT_DIR and OUT_DIR/timing.json with each
scene's length in seconds. record-demo.cjs holds every scene at least that
long, and mix.sh lays the clips on the video at the times it logged.
The model and voices are kokoro-v1.0 (int8 ONNX) and voices-v1.0.bin.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).parent


def main() -> int:
    model, voices, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    spec_path = Path(sys.argv[4]) if len(sys.argv) > 4 else HERE / "narration.json"
    spec = json.loads(spec_path.read_text())
    kokoro = Kokoro(model, voices)
    timing = {}
    for scene in spec["scenes"]:
        audio, rate = kokoro.create(scene["say"], voice=spec["voice"], speed=spec["speed"], lang="en-us")
        sf.write(out / f"{scene['id']}.wav", audio, rate)
        timing[scene["id"]] = round(len(audio) / rate, 2)
        print(f"{scene['id']:<10} {timing[scene['id']]:>5.1f}s")
    (out / "timing.json").write_text(json.dumps(timing, indent=2))
    print(f"total speech {sum(timing.values()):.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
