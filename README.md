# Bioto

Bioto is an autonomous research agent that takes a published computational biology paper (along with its code and benchmark), finds where the method falls short, proposes new ideas, tests them against a locked baseline, and writes a short technical report.

![Bioto live dashboard](docs/images/dashboard.png)

Language models handle idea generation, coding, and writing. Everything that decides whether a result is real runs in deterministic code: MMseqs2 homology-aware splits and leakage checks, a seed-noise-aware result gate, a locked evaluation script, verbatim-quote verification for every claim in the report, and a biosafety stop for pathogen-enhancement or toxin topics. The agent also pauses and asks a human before irreversible decisions.

If you are not a programmer and just want to try it, start with [docs/QUICKSTART.md](docs/QUICKSTART.md).

## How it works

The stage layout follows **ScientistTwo** (Nam et al., arXiv:2609.19644), with pieces from **iBioGenie** (dynamic tool registry), **IdeaScientist** (blind derivation, novelty checks, structure index), and **ScholarPeer** (literature-aware review). Every durable artifact lives on disk, and each step runs in a fresh model session that reads the current state rather than carrying a giant conversation history.

![Research loop](docs/diagrams/02-research-loop.svg)

We made two deliberate cuts compared to ScientistTwo: Bioto writes a ~3-page technical report instead of a full manuscript, and it runs one review round instead of multiple. For the full control plane, evidence pipeline, and extension points, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the five SVGs in [docs/diagrams/](docs/diagrams/).

## What is actually tested (and what is not)

Individual components are validated against real papers, expert-labelled benchmarks, and planted-answer fixtures ([WORKFLOW.md](WORKFLOW.md) §12). The full pipeline has not completed an end-to-end run yet; our first real target (an oligomer stability model on SKEMPI v2) is mid-Stage-0 and its baseline has not reproduced yet.

| Component | Validation |
|---|---|
| Claim judge (Stage V) | Calibrated on 375 expert-labelled SciFact pairs: supported precision **1.00** (55/55), Wilson 95% lower bound 0.935, recall 0.367 (kept conservative on purpose) |
| Verbatim span check | Tested on real paper spans; fabricated quotes are dropped before the judge ever sees them |
| Leakage audit | MMseqs2 clustering recovered all 20 planted families and caught a planted leak. On SKEMPI v2 it found **65.6%** of held-out chains sharing >= 60% sequence identity with training |
| Result gate | `compare_results.py` tested on synthetic win, seed-noise, and guard-regression cases, re-checked by `selftest.py` on every run |
| Protocol lock | Caught a gamed evaluation script |
| Reference check | Caught a real DOI pointing to the wrong paper |
| Paper ingestion | Tested on arXiv LaTeX, Europe PMC XML, Crossref, and Wiley TDM with two cross-validated extractors |
| ScholarPeer reviewer | Reduced live run (`k=1`, `N_QA=4`): 12 calls in ~4 min |
| Tool registry | 8 registered tools (`tools/registry.json`), each admitted only after passing its known-answer fixture (includes SBOL3, GenBank/EMBL/FASTA, and iGEM RFC tools) |
| Not yet run live | `driver.sh` end to end, a `max_call.sh` verdict, and the full novelty loop |

Failures and dead ends we hit along the way (Kaggle API quirks, Apple MPS vs. CUDA, SKEMPI v2 leakage, macOS bash 3.2) are documented in [docs/WHAT_DIDNT_WORK.md](docs/WHAT_DIDNT_WORK.md).

## Quick start and reproducing results

Runs on Linux or macOS, with or without a local GPU. If no CUDA card is found, experiments route automatically to Kaggle's free 16 GB GPU (~30 GPU-h/week). Run `python scripts/compute.py resolve` to see which backend your machine picks.

### Install and run

```bash
./install.sh            # creates environment and installs dependencies (venv or micromamba)
./bioto setup           # browser form to configure .env, problem.json, and STEER.md
./bioto check           # offline, read-only machine readiness check
./bioto run --steps 5   # run the first 5 steps
```

