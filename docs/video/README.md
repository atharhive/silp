# Demo video

A scripted walkthrough of the real app on a live stack with real models, voiced and captioned.

1. `.env`: `OPENROUTER_API_KEY` and `ELEVENLABS_API_KEY` (an ElevenLabs *secret* key starting `sk_`).
2. ffmpeg: `uv run --no-project --with imageio-ffmpeg python -c "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"`; set `FFMPEG` to that path.
3. Voice: `uv run python docs/video/tts.py --list` to choose a voice, then `... tts.py --voice ID`. It writes `out/audio/*.mp3` and `out/durations.json`.
4. Picture: `bash docs/video/prepare.sh` (clean stack, project and BOQ), then `node docs/video/record.mjs`. Scene lengths follow the audio. It also saves caption-free screenshots to `out/shots/`.
5. Mix: `uv run python docs/video/assemble.py` gives `out/silp-demo.mp4`.

`narration.json` is the script, `cards.html` the animated explainer cards. Stretches spent waiting on the model are played 5x faster and are marked as such in the timeline.
