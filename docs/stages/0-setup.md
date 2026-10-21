# Stage 0 — Setup (paper §3.2 "Generating Baseline Results"; [MOD] bio rigor)
Input G = target paper + codebase + benchmark (config/problem.json, written by the human).
Order — each item is one step; skip what is already done in STATE:
1. `config/problem.json` exists? no → human gate `define_problem`.
2. Ingest target + refs: `ingest.py --refs <doi> --limit 30`. Target-paper table check disagreement → human gate.
3. [MOD] Leakage check of the published split: `leakage_split.py check`. Leakage → human gate (both splits will be reported).
4. Baseline Coding Agent (Codex, implement.md, effort high) reproduces G's primary experiments on the FULL benchmark grid. Codex writes code only and returns ready_to_launch with the exact scripts/gpu_launch.sh invocation; it never executes GPU work or probes the GPU. The orchestrator launches (next type launch; the driver runs scripts/doctor.sh first).
5. Baseline verdict (prompts/baseline.md; DRAFT → gate): reproduced | uncertain → gate | failed → STOP.
6. [MOD] Protocol lock: `protocol_lock.py lock <eval script paths>` — after reproduction, before any idea.
7. Lock the test set, by whichever of the two routes the benchmark allows — decide which, and record it.
   (a) Labels CAN be hidden (your own split of your own data): the human runs `holdout.py` by hand; you only check `data/test_manifest.json` exists, else gate.
   (b) Labels are PUBLIC and the "test set" is a fold assignment (most standard benchmarks): encryption protects nothing, since every model must read the label file to train. Do not gate on `data/test_manifest.json` and do not ask the researcher to run `holdout.py`. The substitute, all three mandatory: externally-authored frozen folds, `protocol_lock.py lock` over the eval code + fold map + problem.json, and a `leakage_split.py check` re-run on the exact splits used. State the residual risk — none of this prevents tuning on test folds — in the item-5 verdict.
8. Subset design (prompts/subset_design.md): subset | no_subset.
9. Baseline on the subset (paper: E_base on subset) unless no_subset.
10. One-time precompute of embeddings via a registered tool (never co-resident with the NLI model).
Then `state.py stage 3.1-mining`.
