# Autonomous Research Pipeline

ScientistTwo (Nam et al., Google Cloud AI Research, arXiv:2609.19644) methodology,
adapted for life-sciences + ML research on a constrained budget.

Modifications to the paper are marked **[MOD]**. Everything unmarked is the paper's
design and should not be changed, since that methodology is what produced 80.4% success
across 107 problems.

---

## 0. Input to the system

The paper defines the input as a **scientific problem G** = an accepted paper + its
reproducible codebase + benchmark. Not a prose description.

For this project:

| Component | What |
|---|---|
| Target paper | The paper whose state of the art you intend to beat (full text, ingested) |
| Dataset | Their released dataset |
| Codebase | Their code if released; otherwise a baseline you reproduce yourself |
| Metric + protocol | Exact evaluation definition, splits, what counts as better |
| **[MOD]** Problem statement | Short note from you: which metrics matter, acceptable tradeoffs |

**A runnable baseline is mandatory.** §3.2 opens with the Baseline Coding Agent
reproducing G's primary experiments. Without a baseline to beat, the entire
subset→full-set critic loop has nothing to compare against and the pipeline cannot run.

An elaborate problem description *without* reproducible code does not work.

---

## 1. The invariant (Listing 1)

Every stage has this shape. The orchestrator owns it; agents never improvise control flow.

```python
def stage(candidate, critic, refine, max_rounds):
    for _ in range(max_rounds):
        verdict, feedback = critic(candidate)
        if verdict == "accept":   return candidate
        elif verdict == "refine": candidate = refine(candidate, feedback)
        else:                     return None      # pruned
    return None                                     # budget exhausted
```

Agents answer one question each and return structured verdicts (use structured
outputs; never parse free text).

---

## 2. Models

| Model | Access | Role |
|---|---|---|
| **Opus 5** (`claude-opus-5`) | Claude Pro via Claude Code, headless (`driver.sh`) | Orchestrator + every irreversible judgment |
| **GPT-6 Luna** | Codex CLI (ChatGPT plan) | Code, experiments, cards, summaries, paper reading, abstract decomposition, audits, **claim judging** (§6) |
| **Claude Sonnet 5.5** (`claude-sonnet-5-5`) | Claude Code, headless, own sessions | **ScholarPeer reviewer only** (§3.5) |
| **Gemini Flash** | Google AI Studio, free tier | Retrospective-test judge only (3–6 calls per pair). Optional ScholarPeer backend (§3.5) |

Not used: Jev (nothing left for it), DeepSeek (Luna is cheaper and at least comparable),
Opus 5.5 (added a `bio` safety classifier that Opus 5 lacks).

**No Sonnet inside the orchestrator session.** Prompt caches are model-scoped, so every
Opus↔Sonnet switch inside a session re-reads the whole context at full price. The roles
Sonnet would have held there (both critics, ablation planning) are short-input judgment
calls that are cheap on Opus anyway. Sonnet runs only as the ScholarPeer reviewer, in its own
fresh sessions (`scripts/claude_call.py`), so the Opus cache is never disturbed.

### The two rules that generated every assignment

1. **Automate reversible decisions, escalate irreversible ones.**
   Pruning an idea, discarding a paper, or accepting an attribution are all irreversible and all run on Opus.
2. **Cheap models execute, never select.**
   Running experiments, extracting spans, assembling reports, and flipping ablation flags are safe.
   Deciding what gets explored or thrown away is never safe to delegate.

---

## 3. Execution model

**Claude Code only on the Claude side (Pro plan), headless. Codex CLI for all code.**

```
driver.sh  ──(one FRESH `claude -p` per step, Opus 5, effort per step type)──►  Opus 5 orchestrator
   │  reads: CLAUDE.md (cached prefix) + `state.py brief` + docs/stages/<stage>.md
   │                                     │ calls, via Bash
   │      scripts/codex_run.sh ──► Codex (implement, cards, summaries, audits, paper reader)
   │      scripts/verify.py    ──► spans.py (verbatim proof) + judge.py (Codex claim judge)
   │      scripts/scholarpeer.py ─► Sonnet 5.5 reviewer, fresh session per step (§3.5)
   │      scripts/max_call.sh  ──► separate max-effort Opus session (3 verdicts)
   │
   └── state/   STATE.json (stage, ideas, claims, budgets, activity, jobs) · artifacts/ ·
                needs_human/ · verdicts/ · usage.jsonl          ← dashboard.html reads these
```

Human gates: the orchestrator writes `state/needs_human/<name>.md` and sets
`run_status=human`; the driver stops. You answer on the dashboard (it builds the command),
`state.py resume`, and re-run `./driver.sh`. Usage design and its measurements: WORKFLOW.md §4.

### Compute

| Work | Where |
|---|---|
| PLM embedding precompute | Kaggle (16 GB), run **once** and cached to disk |
| Subset experiments, debugging, ablations | RTX 3050, **5.5 GB usable** (6 GB nominal), unlimited |
| Full-set runs needing >6 GB | Kaggle (16 GB, ~30 GPU-hr/week) |

Kaggle sessions cap at 12 h, so checkpoint everything. Agents never run on Kaggle;
quota burns while a session is open.

---

## 4. Agent-by-agent mapping

### §3.1 Generating Novel Seed Ideas

