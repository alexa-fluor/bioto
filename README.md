# Bioto — an autonomous research agent that generates and tests new ideas for published ML models in biology

**New here and not a programmer? Start with [`docs/QUICKSTART.md`](docs/QUICKSTART.md).**
iGEM judges: criteria map in [`docs/IGEM_SOFTWARE.md`](docs/IGEM_SOFTWARE.md). Licence: MIT.

In plain words: give Bioto a published paper, its code and its benchmark. It finds the method's
weak points, borrows mechanisms from other fields to propose new ideas, checks that each idea is
genuinely new, tests the best against the locked baseline, ablates the winner and writes a short report.
Safeguards keep that output believable: any gain is checked to be real (no train/test leakage, no lucky
seed) and every claim in the report is backed by a verified quote. It asks you before any important decision.

## Who it is for, and why it is not "just an LLM wrapper"

For researchers who want to improve a published computational-biology method (our worked target:
protein stability / mutation-effect models) and need results they can trust. The language models
only propose and write; the biology-specific safeguards are deterministic code, not prompts:
homology-aware splits and a leakage audit (MMseqs2), a seed-noise-aware result gate, a locked
evaluation protocol, verbatim-quote verification of every claim, and a biosafety stop for
pathogen-enhancement or toxin topics. Standards support: SBOL3, GenBank/EMBL/FASTA, iGEM RFC tools.

## Reproduce the main results

```bash
pip install -r requirements.txt          # pinned dependencies
python -m pytest -q                      # 35 offline smoke tests, no model or GPU needed
./bioto check                            # environment readiness report
python scripts/build_calibration.py      # rebuild the 375-pair claim-judge calibration set
python scripts/calibrate.py run --judge codex   # reproduces supported precision 1.00 (55/55), recall 0.367
python scripts/leakage_split.py --help   # leakage audit used to measure 65.6% on SKEMPI v2
```

Larger datasets and model weights are not stored in this repo (size limit); they are downloaded by
script (`SETUP.md`) and archived on Zenodo: *DOI to be added*.

## AI disclosure

