# Claim-judge calibration

`verify.py` refuses the Codex judge without `state/judge_calibration.json`. That file comes from
a run of the judge over 375 expert-labelled SciFact pairs (Wadden et al. 2020, CC BY-NC 2.0).

```bash
python scripts/build_calibration.py          # builds the pair set from SciFact (needs HF access)
python scripts/calibrate.py run --judge codex   # judges every pair -> state/judge_calibration.json
```

| Share | Label | Why |
|---|---|---|
| 150 | `supported` | recall |
| 150 | `not_addressed`: 100 hard same-abstract negatives, 50 NEI | the observed failure, "real paper, fabricated claim": same topic, plausible claim the span does not make |
| 75 | `contradicted` | contradiction signal |

Each pair is (verbatim premise span, claim, gold label), the same input the judge sees in
production. Errors can be read by kind.

## What the numbers mean (2026-10-10)

| Measure | Value |
|---|---|
| Supported precision | 1.00 (55/55) |
| Wilson 95% lower bound | 0.935 |
| Supported recall | 0.367 |

Precision on `supported` is the number that matters: a false `supported` admits a fabricated
premise. Recall is low by design. Most misses are SciFact supports that need inference beyond
the quoted sentence, which the judge rejects. The old NLI classifier's recall ceiling was 0.44
(0.38 at precision 0.98). If this loses too many usable claims, the remedy is a "supported with
inference" label, decided after the first run, not a looser threshold.

## When to re-calibrate

After ANY change to `prompts/judge_claim.md`: `verify.py` compares its sha256 with the one
recorded at calibration and warns on a mismatch. Also re-run when the Codex model changes.
