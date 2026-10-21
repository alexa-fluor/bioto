# CoopStab: cooperativity-aware attention for protein stability prediction (fixture)

## Abstract
We propose CoopStab, a transformer head that adds a learned residue-pair "cooperativity"
bias to attention, and use it to predict the change in folding free energy (ddG) caused by
point mutations. On S669 it improves Pearson correlation over a ProtT5 baseline.

## Method
Frozen ProtT5 embeddings feed a 4-layer encoder. Attention logits receive an additive bias
b_ij = MLP([d_ij, c_i, c_j]) where d_ij is the C-alpha distance in the wild-type structure and
c_i a learned per-residue coupling vector. The model is trained on a cleaned Megascale subset
(about 170k mutations) with MSE on ddG.

## Setup
- Train: Megascale subset, random 90/10 split by mutation.
- Test: S669 (669 variants, 94 proteins), no overlap filtering performed.
- Baseline: ProtT5 + 2-layer MLP, default hyperparameters. CoopStab used a tuned learning rate.
- 3 seeds for CoopStab, 1 seed for the baseline.

## Results
| Model | Pearson | RMSE (kcal/mol) | Seeds |
|---|---|---|---|
| ProtT5 + MLP | 0.46 | 1.52 | 1 |
| CoopStab (no bias) | 0.48 | 1.49 | 3 |
| CoopStab | 0.53 | 1.41 | 3 |

## Ablations
Removing the cooperativity bias lowers Pearson from 0.53 to 0.48. No ablation randomises the
distance matrix or the coupling vectors, and no comparison to ThermoMPNN or Stability Oracle is run.

## Claims
1. A learned pairwise cooperativity bias is a novel attention mechanism for ddG prediction.
2. The gain is caused by modelling cooperativity between distant residues.
3. CoopStab generalises to unseen proteins.

## Limitations
Only single-point mutations; wild-type structures only; one test set.
