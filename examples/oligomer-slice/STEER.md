# Research problem (researcher's steer, 2026-10-12)

## The goal
SPURS (Li & Luo, Nat Commun 2025, doi:10.1038/s41467-025-67609-4) is a strong monomer stability predictor: it rewires ProteinMPNN's
structure embeddings into a frozen ESM-2 through a lightweight Adapter and predicts ddG for
single substitutions, trained on Megascale. By its own account it is **trained only on
single-chain inputs** - an interacting partner's sequence or structure is never given to it.

**We want the oligomer counterpart: a SOTA model for how mutations change the stability of
multi-chain protein assemblies.** Architecture and training data are open choices. The brief is
the best possible model, not the most SPURS-like one - SPURS is the inspiration and the thing to
transfer from, not a template to copy.

## Why the benchmark is SKEMPI v2
There is no large standard benchmark for oligomer *folding* stability. Curated monomer sets
(FireProt, S2648) deliberately delete oligomers, because matching an oligomeric state in a crystal
to a ddG measurement is unreliable. SKEMPI v2 is the only large, standard, actively benchmarked
dataset of mutation effects in multi-chain proteins. It measures **binding** ddG at interfaces,
which is a real part of oligomer stability but not all of it - hence the secondary oligomer
dTm generalization test in `config/problem.json`, which is reported and never optimised against.

## The opening worth exploiting
The standard SKEMPI 3-fold split is complex-disjoint but not homology-disjoint, so published
scores are inflated (ProtBFF; arXiv:2404.10457). Every result here is reported on both the
standard split (`skempi_cv`, for comparability) and the homology-controlled MVA-60 split
(`skempi_mva`, what we actually optimise). A gain that exists only on the leaky split is not a gain.

## What is in `inputs/code/`
- `BA-DDG/` - reproduction target. ICLR 2025 Spotlight, per-structure Pearson 0.5453 on the
  standard split. Public code, ProteinMPNN-based, feasible on 16 GB. Pretrained weights are a
  separate download into `./ckpt`; open issues note the pretraining code and some
  hyperparameters may not be released.
- `ProtBFF/` - source of the homology-controlled MVA folds
  (`data/cross_validation_folds_mva/`, thresholds 30-90%, ten folds each) and of the filtered
  335-complex / 6631-mutation working set.
- `Prompt-DDG/` - weaker baseline (0.4712) with a public checkpoint; useful as a cheap sanity
  reference and for the subset work.
- `SPURS/` - the inspiration, for the transfer step.

The bar to beat is **EBM-DDG, per-structure Pearson 0.5681** on the standard split. It released
no code and trains an ESM-2 3B-initialised energy model on an A100 80GB, so it is a published
number, not something we reproduce.

## Hard constraints
- Training must fit 16 GB (Kaggle); debugging should fit 5.5 GB (local RTX 3050). Backbones above
  the 650M class may only be used as frozen, precomputed embeddings.
- No new experimental data, no supervision beyond SKEMPI v2 plus public pretrained weights.
- RMSE is a hard guard: any regression in RMSE rejects an idea, however good the correlation.
  ddG is a physical quantity, and better ranking with worse magnitudes is not a better predictor.