| Paper agent | Model | Notes |
|---|---|---|
| **[MOD] Mechanism Miner** *(new, runs first)* | **Opus 5** writes queries | Mechanism-shaped, cross-field |
| **[MOD] Discovery** | APIs, no model | OpenAlex / Semantic Scholar / arXiv / structure index → titles + abstracts, ≤150/round; global `--before` cutoff |
| **[MOD] Abstract selection** | **Opus 5** | Reads all abstracts. No cheap filter, since discard is irreversible |
| **[MOD] Mechanism card extraction** | **Luna** | **Faithful compression only**: problem, mechanism, formulation, evidence, verbatim spans. No interpretation |
| **[MOD] Transfer reasoning** | **Opus 5** | Reads ~30 cards, not ~30 full papers. **All cross-field abstraction happens here** |
| Limitation Extractor | **Opus 5** | |
| Limitation Verifier | **Opus 5** | "Can guide novel improvement?" → loop, max 16 rounds |
| Initial Idea Generator | **Opus 5** | h₀ addressing the limitations |
| Novelty Checker | **Opus 5** + Stage V | **[MOD]** paper used 2 Google results; ours is grounded + verified, and compared against a proposal-blind derivation frozen before ideation (IdeaScientist) |
| Idea Generator | **Opus 5** | Expands H₀ to N_seed, sorted descending by novelty score; writes the refined or replacement idea after a critic verdict |
| **[MOD] Human gate** | **You** | Biophysical plausibility (the one filter no model applies) |

**Cross-field is structural, not aspirational.** Queries go to cs.LG, stat.ML, cs.AI,
cond-mat.stat-mech, physics.bio-ph, q-bio.BM, plus NeurIPS/ICML/ICLR proceedings.
Search by *problem shape* (higher-order interactions beyond pairwise, coupled
equilibria, many-body effects, epistasis, frustrated systems), never by your field's
vocabulary. Querying your field's own terms returns your field's own papers; that is
the failure mode.

The cross-field leap happens at **query formulation**, not at filtering. Get the query
right and triage stops requiring a feat of abstraction.

**Novelty critic loop** (paper Table 1: candidate = seed ideas, critic = "Is it novel?",
refine = "Add more novel ideas"). Per candidate the Novelty Checker returns accept | refine |
discard. Refine and discard mark the original `not_novel` (never deleted) and the generator
writes a new idea; refine keeps the lineage (parent + revision, at most 2 per lineage) and must
differ from the named prior art. Accept needs a score of at least `novelty_accept` (default 0.4,
`config/problem.json`). Every candidate written spends `seed_generations` (max 25); on
exhaustion we proceed with the seeds accepted so far. Seed ordering and selection for §3.2 are
the paper's: sort by novelty, top N₀ = 2 first, one further seed per evolution round.

**[MOD] Structure index** (`scripts/idea_index.py`, registered tool `idea_index`). A paper's
*problem_definition* and *intuition* are embedded (`BAAI/bge-small-en-v1.5`, 384-d, fp16, fits
the 3050) so Discovery can search by meaning, with a `--before` cutoff and category filters.
This serves cross-field search by problem shape: a paper in another field with the same
problem structure matches even when no vocabulary is shared. Three sources feed it:
(a) the Svalbard Idea Vault (`Jerry999/SvalbardIdeaVault`, CC-BY-4.0, 2.67M arXiv papers,
mostly cs/physics; IdeaScientist, arXiv:2610.04074), a bulk download the user starts when
ready (~1.9 h, ~6.5 GB); (b) our own discovery rounds, whose abstracts Codex decomposes into
problem / challenge / intuition (`decompose --round N`), indexed only if the decomposition's
verbatim anchor sentence matches the abstract; (c) ingested full texts, via the card fields
`problem_definition`, `challenge`, `intuition` read from `paper.md`
(`schemas/card_v2.schema.json`). Decomposition is Luna's job: faithful compression, no selection.

**Where full texts get downloaded** (two trigger points in §3.1):

```
1. Opus writes queries
2. Discovery APIs -> titles + abstracts only          (no download)
3. Opus reads abstracts, selects ~20-30
4. >>> INGESTION FIRES for those DOIs <<<
5. Luna reads full texts -> structured mechanism cards
6. Opus reads cards -> transfer synthesis -> feeds Limitation Extractor / Idea Generator
7. Novelty Checker + Stage V trigger >>> MORE INGESTION <<< per cited claim
```

### §3.2 Evaluating Ideas (ACoder)

| Paper agent | Model |
|---|---|
| **[MOD] Subset Designer** *(once, at Stage 0)* | **Opus 5** (see below) |
| Baseline Coding Agent | **Luna** |
| Subset Coding Agent | **Luna** |
| Subset Critic Agent → `Good`/`Bad`/`Engineer` | **Opus 5** (paper: "better than the **reproduced** baseline?") |
| Subset Engineering Agent | **Luna** |
| Full-Set Coding Agent | **Luna** |
| Full-Set Critic Agent | **Opus 5** (paper: "better than the **original SOTA** result?" via `compare_results vs-published` + win/tie/loss over the full benchmark grid) |
| Full-Set Engineer | **Luna** |

Metric comparison itself is deterministic; the orchestrator computes it. The critic
only judges "worth more compute or not."

#### `ACoder` (the unified interface)

The paper wraps all seven agents above into **one function**:

```
h, E, C, d, r  =  ACoder(G, h)
```

§3.3 calls `ACoder` per candidate; it never orchestrates the seven agents itself.
Keep this boundary; it buys four things in the implementation:

- the evolution loop is `for h in H_k: result = ACoder(G, h)`, nothing more
- the orchestrator has **one** action type for "evaluate an idea", not seven
- retry and failure handling live at a single boundary
- one Codex session lifecycle per `ACoder` call (fresh session per idea,
  `exec resume` within its engineering sub-loop) maps directly onto one invocation

#### [MOD] Subset design (Opus decides, per problem)

Different papers need different subsets, so this is a judgment call, not a constant.
One cheap Opus call at Stage 0, with dataset statistics, the metric, and the paper's
own evaluation protocol as input. It returns either a subset definition or a refusal.

The decisive question it must answer: **can the subset distinguish a plausible
improvement from seed noise?** If the expected effect size is smaller than
subset-level variance, the subset is worse than useless because the Subset Critic will prune
good ideas on noise, silently and irreversibly.

| Verdict | Meaning |
|---|---|
| `subset: <definition>` | With the grouping, size, and the reasoning for both |
| `no_subset` | Data too small or metric too noisy; **skip straight to full-set** |

