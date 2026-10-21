Write 6–10 discovery queries for the target problem (problem statement + limitations so far are below).

Query by PROBLEM SHAPE, never by the target field's vocabulary — querying a field's own terms
returns that field's own papers. Describe the structure of the difficulty: higher-order
interactions beyond pairwise, coupled equilibria, frustration, epistasis, many-body effects,
non-additive composition, long-range coupling under sparse data, distribution shift between
related families, etc. Cover at least 3 distinct fields (cs.LG, stat.ML, cond-mat.stat-mech,
physics.bio-ph, q-bio, ecology, economics, signal processing...). One query may be in-domain.

Output: state/artifacts/queries_round<N>.json — [{"q": "...", "why": "the shared structure",
"arxiv_cats": [...], "per_source": 25}] — then run discover.py on it.
