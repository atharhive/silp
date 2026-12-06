"""Narration to audio with ElevenLabs. Writes out/audio/<scene>.mp3 and out/durations.json.

Needs ELEVENLABS_API_KEY (a key that starts with sk_) in .env or the environment.
Usage: uv run python docs/video/tts.py [--voice VOICE_ID] [--list]
"""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

import httpx

HERE = Path(__file__).parent
OUT = HERE / "out"
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
MODEL = "eleven_multilingual_v2"
# Calm, young, neutral-accent voices from ElevenLabs' stock set, tried in this order.
PREFERRED = ["Sarah", "Jessica", "Laura", "Liam", "Will", "Matilda"]


def key() -> str:
    if os.environ.get("ELEVENLABS_API_KEY"):
        return os.environ["ELEVENLABS_API_KEY"]
    for line in (HERE.parents[1] / ".env").read_text().splitlines():
        if line.startswith("ELEVENLABS_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("ELEVENLABS_API_KEY is not set")


def voices(client: httpx.Client) -> list[dict]:
    r = client.get("https://api.elevenlabs.io/v2/voices", params={"page_size": 100})
    r.raise_for_status()
    return r.json()["voices"]


def duration(path: Path) -> float:
    err = subprocess.run(
        [FFMPEG, "-i", str(path)], capture_output=True, text=True, check=False
    ).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err).groups()  # type: ignore[union-attr]
    return int(h) * 3600 + int(m) * 60 + float(s)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--speed", type=float, default=1.0)
    args = ap.parse_args()
    client = httpx.Client(headers={"xi-api-key": key()}, timeout=120)
    found = voices(client)
    if args.list:
        for v in found:
            lab = v.get("labels", {})
            print(
                v["voice_id"],
                v["name"],
                lab.get("age"),
                lab.get("gender"),
                lab.get("accent"),
                lab.get("descriptive"),
            )
        return
    voice = args.voice or next(
        (v["voice_id"] for n in PREFERRED for v in found if v["name"].split(" ")[0] == n),
        found[0]["voice_id"],
    )
    (OUT / "audio").mkdir(parents=True, exist_ok=True)
    durations = {}
    for scene in json.loads((HERE / "narration.json").read_text()):
        path = OUT / "audio" / f"{scene['id']}.mp3"
        body = {
            "text": scene["text"],
            "model_id": MODEL,
            "voice_settings": {
                "stability": 0.55,
                "similarity_boost": 0.75,
                "style": 0.0,
                "speed": args.speed,
            },
        }
        r = client.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
            json=body,
            params={"output_format": "mp3_44100_128"},
        )
        r.raise_for_status()
        path.write_bytes(r.content)
        durations[scene["id"]] = round(duration(path), 2)
        print(scene["id"], durations[scene["id"]], "s")
    (OUT / "durations.json").write_text(json.dumps(durations, indent=1))
    print("total", round(sum(durations.values()), 1), "s of speech; voice", voice)


if __name__ == "__main__":
    main()
