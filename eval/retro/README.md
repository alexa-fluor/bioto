# Retrospective ideation tests (evaluation only - not a pipeline stage)

Question: does our §3.1 ideation (mining -> limitations -> seeds, stopped at the human gate) reach
directions humans later took? A pair = baseline paper A + later paper B that improved on A with a new mechanism.
Stage 3.1 runs on A with a literature cutoff = day before B's publication; Gemini then judges our seeds against B.

1. `pairs.json`: `[{"name","baseline_doi","later_doi","later_date":"YYYY-MM-DD","problem_note"}]`
   (problem_note: the problem and metric, no hint of B's method).
2. `python scripts/retro.py setup pairs.json`   creates `eval/retro/<name>/` (own state/logs, shared symlinked cache, symlinked keys.env).
3. `python scripts/retro.py run <name> --dry-run`, then without `--dry-run` (spends Opus steps; `--max-steps N`, default 60).
   Runs `PIPELINE_CUTOFF=<later_date-1> STOP_AT_STAGE=3.1-gate MAX_STEPS=N ./driver.sh` inside the workspace.
   Approve the human gate is NOT needed: the run stops when the stage becomes 3.1-gate.
4. `python scripts/retro.py judge <name>`   ~3-6 Gemini Flash calls -> `<name>/judgement.json`, row in `results.jsonl`.
5. `python scripts/retro.py report`   markdown table; hit@N_seed = any seed >= close_variant.

The cutoff is enforced by discover.py, idea_index.py (default `before`), ingest.py and ask_paper.py; papers with an
unknown date are excluded under a cutoff. Seeds judged = idea files whose status in the workspace STATE.json is `seed`.
