"""[K] K6: end-to-end escalation on the phone line, per speech model: R's emergency frames spoken by espeak-ng,
sent through the 8 kHz mu-law line, transcribed, then R's rules (no LLM). Counts how many still escalate.

espeak is a robotic voice, so this is a stress test, not a realistic one (real speech: eval/voice/critical_words.py).
Run inside the container (needs espeak-ng and the models):
    python -m eval.voice.phone_escalation --model base|ft [--lang hi|bn] [--limit N]
Writes outputs/phone_escalation/<model>-<lang>/{results.jsonl, summary.json}.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORDS = ROOT / "data" / "asr_critical_words_v1.jsonl"


def espeak_pcm16k(text: str, lang: str) -> bytes:
    wav = subprocess.run(["espeak-ng", "-v", lang, "-s", "150", "--stdout", text], check=True,
                         capture_output=True).stdout
    return subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                          input=wav, check=True, capture_output=True).stdout


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=["base", "ft"], required=True)
    ap.add_argument("--lang", choices=["hi", "bn"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.model == "base":  # whisper_model() falls back to WHISPER_MODEL when the per-language variable is empty
        os.environ["WHISPER_MODEL_HI"] = os.environ["WHISPER_MODEL_BN"] = ""
    from agent import rules
    from agent.text import has_indic
    from voice.phone import pcm16k_to_ulaw8k, ulaw8k_to_pcm16k
    from voice.stt import stt

    items = []
    for line in WORDS.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        want = {c for c in r["codes"] if c.startswith("E")}
        if r["priority"] != "emergency" or not want:
            continue
        for f in r["frames"]:
            lang = "bn" if any(0x0980 <= ord(c) <= 0x09FF for c in f["text"]) else "hi"
            if has_indic(f["text"]) and (not a.lang or a.lang == lang):
                items.append((r["id"], lang, f["text"], want))
    items = items[: a.limit] if a.limit else items
    out = ROOT / "outputs" / "phone_escalation" / f"{a.model}-{a.lang or 'all'}"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    with open(out / "results.jsonl", "w", encoding="utf-8") as fh:
        for rid, lang, text, want in items:
            pcm = ulaw8k_to_pcm16k(pcm16k_to_ulaw8k(espeak_pcm16k(text, lang)))
            res = stt(pcm, lang, [], "")
            present, _ = rules.signs(res["text"])
            fired = {c for c, _ in rules.evaluate(rules.Ctx(signs=present, age=65))}
            ref_present, _ = rules.signs(text)
            ref_fired = {c for c, _ in rules.evaluate(rules.Ctx(signs=ref_present, age=65))}
            row = {"id": rid, "lang": lang, "said": text, "heard": res["text"], "engine": res["engine"],
                   "confidence": res.get("confidence"), "text_escalates": bool(ref_fired & want),
                   "escalates": bool(fired & want), "low_conf": (res.get("confidence") or 0) < 0.35}  # agent/core.py re-ask threshold
            rows.append(row)
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    # Only frames whose own text escalates are a fair test of the speech model.
    fair = [x for x in rows if x["text_escalates"]]
    summ = {"model": a.model, "engine": rows[0]["engine"] if rows else None, "frames": len(rows),
            "frames_whose_text_escalates": len(fair),
            "escalates_after_speech": sum(x["escalates"] for x in fair),
            "missed_but_low_confidence": sum((not x["escalates"]) and x["low_conf"] for x in fair),
            "missed_confidently": sum((not x["escalates"]) and not x["low_conf"] for x in fair),
            "time": time.strftime("%Y-%m-%dT%H:%M")}
    (out / "summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summ, ensure_ascii=False))


if __name__ == "__main__":
    main()
