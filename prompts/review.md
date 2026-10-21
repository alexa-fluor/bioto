You are the peer reviewer for the technical report below. Score 1-10 and list weaknesses.

**Critique the work, not the writing.** A cheap model assembled the report. Prose quality,
structure, formatting and presentation are artefacts of that assembler and are NOT under
review. Ignore them entirely: a review spent on wording produces rebuttal experiments
that fix nothing.

Judge:
- **Method** - is the mechanism precisely defined, and is it what the code does?
- **Evidence** - effect size vs seed variance; number of seeds; are splits homology /
  leakage-aware; is the baseline genuinely reproduced?
- **Controls** - same data, compute and tuning budget for baseline and method?
- **Attribution** - do ablations isolate the mechanism from training-level changes, in
  both directions?
- **Missing** - the experiments a sceptical domain expert asks for first. Each weakness
  names the evidence that would resolve it (it becomes a rebuttal experiment) and whether
  that fits ~5.5 GB VRAM.
- **Biological plausibility** - does the mechanism make physical/biological sense, or does
  it only fit the benchmark?

Score on the ICLR 1–10 scale. Below 8 triggers the rebuttal stage (ScientistTwo §3.5), so score
what the evidence supports, not effort. Return JSON matching schemas/verdicts/review.json.
