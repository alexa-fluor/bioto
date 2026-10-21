# iGEM Best Software: how Bioto maps to the criteria

Source: iGEM 2026 Special Awards page, "Best Software" (competition.igem.org/judging/awards/special).
Per-question score wording is unpublished; only the six questions are public, listed below.
Software repository: gitlab.igem.org/2026/software/iisc-bengaluru/bioto. Wiki page: 2026.igem.wiki/iisc-bengaluru/software.

## Eligibility and repository requirements

| Requirement | Status |
|---|---|
| Hosted on iGEM's GitLab, `main` branch | Done |
| OSI-approved licence | Done: MIT (`LICENSE`, team named). The iGEM template's Apache-2.0 was replaced on purpose; either is allowed |
| `README.md`: what, who for, install/run, reproduce, AI disclosure | Done |
| Reproducible build and run, no compiled binaries | Done: `install.sh`, `requirements.txt` |
| Pinned dependencies | Done for the core (`requirements.txt`). Optional extras in `pyproject.toml` are not pinned |
| Repository under 50 MB | Done: about 2 MB |
| No secrets in the repository or its history | Done: the committed content was scanned for key patterns and local paths. `.env` and `keys.env` are git-ignored |
| Large files on Zenodo, linked from the README | Open: nothing large is published yet. Add the record when there is one |
| Document failures | Done: `docs/WHAT_DIDNT_WORK.md` |
| Automated tests and CI | Tests done (35, offline). `.gitlab-ci.yml` is in the repository; check that its pipeline passes |
| Not a Software & AI Village team | The team must confirm; those teams are ineligible |
| Award selected on the Judging Form | Open |

SciFact-derived calibration data is deliberately **not** committed (non-commercial licence); it is
rebuilt by `scripts/build_calibration.py`.

## The six ballot questions

| # | Question | Evidence | Honest gap |
|---|---|---|---|
| 1 | Standards (SBOL, RFCs, formats) | Registered tools `sbol3_io`, `seq_standards` (GenBank/EMBL/FASTA), `igem_rfc`, each proven on a known-answer fixture | The core pipeline targets protein-ML papers, so standards are a side route. The wiki says so |
| 2 | Validated | Claim judge measured on 375 expert-labelled pairs (precision 1.00, 55/55); leakage audit recovered 20 planted families and measured 65.6% leakage on a real split; result gate, protocol lock and reference check each caught a planted failure | The full pipeline has not run end to end. The worked example (literature stages) is the first real run; its results are not yet on the wiki |
| 3 | Useful to other projects | Any paper with released code and a benchmark can be a starting point; literature retrieval, claim verification and the leakage audit work on their own | One worked example is still to be published |
| 4 | Integrates with external tools | One CLI, a JSON schema for every output, a registry for adding free tools (`docs/INTEGRATION.md`) | No REST API and no documented Python API |
| 5 | User-friendly | Browser setup form, plain-English `status` and `gate`, live dashboard, spending limit, `docs/QUICKSTART.md` | Needs Claude Code and Codex CLI accounts (paid); gate decisions are still a terminal file, not buttons |
| 6 | Written for extension | `docs/ARCHITECTURE.md` with five figures, one contract per stage, 30 prompts, 24 schemas, 35 smoke tests, CI file | Docker image is provided but untested |

## What the 2025 Best Software winners did, and where Bioto stands

Winners: BIT-China (BiGEM), Marburg (mATChmaker), Munich (MESA Designer), EPFL (Pyronix software
stack), Lambert-GA (CASPER). EPFL and BIT-China were read in full; the others from page summaries.

| Pattern | Bioto |
|---|---|
| Built from the team's own need, stated first | The page's "Why we built it" is general. It does not link Bioto to the team's own project; that connection is still missing |
| No-code route for wet-lab users | Setup form and dashboard. Gate decisions are terminal-only |
| More than one way in (web, REST, package, CLI) | CLI and importable scripts; no REST API |
| One-command install, Docker | `install.sh`; Dockerfile untested |
| Standard formats | SBOL3, GenBank/FASTA, iGEM RFC |
| Validation against wet-lab or known results | Component benchmarks and fixtures only; no wet-lab data |
| Video and PDF guides | Written quickstart and screenshots instead of a video |
| Architecture diagrams, developer guide, CI, tests | Done |
| Judging questions answered on the wiki | Done: the page has a section for them |
| Honest iteration history | `docs/WHAT_DIDNT_WORK.md` and the wiki's "What did not work" |
| Output archive on Zenodo | Open |
| Software licence stated clearly | Done: MIT |

## The wiki page

Lives in the team wiki repository (`igem-gitlab`) and uses its own page shell, so the styling is the
wiki's:

| File | What |
|---|---|
| `src/contents/software.tsx` | the page: 15 sections in 5 groups (Overview, Using Bioto, How it works, Evidence, Reuse) |
| `src/contents/software.css` | the few pieces the shell lacks (stat tiles, screenshot grid, code block) |
| `src/assets/figures/23-27-bioto-*.svg` | five diagrams in the wiki palette, from `docs/diagrams/build_diagrams.py` (the `wiki` theme) |
| `src/pages.ts` | one entry: Lab group, between Modelling and Biosafety |

Open on the wiki: the worked example's **Results** (marked *awaiting data*), the Zenodo record, and the
three setup-form screenshots. iGEM's server rejects images in the repository, so they must be uploaded to
static.igem.wiki first; the PNGs are staged outside the repository for that.
