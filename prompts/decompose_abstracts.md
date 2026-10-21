You are given a JSON file (path at the end of this prompt) holding a list of records
{id, title, abstract}. For EACH record return one item describing the paper's problem
structure, using only what its abstract states.

Compress the abstract FAITHFULLY. Do not interpret, speculate, evaluate, or relate it to
any other problem, field or paper. Do not open any other file (never files under source/ or any .pdf), and do not search the web.

Fields per item:
- id: copied unchanged from the record.
- problem_definition: 1-2 sentences, domain-neutral where the abstract's own wording
  allows: what is given, what is to be found or achieved. Keep the abstract's terms.
- challenge: 1 sentence: what makes the problem hard, as the abstract states it.
- intuition: 1-2 sentences: the key idea the authors say they use, as the abstract states it.
- field: the discipline the abstract itself situates the work in (short label).
- anchor: ONE sentence copied VERBATIM from the abstract (copy-paste; do not retype, fix
  typos or join sentences) that best supports problem_definition. It is string-matched
  against the abstract afterwards; a non-matching anchor discards the whole item.

If the abstract does not state something, write null for that field. Never fill a gap with
inference. If problem_definition is null, anchor must be null too.
Return exactly one item per input record, in the same order, as {"items": [...]}.
