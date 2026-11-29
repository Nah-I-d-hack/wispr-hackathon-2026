"""[K for R, R7] Native-script red flags and negation (#109): a word-final anusvara/chandrabindu is a nasal vowel,
not an 'n' (नहीं = nahi). Before the fix 'सांस नहीं आ रही' raised nothing and 'सीने में दर्द नहीं है' read as chest pain."""
import pytest

from agent import rules
from agent.text import light


@pytest.mark.parametrize("native,latin", [("नहीं", "nahii"), ("में", "me"), ("हैं", "hai"), ("साँस", "saans"),
                                          ("सांस", "saans"), ("आँख", "aankh"), ("साँप", "saanp")])
def test_final_nasal_dropped_medial_kept(native, latin):
    assert light(native) == latin


@pytest.mark.parametrize("text", ["सांस नहीं आ रही", "साँस नहीं आ रही", "सीने में दर्द है और सांस नहीं आ रही"])
def test_devanagari_cant_breathe_escalates(text):
    present, _ = rules.signs(text)
    assert "breath_severe" in present
    assert ("E3_breathing", "emergency") in rules.evaluate(rules.Ctx(signs=present))


def test_devanagari_negation():
    present, negated = rules.signs("सीने में दर्द नहीं है")
    assert "chest" in negated and "chest" not in present


def test_devanagari_no_answer():
    assert rules.yes_no("नहीं") == "no"
