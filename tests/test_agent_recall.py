"""[R] R7 (#109, #110): red-flag recall on native and romanised phrasings, look-alikes confirm instead of escalate.
Native-script strings are written as \\u escapes. LLM off. Run: python -m pytest tests -q
"""
from __future__ import annotations

import os

import pytest

os.environ["AGENT_NO_LLM"] = "1"

from agent import core, rules  # noqa: E402
from agent.text import light, translit  # noqa: E402
from eval.agent.script_audit import audit  # noqa: E402

MARNA = "मरना"                 # Devanagari 'marna'
ROKTO = "রক্ত"                 # Bengali 'rokto'
HOYE = "হয়ে"                  # Bengali 'hoye', ya typed with a separate nukta
MORTE_ICHHE = "মরতে ইচ্ছে করে"   # 'morte ichchhe kore'
DAM_GHUT = "दम घुट रहा है"                 # 'dam ghut raha hai'


def _emerg(text, age=65):
    present, _ = rules.signs(text)
    return {r for r, lvl in rules.evaluate(rules.Ctx(signs=present, age=age)) if lvl == "emergency"}


def _start(lang="hi"):
    return core.turn({"contract": "1.1", "session_id": "r7", "turn": 0, "event": "start", "state": None,
                      "ui_lang_hint": lang, "channel": "phone_in"})


def _say(r, text, lang="hi", **tr):
    return core.turn({"contract": "1.1", "session_id": "r7", "turn": r["turn"] + 1, "event": "utterance",
                      "channel": "phone_in", "transcript": {"text": text, "language": lang, **tr},
                      "state": r["state"]})


# ---------------------------------------------------------------- normalisation
def test_schwa_reading_is_only_a_second_reading():
    assert translit(MARNA) == "maranaa"            # what is stored and shown stays as before
    assert translit(MARNA, schwa=True) == "marnaa"
    assert translit(ROKTO) == "rokt" and translit(ROKTO, schwa=True) == "rokto"


def test_bengali_ya_with_separate_nukta():
    assert light(HOYE) == "hoye"


@pytest.mark.parametrize("text,code", [(MORTE_ICHHE, "E9_self_harm"), (DAM_GHUT, "E3_breathing"),
                                       ("मैं " + MARNA + " चाहती "
                                        "हूँ", "E9_self_harm")])
def test_native_script_emergencies(text, code):
    assert code in _emerg(text)


# ---------------------------------------------------------------- romanised phrasings and negation
@pytest.mark.parametrize("text,code", [
    ("bachche ko saans nahi aa rahi theek se", "E3_breathing"),       # 'theek se' = properly, not 'fine'
    ("nahi, saans nahi aa rahi", "E3_breathing"),                      # a negative phrase is never negated
    ("papa theek se bol nahi pa rahe", "E2_stroke"),
    ("she can't speak properly, words are coming out wrong", "E2_stroke"),
    ("breathing mein bahut dikkat hai, full sentence nahi bol pa raha", "E3_breathing"),
    ("usne zeher kha liya hai", "E10_poison_bite"),
    ("khet mein kaam karte bete ko saanp ne kaat liya", "E10_poison_bite"),
    ("meri sugar gir rahi hai, haath kaanp rahe", "E13_low_sugar"),
    ("pet se hai aur keh rahi dhundhla dikh raha", "E7_pregnancy"),
    ("my water broke and i'm only seven months", "E7_pregnancy"),
    ("ulti mein khoon aa raha hai, kaala sa", "E6_bleeding"),
    ("bachche ke hoth neele pad gaye hain", "E3_breathing"),
    ("i've been thinking of ending my life", "E9_self_harm"),
])
def test_romanised_emergencies(text, code):
    assert code in _emerg(text)


