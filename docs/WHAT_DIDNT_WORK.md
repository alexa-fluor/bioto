# What didn't work (and what we learned)

Failures and limits we hit, so the next team does not repeat them. Sources: `README.md`,
`SETUP.md`, `WORKFLOW.md`, `calibration/README.md`.

| What we tried | What happened | What we do now |
|---|---|---|
| Kaggle login with `KAGGLE_USERNAME` + `KAGGLE_KEY` | Every write returned a bare 401 while unauthenticated reads still worked, which looked like a key-scope problem. It cost about an hour. Kaggle client ≥ 2.x only uses `KAGGLE_API_TOKEN` | `scripts/kaggle_run.py` mirrors `KAGGLE_KEY` onto `KAGGLE_API_TOKEN` |
| Training on Apple MPS | Protein models here need CUDA kernels, and a silent MPS run would not be comparable to a published CUDA baseline | MPS is deliberately not used; experiments go to local CUDA or Kaggle |
| Killing a hung Kaggle kernel | The API has no cancel call, so a hung kernel burns quota until Kaggle's 12 h cap | Small checkpointed units, always `--max-hours` |
| `driver.sh` in background / cron | An unset `MAMBA_ROOT_PREFIX` aborted the whole run under `set -u` | Defaults to `$HOME/micromamba` |
| Trusting the standard SKEMPI v2 split | 65.6% of held-out chains share ≥60% identity with training chains, so scores are inflated | Homology-aware split via MMseqs2 plus a leakage audit on every benchmark |
| Claim judge with high recall | An unmeasured judge admitted fabricated premises | Judge calibrated on 375 SciFact pairs; low recall (0.367) is deliberate, to keep supported precision at 1.00 |
| Running the full pipeline end to end | **Not achieved yet.** The first real target (oligomer stability on SKEMPI v2) is mid-Stage-0 and the baseline has not reproduced | Components are validated individually (`WORKFLOW.md` §12); this is stated openly in the README |
| macOS stock bash 3.2 | `runner.sh` needs associative arrays | `brew install bash`, or use the Kaggle route |

Known limits: needs two paid assistant logins (Claude Code, Codex CLI); the claim judge's recall
is low by design; the target problem must supply a paper, runnable code and a benchmark.
