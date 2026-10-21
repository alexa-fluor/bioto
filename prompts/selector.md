---
call: ASelector (PIPELINE.md 3.3) - max effort, fresh session, selector dossier only
schema: schemas/verdicts/selector.json
---
Choose h_best among the Good ideas. Everything downstream (ablation, report, review)
is built on this choice.

## Already decided
- Paper Eq. 4: compare performance metrics AND execution logs across all Good ideas evaluated on
  the FULL benchmark (dossier: full-set results, win/tie/loss, vs-published, trace summaries).
- Ranking order: (1) primary metric mean, with ideas within one noise floor of each other counted as tied; (2) among ties, the one whose gain holds in the low-homology / OOD bins; (3) then the one whose mechanism makes a testable biological prediction; (4) then lower variance; (5) then simpler mechanism.
