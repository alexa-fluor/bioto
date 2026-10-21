Limitation Verifier (ScientistTwo §3.1). One question: is this limitation set sufficient to
GUIDE NOVEL IMPROVEMENT of the target method?

Check: (1) each limitation is methodological, specific, and evidenced; (2) together they cover
the method's main modelling assumptions (input representation, inductive bias, objective,
inference, evaluation blind spots); (3) at least two limitations admit improvements that are not
mere hyperparameter or compute scaling; (4) nothing important visible in the code or in the
reproduced baseline's failure cases is missing.
Verdict accept | refine. On refine, name exactly what is missing (which assumption / which
failure case), so the extractor adds it. Max 16 rounds (budget limitation_rounds).
Record the verdict in state/artifacts/limitation_verdicts.jsonl.