`no_subset` is a legitimate and expected outcome on small datasets. It costs more
compute per idea; it does not cost you good hypotheses.

#### [MOD] Reproducibility by construction

The paper prompts its Coding Agent *during* experimentation to emit self-contained,
reproducible scripts, which is why score verification passed 49/49 with no post-hoc
repair. `prompts/implement.md` must require, every time:

- one self-contained entry script plus the exact command to run it
- all seeds pinned and recorded in `results.json`
- no hidden state: runs correctly from a clean checkout
- every reported number written to `results.json` by the script, never transcribed

### §3.3 Refining Ideas

| Paper agent | Model |
|---|---|
| Idea Evolver `AEvolve` | **Opus 5** (reads traces R<k, **Good and Bad alike**) |
| Exploration/exploitation mix | orchestrator: 1 evolved + 1 unevaluated seed by descending novelty |
| Selector Agent `ASelector` | **Opus 5** → h_best |

Traces must be **compact by construction**: Luna summarises each run into short JSON
(what changed, metrics, failure reason). Opus never reads a raw log.

This stage is 45.4% of the paper's cost and where the gains come from. Everything
else serves it.

### §3.4 Ablation Studies

| Paper agent | Model |
|---|---|
| Ablation Planner | **Opus 5** |
| Ablation Coding Agent | **Luna** |
| **Ablation Critic** `AAblCritic` → `Good`/`Refine` | **Opus 5 (non-negotiable)**. Paper: "is the component breakdown clean?" = attribution **and** pruning of components that contribute nothing |
| Full-Set Engineering Agent `AFullEng` | **Luna** |
| Result Comparison Agent | orchestrator (deterministic); **Opus 5** adjudicates ties |

The Ablation Critic is the highest-value agent in the pipeline. In the paper it
rejected a real +4.45% gain after tracing it to EMA and label smoothing rather than
the proposed architecture. A weaker model accepts that gain and you publish an artifact.

Build every component behind a feature flag during §3.2, so ablations are config
switches rather than new code.

#### The re-execution loop (do not omit this)

The paper: *"When an update occurs, ScientistTwo re-executes the ablation planning
phase on the updated candidate."*

```
plan ablations -> run them -> Ablation Critic
    Good    -> finalise h_best, proceed
    Refine  -> AFullEng produces h_new, E_new, C_new
               Result Comparison: is E_new STRICTLY better than E_best?
                   yes -> (h_best,E_best,C_best) <- (h_new,E_new,C_new)
                          GO BACK to "plan ablations"     [budget permitting]
                   no  -> discard the refinement, keep previous best, proceed
```

Bounded by `ablation_refinement` = 1, so at most one re-execution.

**Why it matters:** without the loop-back, `AFullEng` produces a refined idea that
never receives its own ablation, so the attribution verdict you ship describes the
**superseded** idea, not the one in your results. That silently voids the single most
valuable check in the pipeline.

### §3.5 Review *(manuscript dropped, review kept)*

| Paper agent | Model | |
|---|---|---|
| ~~Initial Drafter (PaperOrchestra)~~ | n/a | **[MOD] dropped** |
| **[MOD] Report Assembler** | **Luna** (Codex) | ~3pp markdown. **Tables rendered by code** |
| Peer-Reviewer `AReviewer` | **Sonnet 5.5** via ScholarPeer | Reviews the report; weaknesses + score 1–10; **< 8 triggers rebuttal** (paper threshold) |
| Rebuttal Planner `ARebPlan` | **Opus 5** | → N_t supplementary experiments |
| Rebuttal Coding Agent `ARebCoder` | **Luna** | Runs them |
| ~~Paper Enhancer~~ → Report Updater | **Luna** | **[MOD]** folds results back in, no prose polish |

Review is kept because it is a **method-improvement engine**, not writing polish.
Table 6 of the paper shows review-driven refinement turning LFR-Engram into
FCD-Engram, a genuinely better method (0.897 → 0.916).

The reviewer reads the same technical report that eventually lands on your desk.
No extra artifact is produced.

**[MOD] Literature-aware reviewer: ScholarPeer** (Goyal et al., arXiv:2601.22638). A review
that cannot search the literature cannot judge novelty or missing baselines. The reviewer is
Claude Sonnet 5.5 with Claude Code's WebSearch/WebFetch, one fresh headless session per step
(`scripts/claude_call.py`, `scripts/scholarpeer.py --backend sonnet`, the default): summarizer →
literature review → k = 3 expansion rounds → sub-domain historian → baseline scout → N_QA = 10
probing questions (novelty, plus soundness / controls / attribution / biological plausibility /
leakage), each answered with search → review generator → `schemas/verdicts/review.json`
(score 1–10; < 8 triggers rebuttal). About 20 calls per review. Every intermediate artifact is
saved under `state/reviews/<report>/` and the review resumes from them. It reads the report
`.md` only and refuses PDFs. The paper used Gemini 3 Pro + Google Search; Gemini remains an
optional backend (`--backend gemini`, `scripts/gemini.py`), but the free tier gives no search
grounding and only 20 requests/model/day, so there the backend falls back to our own search
(OpenAlex / S2 / arXiv / the structure index). Still 1 review round (§7).

**The reviewer critiques the work, not the writing.** A cheap model assembles the report,
so `prompts/review.md` must state explicitly: judge the method, the evidence, the
controls, the attribution, and what is missing. **Ignore prose quality, structure,
formatting and presentation entirely**; those are artifacts of a cheap assembler and
are not the object under review. A review that spends itself on wording produces
rebuttal experiments that fix nothing.

### §3.6 Meta-Review

| Paper agent | Model |
|---|---|
| Meta-Review Agent `AMeta` → `Accept`/`Refine` | **Opus 5** |
| `AFullEng` refinement | **Luna** |
| **Result Comparison → strictly superior?** | orchestrator (**hard gate, keep exactly**) |

