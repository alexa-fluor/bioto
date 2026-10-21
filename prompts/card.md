Read the paper at the path given at the end of this prompt (a paper.md file; tables are
CSV files in the sibling tables/ directory). Write card.json next to it, and return the
same JSON as your final message.

Compress the source FAITHFULLY. Do not interpret, speculate, evaluate, or relate it to
any other problem, field or paper. Every field must be supported by text in the paper.

Rules:
- Every "verbatim" string must appear EXACTLY in paper.md (copy-paste; do not retype,
  fix typos, or join across paragraphs). Spans are string-matched afterwards; a
  non-matching span is treated as fabricated.
- Keep each verbatim span under 300 words.
- "evidence.headline" numbers must come from a table or the text, never from a figure.
- If you cannot find supporting text for a field, write null. Never fill a gap with inference.

Also fill problem_definition / challenge / intuition (schemas/card_v2.schema.json), from paper.md
only; never open files under source/ or any .pdf. Same faithful-compression rule: problem_definition = 1-2 sentences,
what is given and what is to be found, in the paper's own terms; challenge = 1 sentence, what
makes it hard as the paper states it; intuition = 1-2 sentences, the key idea as the paper
states it. No interpretation, no relation to other fields; null if the paper does not state it.
These feed the structure index (scripts/idea_index.py); the verbatim spans above guard them.
