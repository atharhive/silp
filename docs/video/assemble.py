"""Mix the recording with the per-scene voice clips into out/silp-demo.mp4.

Needs out/raw.webm and out/timeline.json (record.mjs). With out/audio/<scene>.mp3 (tts.py) the
voice is mixed in; without it the cut is silent and the burned-in captions carry the script.
Stretches where the recorder waited on a model are played faster (timeline "skips"), and the
voice is moved to match. FFMPEG env var points at the ffmpeg binary.
"""

import json
import os
import subprocess
from pathlib import Path

OUT = Path(__file__).parent / "out"
FF = os.environ.get("FFMPEG", "ffmpeg")
tl = json.loads((OUT / "timeline.json").read_text())
scenes, skips = tl["scenes"], tl.get("skips", [])
total = tl["total_ms"] / 1000


def remap(ms: float) -> float:
    """Where a moment of the raw recording lands once the skipped stretches are sped up."""
    saved = sum(
        min(max(ms - s["from_ms"], 0), s["to_ms"] - s["from_ms"]) * (1 - 1 / s["factor"])
        for s in skips
    )
    return ms - saved


cuts, v = [], []
edges = [0.0]
for s in skips:
    edges += [s["from_ms"] / 1000, s["to_ms"] / 1000]
edges.append(total + 5)
for i in range(len(edges) - 1):
    a, b = edges[i], edges[i + 1]
    factor = skips[(i - 1) // 2]["factor"] if i % 2 else 1
    cuts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{factor}[v{i}]")
    v.append(f"[v{i}]")
filt = cuts + ["".join(v) + f"concat=n={len(v)}:v=1:a=0,fps=30[vout]"]
args, labels = [], []
voiced = (OUT / "audio").is_dir()
for i, s in enumerate(scenes if voiced else []):
    ms = int(remap(s["start_ms"]))
    args += ["-i", str(OUT / "audio" / f"{s['id']}.mp3")]
    filt.append(f"[{i + 1}:a]adelay={ms}|{ms}[a{i}]")
    labels.append(f"[a{i}]")
if voiced:
    filt.append(
        "".join(labels) + f"amix=inputs={len(scenes)}:normalize=0:dropout_transition=0[aout]"
    )
last = scenes[-1]
end = remap(last["end_ms"]) / 1000 + 0.5
cmd = [
    FF,
    "-y",
    "-i",
    str(OUT / "raw.webm"),
    *args,
    "-filter_complex",
    ";".join(filt),
    "-map",
    "[vout]",
    "-t",
    f"{end:.2f}",
    "-c:v",
    "libx264",
    "-preset",
    "medium",
    "-crf",
    "20",
    "-pix_fmt",
    "yuv420p",
    *(["-map", "[aout]", "-c:a", "aac", "-b:a", "160k"] if voiced else []),
    "-movflags",
    "+faststart",
    str(OUT / "silp-demo.mp4"),
]
subprocess.run(cmd, check=True)
print(f"wrote {OUT / 'silp-demo.mp4'} ({end:.0f} s)")
