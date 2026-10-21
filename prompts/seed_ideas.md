Seed idea generation (ScientistTwo §3.1). mode = initial (h0), expand (one more distinct idea), refine (variant of an overlapped idea) or
replace (unrelated idea after a discard).

Inputs: state/artifacts/limitations.json, transfer.md, existing ideas (to stay DISTINCT from),
the tool index (`registry.py index`) and compute limits (RTX 3050 ~5.5 GB fp16; Kaggle 16 GB).
Never read state/verdicts/blind_derivation.json — it is a frozen comparison, not a prompt.

mode=refine - input: the overlapped idea <parent> and the Novelty Checker's `overlap` text
(state/artifacts/novelty/<parent>.json). Write a NEW idea (new id) that keeps what was promising but
explicitly differs from the named prior art: `closest_prior` must name that prior art and state how the new
idea differs (a different mechanism step, not a re-wording or a bigger model). Set `parent` = the overlapped
idea's id and `revision` = parent's revision + 1; at most 2 revisions per lineage (a parent already at
revision 2 is never refined - write an unrelated idea instead). `state.py idea add ... --parent <parent>`.
mode=replace - after a `discard`: write an idea UNRELATED to the discarded one (different borrowed
mechanism / different limitation), `parent` = null, `revision` = 0. Do not reuse the discarded mechanism.
Every candidate written (any mode) costs one `state.py budget seed_generations --inc 1`; on exit 3 stop
generating (see docs/stages/3.1-seeds.md).

Write state/artifacts/ideas/<id>.json (schema schemas/artifacts/idea.json):
- Each component names the limitation (L#) it addresses and the config flag that switches it off.
- Prefer a mechanism transferred from a different field (source_inspiration + mapping + condition);
  in-domain inspiration only with a non-trivial difference from the closest prior.
- falsifiable_predictions: what the mechanism implies beyond "the metric goes up" — e.g. the gain
  concentrates in high-epistasis families; disappears when the coupling input is shuffled.
  Each with a kill_condition. These become ablations later.
- training_level_changes MUST be empty unless intrinsic to the mechanism. Do not propose
  compute-scaling knobs (wider model, more epochs, ensembles) — ScientistTwo deliberately excludes them.
- Must be implementable on the hardware; otherwise state the smallest faithful variant.
Register each literature claim (`state.py claim add`), then `state.py idea add --id <id> --origin seed
--statement "<statement>"`, validate the JSON. Next step: novelty.
