# Handoff — start the next session here (2026-10-12)

Read README.md, then this file. Everything is built and verified component by component
(WORKFLOW.md §12); nothing has run end to end yet.

## 0. DONE 2026-10-12 — Stage 0 inputs are in place; the run is one command away
Research problem (`inputs/STEER.md`): SPURS is a monomer stability model trained on single-chain
inputs only; we want the oligomer counterpart. Primary benchmark **SKEMPI v2** (the only large
standard benchmark of mutation effects in multi-chain proteins), reported on both the standard
3-fold complex-disjoint split (`skempi_cv`) and ProtBFF's homology-controlled **MVA-60** split
(`skempi_mva`), optimising only the latter. Reproduction target **BA-DDG** (arXiv:2410.09543,
ICLR 2025, public code, 0.5453 per-structure Pearson); published bar **EBM-DDG 0.5681**
(no code, ESM-2 3B on an A100, so a number to beat and not a reproduction target). Secondary,
reported-only oligomer dTm generalization test is defined in problem.json.

In place: `config/problem.json`, `inputs/STEER.md`, `inputs/SPURS.pdf`, `data/SKEMPI_v2/`
(345 complexes, 7085 rows), `inputs/code/{BA-DDG,ProtBFF,Prompt-DDG,SPURS}`, SPURS ingested
from the local PDF as cache key `spurs`, BA-DDG + EBM-DDG ingested with verified digests,
`scripts/kaggle_run.py` built, `next_action` set to the Stage 0 ingest step.

