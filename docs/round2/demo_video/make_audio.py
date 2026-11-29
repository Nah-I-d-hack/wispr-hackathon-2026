"""[R] S5: synthetic patient voices for the fallback demo video (docs/round2/DEMO_SCRIPT.md).

Every patient line is text-to-speech (Microsoft Edge neural voices through the free `edge-tts` package), written by
the team. Output: outputs/demo/audio/<id>.wav, 16 kHz mono PCM16 (what the call screen streams to Whisper), with
0.3 s of silence before the speech. Nothing here is a real patient.

    pip install edge-tts
    python docs/round2/demo_video/make_audio.py            # only missing files
    python docs/round2/demo_video/make_audio.py --force    # regenerate all
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "outputs" / "demo" / "audio"

DAUGHTER = "hi-IN-SwaraNeural"     # scene 1, female
SON = "hi-IN-MadhurNeural"         # scene 3, male
BN_CAREGIVER = "bn-IN-BashkarNeural"  # scene 2, a son (male)

# id -> (voice, rate, native text, romanised, English gloss). Native script gives the TTS the right pronunciation;
# captions in the video use the romanised text and the gloss.
LINES: dict[str, tuple[str, str, str, str, str]] = {
    # Wording checked against the app's Whisper (small): "do din" is heard as "doodhin", which the agent doesn't read
    # as a duration; "parson se" (since the day before yesterday, i.e. about two days) is heard and understood.
    "s1_open": (DAUGHTER, "-5%", "माँ को परसों से चक्कर आ रहे हैं, मैं उनकी बेटी बोल रही हूँ।",
                "maa ko parson se chakkar aa rahe hain, main unki beti bol rahi hoon",
                "Mum has been dizzy since the day before yesterday, I'm her daughter"),
    "s1_dur": (DAUGHTER, "-5%", "परसों से।", "parson se", "since the day before yesterday"),
    "s1_fix": (DAUGHTER, "-5%", "तीन दिन से।", "teen din se", "for three days"),
    "s1_spin": (DAUGHTER, "-5%", "कमरा घूमता हुआ लगता है।", "kamra ghoomta hua lagta hai", "the room seems to spin"),
    "s1_age": (DAUGHTER, "-5%", "पचहत्तर साल।", "pachattar saal", "seventy-five"),
    "s1_no": (DAUGHTER, "-5%", "नहीं।", "nahi", "no"),
    "s1_corr": (DAUGHTER, "-5%", "नहीं, तीन दिन से।", "nahi, teen din se", "no, for three days"),
    "s1_yes": (DAUGHTER, "-5%", "हाँ जी।", "haan ji", "yes"),
    # Bengali: Whisper (small) handled the male voice better; "na, aar kichhu na" came out garbled, "na, nei" didn't.
    "s2_open": (BN_CAREGIVER, "-5%", "আমি ছেলে বলছি। মায়ের তিন দিন ধরে জ্বর, মায়ের বয়স সত্তর।",
                "ami chhele bolchhi. mayer teen din dhore jor, mayer boyos sottor",
                "I'm her son. Mother has had fever for three days, she is seventy"),
    "s2_age": (BN_CAREGIVER, "-5%", "সত্তর।", "sottor", "seventy"),
    "s2_no": (BN_CAREGIVER, "-5%", "না, নেই।", "na, nei", "no, none"),
    "s2_yes": (BN_CAREGIVER, "-5%", "হ্যাঁ, একদম ঠিক।", "hya, ekdom thik", "yes, exactly right"),
    "s3_gas": (SON, "-5%", "पापा को छाती में गैस हो रही है।", "papa ko chhati mein gas ho rahi hai",
               "Dad has gas in his chest"),
    "s3_sweat": (SON, "-5%", "हाँ, पसीना भी आ रहा है, बासठ साल के हैं।",
                 "haan pasina bhi aa raha hai, baasath saal ke hain", "yes, he's sweating too, he's sixty-two"),
}


async def _one(lid: str, force: bool) -> None:
    voice, rate, text, *_ = LINES[lid]
    wav = OUT / f"{lid}.wav"
    if wav.exists() and not force:
        return
    mp3 = OUT / f"{lid}.mp3"
    await edge_tts.Communicate(text, voice, rate=rate).save(str(mp3))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-af", "adelay=300,aresample=16000",
                    "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], check=True)
    mp3.unlink()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    async def run():
        for lid in LINES:
            await _one(lid, a.force)
    asyncio.run(run())
    meta = {lid: {"voice": v, "rate": r, "romanised": ro, "gloss": g, "engine": "edge-tts (Microsoft Edge neural TTS)"}
            for lid, (v, r, _t, ro, g) in LINES.items()}
    (OUT / "lines.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    print(f"[R] {len(LINES)} patient lines in {OUT}")


if __name__ == "__main__":
    main()
