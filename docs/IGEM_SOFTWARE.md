# iGEM Best Software — how Bioto maps to the criteria

Source: iGEM 2026 Special Awards page, "Best Software" (competition.igem.org/judging/awards/special).
Per-question score wording is unpublished; only the six questions are public, listed below.

## Eligibility

| Requirement | Status |
|---|---|
| Documented | Yes: README, SETUP, QUICKSTART, ARCHITECTURE, per-stage contracts |
| OSI-approved open-source licence | Yes: MIT (`LICENSE`, `pyproject.toml`) |
| Source hosted on iGEM's GitLab (`gitlab.igem.org/2026/<team>`) | **TODO: push before the deadline.** Follow the Software Project page (needs a team login) |
| Not a Software & AI Village team | **Team must confirm.** Those teams are ineligible |
| Award selected on the Judging Form; wiki Software page filled in | **TODO** (see "Wiki page" below) |

### iGEM Software Project requirements (repository checklist)

| Requirement | Status |
|---|---|
| Hosted on iGEM GitLab | TODO (push) |
| `README.md`: what, who for, install/run, reproduce, AI disclosure | Done (top of README: audience, reproduce, AI disclosure) |
| OSI `LICENSE` | Done (MIT). **TODO:** replace "Bioto contributors" with the team name |
| Reproducible build/run, no compiled binaries | Done (`install.sh`, `requirements.txt`) |
| Pinned dependencies / lockfile | Done: `requirements.txt` (core). Optional extras in `pyproject.toml` are unpinned |
| Repo under 50 MB | Done: about 0.9 MB of tracked files (rest is git-ignored workspace). Verify with `du -sh .git` after the first commit |
| Large files on Zenodo, linked from README | TODO: upload if you publish any dataset or weights, then fill the DOI in the README |
| Document failures | Done: `docs/WHAT_DIDNT_WORK.md` |
| CI + automated tests | Done: `.gitlab-ci.yml`, `tests/test_smoke.py` (7 pass). CI is unrun until pushed |
| 2–5 min demo video on Video Universe, linked from wiki | TODO |
| No secrets in repo or history | Start a **fresh** `git init` from this folder, so no history exists. Do not copy `keys.env` / `.env` |
| Code review via merge requests | Process: work on branches, merge through GitLab MRs |

**Before pushing:** `keys.env` and `.env` hold real API keys. They are in `.gitignore`, but the
folder is not yet a git repository, so confirm with `git status` that neither is staged, and
rotate any key you have ever pasted anywhere public. Also exclude `cache/`, `runs/`, `logs/`,
`state/` and `data/` (already ignored; about 5 GB).

## The six ballot questions

| # | Question | Evidence in the repo | Honest gap |
|---|---|---|---|
| 1 | Compatible with / leverages synthetic-biology standards (SBOL, RFCs, formats) | Registered tools `sbol3_io` (SBOL3 read/write/validate), `seq_standards` (GenBank/EMBL/FASTA), `igem_rfc`; each passed a known-answer fixture before registration | The core pipeline targets protein-ML papers, so standards are a side tool, not the main path. Say this plainly on the wiki |
| 2 | Validated (experiments, test data, benchmarking) | Claim judge calibrated on 375 expert-labelled SciFact pairs (supported precision 1.00, 55/55); MMseqs2 leakage audit recovered 20 planted families and measured 65.6% leakage on a real benchmark; deterministic result gate; protocol lock; tool fixtures in `tests/fixtures` | **README states it has not run end to end.** Judges will weigh this. Completing one full run (even on a small problem) and publishing its report is the single highest-value task left |
| 3 | Useful to other projects | General: any team with a published method + code + benchmark can run it; literature, claim-verification and leakage tools work standalone | Needs a short worked example a team can reproduce quickly |
| 4 | Integrates with external tools (APIs, packages) | Single CLI (`bioto`), `pip install -e .`, JSON schemas for every artefact, tool registry for adding tools, UniProt/AlphaFold DB/NCBI/Kaggle/Colab connectors | No Python API documented; no CI |
| 5 | User-friendly | `./install.sh`, browser setup wizard (`./bioto setup`, no config files to edit), `./bioto check`, plain-English `status`/`gate`, live dashboard, `docs/QUICKSTART.md` | Requires Claude Code and Codex CLI logins (paid): a real barrier. State it up front |
| 6 | Written and documented for extension | `docs/ARCHITECTURE.md` (Mermaid diagrams, extension points), 30 prompts, 24 schemas, stage contracts, installers | No unit-test suite beyond `selftest.py` and fixtures; add a small `pytest` set and a CI file |