**[MOD]** Set the bar at "worth a researcher's time to read", not the paper's ICLR-8.
You are the real review.

#### Both branches (the positive one was missing)

```
Meta-Review -> Accept  -> finalise. Done.
            -> Refine  -> AFullEng produces h_new, E_new, C_new
                          Result Comparison: STRICTLY better than E_best?

   NO  -> discard the refinement, terminate on the previous best.
          Prevents optimising for reviewer preference over performance.

   YES -> update (h_best, E_best, C_best), then RE-EXECUTE DOWNSTREAM:
            1. ablation planning + execution   (the idea changed; old ablations
                                                 describe a method you no longer have)
            2. report assembly
            3. review cycle (fresh review round, new artifact)
```

Bounded by `meta_refinement` = 1, so the whole downstream re-run happens at most once.

Same failure mode as §3.4: an accepted refinement that inherits stale ablations ships
an attribution verdict for the wrong method. The paper re-runs these stages for
exactly this reason.

### CoE Integrity Audits

| Check | Model | |
|---|---|---|
| Score verification | **Luna** reruns cold; orchestrator diffs | keep |
| Specification compliance / reward hacking | **Luna** flags, **Opus 5** adjudicates | paper runs it **immediately after each experiment** (validation filter), not only post-hoc → inside ACoder (`prompts/spec_check.md`) |
| Protocol immutability (paper App. B, I2) | `scripts/protocol_lock.py` | **structural**: eval code + data hash-locked at Stage 0, checked after every run |
| Reference verification | **Stage V** (claims) + `verify_refs.py` (bibliography) | **[MOD]** strengthened: claims verified at ideation; report references checked before review |
| Method–code alignment | **Luna** audits, **Opus 5** adjudicates | keep, as idea↔code |

---

## 5. [MOD] Ingestion (a cached service, not a phase)

Called **on demand** by §3.1 (0.5, novelty), Stage V, and §3.3. Never a batch job.

```
DOI -> cache hit? return
     |
     +-1  arXiv LaTeX source              <- best: zero extraction error (tables parsed from \tabular)
     +-2  bioRxiv / medRxiv
     +-3  Europe PMC OA JATS XML         <- publisher-typeset tables, no extraction step
     +-4  Unpaywall  (finds legal OA copies of apparently-paywalled DOIs)
     +-5  Crossref text-mining links
     +-6  Wiley TDM API (WILEY_API_KEY)
     +-7  publisher citation_pdf_url meta tag (no browser)
     +-8  authenticated / IP-based browser session (scripts/login.py)
     +-9  unavailable -> logged to logs/fetch_failures.jsonl; claim cannot be load-bearing

  validate   %PDF magic bytes                             <- HTTP 200 != a PDF
  extract    Docling    -> paper.md, sections, captions, tables
             pdfplumber -> second opinion on table count/shape (cross-validation)
             PyMuPDF    -> figures/*.png + caption pairing
  references OpenAlex / Crossref BY DOI  <- structured, not parsed from the PDF
  cache/{key}/
```

**Models never see raw downloads.** The PDF, LaTeX tarball or XML lands in
`cache/<key>/source/`, which no prompt references; content prompts say "Never open files under
`source/` or any `.pdf`". A model sees a full text only as `paper.md` + `tables/*.csv` +
`figures/*.png`, and figures only through `codex exec -i`.

**Two-tier retrieval.** Discovery returns hundreds of abstracts for free; only the
~20–30 Opus selects ever get downloaded and parsed. This also makes rate-limiting a
non-issue: tens of papers over weeks, not hundreds in an afternoon.

**Resolve order matters.** Steps 1–3 are free, legal, and give better text than any
PDF extraction. Unpaywall in particular catches a large fraction of apparently
paywalled papers (author manuscripts, repository deposits, preprints). Crossref and the Wiley
TDM API cover publisher full text that is licensed for mining. Elsevier ScienceDirect is not
wired: the key works for Scopus, but full-text APIs return 401/403 until the IISc library
provides an institutional token (`ELSEVIER_INSTTOKEN`). On campus, institutional access is
IP-based; ScienceDirect blocks automated browsers.

**Seed warm start:** the target paper + its direct references (~20–30) at Stage 0.
These double as the ingestion test set, since you already know what those tables say.

### Table validation (deterministic, not a model)

| Check | How |
|---|---|
| Structural | Row/col counts consistent, no ragged rows |
| Type | Numeric columns parse; flag stray `—`, `*`, footnote markers |
| Arithmetic | Row/column totals reconcile; means match their columns |
| **Cross-extractor agreement** | Run **two** extractors, diff the output |

Cross-extractor agreement is the strongest signal and costs nothing. Disagreements get
a VLM spot-check via `codex exec -i` (crop the table region, pass the extracted CSV,
"do these match?") then your eyes.

### Figures

