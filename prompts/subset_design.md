---
call: Subset Designer (PIPELINE.md 3.2 [MOD]) - once at Stage 0
schema: schemas/verdicts/subset_design.json
---
Design the subset the Subset Critic will judge ideas on, or refuse (no_subset).
Inputs: dataset statistics, metric, the paper's evaluation protocol, baseline seed
variance on candidate subsets (run them before deciding).

## Already decided
- Decisive question: can the subset distinguish a plausible improvement from seed noise?
  If expected effect < subset-level variance, it prunes good ideas on noise - silently
  and irreversibly. no_subset is legitimate and expected on small datasets.
- Subsets respect the leakage grouping (whole MMseqs2 clusters / families), never random rows.
- "Plausible improvement" size: the smallest gain the field would publish, taken as the gap between the target paper and its strongest cited baseline.
- Required separation: subset std (3 seeds) <= half that gain.
- Subset composition: stratified by family / identity to the training set, so OOD behaviour is visible early.
