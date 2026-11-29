# agent/: Bolo intake agent (R3)

*[R]* Speaks contract C1 1.1 (`contracts/INTAKE.md`; 1.0 clients still work). Transcript in; next utterance, intake state and red flags out.

```bash
python -m agent.server                      # POST /v1/turn, GET /v1/health on :9000 (stdlib only)
AGENT_URL=http://localhost:9000 uvicorn app.server:app   # K's app talks to it instead of the mock
python -m pytest tests/test_agent.py -q     # offline tests (LLM switched off)
python eval/agent/run.py                    # Bolo vs baselines on data/*.jsonl, writes eval/agent/results/
```

Needs `GEMINI_API_KEY` in `.env` for the understanding layer. Without it (or with `AGENT_NO_LLM=1`) the agent still
runs: rules, red flags, idiom questions and the question order all work offline; only field extraction and the
patient read-back get simpler.

## How a turn works

1. **Rules** (`rules.py`, no network): signs from a Hindi/Bengali/English lexicon with negation ("pasina nahi"),
   ages, durations and corrections ("do din nahi, ek hafte se"), the everyday phrases of `docs/SAFETY.md` section 4,
   and the red-flag rules of section 3. Native script is transliterated first (`text.py`).
2. **Gemini** (`llm.py`, `core.py`): turns the utterance into intake fields (with a fixed JSON schema) and extra
   signs, and writes the patient read-back. Its signs are only *added* to the rules' signs. If it fails or takes longer
   than `AGENT_LLM_TIMEOUT` (3 s), the turn completes on rules alone (`debug.fallback: true`).
3. **Policy** (`core.py`): a new red flag escalates at once (emergency: 112, self-harm: 14416, urgent: see a doctor
   today). Otherwise it asks the follow-up for any everyday phrase it heard, then the missing basics (complaint, since
   when, age, anything else, existing illness, medicines), then reads back and waits for a yes.
4. **Fixed lines** (`lines_src.json` -> `lines.json`): every question and escalation is pre-written. hi/bn are
   written romanised in `lines_src.json` and converted to native script by `python -m agent.build_lines`. The agent
   never improvises medical wording; LLM text that names a condition or medicine is dropped (`_BANNED`).

