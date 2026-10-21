# Stage audit — CoE integrity audits (paper Table 7)
I1 score verification (Codex reruns cold; compare numbers), I2 protocol (`protocol_lock.py check`),
I3 references (`verify_refs.py`), I4 method–code alignment (Codex audit.md) — you adjudicate each with
schemas/verdicts/audit.json. Any violation → fix or void; never ship a failed audit.
Then `state.py set run_status '"done"'`. Final test-set scoring is the human's `holdout.py score`.