1. Extract all captions (Docling, free text)
2. Caption triage decides which figures are worth looking at (typically 1–2 of 6
3. **Codex** (`codex exec -i`) for the bulk (triage, trend reading, figure typing)
4. **Opus 5 by hand** for the 5–10 architecture diagrams that actually motivate an idea

Always send the caption with the image. Crop multi-panel figures per panel.

**Known gap:** a quantitative claim that exists only as a plotted curve, with no table
and no released data, cannot be reliably recovered automatically. Find the repo, check
supplementary, or read it yourself.

---

## 5b. [MOD] Tool registry (dynamic action space)

Adopted from iBioGenie (Chen et al. 2026, iCloudBiofoundry). Their key design point:
**never load every tool into the agent's context**; discover, inspect, and invoke on demand.
They run ~30 tools/databases this way.

`tools/registry.json`, one entry per tool (real entry):

```json
{
  "id": "mmseqs2_cluster",
  "purpose": "cluster sequences by identity; homology-aware train/val/test splits and leakage checks",
  "tags": ["sequence", "identity", "homology", "split", "leakage", "cluster"],
  "inputs": {"fasta": "path"},
  "invoke": "python scripts/leakage_split.py cluster {fasta} --out {out} --min-id {min_id}",
  "resources": {"gpu_gb": 0},
  "validate": "python tools/adapters/validate_builtin.py mmseqs",
  "validated_on": "tests/fixtures/20_families.fasta",
  "validated_at": "2026-10-10"
}
```

**Ideation reads only `registry.py index`** (id, one line, GPU), costing ~10 tokens per tool.
Discover among registered tools with `registry.py search <words>`, inspect with `show`
(contract + recent run/repair history), run with `invoke` (every run logged to
`tools/history.jsonl`; two consecutive failures quarantine the tool for repair).
Registered now (all fixture-validated): MMseqs2 clustering, the NLI classifier (kept as an
optional judge), UniProt and AlphaFold DB fetchers, the structure index, and three
synthetic-biology standards adapters: `seq_standards` (GenBank / EMBL / FASTA / SwissProt
read, write and convert, plus NCBI fetch by accession), `sbol3_io` (SBOL3 read, write and
validate, so a design leaves the pipeline in the interchange standard other tools accept) and
`igem_rfc` (BBF RFC[10] / RFC[12] / RFC[25] assembly-standard compliance: forbidden and
discouraged restriction sites on both strands, and prefix/suffix flanking). Everything else is
added on demand.

**Why the standards adapters are registered rather than assumed.** A dynamic action space can
in principle fetch anything, but "it could call GenBank" is a mechanism, not a capability: until
an adapter exists with a passing fixture, nothing in the pipeline can read a GenBank record.
These three are the formats this work actually touches, so they are present, validated and
discoverable through `registry.py search` like any other tool.

### When an idea needs a tool that isn't registered

This is the path that makes "run AlphaProteinNovo" possible rather than aspirational:

```
idea requires tool T
  -> registry.py search: already registered?           yes -> invoke
  -> tool_catcher.py "<capability>": bio.tools, HuggingFace, GitHub, bioconda -> Opus picks
  -> resource gate FIRST: does T fit ~5.5 GB (3050, fp16) or 16 GB (Kaggle)?
       no, and no smaller variant  -> idea marked infeasible, logged, pruned
  -> Codex (prompts/tool_add.md): isolated env tool-<id>, tools/adapters/<id>.py, known-answer fixture
  -> registry.py add: RE-RUNS the fixture, refuses to register on failure
       fails twice -> escalate to human, do NOT silently proceed
  -> idea proceeds
```

**The validation step is mandatory.** An unvalidated tool that runs but produces
subtly wrong output is the same failure class as a silently mis-parsed table; it
corrupts everything downstream and reports no error. Every adapter ships with a
fixture whose correct output is known.

**Infeasible is a legitimate verdict.** A 15B-parameter model does not fit your
hardware. The idea gets status `infeasible`, stays in `traces/` with the reason, and
feeds the Idea Evolver like any other failure, so the Evolver can then propose a variant
that does fit.

### `BACKLOG.md` (the compute-blocked queue)

Every `infeasible` idea is **also** appended to `BACKLOG.md` at the project root, so
it is one file away when you get cluster access. Never buried in a trace directory.

```markdown
## h7: <idea title>
- **Blocked by:** needs ~24 GB VRAM; no variant under 6 GB preserves the mechanism
- **Logged:** 2026-11-02, evolution round 2
- **Would need:** 1x A100 40GB, est. 6h
- **Where to resume:** traces/t_014/ (idea.json, partial adapter in runs/h7/)
- **Why it was worth trying:** <the Evolver's reasoning, verbatim>
- **Smaller variant attempted?** yes -> h7b, ran, underperformed (traces/t_019)
```

The orchestrator appends on every `infeasible` verdict. Two rules: never delete an
entry, and always record whether a scaled-down variant was tried; that is what tells
you later whether the idea failed on merit or only on hardware.

---

## 6. [MOD] Stage V (claim verification)

Runs wherever a claim is made: mechanism mining, novelty check, ideation, rebuttal.

```
claim + cited DOI
  -> ingestion service (cache or fetch)
  -> Luna (Codex) quotes a span from paper.md
  -> scripts/spans.py proves the span is VERBATIM in paper.md
  -> scripts/judge.py: Codex, fresh ephemeral session per batch of <=20, sees ONLY
     (premise span, claim) -> supported | not_addressed | contradicted (+ confidence, reason)
  -> not supported  =>  claim struck
                        Opus decides whether the idea depends on it; if so the idea dies HERE
                        (stage 1), not after three weeks of experiments
  -> contradicted   =>  always surfaced to the human
```

**Why a different model family judges.** The model that writes claims (Opus) must not rule on
whether the evidence suffices. Codex is a different family, runs on the ChatGPT plan, and sees
no provenance: only the span and the claim. This targets the observed failure: *real paper,
real title, resolving DOI, fabricated claim.* Checking that a citation exists does not catch it.

| Claim type | Acceptable evidence |
|---|---|
| Quantitative ("X achieves Y on Z") | **Table or text only** (never figure-derived) |
| Methodological ("X uses mechanism M") | Text, or figure + caption (flagged lower confidence) |
| Mechanism inspiration (§3.1 mining) | Figure + caption acceptable (motivates, does not ground) |

### The judge and its calibration

`scripts/verify.py` uses `--judge codex` by default (`--judge nli` remains: the local
DeBERTa-v3-large classifier in `scripts/nli.py`, `MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`,
kept as a fallback). verify.py **refuses the Codex judge without `state/judge_calibration.json`**
and warns if `prompts/judge_claim.md` changed since calibration (sha256).

Calibration (`python scripts/calibrate.py run --judge codex`) uses 375 expert-labelled
SciFact pairs (Wadden et al. 2020, CC BY-NC 2.0; built by `scripts/build_calibration.py`):
150 supported, 150 not_addressed (100 hard same-abstract negatives, 50 NEI), 75 contradicted.
Result: **supported precision 1.00 (55/55), Wilson 95% lower bound 0.935, supported recall
0.367.** Most misses are SciFact supports that need inference beyond the quoted sentence, which
the judge rejects by design. For comparison the NLI classifier's recall ceiling was 0.44 (0.38
at precision 0.98). Open item: a "supported with inference" label, to be considered after the
first run.

