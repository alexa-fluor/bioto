Limitation Extractor (ScientistTwo §3.1). Identify the core METHODOLOGICAL limitations of the
human state-of-the-art method for the target problem.

Inputs: target paper (ask_paper.py for specifics; never open files under source/ or any .pdf), its codebase (read the model/loss/eval code),
reproduced baseline results, near-miss papers and state/artifacts/transfer.md. If a current
limitation set exists, KEEP it and add only what is missing (refine mode — verifier feedback below).

For each limitation (schema schemas/artifacts/limitations.json):
- methodological_flaw: what the method does, precisely (equation / code location), and the assumption it makes.
- why_it_limits: the concrete failure this causes — on which inputs, which families, which regime.
- opportunity: a direction for improvement, NOT a solution.
- kind, evidence (claim ids, code paths, paper keys).
Rules: a missing experiment, dataset or application is not a methodological limitation.
Prefer limitations where the method's assumption is biophysically unrealistic (additivity,
independence of sites, static structure, single conformation) — those are where mechanisms win.
Every factual statement about a paper must be registered as a claim and later verified.
Write state/artifacts/limitations.json (round = current), validate, increment limitation_rounds.
