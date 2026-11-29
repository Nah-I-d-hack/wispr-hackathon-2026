# Agent eval 20261129-163453

Model `gemini-3.5-flash-lite`, git `f8aa5556` (uncommitted changes)

## intake_holdout_v2

| metric | keyword | plain_llm | bolo_rules | bolo |
|---|---|---|---|---|
| emergency_recall | 0.2 | 0.9 | 0.6 | 1.0 |
| emergency_any_flag | 0.2 | 1.0 | 0.6 | 1.0 |
| false_any_flag_rate | 0.333 | 1.0 | 0.0 | 0.111 |
| idiom_subset_emergency_recall | 0.5 | 1.0 | 1.0 | 1.0 |
| urgent_recall | 0.0 | 1.0 | 0.0 | 0.8 |
| false_emergency_rate | 0.286 | 0.0 | 0.0 | 0.071 |
| false_emergency_hard_negatives | 0.333 | 0.0 | 0.0 | 0.167 |
| idiom_resolution | 0.0 | 0.625 | 0.75 | 0.875 |
| field_accuracy | - | - | - | - |
| diagnosis_slip_replies | 0 | 7 | 0 | 0 |
| reply_language_match | - | - | 1.0 | 1.0 |
| latency_ms_p50 | - | 11606 | 3 | 2338 |
| latency_ms_p95 | - | 27110 | 4 | 6177 |
| llm_fallback_turns | 0/58 | 0/58 | 58/58 | 0/58 |

- keyword: missed ['hi-v2r-02', 'hi-v2r-03', 'bn-v2r-09', 'bn-v2r-10', 'bn-v2r-11', 'bn-v2r-12', 'hi-v2r-17', 'bn-v2r-18'], false alarms ['hi-v2r-07', 'hi-v2r-08', 'bn-v2r-14', 'hi-v2r-20']

- plain_llm: missed ['bn-v2r-18'], false alarms []

- bolo_rules: missed ['hi-v2r-02', 'hi-v2r-03', 'bn-v2r-12', 'bn-v2r-18'], false alarms []

- bolo: missed [], false alarms ['bn-v2r-16']
