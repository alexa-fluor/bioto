Summarise one experiment run into a compact trace. Inputs (paths at the end): the run's
log.txt, its results.json, the compare_results.py output, and the idea statement.

Return JSON matching the provided schema. Rules:
- "metrics": copy the compare_results.py output verbatim. Do not compute, round or restate numbers.
- "what_changed": <=2 sentences, from the code diff / config, not from the idea's intent.
- "diagnostics": up to 5 concrete observations from the log a future idea could use
  ("val loss plateaus by epoch 3", "OOM at batch 64"). Observations only - no
  recommendations, no judgement of whether the idea is good.
- Be short. This file is read many times by an expensive model.