Useful day-to-day commands: `./bioto help` lists everything, `./bioto status` prints where a run is in plain English, `./bioto gate` shows any human checkpoint waiting for input, and `./serve.sh` opens the live dashboard (`dashboard.html`). Full setup instructions and troubleshooting live in [SETUP.md](SETUP.md).

### Reproduce the offline checks and benchmarks

```bash
pip install -r requirements.txt
python -m pytest -q                             # offline smoke tests, no model or GPU needed
./bioto check                                   # readiness report
python scripts/build_calibration.py             # rebuild the 375-pair SciFact calibration set
python scripts/calibrate.py run --judge codex   # reproduces 55/55 supported precision (recall 0.367)
python scripts/leakage_split.py --help          # MMseqs2 leakage audit used on SKEMPI v2
```

To point Bioto at your own paper and benchmark, see [inputs/README.md](inputs/README.md) and [SETUP.md](SETUP.md) §3-4. All 30 prompts are finalized.

## Documentation map

| File | What is in it |
|---|---|
| [SETUP.md](SETUP.md) | Installation, GPU/Kaggle backends, running jobs, troubleshooting |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Control plane, research loop, evidence path, dynamic tools, and how to extend them |
| [docs/DEMO.md](docs/DEMO.md) | Run the bundled demo slice on a fresh machine in five commands |
| [docs/WHAT_DIDNT_WORK.md](docs/WHAT_DIDNT_WORK.md) | Real bugs, failed approaches, and lessons learned |
| [PIPELINE.md](PIPELINE.md) | Full methodology: agents, budgets, design choices, and fidelity audit (§12) |
| [WORKFLOW.md](WORKFLOW.md) | Operational details: driver loop, Codex wrapper, permissions, dashboard, test status |
| [CLAUDE.md](CLAUDE.md) | Rules loaded by every orchestrator step |
| [docs/stages/](docs/stages/) | Per-stage contracts |
| [docs/diagrams/](docs/diagrams/) | Five architecture SVGs and the script that generates them |
| [docs/IGEM_SOFTWARE.md](docs/IGEM_SOFTWARE.md) | iGEM software criteria map |

## Models and AI disclosure

We did not train or fine-tune any models. Bioto calls external models through their CLIs/APIs (Claude Pro + ChatGPT plan; all other services are free-tier):

| Model | Role |
|---|---|
| Claude Opus 5 / Opus 5.5 (Claude Code) | Orchestration and irreversible judgements (`config/models.json` maps each step) |
| Codex CLI | Code generation, paper reading, claim judging |
| Claude Sonnet 5.5 | Literature-aware reviewer (ScholarPeer) |
| Gemini Flash | Retrospective test only |
| DeBERTa-v3-large NLI, ESM-2 650M (local) | Optional local claim judge and protein embeddings |

Outputs are research suggestions that still require expert review, and claim-judge recall is intentionally low (0.367) to avoid false positives. Code and prompts were written with assistance from Claude Code and Codex CLI and reviewed by the team; see [.claude/RESPONSIBLE_AI_USE.md](.claude/RESPONSIBLE_AI_USE.md).

## Contributing

Issues and pull requests are welcome. Before opening a PR, run `python -m pytest -q` and `./bioto check`.

Prompts, schemas, and configs are part of the scientific method here. Check [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) §7 before changing them, and preserve two invariants: numerical results never pass through a language model, and no claim enters a report without a verbatim source quote marked supported by a different model family.

## Data, authors, and license

This repository contains source code only; datasets and model weights are downloaded by script ([SETUP.md](SETUP.md)).

Built by the iGEM IISc Bengaluru 2026 team. Licensed under MIT (see [LICENSE](LICENSE)). Text and figures on the [team wiki](https://2026.igem.wiki/iisc-bengaluru/software) are CC BY 4.0.
