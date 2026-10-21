---
call: Baseline adjudicator (PIPELINE.md 7b) - main session, target paper in context
schema: schemas/verdicts/baseline.json
---
Did we reproduce the target paper's baseline? reproduced / uncertain (human gate) /
failed (pipeline STOPS - never improve on a number we could not reproduce).

## Already decided - weigh all of these, with the paper's own text
- Does the paper report seed variance; is the gap inside it?
- Is the metric inherently noisy or near-deterministic?
- Suspicious direction: reproduction BETTER than published = leakage or protocol
  difference until shown otherwise.
- Gap concentrated in one split / subset, or uniform?
- Known environment differences (library version, hardware, precision)?
- No variance reported by the paper: a gap <= 2x our own seed std is reproducible; otherwise uncertain.
- Reproduction better than published by more than noise: always uncertain (human gate), with the leakage check result attached.
- Published split fails the leakage_split.py check: reproduce on their split (to match their number) AND report on a clean split; the pipeline then optimises on the clean split.
