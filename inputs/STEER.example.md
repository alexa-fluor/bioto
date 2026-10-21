# Research problem (template — replace everything)

This file is the one place you tell the pipeline what you actually want, in your own words.
It is read by the limitation extractor and the idea generator, so write it as you would brief
a new student: the goal, the constraints, and what you believe the opening is.

The example below is the real steer from the run this pipeline was first built for, kept as a
shape to copy. Structure matters more than length — one page is plenty.

---

## The goal

`<Method X>` (`inputs/<X>.pdf`) is a strong predictor for `<the easy case>`. By its own account
it is trained only on `<the restriction>` — `<what it never sees>`.

**We want the `<harder case>` counterpart: a state-of-the-art model for `<the target task>`.**
Architecture and training data are open choices. The brief is the best possible model, not the
most `<X>`-like one — `<X>` is the thing to transfer from, not a template to copy.

## Why this benchmark

`<Benchmark>` is `<why it is the only/best standard choice>`. State plainly what it does **not**
measure: `<the gap between the benchmark and the real question>` — hence the secondary,
reported-only generalization test in `config/problem.json`, which is never optimised against.

If no large standard benchmark exists for the real question, say so here. An honest mismatch
stated up front becomes a limitation in the report; an unstated one becomes a reviewer's fatal
weakness.

## The opening worth exploiting

`<The methodological weakness you believe is real>` — e.g. the standard split is
complex-disjoint but not homology-disjoint, so published scores are inflated. Every result is
therefore reported on both `<the standard split>` (for comparability) and `<the clean split>`
(what we optimise). A gain that exists only on the leaky split is not a gain.

Measure this yourself rather than citing it: `scripts/leakage_split.py check` at two identity
thresholds, before the baseline runs.

## What is in `inputs/code/`

- `<Target>/` — reproduction target. `<venue, public code, the number to reproduce>`.
- `<Other>/` — `<what it supplies: a split definition, a cheap sanity baseline, weights>`.
- `<Inspiration>/` — the method you transfer the mechanism from.

The bar to beat is `<SOTA, number>`. If it released no code, say so: it is a published number,
not a reproduction target.

## Hard constraints

- Training must fit `<VRAM budget>`; debugging should fit `<the smaller local budget>`.
  Backbones above `<size>` may only be used as frozen, precomputed embeddings.
- No new experimental data; no supervision beyond `<the dataset>` plus public pretrained weights.
- `<Metric>` is a hard guard: any regression rejects an idea, however good the headline metric.
  State the physical reason — a better ranking with worse magnitudes is not a better model.