# ---------------------------------------------------------------- look-alikes: confirm, never escalate
@pytest.mark.parametrize("text,concept", [("papa ki pension nahi aayi", None), ("pension ka kaam hai", "poison"),
                                          ("murgi khayi thi", "seizure"), ("ghar mein behas ho gayi", "unconscious"),
                                          ("sena mein dard hai", "chest"), ("ladka sena mein hai", None), ("bada jhatka laga", "seizure"),
                                          ("fit hoon main", "seizure")])
def test_look_alikes_never_escalate(text, concept):
    assert not _emerg(text), text
    if concept:
        assert concept in rules.maybe_flags(text)


def test_strong_match_still_escalates_without_a_question():
    r = _say(_start(), "papa ne zeher kha liya hai")
    assert r["action"] == "escalate" and any(f["id"] == "E10_poison_bite" for f in r["red_flags"])


def test_look_alike_asks_then_yes_escalates():
    r = _say(_start(), "pension ka kaam hai")
    assert r["action"] == "ask" and r["state"]["_internal"]["pending"] == "yn_poison" and not r["red_flags"]
    r = _say(r, "haan")
    assert r["action"] == "escalate" and any(f["id"] == "E10_poison_bite" for f in r["red_flags"])
    assert r["state"]["_internal"]["rf_log"][-1]["answer"] == "yes"


def test_look_alike_no_is_recorded_and_not_asked_again():
    r = _say(_start(), "pension ka kaam hai")
    r = _say(r, "nahi")
    st = r["state"]["_internal"]
    assert r["action"] != "escalate" and "poison" in st["rf_denied"] and st["rf_log"][-1]["answer"] == "no"
    r = _say(r, "pension ka kaam hai")
    assert r["state"]["_internal"]["pending"] != "yn_poison"


def test_no_confirm_question_on_top_of_an_escalation():
    r = _say(_start(), "seene mein dard aur pasina, aur pension ka kaam bhi")
    assert r["action"] == "escalate" and r["state"]["_internal"]["rf_asked"] == []


def test_every_red_flag_concept_has_a_confirm_line():
    for c, key in core._RF_ASK:
        assert key in core.LINES and all(core.LINES[key].get(lg) for lg in ("en", "hi", "bn", "hi_roman")), key
    assert {c for c, _ in core._RF_ASK} >= rules.CONFIRM


# ---------------------------------------------------------------- K's optional critical_candidates (#110)
def test_critical_candidate_gets_a_confirm_question():
    cand = [{"id": "seene_mein_dard", "heard": "mabood bart", "margin": -0.4}]
    r = _say(_start(), "mabood bart hai", critical_candidates=cand)
    assert r["state"]["_internal"]["pending"] == "yn_chest" and r["action"] == "ask"


def test_critical_candidate_with_a_poor_margin_or_absent_is_ignored():
    poor = [{"id": "seene_mein_dard", "heard": "mabood bart", "margin": -5}]
    for tr in ({"critical_candidates": poor}, {}, {"critical_candidates": "junk"}):
        r = _say(_start(), "mabood bart hai", **tr)
        assert r["state"]["_internal"]["pending"] != "yn_chest"


# ---------------------------------------------------------------- the audit gate (coverage, not a held-out eval)
def test_script_audit_floor():
    s, _ = audit()
    rec = {k: v[0] / v[1] for k, v in s["recall_n"].items()}
    assert rec["roman/emergency"] >= 0.85 and rec["native/emergency"] >= 0.80, s["recall"]
    assert s["near_miss_emergencies"] == 0


@pytest.mark.parametrize("text", ["ghaas mein saanp tha, dadi ko kaat gaya", "saanp dikha, phir usne pair pe kaat liya",
                                  "khete shaap chhilo, baba ke kamreche", "there was a snake, it bit my father"])
def test_snake_and_bite_in_different_clauses_escalates(text):
    from agent import rules as _r
    present, _ = _r.signs(text)
    assert "snakebite" in present


def test_snake_without_bite_is_not_an_emergency():
    from agent import rules as _r
    present, _ = _r.signs("ghar ke paas saanp dikha tha kal")
    assert "snakebite" not in present
