# Fallback demo video (automated recording of the real app)

*[R] S5. This is a fallback in case the hand-made demo (K's lane, `DEMO_SCRIPT.md`) isn't ready. The video itself isn't
committed: it's over 5 MB and lives in `outputs/demo/`.*

## Rebuild in one command

```bash
docker compose up --build -d && python docs/round2/demo_video/make_audio.py && python docs/round2/demo_video/record.py
```

Needs: Docker, Google Chrome, ffmpeg on PATH, and `pip install playwright edge-tts gTTS indic-transliteration numpy`.
`GEMINI_API_KEY` in `.env` makes the agent run as it does in the demo. Restart the container first
(`docker compose restart bolo`) so the desk shows only this recording's calls. Everything used is free (edge-tts and
gTTS call free public endpoints; no paid API).

Output: `outputs/demo/Bolo_Round2_demo_fallback.mp4` (1280x720, H.264 + AAC) and `outputs/demo/manifest.json`
(git sha, models, voices, what's synthetic, scene timings). The per-scene raw recordings and logs are in
`outputs/demo/run/`, and `record.py --build-only` re-edits without recording again.

## What is real and what is synthetic

| part | in the video |
|---|---|
| app, intake agent, escalation, desk alert | **real**: the running container, `/call` and `/desk` in Chrome |
| speech recognition | **real**: the patient audio is streamed by the call page to the server, and Whisper (small) transcribes it |
| patient voices | **synthetic**: Microsoft Edge neural TTS (`edge-tts`), lines written by the team (`make_audio.py`) |
| Bolo's voice | **re-synthesised**: the page's `speechSynthesis` is replaced by a shim that plays gTTS audio of exactly the text the app asked it to speak (played at 1.2x), because browser speech can't be recorded |
| desk beep | re-created (the desk's own 880 Hz tone); browser audio isn't recorded |
| title-card narration | synthetic (edge-tts) |

**How the audio gets into the app:** an init script replaces `getUserMedia` with a WebAudio stream. When the call
screen says it's listening, the recorder plays the next patient WAV into that stream, and the app's own AudioWorklet
sends it over `/ws/call` the same way it would send a microphone. The patient's answer depends on which question Bolo
actually asked (matched against `agent/lines.json`), not on a fixed order. If the app says its own "please say that
again" line, the patient repeats the last answer.

**Takes.** Each take restarts the container, so the desk shows only that take's calls, and records scenes 1 to 4.
A take is rejected, and a new one starts (`--takes`, default 4), if a scene doesn't reach its end
(done / escalate) or if a read-back's native-script text doesn't match its own `text_roman`. The second check exists
because of an agent bug seen in the dry runs: Gemini's Hindi read-back summary (`summary_patient`, which is spoken and
shown) was sometimes garbled while `summary_patient_roman` was fine. Captions use `text_roman`, so such a take would
show a sensible caption over nonsense speech. Every take and its problems are listed in `outputs/demo/takes.json` and
the manifest.

## Differences from DEMO_SCRIPT.md

- **All scenes use `/call`, not `/`.** Without a Wispr key, `/` uses Chrome's Web Speech API. Chrome detected speech
  from the fake microphone but returned no transcript in an automated (or flag-launched) Chrome, so `/` had no real
  audio path here. Typing would not have been a voice demo. As a result, the "what we understood" card isn't shown;
  the desk on the right shows the intake and the English summary instead.
- Some patient lines are reworded so that Whisper-small hears them correctly. In scene 1 the daughter says
  "maa ko **parson se** chakkar aa rahe hain" ("since the day before yesterday"). Whisper heard "do din" as
  "doodhin", and the agent then asked for the duration again. Her yes is "haan ji". The correction is still
  "nahi, teen din se". In scene 2 a son speaks (male voice), says "ami chhele bolchhi", and answers the follow-ups
  with "na, nei".
- Edits, all labelled on screen: silent waits longer than 1.2 s (speech-to-text plus agent) play at 4x. The call
  screen still shows the real "speech end -> Bolo speaking" latency. Scene 1 plays the age question and the three
  "nahi" answers at 2x. Scene 2 jump-cuts from the first follow-up to the read-back. Scene 1 starts at the daughter's
  first line, because scene 3 shows the greeting.
