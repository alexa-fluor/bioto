Assemble a ~3 page technical report in markdown at reports/report_v<N>.md from the files
listed at the end. You are an assembler, not an author: add no claims, interpretations
or adjectives that are not in the inputs.

Every table is rendered BY CODE: write reports/render_tables.py that reads results.json /
compare_results.py outputs and emits markdown; paste its output. Never type a number.

Sections, in order (PIPELINE.md 11):
1. The idea - mechanism, stated precisely
2. Baseline reproduction - ours vs published, gap, adjudicator's explanation
3. Main results - all metrics, all splits, mean ± std across seeds
4. Ablation table - each component added/removed one at a time
5. Attribution verdict - verbatim from state/verdicts/ablation_*.json
6. Failure log - every idea tried and rejected: id, one line, verdict, reason, trace path
7. Reproduction - exact command, entry script, checkpoint, seeds
8. Claims and evidence - each literature claim used, DOI, verify.py status