**Asymmetric threshold, by design.** A false `supported` admits a fabricated premise and costs
weeks; a false `not addressed` costs one manual check. We tune for precision on `supported`
and accept the recall loss. **`contradicted` is a signal, not a rejection:** a cited paper
actively contradicting the claim is either a misreading or something genuinely interesting.

Why the old reason for general NLI no longer applies: mining is deliberately cross-field
(cond-mat, stat.ML, cs.AI alongside biology), and an LLM judge degrades more gracefully
across domains than SciFact-trained models, while the premise stays short and one span at a time.

---

## 7. Budgets (Appendix A.2)

| Loop | Budget |
|---|---|
| Limitation extraction | 16 rounds |
| `N_seed` (seed pool size) | **10** (see note) |
| `N₀` (ideas run in round 0) | **2** seeds (no evolved ideas exist yet) |
| Ideas per evolution round | 2 (one unevaluated seed + one evolved) |
| Evolution rounds | max 4, early stop at 4 successes |
| Engineering refinement per idea | max 2 |
| Ablation-driven refinement | max 1 |
| Peer review | **[MOD] 1 round** (paper allows 2) |
| Review-driven refinement | max 1 |
| **[MOD]** Discovery candidates per round | ≤150 abstracts |
| **[MOD]** `seed_generations` (candidates written in the novelty loop) | max 25 |

**Why 1 review round, not 2:** the paper's own held-out evaluator (Stanford Agentic
Reviewer) *dropped* from 73.5% → 69.4% acceptance at round 2, while the in-distribution
reviewer rose. That is reviewer overfitting. The §3.6 meta-refinement is immune because
of the strict-improvement gate, so it keeps its budget of 1.

Zero successes after round 4 → terminate, as the paper specifies.

**On `N_seed` = 10.** The paper names `N_seed` but gives no value in the main text or
A.2, so this is ours. Its budget consumes 5 seeds (2 in round 0, then 1 per round for
3 rounds); 10 gives the Evolver a real pool to draw from while costing nothing:
generating seed ideas is text, not experiments.

**The binding constraint is experiments, not ideas.** 2 candidates × 4 rounds = **at
most 8 evaluated ideas**, which is exactly the paper's budget. Each costs a subset run
(3050, unlimited) plus a full-set run if promoted, plus up to 2 engineering reruns.
On ~30 GPU-hr/week expect **2–4 weeks for a full evolution cycle**. If that proves too
slow, cut `evolution_rounds` to 3; do not cut the seed pool, which is free.

---

## 7b. Two structural guarantees

These are not policies. Policies get violated by agents with shell access.

### Test labels live OUTSIDE the workspace

A model that can run arbitrary code will eventually read anything readable. The
spec-violation audit catches leakage only *after* the experiment is burned.

```
~/holdout/                 OUTSIDE the project, not readable by Codex
  test_sequences.fasta
  test_labels.csv
  SHA256SUMS

project/data/
  train/   val/            the ONLY data the pipeline can see
  test_manifest.json       IDs + hashes only, NO labels
```

- Stage 0 groups by the domain's leakage criterion and assigns **whole groups**; the
  test groups are moved out of the workspace by **you**, manually, once.
- Codex sees IDs and hashes, never labels. Any idea that needs test labels mid-run is
  a spec violation by construction; it cannot even run.
- Final evaluation is a **single manual step**: you mount the holdout, run the scoring
  script, verify `SHA256SUMS` is unchanged, record the number.
- If the hash changed, the result is void. No discussion.

### Baseline reproduction: defined tolerance, defined failure

A fixed percentage is the wrong instrument because it is blind to context. A 3% gap on a
noisy metric can be fine; a 0.5% gap on a deterministic one can mean a real bug.

**Opus 5 adjudicates**, with the paper in context. It weighs:

- Does the paper report seed variance? Is the gap inside it?
- Is the metric inherently noisy, or should it be near-deterministic?
- Is the gap in a **suspicious direction**? Reproduction *better* than published is a
  red flag for leakage or a protocol difference, not good news
- Does the gap concentrate in one split/subset, or is it uniform?
- Are there known environment differences (library version, hardware, precision)?

It returns one of three verdicts, logged with reasoning:

| Verdict | Then |
|---|---|
| `reproduced` | Proceed. The gap and its explanation go into STATE.json |
| `uncertain` | **Human gate** (Opus states what it cannot resolve and what it would need) |
| `failed` | **STOP at Stage 0.** Ask the user |

The one hard rule stands: **never proceed on a number you could not reproduce.** If
the verdict is `failed`, the pipeline halts rather than trying to improve on a
baseline it does not actually have. That is a research problem, not a pipeline one.

1. **Split by the domain's leakage criterion, whole groups per split** (sequence
   identity for proteins, subject/site for clinical, scaffold for molecules, time for
   forecasting. Random splits are the single most likely source of a beautiful number
   that means nothing. Opus reviews this code specifically.
2. **Test set locked at Stage 0, touched once**, at the very end. Everything iterates
   on validation.
3. **Multiple seeds, report mean ± std.** On a small dataset, a single-seed 1–2% gain is noise.
4. **Attribution ablations in both directions:** your mechanism without the training
   tricks, and the tricks without your mechanism.
5. **Numbers never pass through a language model.** Code reads the cell; the model
   reasons about meaning.
6. **No claim without a verified verbatim span.**

