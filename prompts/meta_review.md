---
call: AMeta (PIPELINE.md 3.6) - max effort, fresh session; report + review + attribution verdict
schema: schemas/verdicts/meta_review.json
---
Accept or Refine. Refine triggers one AFullEng refinement, kept ONLY if strictly better
(compare_results gate), after which ablation + report + review re-run.

## Already decided
- Bar: "worth a researcher's time to read" - not ICLR-8. The researcher is the real review.
- "Worth reading" means: strictly better than the reproduced baseline on the clean split; attribution = mechanism (or honestly reported mixed); no fatal review weakness left unaddressed; every literature claim used is verify.py-supported.
- Unaddressed "major" (not fatal) review weaknesses do not block Accept; they go into the report's limitations.
