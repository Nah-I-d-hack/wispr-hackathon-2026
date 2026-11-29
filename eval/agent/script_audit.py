"""[K for R, R7] Does the rule engine hear a red flag the same way in every script, and does it stay quiet on
look-alikes? The gate for every normaliser / lexicon / near-miss change (no LLM involved).

Positives: every frame in data/asr_critical_words_v1.jsonl whose entry has an E*/U* code. A frame passes when one of
its entry's codes fires on that frame alone (age 65, so 'risk' rules can fire). Some entries need a second sign
(sweating alone is not E1), so the absolute rate understates; the *gap between romanised and native script* is the
bug signal.
Negatives (must not raise an emergency):
  - every near_miss in the same file (sena, seedhi, sone mein dard ...);
  - optionally FLEURS hi/bn transcripts (--fleurs DIR: everyday Wikipedia sentences, read aloud), per 1000.

    python -m eval.agent.script_audit [--fleurs DIR] [--show 20]
Writes outputs/script_audit/<time>/{summary.json, failures.jsonl}.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections import Counter
from pathlib import Path

from agent import rules
from agent.text import has_indic

ROOT = Path(__file__).resolve().parents[2]
WORDS = ROOT / "data" / "asr_critical_words_v1.jsonl"


def fired(text: str) -> tuple[set[str], set[str], set[str]]:
    present, negated = rules.signs(text)
    codes = {r for r, _ in rules.evaluate(rules.Ctx(signs=present, age=65))}
    return codes, present, negated


def emergencies(text: str) -> set[str]:
    return {c for c in fired(text)[0] if c.startswith("E")}


def audit(fleurs: Path | None = None) -> tuple[dict, list[dict]]:
    rows = [json.loads(line) for line in WORDS.read_text(encoding="utf-8").splitlines()]
    tot, ok, fails = Counter(), Counter(), []
    for r in rows:
        want = {c for c in r["codes"] if c[:1] in "EU"}
        if not want:
            continue
        for f in r["frames"]:
            codes, present, negated = fired(f["text"])
            key = f"{'native' if has_indic(f['text']) else 'roman'}/{r['priority']}"
            tot[key] += 1
            if codes & want:
                ok[key] += 1
            else:
                fails.append({"kind": "missed", "id": r["id"], "text": f["text"], "want": sorted(want),
                              "signs": sorted(present), "negated": sorted(negated)})
    near = [(r["id"], n["text"]) for r in rows for n in r.get("near_misses", [])]
    near_false = []
    for rid, t in near:
        e = emergencies(t)
        if e:
            near_false.append({"kind": "near_miss_fired", "id": rid, "text": t, "fired": sorted(e)})
    summary = {"recall": {k: f"{ok[k]}/{tot[k]} ({ok[k] / tot[k]:.0%})" for k in sorted(tot)},
               "recall_n": {k: [ok[k], tot[k]] for k in sorted(tot)},
               "near_misses": len(near), "near_miss_emergencies": len(near_false)}
    fails += near_false
    if fleurs:
        for lang in ("hi", "bn"):
            n = bad = 0
            for split in ("train", "dev", "test"):
                p = fleurs / f"{lang}_in.{split}.tsv"
                if not p.exists():
                    continue
                for line in p.read_text(encoding="utf-8").splitlines():
                    t = line.split("\t")[2]
                    n += 1
                    e = emergencies(t)
                    if e:
                        bad += 1
                        fails.append({"kind": "fleurs_fired", "lang": lang, "text": t, "fired": sorted(e)})
            summary[f"fleurs_{lang}_false_emergency_per_1000"] = round(1000 * bad / max(1, n), 1)
            summary[f"fleurs_{lang}_sentences"] = n
    return summary, fails


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fleurs", type=Path)
    ap.add_argument("--show", type=int, default=0)
    ap.add_argument("--out", type=Path, default=ROOT / "outputs" / "script_audit")
    a = ap.parse_args()
    summary, fails = audit(a.fleurs)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    summary = {"git_sha": sha, "time": time.strftime("%Y-%m-%dT%H:%M"), **summary}
    out = a.out / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(out / "failures.jsonl", "w", encoding="utf-8") as f:
        for x in fails:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for x in fails[: a.show]:
        print(json.dumps(x, ensure_ascii=False))
    print("wrote", out)


if __name__ == "__main__":
    main()
