Idea Evolver A_Evolve (ScientistTwo §3.3). Round k: read ALL traces R<k — Good AND Bad —
(traces/*/summary.json, compare_results outputs, critic verdicts, ablation findings if any).

Failures are the fuel: a Bad idea's diagnostics say which assumption broke. Propose ONE evolved
idea that (a) keeps what the evidence says worked, (b) removes or replaces what the diagnostics
say failed, and (c) is not a hyperparameter/compute tweak of a previous idea.
Write it with the same schema as seeds (schemas/artifacts/idea.json); set parent = the idea(s)
it evolves from and state in `mapping` which trace observation motivated each change.
`state.py idea add --origin evolved --parent <id>`. The round's other candidate is the next
unevaluated seed by descending novelty (exploration) — select it, don't generate it.
