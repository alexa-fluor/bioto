# Oligomer-stability demo (literature-only slice)

A ready-made problem for trying Bioto's own idea-generation machinery without a GPU:

> SPURS predicts how mutations change the stability of **single-chain** proteins. Propose and
> novelty-check ideas for the **multi-chain (oligomer) counterpart**, starting from the best
> published binding-affinity method (BA-DDG) and the bar to beat (EBM-DDG).

`./bioto demo` sets it up in one command:

| What it does | Where it comes from |
|---|---|
| Fetches 3 papers | BA-DDG `10.48550/arXiv.2410.09543`, EBM-DDG `10.48550/arXiv.2508.10629`, SPURS `10.1038/s41467-025-67609-4` |
| Clones 4 code bases at pinned commits | BA-DDG, ProtBFF, SPURS, Prompt-DDG (GitHub) |
| Installs the brief and problem definition | `STEER.md`, `problem.json` in this folder |
| Starts the pipeline at Stage 3.1 | mining, limitations, seed ideas with the novelty critic |

**What this is not.** Stage 0 (reproducing the BA-DDG baseline on a GPU, which takes hours) is
deliberately skipped, and the published numbers in `problem.json` stand in for it. No experiment is
run. Everything produced is a literature-level result (verified limitations and novelty-checked ideas),
not a validated improvement. The skip is written to the run log by the setup command.