---

## 9. Setup

**Keys**

| | Cost | For |
|---|---|---|
| Claude Pro | **have it** | Opus 5 orchestrator; Sonnet 5.5 for ScholarPeer |
| Codex CLI | **have it** (`Logged in using ChatGPT`) | Luna, incl. the claim judge. Fallback: `codex login --with-api-key`, ~$20 |
| Kaggle API token | free | full-set runs >6 GB |
| NCBI E-utilities key | free, 2 min | 10 req/s instead of 3 |
| Semantic Scholar key | free, optional | **in `.env`** |
| Institutional access | IP-based on campus | `scripts/login.py --check`; profile in `~/.config/research-pipeline/` |
| Google AI Studio key (`GEMINI_API_KEY`) | free tier | retrospective judge; optional ScholarPeer backend. **in `.env`** |
| `WILEY_API_KEY` | free | Wiley TDM full text (verified). **in `.env`** |

No key needed: Unpaywall (email in the request), OpenAlex, arXiv, bioRxiv, Europe PMC.

Figures need no Google key: `codex exec -i <image>` accepts images, so Codex handles figure
triage and VLM reads itself.

**Environment (no root required).** `./install.sh` creates it: a `.venv` by default, or a
micromamba env with `--micromamba` (which also brings `mmseqs2`, the one dependency pip cannot
supply). Every entry point then resolves the interpreter through `scripts/_env.sh`, in order:
`$BIOTO_PYTHON` → `.venv` → a conda/micromamba env named `$BIOTO_ENV` → the active `python3`.
Nothing assumes a particular package manager, env name, or home directory. Operational detail,
including the macOS differences (bash 3.2, no `timeout`, no `setsid`): `SETUP.md`.

Keys live in `.env` (`.env.example` is the template; the older `keys.env` is still read):
Unpaywall email, NCBI, Semantic Scholar, Kaggle, `GEMINI_API_KEY`, `WILEY_API_KEY`; optional
`INSTITUTION_LOGIN_URL`, `INSTITUTION_PROXY_PREFIX`. Loaded with `python-dotenv`, never
overriding a variable already in the environment. **Every one of them is optional**; the
pipeline installs and self-checks with an empty `.env`; each absent key costs a named capability,
not a crash. No HuggingFace token is needed (every model downloaded is public), and no Elsevier
key is read by any code (ScienceDirect full text needs an institutional token most libraries do
not issue; the browser session in `login.py` covers that case instead).

