Novelty Checker (ScientistTwo §3.1 critic "Is it novel?"; [MOD] grounded search + IdeaScientist's
adversarial reviewer + non-obviousness). Listing 1 per candidate seed: accept | refine | discard.

For idea <id> (state/artifacts/ideas/<id>.json):
1. Disconfirming search - try to PROVE the idea is not new. 2–4 queries, each combining the idea's
   borrowed MECHANISM (source_inspiration.mechanism / statement) with the TARGET PROBLEM
   (config/problem.json). Write them to a queries file and run `discover.py` once with
   sources openalex, s2, arxiv AND index (the structure index matches problem STRUCTURE, not wording;
   use per_source ~10, index k ~15). Ingest the 2–3 closest hits and `ask_paper.py <doi> "what mechanism
   does it use?" "does it do <idea's central step> on <target problem>?"`. Honour PIPELINE_CUTOFF
   if set (the scripts do it for you; never work around it).
2. Compare with the frozen blind derivation (state/verdicts/blind_derivation.json - you may read it
   now): does any proposal-blind candidate already reach this idea's central mechanism?
3. Score with schemas/artifacts/novelty.json. Anchors for score:
   0.0–0.2 same central mechanism as a found paper or blind candidate · 0.2–0.4 minor adaptation /
   straightforward combination · 0.4–0.6 distinct step, substantial overlap · 0.6–0.8 materially
   different · 0.8–1.0 strongly distinct and non-obvious. Reward real novelty, not novelty-by-jargon.
   obviousness: trivial_combination | routine_extension | non_obvious_step | surprising
   (upper levels only when you can name the step every blind candidate misses).
4. Verdict (Listing 1 shape):
   - accept  - the disconfirming search found nothing that already does the central step. Requires
     score >= novelty_accept (read `novelty_accept` from config/problem.json; 0.4 if absent). A score
     below the threshold can NEVER be accept. `overlap` = closest partial overlap, or null.
   - refine  - overlapping prior art exists (a found paper or a blind candidate) but a distinct
     variant is plausible. `overlap` MUST name the prior art (title/DOI or blind candidate) and exactly
     what overlaps. Only allowed while the idea's revision < 2 (read `revision` in the idea JSON,
     default 0); at revision 2 the verdict is discard.
   - discard - the central mechanism already exists in a found paper or in the blind derivation, and
     no distinct variant is plausible. `overlap` states where.
   Record every query you ran in `disconfirming_queries`.
Write state/artifacts/novelty/<id>.json and validate it. Then record:
- `state.py set` the idea's novelty_score (all verdicts).
- accept: nothing else; the idea stays status `seed` and counts toward N_seed.
- refine / discard: `state.py idea status <id> not_novel --reason "<verdict>: <overlap>"` (never delete).
Next step per verdict: see docs/stages/3.1-seeds.md (refine -> seed_ideas mode=refine; discard -> new unrelated idea).