No model was trained or fine-tuned by us. Models used (via their providers' APIs/CLIs):

| Model | Role |
|---|---|
| Claude Opus 5 / Opus 5.5 (Claude Code) | orchestration and every irreversible judgement; `config/models.json` maps each step |
| Codex CLI | writes code, reads papers, judges claims |
| Claude Sonnet 5.5 | literature-aware reviewer (ScholarPeer) |
| Gemini Flash | retrospective test only |
| DeBERTa-v3-large NLI (local, Hugging Face), ESM-2 650M (local) | optional claim judge and protein embeddings |

**Evaluation:** the claim judge is calibrated on 375 SciFact (expert-labelled biomedical) pairs;
other components were validated against planted-answer fixtures (`tests/fixtures`, `WORKFLOW.md` §12).
**Known limitations:** claim-judge recall is low by design (0.367); the pipeline has not yet run
end to end; outputs are research suggestions that need expert review; failures are in
`docs/WHAT_DIDNT_WORK.md`.

## Technical summary — ScientistTwo, adapted for biology

An autonomous research agent that takes a published biology/ML paper with its code and
benchmark, finds the method's limitations, generates and tests new mechanisms, ablates the
winner, and writes a ~3-page technical report with every claim verified against its source.

Methodology: **ScientistTwo** (Nam et al., arXiv:2609.19644), followed stage by stage.
Additions: biology rigor (homology-aware splits, encrypted test set, claim verification),
**iBioGenie**'s dynamic tool action space, **IdeaScientist**'s non-obviousness check and
structure index, and **ScholarPeer**'s literature-aware reviewer.
Deliberate cuts: no manuscript drafting (a report instead), one review round.

## Install

```bash
./install.sh            # environment + dependencies, venv or micromamba
./bioto setup           # guided form in your browser: no config files to edit by hand
./bioto check           # offline, read-only: is this machine ready?
./bioto run --steps 5   # first run
```

One command fronts the whole pipeline — `./bioto help` lists it; `./bioto status` says where a
run is in English; `./bioto gate` shows what it is blocked on and how to answer.

Linux or macOS, **with or without a GPU** — no CUDA card means experiments route to Kaggle's free
16 GB automatically (`python scripts/compute.py resolve` tells you which backend you got and why).
Full instructions, extras and troubleshooting: **`SETUP.md`**.

| Read | For |
|---|---|
| `SETUP.md` | install, compute backends, running it, troubleshooting |
| `docs/ARCHITECTURE.md` | how the pieces fit — diagrams of the control plane, research loop, evidence path and action space, and how to extend each |
| `PIPELINE.md` | the methodology — every agent, model, budget and modification, with reasons (§12: fidelity audit) |
| `WORKFLOW.md` | how it runs — driver, Codex, permissions, dashboard, usage design, test status |
| `CLAUDE.md` | the rules every orchestrator step loads |
| `docs/stages/` | one contract per stage |
| `docs/DEMO.md` | run the ready-made demo on a new machine in five commands |
| `docs/diagrams/` | the five architecture figures (SVG + PNG) and the script that draws them |
| `dashboard.html` | live view (`./serve.sh`) |

**Models:** Opus 5 (`claude-opus-5`) via Claude Code for the orchestrator and every irreversible
judgment · Codex CLI (Luna) for code, reading and claim judging · Sonnet 5.5 for the ScholarPeer
reviewer only · Gemini Flash (free) for the retrospective test only.
**Compute:** any CUDA GPU, or Kaggle (16 GB, ~30 GPU-h/week, free), chosen per machine in
`config/compute.json`. **Cost:** Claude Pro + ChatGPT plan; every other service used is free-tier.

## Status

**Validated component by component** (`WORKFLOW.md` §12); **not yet run end to end.** Stated
plainly because it is what a reader needs to know:

| Component | Evidence |
|---|---|
| Claim judge (Stage V) | calibrated on 375 expert-labelled SciFact pairs: supported precision **1.00** (55/55), Wilson 95% lower bound 0.935, recall 0.367 (low by design) |
| Verbatim span check | real paper spans; a fabricated quote is struck before the judge runs |
| Leakage audit | MMseqs2; recovered 20 planted families, caught a planted leak. On the first real benchmark it measured **65.6%** of held-out chains sharing ≥60% identity with training — i.e. the standard published split is leaky |
| Deterministic gate | `compare_results.py` on synthetic win / seed-noise / guard-regression cases, re-checked by `selftest.py` on every run |
| Protocol lock | detected a gamed evaluator |
| Reference check | detected "real DOI, wrong paper" |
| Ingestion | real papers via arXiv LaTeX, Europe PMC XML, Crossref, Wiley TDM; two extractors cross-validated |
| ScholarPeer reviewer | real reduced run (k=1, N_QA=4): 12 calls, ~4 min |
| Tool registry | 7 tools, each registered only after its known-answer fixture passed |
| **Not yet** | `driver.sh` end to end · a `max_call.sh` verdict · the novelty loop live |

The first real target problem (an oligomer-stability model on SKEMPI v2) is mid-Stage-0: the
baseline has **not** reproduced yet. That run's workspace is not part of this repo — see
`inputs/README.md` for how to point the pipeline at your own problem.

To run it on yours: `SETUP.md` §3–4. All 30 prompts are final (no DRAFT gates remain).

## Contributing
Issues and merge requests are welcome. Before changing anything, run `python -m pytest -q` (offline, no model
needed) and `./bioto check`. Prompts, schemas and configuration are part of the method: see
`docs/ARCHITECTURE.md` section 7 for what is safe to change and the two invariants to preserve (numbers never
pass through a language model; no claim without a verbatim span a different model family marked supported).

## Authors and acknowledgment
Built by the iGEM IISc Bengaluru 2026 team. The method follows ScientistTwo (Nam et al.), iBioGenie, IdeaScientist
and ScholarPeer; full references are on the team wiki's Software page and in `docs/ARCHITECTURE.md`. Code and
prompts were written with AI assistance (Claude Code and Codex CLI) and reviewed by the team; see the AI
disclosure above and `.claude/RESPONSIBLE_AI_USE.md`.

## Data and large files
This repository holds source code only. Datasets, model weights and large outputs are not committed; they are
downloaded by script (`SETUP.md`) or archived on Zenodo (record to be added here).

## License
MIT (see `LICENSE`), an OSI-approved open-source licence. Text and images on the team wiki are CC BY 4.0.
