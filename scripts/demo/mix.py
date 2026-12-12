"""Lay the narration clips on the recorded video and encode the final MP4.

    python scripts/demo/mix.py OUT_DIR CLIPS_DIR docs/clashmap-demo.mp4 [WIDTHxHEIGHT]

OUT_DIR holds marks.json and the picture: demo.webm from record-demo.cjs, or
frames.ffconcat (frames painted by Chrome) from record-teaser.cjs. CLIPS_DIR holds
the WAVs from narrate.py. Each clip starts LEAD seconds after its scene, the
voice is cleaned up and normalised to -16 LUFS, and the picture is scaled to
1080p H.264.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

LEAD = 0.25


def main() -> int:
    out, clips, target = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    width, height = (sys.argv[4] if len(sys.argv) > 4 else "1920x1080").split("x")
    marks = json.loads((out / "marks.json").read_text())
    end = marks.pop("end")
    scenes = [(sid, t) for sid, t in marks.items() if (clips / f"{sid}.wav").exists()]

    concat = out / "frames.ffconcat"
    picture = ["-f", "concat", "-safe", "0", "-i", str(concat)] if concat.exists() else ["-i", str(out / "demo.webm")]
    cmd = ["ffmpeg", "-v", "error", "-y", *picture]
    parts = []
    for i, (sid, t) in enumerate(scenes, start=1):
        cmd += ["-i", str(clips / f"{sid}.wav")]
        ms = int((t + LEAD) * 1000)
        parts.append(f"[{i}:a]aresample=48000,adelay={ms}|{ms}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(1, len(scenes) + 1))
    fade_out = max(end - 1.0, 0)
    graph = ";".join(parts) + (
        f";{mix}amix=inputs={len(scenes)}:normalize=0,"
        "highpass=f=70,acompressor=threshold=-20dB:ratio=2.5:attack=5:release=120,"
        f"loudnorm=I=-16:TP=-1.5:LRA=11,apad,atrim=0:{end:.2f}[aout];"
        f"[0:v]scale={width}:{height}:flags=lanczos,fps=30,fade=t=in:st=0:d=0.6,"
        f"fade=t=out:st={fade_out:.2f}:d=1[vout]"
    )
    cmd += [
        "-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
        "-t", f"{end:.2f}", target,
    ]
    subprocess.run(cmd, check=True)
    print("wrote", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