## Wiki page checklist (from the 2026 example Software page)

Overview in non-technical language · step-by-step usage with screenshots (dashboard, `status`,
`gate`) · integration with other tools · key design choices and trade-offs (fresh session per step,
cheap models execute / strong model decides) · architecture overview (reuse the Mermaid diagrams)
· install and deploy instructions · API/CLI overview.

## Known issues at time of writing

* `./bioto check`: `codex` CLI missing on the audited machine (1 FAIL, 33 ok).
* Top of README was written for ML readers; now points life scientists to `docs/QUICKSTART.md`.
* Verify `LICENSE` copyright line ("Bioto contributors") should name the team.

## What the 2025 Best Software winners did (and where Bioto stands)

Winners reviewed from their wiki Software pages: BIT-China (BiGEM), Marburg (mATChmaker),
Munich (MESA Designer), EPFL (Pyronix software stack), Lambert-GA (CASPER). The EPFL and BIT-China
pages were read in full; Marburg, Munich and Lambert-GA via page summaries.

| Pattern | Seen in | Bioto |
|---|---|---|
| Built from the team's own pain, stated first | BIT, Munich, Lambert, Marburg | **Needs your team's story** (wiki draft has the slot) |
| No-code route for wet-lab users (web UI, guided steps, menu CLI) | Munich, Lambert, BIT, Marburg | Setup wizard + dashboard. **Gap:** gate decisions are terminal-only |
| More than one way in (web app, REST API, Python package, CLI) | Munich, Lambert, EPFL | CLI + importable scripts. **Gap:** no REST API |
| One-command install, Docker | Marburg, Munich | `install.sh`; `Dockerfile` added, **untested** (no Docker on this machine) |
| Standard formats (GenBank, FASTA, CSV, SBOL, RFC) | Munich, EPFL, Marburg, Lambert | SBOL3, GenBank/FASTA, iGEM RFC tools |
| Validation against wet-lab or known results | Munich, Marburg, Lambert | Benchmarks and fixtures only. **Gap:** no wet-lab or worked real case |
| Video guides, PDF guides, troubleshooting | Munich, Marburg | Docs yes; **video TODO** |
| Architecture diagrams, developer guide, CI, tests | EPFL, Marburg | Done: 5 designed figures in `docs/diagrams/`, smoke tests, CI file |
| Answers the judging questions explicitly on the wiki | EPFL (overview mirrors them) | `docs/WIKI_SOFTWARE_PAGE.md` does the same |
| Honest iteration history and future work | BIT (V1/V2/final), EPFL | `docs/WHAT_DIDNT_WORK.md` |
| Output archive on Zenodo | Marburg | **TODO** |
| Software licence clearly stated | **Several winners did not state one, or used CC-BY on code, which iGEM says is not appropriate** | MIT, stated: an easy advantage |

LLM-based tools can win (BiGEM calls an LLM), but each winner adds domain-specific value,
which matches iGEM's stated anti-pattern of a thin wrapper around a commercial model.

## The wiki page

Built inside the team wiki repository (`igem-gitlab`), using its own page shell, so the styling is
the wiki's, not a copy:

| File | What |
|---|---|
| `src/contents/software.tsx` | the page: 15 sections in 5 groups (Overview, Using Bioto, How it works, Evidence, Reuse) |
| `src/contents/software.css` | the few pieces the shell lacks (stat tiles, screenshots, code block) |
| `src/assets/figures/23-27-bioto-*.svg` | the five diagrams, drawn in the wiki palette by `docs/diagrams/build_diagrams.py` (the `wiki/` theme) |
| `src/assets/software/setup-{1,4,6}.png` | real screenshots of the setup form |
| `src/pages.ts` | one entry: Lab group, between Modelling and Biosafety |

Left for the team to fill: the **Results** values (marked *awaiting data*, as on the Results page),
the software repository link, and the Zenodo record. Raster images go through the wiki's static-host
plugin, so upload `software-setup-1`, `software-setup-4` and `software-setup-6` with the other images.
