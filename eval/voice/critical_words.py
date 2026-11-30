"""[K] K6: critical-word recall on real speech, the gate for the speech fine-tune (#101).

For every clip we find which of R's critical words (data/asr_critical_words_v1.jsonl, native-script forms) are in the
reference transcript and which are in the engine's transcript. Matching is on whole words after normalisation, so
the test is acoustic: "did the word that was spoken come out", whatever the sentence is about.

    recall      critical words in the reference that the engine also wrote
    false_hits  critical words the engine wrote that were not spoken (per 100 clips). A false 'seene mein dard'
                escalates a patient who is fine; the fine-tune must not raise this.

Usage (FLEURS hi/bn: CC BY 4.0, read speech, no login needed):
    python -m eval.voice.critical_words --fleurs DIR --lang hi --split test --config plain
    python -m eval.voice.critical_words --fleurs DIR --lang hi --split test --config critical
Writes outputs/critical_words/<lang>-<split>-<config>-<engine>/{results.jsonl, summary.json}.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
import unicodedata
from pathlib import Path

from eval.voice.metrics import cer, normalise, wer

ROOT = Path(__file__).resolve().parents[2]
WORDS = ROOT / "data" / "asr_critical_words_v1.jsonl"
NUKTA = "़"


def norm(text: str) -> str:
    """metrics.normalise plus nukta removal (ज़हर = जहर) and Bengali/Devanagari danda handling."""
    return normalise(unicodedata.normalize("NFD", text or "").replace(NUKTA, "")).replace("।", " ")


def load_terms(lang: str, path: Path = WORDS) -> dict[str, list[str]]:
    """{critical id: [normalised native-script forms]} for one language."""
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        forms = sorted({norm(t) for t in r["native"].get(lang, []) if norm(t)})
        if forms:
            out[r["id"]] = forms
    return out


def found(text: str, terms: dict[str, list[str]]) -> set[str]:
    t = f" {norm(text)} "
    return {rid for rid, forms in terms.items() if any(f" {f} " in t for f in forms)}


def score(ref: str, hyp: str, terms: dict[str, list[str]]) -> dict:
    r, h = found(ref, terms), found(hyp, terms)
    return {"ref_ids": sorted(r), "hyp_ids": sorted(h), "hit": sorted(r & h), "missed": sorted(r - h),
            "false": sorted(h - r)}


def summarise(rows: list[dict]) -> dict:
    n_ref = sum(len(x["ref_ids"]) for x in rows)
    n_hit = sum(len(x["hit"]) for x in rows)
    n_false = sum(len(x["false"]) for x in rows)
    with_word = [x for x in rows if x["ref_ids"]]
    return {"clips": len(rows), "clips_with_critical_word": len(with_word), "critical_words_spoken": n_ref,
            "recall": round(n_hit / n_ref, 3) if n_ref else None,
            "false_hits": n_false, "false_hits_per_100_clips": round(100 * n_false / max(1, len(rows)), 2),
            "wer": round(sum(x["wer"] for x in rows) / max(1, len(rows)), 3),
            "cer": round(sum(x["cer"] for x in rows) / max(1, len(rows)), 3)}


def fleurs_items(root: Path, lang: str, split: str, only_critical: bool, terms, limit: int | None, negatives: int):
    """FLEURS layout: <root>/<lang>_in.<split>.tsv and <root>/audio/<lang>_in_audio_<split>/<split>/<file>.wav.
    Keeps every clip with a critical word plus the first `negatives` clips without one (for false hits)."""
    tsv = root / f"{lang}_in.{split}.tsv"
    adir = root / "audio" / f"{lang}_in_audio_{split}" / split
    pos, neg = [], []
    for line in tsv.read_text(encoding="utf-8").splitlines():
        p = line.split("\t")
        wav = adir / p[1]
        if not wav.exists():
            continue
        item = {"id": f"fleurs-{lang}-{split}-{p[1][:-4]}", "wav": wav, "ref": p[2]}
        (pos if found(p[2], terms) else neg).append(item)
    items = pos + ([] if only_critical else neg[:negatives])
    return items[:limit] if limit else items


def pcm16k(wav: Path) -> bytes:
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                          check=True, capture_output=True).stdout


def prompt_for(config: str, lang: str, terms: dict[str, list[str]]) -> list[str]:
    """plain: no hints. critical: every native critical form as Whisper hints (what a static vocabulary would do)."""
    if config == "plain":
        return []
    if config == "critical":
        return [f for forms in terms.values() for f in forms]
    raise SystemExit(f"unknown config {config}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fleurs", type=Path, required=True)
    ap.add_argument("--lang", choices=["hi", "bn"], required=True)
    ap.add_argument("--split", default="test")
    ap.add_argument("--config", default="plain", choices=["plain", "critical"])
    ap.add_argument("--negatives", type=int, default=60, help="clips with no critical word, for false hits")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--phone", action="store_true", help="pass audio through the 8 kHz mu-law phone line first")
    ap.add_argument("--out", type=Path, default=ROOT / "outputs" / "critical_words")
    a = ap.parse_args()

    from voice.phone import pcm16k_to_ulaw8k, ulaw8k_to_pcm16k
    from voice.stt import engine_name, stt, whisper_model
    terms = load_terms(a.lang)
    items = fleurs_items(a.fleurs, a.lang, a.split, False, terms, a.limit, a.negatives)
    hints = prompt_for(a.config, a.lang, terms)
    eng = os.environ.get("STT_ENGINE") or engine_name()
    tag = f"{a.lang}-{a.split}-{a.config}{'-phone' if a.phone else ''}-{eng}-{Path(whisper_model(a.lang)).name}"
    out = a.out / tag
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for i, it in enumerate(items):
            pcm = pcm16k(it["wav"])
            if a.phone:
                pcm = ulaw8k_to_pcm16k(pcm16k_to_ulaw8k(pcm))
            res = stt(pcm, a.lang, hints, "")
            row = {"id": it["id"], "ref": it["ref"], "hyp": res["text"], "engine": res["engine"],
                   "latency_ms": res["latency_ms"], "wer": wer(it["ref"], res["text"]),
                   "cer": cer(it["ref"], res["text"]), **score(it["ref"], res["text"], terms)}
            rows.append(row)
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if i % 20 == 0:
                print(i, len(items), json.dumps(summarise(rows)), flush=True)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    summary = {"inputs": {"dataset": "google/fleurs (CC BY 4.0)", "lang": a.lang, "split": a.split,
                          "config": a.config, "phone_line": a.phone, "hints": len(hints), "words": str(WORDS.relative_to(ROOT)),
                          "negatives": a.negatives},
               "engine": rows[0]["engine"] if rows else eng, "git_sha": sha, "time": time.strftime("%Y-%m-%dT%H:%M"),
               **summarise(rows)}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
