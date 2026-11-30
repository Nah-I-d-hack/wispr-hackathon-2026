"""[K] K6: convert the open Hindi and Bengali Whisper fine-tunes to CTranslate2 int8 for faster-whisper.

Runs in the Dockerfile's build stage (needs torch + transformers + ctranslate2, which the final image does not ship).
    python deploy/convert_models.py OUT_DIR
Each model lands in OUT_DIR/<name>/ with a manifest.json (source, revision, licence, what it was trained on).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Pinned revisions. Both are fine-tunes of openai/whisper-small (MIT), ungated on Hugging Face.
MODELS = {
    "whisper-hindi-small": {
        "repo": "vasista22/whisper-hindi-small", "revision": "fb4a24afc20c42906deed31c3689e4be31da41fe",
        "license": "apache-2.0", "by": "Speech Lab, IIT Madras",
        "trained_on": "GramVaani, ULCA, Shrutilipi, FLEURS hi train+dev (FLEURS test is held out: our eval set)"},
    "whisper-small-bn": {
        "repo": "anuragshas/whisper-small-bn", "revision": "8655c396f51b755960029f2f3a9ac1eddfdc9546",
        "license": "apache-2.0", "by": "Anurag Singh (Whisper fine-tuning sprint)",
        "trained_on": "Common Voice 11 bn (FLEURS bn is not in it: our eval set)"},
}


def convert(name: str, spec: dict, out: Path) -> None:
    from ctranslate2.converters import TransformersConverter
    from transformers import WhisperTokenizerFast
    dest = out / name
    TransformersConverter(spec["repo"], copy_files=["preprocessor_config.json"], revision=spec["revision"]) \
        .convert(str(dest), quantization="int8", force=True)
    # The repos ship only the slow tokenizer files; faster-whisper wants tokenizer.json.
    WhisperTokenizerFast.from_pretrained(spec["repo"], revision=spec["revision"]) \
        .backend_tokenizer.save(str(dest / "tokenizer.json"))
    (dest / "manifest.json").write_text(json.dumps({"name": name, **spec, "quantization": "int8"}, indent=2))
    print("converted", name, "->", dest)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "models")
    for n, s in MODELS.items():
        convert(n, s, out)
