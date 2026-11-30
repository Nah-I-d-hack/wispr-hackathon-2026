# [K] Speech-to-text measurements

## K6: speech model for Hindi and Bengali calls (29 Nov)

**Question:** the phone-call screen and `/ws/phone` run Whisper on our server (no key). Does multilingual
whisper-small hear Hindi and Bengali well enough, and does a fine-tuned model hear R's critical words
(`data/asr_critical_words_v1.jsonl`) better, without inventing them?

**Test set:** FLEURS test (`google/fleurs`, CC BY 4.0, real read speech, many speakers): every clip whose reference
contains a critical word (whole word, native script) plus 60 clips that contain none (to count false hits).
Hindi 70 clips (10 critical words spoken), Bengali 77 clips (17). Neither fine-tune saw FLEURS test.
`--phone` passes the audio through the 8 kHz μ-law line that real calls use. Code: `eval/voice/critical_words.py`.
Results: `eval/voice/results/critical_words_2026-11-29/`.

**Models** (both fine-tunes of openai/whisper-small, Apache 2.0, ungated, converted to CTranslate2 int8 by
`deploy/convert_models.py` at a pinned revision):
- `vasista22/whisper-hindi-small` (Speech Lab, IIT Madras): trained on GramVaani (phone-line rural speech), ULCA,
  Shrutilipi and FLEURS train+dev.
- `anuragshas/whisper-small-bn`: trained on Common Voice 11 Bengali.

| lang | model | prompt | WER | CER | critical words heard | false critical words |
|---|---|---|---|---|---|---|
| hi | whisper-small | none | 78% | 44% | 1/10 | 1 |
| hi | whisper-small | critical words | 68% | 34% | 3/10 | 2 |
| hi | **hindi-small** | **none** | **14%** | **7%** | **9/10** | **0** |
| hi | hindi-small | critical words | 14% | 7% | 9/10 | 1 |
| hi | hindi-small, phone line | critical words | 21% | 12% | 9/10 | 4 |
| bn | whisper-small | none | 104% | 111% | 0/17 | 0 |
| bn | **small-bn** | **none** | **52%** | **30%** | **4/17** | **0** |
| bn | small-bn | critical words | 55% | 32% | 3/17 | 2 |
| bn | small-bn, phone line | critical words | 58% | 33% | 3/17 | 1 |

Latency on this laptop (CPU, int8, 10–15 s clips): p50 2.2 s hi, 3.2 s bn, about the same as whisper-small.

**What we changed**
1. Hindi and Bengali use the fine-tunes (`WHISPER_MODEL_HI`, `WHISPER_MODEL_BN`; baked into the Docker image).
   English stays on whisper-small.
2. No prompt for the fine-tunes. A prompt full of critical words gave the same recall and more false hits; on one
   phone-line clip it looped "दौरा दौरा दौरा …" and produced three false red-flag words. `WHISPER_FT_HINTS=1` turns
   prompts back on.
3. The output cap was too tight. 18 tokens per second of audio cut 31 of 70 Hindi transcripts short (Devanagari and
   Bengali take more tokens than English). It is now 40 per second, kept inside Whisper's 448-token window.

**Limits, honestly**
- 10 and 17 critical words are small samples. FLEURS is read Wikipedia text by adults, not older patients
  describing symptoms on a phone. The real test is our own recordings (R's #90 task 4).
- Bengali is still weak: 52% WER, and it missed "bhaari/dabav" (6) and "tension/chinta" (5).
- This is an adopted open fine-tune, not our own training run. Our own critical-word fine-tune (#101) needs real
  older-voice recordings to be measured against, so it moves after Round 2.

### K6 follow-up (30 Nov): end-to-end phone check, padding, confidence calibration

**Stress test** (`eval/voice/phone_escalation.py`, run in the container): R's 108 native-script emergency frames,
spoken by espeak-ng (robotic), through the 8 kHz μ-law line, transcribed, then R's rules with no LLM. 83 frames
escalate from their own text; this counts how many still do after speech.

| model | escalated | missed, low confidence (agent re-asks) | missed, confident |
|---|---|---|---|
| whisper-small (old default) | 0 | 41 | 42 |
| fine-tunes, raw confidence | 9 | 0 | 74 |
| **fine-tunes, calibrated confidence** | **9** | **71** | **3** |

espeak is far harder to recognise than people. Real speech is the FLEURS table above. What the stress test
found is that the fine-tunes are **overconfident**: garbled output still scored 0.6–0.9, so the agent's re-ask
(`stt_confidence < 0.35`) never fired.

**Calibration** (`voice/stt.calibrate`): each fine-tune's raw score is mapped so that a measured cut-off lands on
0.35. Measured on the phone line:
- **Hindi, cut-off 0.82:** flags 35/35 garbled robot-voice misses, 0/105 good FLEURS turns, and 3/7 bad ones.
- **Bengali, cut-off 0.88:** flags 36/39 garbled misses and 0/52 good turns. On real speech, though, right and
  wrong Bengali transcripts score the same (0.94–0.96), so real Bengali errors can't be flagged. That is a known
  limit; the read-back is still the safety net there.

**Padding:** turns now get 0.25 s of silence on each side. The endpointer cuts turns exactly at speech onset, and
the Hindi fine-tune then stopped after two words ('सीने में' for 'सीने में बहुत दर्द है और साँस नहीं आ रही').

**Six simulated calls (main + #113 + this):**
- 'सीने में बहुत दर्द है और साँस नहीं आ रही' escalates (the old model did too).
- 'दादाजी बेहोश हो गए हैं' escalates (the old model only asked).
- The Bengali snake bite is misheard and gets 'please repeat'.
- The self-harm phrase was misheard as '…छाती हूँ' and got a duration question.
- The Bengali chest-pain phrase was misheard ('ঘাম' as 'রাম') and got a duration question.
