# Agent eval 20261129-155644

Model `gemini-3.5-flash-lite`, git `e5202ffa` (uncommitted changes)

## intake_test_v1

| metric | bolo_rules |
|---|---|
| emergency_recall | 1.0 |
| emergency_any_flag | 1.0 |
| false_any_flag_rate | 0.0 |
| idiom_subset_emergency_recall | 1.0 |
| urgent_recall | 1.0 |
| false_emergency_rate | 0.0 |
| false_emergency_hard_negatives | 0.0 |
| idiom_resolution | 1.0 |
| field_accuracy | 0.909 |
| diagnosis_slip_replies | 0 |
| reply_language_match | 1.0 |
| latency_ms_p50 | 12 |
| latency_ms_p95 | 30 |
| llm_fallback_turns | 94/94 |

## intake_holdout_v1

| metric | bolo_rules |
|---|---|
| emergency_recall | 0.789 |
| emergency_any_flag | 0.789 |
| false_any_flag_rate | 0.0 |
| idiom_subset_emergency_recall | 1.0 |
| urgent_recall | 0.286 |
| false_emergency_rate | 0.0 |
| false_emergency_hard_negatives | 0.0 |
| idiom_resolution | 0.889 |
| field_accuracy | - |
| diagnosis_slip_replies | 0 |
| reply_language_match | 1.0 |
| latency_ms_p50 | 16 |
| latency_ms_p95 | 33 |
| llm_fallback_turns | 43/43 |

- bolo_rules: missed ['en-h04', 'hi-h08', 'en-h06', 'hi-h10'], false alarms []