**Compute is per machine, not per problem** (`config/compute.json`, resolved by
`scripts/compute.py` and checked by `scripts/doctor.sh` before any launch step:
`local_gpu` when torch sees CUDA, else `kaggle` when credentials exist (16 GB, ~30 GPU-h/week,
free, a primary route rather than a fallback), else `cpu`, where every stage except experiments
still runs. It is deliberately separate from `problem.json`, which describes the research problem
and is hash-locked.

**No Docker, no GROBID.** Docling (pure pip) covers sections, captions and tables;
references come structured from OpenAlex/Crossref by DOI, which beats parsing them
out of a PDF. `zotero/translation-server` is **deferred** because it only serves the
paywalled tail, so measure that tail on your first ~30 papers before deciding. If
needed later: `micromamba install -c conda-forge nodejs`, still no root.

**Installed and verified** in the `pipeline` env (2026-10-10):

| | |
|---|---|
| `torch` 2.14.1+cu130 | CUDA live, RTX 3050, ~5.5 GB free VRAM |
| `transformers` 5.19.0 · `sentencepiece` 0.2.2 | optional NLI judge (DeBERTa-v3-large, 841 MB fp16) · structure-index embedder (bge-small); in `cache/hf` |
| `docling` 2.135.0 | sections, captions, tables, markdown |
| `pymupdf` 1.28.2 · `pdfplumber` 0.11.10 | figures; second-opinion table extraction |
| `playwright` 1.63.0 + Chromium | browser session fallback (`scripts/login.py`) |
| `mmseqs2` 18.8cc5c (bioconda) | homology splits + leakage checks |
| `biopython` 1.88 · `jsonschema` · `feedparser` · `lxml` · `pandas` | parsing, schema checks, arXiv feed, JATS XML |
| Claude Code 2.1.296 · codex-cli 0.161.0 | both authenticated; real calls verified |

Table cross-validation uses **docling vs pdfplumber** (both installed) rather than
camelot, which wants ghostscript and therefore root.

No `openai` SDK and no `google-generativeai`; Luna is reached through the Codex CLI,
figure vision via `codex exec -i`, Sonnet through the Claude Code CLI.

**Optional:** Zotero + Better BibTeX auto-export to JSON (then the pipeline reads the
exported index rather than the locked `zotero.sqlite`)

**Data:** the target paper's dataset · any domain foundation-model checkpoints

**Total spend: $20/mo Claude Pro + electricity.** Codex runs on the existing ChatGPT
login; ~$20 of OpenAI credit is the fallback only if that tier refuses `exec`.

---

## 10. Build order (status 2026-10-10)

| # | Step | Status |
|---|---|---|
| 1 | Ingestion service (arXiv LaTeX, Europe PMC XML, PDF; references by DOI) | **built, tested** on real papers |
| 2 | Orchestrator skeleton (state, Listing 1, gates, driver, dashboard) | **built**; driver flags verified with real calls; first live run pending |
| 3 | Stage 0 (baseline, protocol lock, holdout, splits) | **tools built + tested**; needs your target paper |
| 4 | Stage V: Codex claim judge, calibrated on SciFact | **built, calibrated** (§6) |
| 5 | §3.1–3.4: one cycle on a deliberately simple idea | 30 prompts in `prompts/`, all final |
| 6 | §3.5–3.6 + audits | prompts + checkers built; ScholarPeer reviewer built and validated on a reduced run |

Do not build review before evolution. If the evolution loop does not work, review has
nothing to review.

---

## 11. Deliverable: what the final report must contain

1. The idea, stated precisely (mechanism, not marketing)
2. Baseline reproduction: your numbers vs the paper's published, gap explained
3. Main results: all metrics, all splits, mean ± std across seeds
4. Ablation table: each component added one at a time
5. **Attribution verdict in writing**: did the gain come from the proposed mechanism,
   or from EMA / label smoothing / wider model / longer training?
6. **Failure log**: every idea tried and rejected, with trace and reason
7. Reproduction instructions: exact command, file, checkpoint

Item 6 is the one people discard and shouldn't: the limitations and discussion
sections of your eventual paper come almost entirely from knowing what didn't work,
and §3.3 generates it for free.

---

## 12. Fidelity audit vs the papers (2026-10-10, full re-read incl. ScientistTwo Appendix B–C)

Corrections made so the build matches the paper (everything else already did):

| Paper says | Was | Now |
|---|---|---|
| Subset critic compares with the **reproduced** baseline; full-set critic with the **original SOTA** (Table 1) | both vs reproduced | `compare_results gate` (subset) / `vs-published` (full set) |
| Holistic benchmark: multi-dataset, multi-metric; reports win/tie/loss per dataset | single primary metric | `dataset/metric` keys, win/tie/loss table, `<metric>@mean` primary |
| Baseline reproduced **on the subset** too (E_base) | full only | Stage 0 item 9 |
| Spec-compliance filter **right after experimentation** | end-of-pipeline audit only | in ACoder, plus `protocol_lock.py check` |
| Protocol-immutability audit I2 blocks evaluator edits structurally | prompt-level rule | `protocol_lock.py` |
| Reference verification (I3) of the bibliography | claims only | `verify_refs.py` before review |
| Method–code alignment: writer **rectifies the method section** | flag only | Report Updater fixes method text to match code |
| Ablation critic also **prunes** non-contributing components | attribution only | ablation_critic.md (a) + (b) |
| Review score < 8 → rebuttal | unspecified | review.md |
| Idea generator excludes compute-scaling knobs (App. B) | unstated | seed_ideas.md |
| Limitation format: flaw / why it limits / opportunity (App. C) | unstated | schemas/artifacts/limitations.json |
| Each idea component addresses a numbered limitation (App. C) | unstated | schemas/artifacts/idea.json |

Kept **[MOD]**s, each with its reason: multi-seed mean±std (paper's example reports use seed 0);
report not manuscript; 1 review round; Opus/Codex split instead of Gemini/Claude Code; human
plausibility gate; Stage V claim verification; mechanism mining; leakage-aware splits; encrypted holdout.

### Adopted from IdeaScientist (arXiv:2610.04074), inside ScientistTwo's stages
- **Proposal-blind derivation** frozen before ideation; novelty is scored against it
  ("mechanism non-obviousness") as well as against retrieved papers. Fresh session = genuinely blind.
- **Innovator fields** in the idea schema: source inspiration, mapping, key assumption, closest
  prior + difference, main risk, novelty type.
- **Falsifiable predictions with kill conditions** per idea → become ablation plans.
- **Disconfirming search** in the Novelty Checker (borrowed mechanism + target problem queries).
- **Isolated paper reader** (`ask_paper.py`): full text never enters Opus's context; every quoted
  span is string-verified (stronger than IdeaScientist's locator receipts).
- **Structure index** over problem_definition / intuition (§4, §3.1), searchable by meaning.
Not adopted: RL-trained roles (we don't train the orchestrator), results masking (we want
results). Historical cutoffs are used for evaluation only, below.

### Retrospective test (evaluation only, not a pipeline stage)
Does §3.1 reach directions humans later took? `scripts/retro.py` takes a pair (baseline paper A,
later paper B that improved on A), runs §3.1 on A in an isolated workspace (`eval/retro/`) with
`PIPELINE_CUTOFF` = the day before B, enforced in discover, idea_index, ingest (unknown dates
excluded) and ask_paper, stops at `STOP_AT_STAGE=3.1-gate`, then has Gemini judge whether our
seeds reach B's mechanism. Operations: `eval/retro/README.md`.

### Dynamic action space (iBioGenie, corrected)
The first build was a static, hand-filled registry. Now: `tool_catcher.py` discovers unregistered
tools (bio.tools, HuggingFace, GitHub, bioconda) → Opus picks → `prompts/tool_add.md` (Codex:
resource gate, isolated env, adapter, known-answer fixture) → `registry.py add` (re-runs the fixture,
refuses on failure) → `registry.py search|show|invoke` with a per-tool run/repair history;
two consecutive failures quarantine a tool for `prompts/tool_repair.md`. ESM-2 was unregistered:
it is fetched only when an idea needs it (its adapter remains as the reference template).

---

## Appendix: Opus budget management

Biggest consumers, in order, and their mitigations:

| Consumer | Mitigation |
|---|---|
| Reading full texts in §3.1 | **Luna writes mechanism cards; Opus reads cards.** Cuts this ~90% |
| Idea evolution reading traces | Traces compact by construction (Luna summarises logs to short JSON) |
| Abstract selection | ~150 × 350 tok ≈ 50K tokens per round. One modest call |
| Limitation loop (16 rounds) | Each round small |

**The compute bottleneck paces the pipeline, not the LLM.** Four evolution rounds
cannot run in one week, since each needs full-set experiments against a 30 GPU-hr/week
quota. Opus usage therefore spreads naturally across many weekly windows.

Run `/usage` in Claude Code to see actual consumption. Measure after round 1 and
extrapolate.

**If allowance runs short mid-project**, pause rather than downgrade. Switching the
Claude-side model mid-session invalidates the cache and costs more than it saves, and
the roles at risk (Ablation Critic, critics, Selector, Meta-Reviewer) are exactly the
ones that must not be downgraded. The weekly window resets; the pipeline is resumable
by design.
