# `inputs/` — the research problem, supplied by you

ScientistTwo's input is not a prose description: it is **an accepted paper + its reproducible
codebase + its benchmark** (PIPELINE.md §0). A runnable baseline is mandatory — without a number
to beat, the subset → full-set critic loop has nothing to compare against and the pipeline cannot
start.

Nothing in this directory is version-controlled (see `.gitignore`): target papers and third-party
codebases belong to their authors, and benchmark data is often large and licence-encumbered. Each
user assembles their own.

## What to put here

| Path | What | Required |
|---|---|---|
| `inputs/STEER.md` | your problem statement: the goal, why this benchmark, what is open | yes |
| `inputs/code/<Target>/` | the target paper's released code, as a clean clone | yes |
| `inputs/code/<Other>/` | weaker baselines, split definitions, methods you transfer from | no |
| `inputs/<paper>.pdf` | the target paper, if you have a local copy | no — a DOI is enough |

Then fill in `config/problem.json` (copy `config/problem.example.json`): benchmark grid, metric
directions, published numbers per `dataset/metric` with the table they came from, the split rule
and its reason, guard metrics, `min_seeds`.

Benchmark data goes in `data/`, also untracked. Prefer a download script over a copy, so the
provenance of every row is reproducible — the first run of the pipeline used the target paper's
own `get_<dataset>.sh`.

## The paper itself

You do not need a PDF. `python scripts/ingest.py --refs <doi> --limit 30` resolves the target and
its references through arXiv, bioRxiv, Europe PMC, Unpaywall, Crossref and Wiley TDM, and caches
each as `cache/<key>/paper.md` + `tables/*.csv`. Models only ever read those; raw PDFs stay in
`cache/<key>/source/`, which no prompt references.

`inputs/STEER.example.md` shows the shape of a problem statement that worked.