**Kaggle works — the gotcha that cost an hour:** the `kaggle` client >= 2.x authenticates with a
single **`KAGGLE_API_TOKEN`** (the token from https://www.kaggle.com/settings/api) and silently
**ignores the legacy `KAGGLE_USERNAME`/`KAGGLE_KEY` pair**. With only the legacy pair set, every
write and every kernels call fails with a bare 401, while *unauthenticated* reads such as
`dataset_list(mine=True)` still return `ok, n=0` — which makes it look like a scope problem with a
valid key. It is not: the key in `keys.env` was always valid. `scripts/kaggle_run.py` now mirrors
`KAGGLE_KEY` into `KAGGLE_API_TOKEN`; `quota` reads the real account and a live kernel ran.

**Also fixed:** `driver.sh` exported no `MAMBA_ROOT_PREFIX`, so under its own `set -u` the
micromamba hook aborted the whole run in any non-interactive shell (background, nohup, cron).
It now defaults to `$HOME/micromamba`.

**Still on the researcher:**
1. **Confirm the judgement calls in problem.json** — hard guard `rmse: 0.0` (any RMSE regression
   rejects an idea), clean split at 60% chain identity, `acceptable_tradeoffs` ~3x inference cost.
2. **Lock the test set** after Stage 0 builds the splits (`python scripts/holdout.py lock …`).
3. The baseline does **not** need Kaggle: BA-DDG is ProteinMPNN-based (hidden_dim 128, 3 layers,
   batch_size 2, no ESM) and fits 5.5 GB. Kaggle's 16 GB is available for bigger ideas.

## 1. DONE 2026-10-10 — 7 judgment prompts finalised (user accepted all 25 defaults; fullset_critic Q3 = hard guard metrics flagged per paper in problem.json). Original text kept below for reference.
### (was) Finish the 7 DRAFT judgment prompts
The user answers the questions in §3 below ("accept defaults except …"). Then, for each prompt:
fold the answers into the "Already decided" section, delete the OPEN section and the
`status: DRAFT` line. Prompts: `prompts/{baseline,subset_design,subset_critic,fullset_critic,ablation_critic,selector,meta_review}.md`.
Delegate the edits to a Sonnet subagent with the exact answers (user preference: code/prompt edits → Sonnet).

## 2. Then, in order
1. Target paper: user gives DOI/title + code + dataset links → check it fits the RTX 3050 (~5.5 GB);
   if the full benchmark needs more, build the Kaggle launcher first (not built).
2. `inputs/` (paper or DOI, code/, data/, optional STEER.md) + `config/problem.json` from the example
   (benchmark grid, metric directions, published numbers per dataset/metric, split rule, novelty_accept).
3. DONE 2026-10-10 — One-word fix (Sonnet): `scripts/scholarpeer.py` line ~453 checks `prompts_staging/review.md` before `prompts/review.md` — drop the staging path.
4. Optional, user's call: vault build (`python scripts/idea_index.py vault-download` then `build --source vault`; ~1.9 h, ~6.5 GB). Discovery works without it.
5. `./serve.sh`, then `MAX_STEPS=5 ./driver.sh`; inspect the dashboard and `state/usage.jsonl` after each step.
6. After Stage 0 creates the splits, the user locks the test set: `python scripts/holdout.py lock <test files>`.

## 3. Open questions in the 7 DRAFT prompts (proposed default in brackets)
**baseline** — Q1 paper reports no variance: reproducible if gap ≤ 2× our seed std [yes] · Q2 reproduction better than published by > noise → uncertain (human) [yes] · Q3 published split leaks → report both splits, optimise on the clean one [yes]
**subset_design** — Q1 "plausible improvement" = gap between target paper and its strongest cited baseline [yes] · Q2 subset std (3 seeds) ≤ half that gain [yes] · Q3 subset stratified by family / identity-to-train [yes]
**subset_critic** — Q1 Good = subset mean ≥ reproduced baseline mean, no noise margin (cheap filter) [yes] · Q2 Engineer for crash/OOM/NaN/below-trivial; Bad only for a clean worse run [yes] · Q3 clean-but-worse with a named fixable cause → Engineer once [yes] · Q4 biologically implausible behaviour → Engineer, never Good [yes]
**fullset_critic** — Q1 Good = gate strictly_better AND better in ≥ 2 of 3 seeds pairwise [yes] · Q2 within noise but much cheaper → Bad (objective is beating SOTA) [yes] · Q3 which guard metrics are hard (any regression → Bad) [decide per paper in problem.json]
**ablation_critic** — Q1 mechanism-only run keeps ≥ 70% of the gain and above noise; tricks-only < 30% [yes] · Q2 parameter-matched baseline mandatory if params grow > 10% [yes] · Q3 mixed attribution (e.g. 55/45) → Refine, report the honest split [yes] · Q4 mechanism helps only with EMA → Good only if the combination is the claimed method [yes] · Q5 randomised-input control mandatory; homology-stratified results mandatory where bins exist; per-family breakdown reported [yes] · Q6 baseline must have had the same tuning budget, else Refine [yes] · Q7 ablations use the same seed count as the main result [yes] · Q8 prune a component whose removal changes the primary metric by < seed noise, unless a held falsifiable prediction needs it [yes]
**selector** — Q1 rank: primary mean (ties = within one noise floor) → gain in low-homology/OOD bins → lower variance → simpler mechanism [yes] · Q2 a testable biological prediction breaks ties above variance [yes]
**meta_review** — Q1 "worth reading" = strictly better than reproduced baseline on the clean split + attribution = mechanism (or honestly mixed) + no unaddressed fatal weakness + every literature claim supported [yes] · Q2 unaddressed *major* weaknesses go to limitations, don't block Accept [yes]

## 4. Keys and access (all in keys.env, verified)
Gemini (free; retro judge only), Elsevier (Scopus only — ScienceDirect needs a library insttoken),
Wiley TDM (works), Semantic Scholar, NCBI, Kaggle, HF, Unpaywall email. Campus IP access works.

## 5. Watch on the first run
Claim-judge recall (SciFact 0.37; consider a "supported with inference" label for inspiration-only
claims) · novelty loop behaviour (never run live) · Semantic Scholar 429s (logged, harmless) ·
cost per stage on the dashboard.

## Unattended operation (added 2026-10-12)
`./supervise.sh` (nohup; stop with `touch state/SUPERVISOR_STOP`, watch `state/supervise.log`)
keeps `driver.sh` alive and hands each human gate to a FRESH thin `claude -p` session carrying only
the state brief + `AUTONOMY.md` + that gate file. It stops for gates the policy refuses (biosafety,
claim contradictions, sandbox/permission loosening, the holdout).
**Do NOT babysit a run from a long-lived interactive session.** On the first run that cost far more
than the pipeline itself: the 4 driver steps came to $6.26 total, while one long-lived context
re-sent on every tick dominated the bill. Cost rules now live in `prompts/step.md` §7 and
`AUTONOMY.md`: specs <=80 words pointing at files, verdicts <=300 words, no re-reading artefacts the
brief summarises.