| setting | default | meaning |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | ~1 s per call in our test |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.1-flash-lite` | used on retry |
| `AGENT_LLM_TIMEOUT` / `AGENT_LLM_RETRIES` | `3.0` / `0` | live turn budget |
| `AGENT_NO_LLM` | unset | `1` = rules only |
| `AGENT_LLM_MIN_INTERVAL` | `0` | pacing for batch runs on a free-tier key (eval uses 4 s) |

## Contract 1.1 (phone-style calls)

- `channel: phone_in | phone_out`: phone greeting, no screen references, emergency numbers spoken digit by digit
  ("1 1 2"); emergencies set `escalation.transfer: true`. `phone_out` + `context.patient_first_name` greets by name.
- Every reply carries `expect.fillers` (3 short acknowledgements in the session language, none after an escalation
  or at the end) and `expect.stt_hints` (likely next words for the current question).
- Self-harm escalations: `call` = 14416, `calls` = [112].

## R4: phone calls and misheard speech

- **Phone (`phone_in` / `phone_out`)**: no line refers to a screen (tested over every line, all languages). An emergency
  on a phone call sets `transfer: true` and speaks the `*_transfer` line in full ("connecting you to emergency help
  now ... if the call drops, call 1 1 2"); web keeps the original "call 112 now" wording. Numbers are spelled digit
  by digit in both `text` and `text_roman`.
- **Values that don't parse** (all channels): an answer to "since when?" / "how old?" that gives no value gets one
  simpler re-ask with examples (`q_duration_retry`, `q_age_retry`; a bare number like "chaalis" is accepted). A second
  miss stores the words in `_internal.unclear` and moves on; the read-back then says what was not understood
  (`unclear_*`), and an answer at the read-back fills it and reads back again. Never on a red-flag turn.
- **Two misheard turns in a row** (empty transcript, or `stt_confidence` < 0.35 with nothing understood): switch to
  yes/no questions (`yn_*`) for the rest of the call. A "yes" adds the matching sign, so red-flag rules treat it like
  the spoken words; the tension question keeps its self-harm screen (`yn_I_tension`, yes -> 14416 then 112).
  Follow-ups without a yes/no form (ghabrahat, BP, sugar, jalan, garmi-thand) are skipped. Five misheard turns in a row end politely, keeping what was collected.
- **Reply language**: set by the first utterance, then changes only after two turns in a row in another language.
- **Possibly misheard red-flag word** (a word one letter from "seene", "saans", "khoon", "behosh"..., or a red-flag
  word only in `transcript.alternatives`): asked about directly ("Kya seene mein dard hai?").
- **Numbers and ages, rules only**: Hindi and Bengali number words 1-100 (romanised spellings, spelling variants and
  native script: "pachattar saal", "boyos sottor", "baasath saal ke") and English "seventy-five". A duration
  ("teen din se", "dui bochhor dhore") never fills the age, even as the answer to "how old?". Everyday words whose
  fuzzy skeleton lands on a sign word ("dhore" ~ diarrhoea, "ghoomta" ~ Bengali "ghamte" = sweating, "chinta" ~
  chest) are never fuzzy-matched (`_NOT_FUZZY` in `rules.py`); tests in `tests/test_agent_numbers.py`.
- **Spoken correction of "since when"** ("nahi, teen din se" at the read-back, or any "no, ..." turn with a new
  duration): updates `symptoms[0].duration` and marks it `corrected` (the card), swaps the duration words inside the
  complaint the card and read-back quote ("maa ko teen din se chakkar..."; native script too), notes "corrected by the
  caller; first said 2 days" in the clinician summary, and reads back again. It wins over the model's fields; the
  read-back after a correction is built from the corrected words. The transcript log keeps the verbatim original.
- `python -m agent.build_lines --changed` converts only new or edited lines and keeps the reviewed ones as they are.

## R7: red-flag recall in every script, look-alikes confirm instead of escalate (#109, #110)

- **Two readings of native script** (`text.py`, `translit(s, schwa=True)`): the second drops a medial inherent
  vowel in the usual vowel-consonant-_-consonant-vowel position ("maranaa" -> "marnaa", Bengali "morote" -> "morte")
  and keeps the Bengali final "o" after a conjunct ("rokt" -> "rokto"). It is used **only for lexicon matching**;
  what is stored, shown and read back is unchanged. Bengali ya/dda typed with a separate nukta now read as y/r
  ("hoye", "pore"), Bengali a reads "o" ("obosh").
- **Short words** (skeleton of 3 or fewer) match their spelling up to vowel length and chchh/chh ("khuun" = "khoon",
  "ichchhe" = "ichhe"); "mein/me/main" are one word for matching.
- **Vowels count**: a skeleton match whose vowels differ (sonstha ~ susti, baaki ~ buke, poshan ~ poison) no longer
  matches. This is what cut the FLEURS false emergencies.
- **Negation**: a phrase that is negative itself ("saans nahi aa", "bol nahi pa", "full sentence nahi") is never
  negated, and "theek se" / "thik moto" (properly) is not a negation.
- **Strong vs weak**: an exact or skeleton match of a red-flag phrase escalates at once, as before. A *weak* match
  never escalates: a look-alike word (`_LOOKALIKE`: pension ~ poison, murgi ~ mirgi, behas ~ behosh, sena/sone ~
  seena next to a pain word), a one-word pattern with an everyday meaning (`_AMBIGUOUS`: bish, fit, jhatka, neel,
  zeher, saanp), a word one letter off a red-flag word, or a red-flag word only in `transcript.alternatives`.
  It gets **one direct yes/no question** (`core._RF_ASK`; every concept in `rules.CONFIRM` has one, lines `yn_*`),
  at most one per turn, never on a turn that escalates, each question once per call. "Yes" adds the signs
  (`_RF_YES`) and the rules decide; "no" goes to `_internal.rf_denied`. Every question and its answer is logged in
  `_internal.rf_log` (turn, concept, question, heard, answer) so false confirms can be measured on real calls.
- **K's acoustic candidates (optional, no contract change)**: `transcript.critical_candidates` (or a top-level
  `critical_candidates`) = `[{id, heard, margin}]`, `id` from `data/asr_critical_words_v1.jsonl`. A candidate whose
  `margin` is not below `-AGENT_CRITICAL_MARGIN` (default 1.0; no margin = supported) is treated like a weak match:
  a confirm question for its red-flag concept, never an escalation. Absent or malformed: ignored.
- Rule changes (all within SAFETY.md section 3): E7 also on pregnancy with blurred vision, severe headache or high
  fever, on the waters breaking ("water broke", "jol bhenge") and on a baby not moving; E13 on "sugar gir gayi" with
  shaking, sweating, confusion or drowsiness; E8 on an unconscious child; E11 on head injury with lethargy; U2 on
  "vomits everything". The lexicon additions are in `_LEX_R7`.
- Gate: `python -m eval.agent.script_audit --fleurs DIR` (numbers in `eval/agent/RESULTS.md`); tests in
  `tests/test_agent_recall.py`.

