"""[K] K6: scoring for the critical-word recall eval."""
from eval.voice.critical_words import found, load_terms, score, summarise


def test_terms_load_native_forms():
    hi = load_terms("hi")
    assert "seene_mein_dard" in hi and "सीने में दर्द" in hi["seene_mein_dard"]


def test_whole_word_and_nukta():
    terms = {"zeher": ["जहर"], "bish": ["বিষ"]}
    assert found("उसने ज़हर खा लिया", terms) == {"zeher"}       # nukta removed
    assert found("এই বিষয়ে কথা", terms) == set()              # বিষয় (subject) is not বিষ (poison)
    assert found("বিষ খেয়েছে।", terms) == {"bish"}


def test_score_and_summary():
    terms = {"a": ["बुखार"], "b": ["चक्कर"]}
    r1 = {**score("तेज़ बुखार है", "तेज बुखार है", terms), "wer": 0.0, "cer": 0.0}
    r2 = {**score("कुछ नहीं", "चक्कर नहीं", terms), "wer": 0.5, "cer": 0.3}
    assert r1["hit"] == ["a"] and r2["false"] == ["b"]
    s = summarise([r1, r2])
    assert s["recall"] == 1.0 and s["false_hits"] == 1 and s["false_hits_per_100_clips"] == 50.0


def test_per_language_whisper_model(monkeypatch):
    from voice.stt import whisper_model
    monkeypatch.delenv("WHISPER_MODEL", raising=False)
    monkeypatch.setenv("WHISPER_MODEL_HI", "/opt/models/whisper-hindi-small")
    monkeypatch.delenv("WHISPER_MODEL_BN", raising=False)
    assert whisper_model("hi") == "/opt/models/whisper-hindi-small"
    assert whisper_model("bn") == "small" and whisper_model("en") == "small"


def test_confidence_calibration():
    from voice.stt import calibrate
    assert calibrate(0.82, "/opt/models/whisper-hindi-small") == 0.35
    assert calibrate(0.70, "/opt/models/whisper-hindi-small") < 0.35      # garbled robot-voice turn: re-ask
    assert calibrate(0.93, "/opt/models/whisper-hindi-small") > 0.7       # typical good real turn
    assert calibrate(0.85, "/opt/models/whisper-small-bn") < 0.35
    assert calibrate(0.6, "small") == 0.6                                  # base model unchanged
