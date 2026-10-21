# Operations — how the pipeline actually runs

Companion to `PIPELINE.md` (the methodology). This file is the wiring, as built and tested
on this machine on 2026-10-10. Everything here exists; anything not yet run for real is marked.

---

## 1. The three processes

| Process | Binary | Auth | Job |
|---|---|---|---|
| Orchestrator + every judgment | `claude` 2.1.296, model **`claude-opus-5`** | Claude Pro | Selection, critics, attribution — never Opus 5.5 (its bio classifier can block this work) |
| Implementation | `codex` 0.161.0 | ChatGPT login | Code, experiments, mechanism cards, trace summaries, paper reading, abstract decomposition, audits, claim judging (`scripts/judge.py`) |
| Reviewer | `scripts/scholarpeer.py` | Claude Pro | Sonnet 5.5 (`claude-sonnet-5-5`) with WebSearch/WebFetch, one fresh headless session per step; the only place Sonnet runs |

Claude Code is the only Claude surface (no claude.ai chat, no Cowork). It calls Codex itself,
through one wrapper, so Codex transcripts never enter Claude's context.

---

## 2. Running it

```bash
./install.sh                  # once; see SETUP.md
./bioto serve                 # dashboard at http://localhost:8000/dashboard.html
./bioto run --steps 5         # first run: watch the dashboard + state/usage.jsonl
./bioto run                   # long run
./bioto stop                  # stop after the current step
./bioto status                # where it is, in English;  ./bioto gate  if it is blocked on you
```

`bioto` is a thin front end over the same scripts (`bioto_cli.py`); `./driver.sh`, `./serve.sh`
and `python scripts/<name>.py ...` all still work unchanged.

No manual `activate` step: every entry point sources `scripts/_env.sh`, which finds the
interpreter (`$BIOTO_PYTHON` → `.venv` → `$BIOTO_ENV` conda/micromamba env → active `python3`)
and shims what a stock macOS lacks (`timeout`, `setsid`, GNU `ps`/`date` flags). A machine with
no usable environment gets one actionable error, not a failure deep inside a step.

Evaluation of §3.1 against later literature (not a stage): `eval/retro/README.md`.

When the pipeline needs you it stops with `run_status = human`. The dashboard shows the
question in a purple panel; *Copy command* gives you a ready-to-paste block that writes
`state/verdicts/<name>.md`, runs `state.py resume` and restarts the driver.

---

## 3. How one step works

```
driver.sh
  ├─ run_status human/done/STOP?  → stop
  ├─ next_action.type == wait?    → poll experiment PIDs in bash (zero tokens), then type=collect
  ├─ effort = config/effort.json[type]            low (plumbing) | high (judgment)
  └─ claude -p (FRESH session, identical flags every step)
        prompt = `state.py brief` (~500 tokens: state + the current docs/stages/<stage>.md card)
               + prompts/step.md
        CLAUDE.md is loaded automatically → the stable, cached prefix
        Opus: sets dashboard activity → does ONE step → records it → sets next_action → exits
     usage of the step → state/usage.jsonl
  two consecutive failed steps → human gate (no allowance burnt in an error loop)
```

Durable state is entirely on disk, so a fresh session loses nothing. The three highest-stakes
verdicts (Ablation Critic, Selector, Meta-Review) never run inside a step: the step writes a
dossier and calls `scripts/max_call.sh`, a separate max-effort session (§6).

---

## 4. Usage design — measured, not assumed

Two tiny real calls (2026-10-10) established: `claude-opus-5` resolves; a stripped session's
prefix is ~4K tokens; the cache TTL is **1 hour**; a **brand-new session reads the shared
prefix from cache** (the cache is keyed on content, not on session). Hence:

| Lever | Where | Effect |
|---|---|---|
| Fresh session per step | `driver.sh` | pays for a ~500-token brief, not a growing history; no context rot |
| Identical flags + short `CLAUDE.md` | `driver.sh`, `CLAUDE.md` | the prefix is a cache read for every step within the hour |
| Slim sessions | `--disable-slash-commands --strict-mcp-config --exclude-dynamic-system-prompt-sections --tools Bash,Read,Write,Edit,Glob,Grep` | drops ~6K tokens of skill listings and MCP schemas; per-machine sections no longer break the cache |
| Stage cards | `docs/stages/*.md` | ~400 tokens instead of re-reading PIPELINE.md (~9K) |
| Effort per step type | `config/effort.json` | plumbing at low; judgment at high; 3 verdicts at max |
| Zero-token waiting | `next_action = wait` | no model runs while GPUs work |
| Isolated reading | `scripts/ask_paper.py` (Codex, low effort) | full papers never enter Opus's context |
| Codex effort | `codex_run.sh --effort low|medium|high` | cards, summaries, reading at low |
| Measured | `state/usage.jsonl` → dashboard | cost per stage, share of input from cache |
| One Claude model per session | Opus 5 in the orchestrator; Sonnet only in ScholarPeer's own sessions | no cache invalidation from model switches; no Sonnet inside the orchestrator |

If the weekly allowance runs short, pause; never downgrade the model for the critics.

---

### Model routing

`driver.sh` picks the model per step from `config/models.json` via `model_for()`. Biological steps
(reading biological content or making a research judgement) run on `claude-opus-5`; technical steps
(plumbing, code, orchestration, reporting) run on `claude-opus-5-5`. The newer model's bio safety
classifier may refuse legitimate life-science work, hence the split. Unlisted types default to
`claude-opus-5`. `PIPELINE_MODEL`, if set, overrides every step. `max_call.sh` verdicts and
`supervise.sh` gate sessions stay on `claude-opus-5`. Usage rows in `state/usage.jsonl` carry a `model` field.

## 5. Codex

All calls go through `scripts/codex_run.sh` (verified with a real call):

```bash
scripts/codex_run.sh <name> prompts/<p>.md [--schema schemas/x.json] [--resume] [--ephemeral] \
                     [--effort low|medium|high] [--what "dashboard text"] -- <task text>
# final message -> runs/_codex/<name>.out   (the only thing Opus reads)
# transcript    -> logs/codex_<name>.log
```

Gotchas found by real calls, already handled in the wrapper:
- `--skip-git-repo-check` is required (Desktop is not a git repo).
- `--approve-for-me` already selects the workspace-write sandbox; codex 0.161 **rejects** it
  combined with `-s`. Do not add `-s`.
- `--output-schema` needs strict schemas (`additionalProperties: false`, every property required).

Sessions: fresh per idea; `--resume` only inside one idea's engineering loop (max 2 rounds);
`--ephemeral` for one-shot work. A fresh Codex prompt must be self-contained.

Heavy models: Stage 0 precompute only, cached to disk; fp16 is mandatory on ~5.5 GB
(650M-class fits in fp16, 3B-class does not → Kaggle or `infeasible`). `HF_HOME=./cache/hf`
is set by the wrapper — without it downloads fail inside the sandbox and look like network errors.
Kaggle sessions cap at 12 h: checkpoint; push results as a Kaggle Dataset. (No Kaggle
launcher script exists yet — listed as an open item in README.md.)

---

## 6. High-stakes verdicts — dossiers + `max_call.sh`

```bash
python scripts/dossier.py attribution <id> --baseline B/results.json --candidate C/results.json --ablation A*/results.json
python scripts/dossier.py selector <every Good idea's results.json>
scripts/max_call.sh <call> prompts/<p>.md state/dossiers/<file>.md schemas/verdicts/<s>.json
# -> state/verdicts/<call>.json (structured) + .raw.json; usage appended to state/usage.jsonl
```

The attribution dossier's **WHAT ELSE CHANGED** table is computed from the two configs, not
written by a model — it flags training-level keys (EMA, label smoothing, width, LR, epochs…),
which is exactly what the paper's Ablation Critic caught (+4.45% from EMA + label smoothing).
`max_call.sh` refuses any prompt still marked `status: DRAFT`. `CALL_EFFORT=high` overrides
max (used for the blind derivation).

### Claim judge and reviewer

```bash
python scripts/verify.py all --idea <id>            # spans.py proof, then judge.py (Codex, batches of <=20)
python scripts/verify.py all --idea <id> --judge nli   # the old local classifier, still available
python scripts/calibrate.py run --judge codex       # re-run after ANY change to prompts/judge_claim.md
python scripts/scholarpeer.py reports/report_v1.md  # --backend sonnet (default) | gemini; resumes from state/reviews/<report>/
python scripts/idea_index.py decompose --round N    # Codex decomposes a discovery round; anchor-verified before indexing
```

`verify.py` refuses the Codex judge without `state/judge_calibration.json` and warns if the
prompt's sha256 changed since calibration. Calibration: `calibration/README.md`. A ScholarPeer
review is ~20 calls; a reduced real run (k=1, N_QA=4) took 12 calls, ~4 min, ≈ $0.8 list-price
equivalent. Gemini's free tier has no search grounding and 20 requests/model/day, so that backend
falls back to our own search. The report must be `.md`; PDFs are refused.

---

## 7. Dashboard contract

`dashboard.html` (served by `serve.sh`; `BIND=0.0.0.0` to let others on your network watch —
`keys.env`, `data/`, `.claude/` are never served) reads, every 5 s:

| File | Shown as |
|---|---|
| `state/STATE.json` → `activity` | **Right now**: who (Opus / Codex / experiment / you), what, for how long |
| `STATE.json` → `jobs`, `current_stage`, `next_action`, `budgets` | running jobs; stage map with budgets on the stage they govern |
| `STATE.json` → `ideas`, `claims`, `log`, `pending_human` | idea lineage, evidence, events, the gate panel |
| `state/usage.jsonl` | Opus steps, list-price equivalent, % input from cache, cost per stage |
| `tools/registry.json` | registered tools and their validation status |
| `logs/{discovery,fetch,toolsearch}_failures.jsonl` | fetch failures — informational only, never change the path |

Writers: `state.py activity` (Opus, first command of every step), `codex_run.sh` and
`max_call.sh` (automatically), `state.py job` (experiments), `driver.sh` (waiting).

---

## 8. Permissions — two layers

| File | Binds | Denies |
|---|---|---|
| `.claude/settings.json` | every session, incl. yours | reading `~/holdout`, the browser profile; running `holdout.py`; `rm -rf`; deleting traces |
| `config/orchestrator.settings.json` | only `driver.sh` / `max_call.sh` (`--settings`) | editing prompts, schemas, calibration, config, scripts, data, inputs, the registry |

The autonomous orchestrator therefore cannot loosen its own evidence standards; you and an
interactive session can, which is what writing the prompts together needs.

---

## 9. Layout

```
<project root>/
  README.md  SETUP.md  PIPELINE.md  WORKFLOW.md  CLAUDE.md  AUTONOMY.md  BACKLOG.md
  install.sh  driver.sh  supervise.sh  runner.sh  serve.sh  dashboard.html
  pyproject.toml  .env.example → .env (you)  LICENSE  .gitignore
  config/      problem.example.json → problem.json (you)   compute.json (this machine)
               effort.json   models.json   orchestrator.settings.json
  docs/stages/ one contract card per stage (what a fresh step reads)
  prompts/     30 agent prompts, all final (max_call.sh refuses any marked status: DRAFT)
  schemas/     Codex output schemas · verdicts/ (Opus verdicts) · artifacts/ (ideas, limitations, …)
  scripts/     _env (interpreter + portability shims) · state · compute · doctor · selftest
               ingest/resolve/extract · discover · idea_index · verify/judge/spans/nli
               calibrate/build_calibration · ask_paper · scholarpeer/claude_call/gemini · retro
               compare_results · dossier · max_call · codex_run · protocol_lock · verify_refs
               leakage_split · holdout · login · registry · tool_catcher · check_schema
               kaggle_run (Kaggle compute) · gpu_launch (local GPU)
  tools/       registry.json · history.jsonl · adapters/ (biodb · seqstandards · sbol · igem_rfc;
               _template_esm2.py = the adapter template)
  tests/fixtures/   known-answer fixtures for every registered tool
  calibration/ README.md + the SciFact-derived judge calibration set
  eval/retro/  retrospective-test harness (README.md; one isolated workspace per pair)
  state/       STATE.json · artifacts/ · needs_human/ · verdicts/ · dossiers/ · usage.jsonl
               discovery/ · tool_candidates/ · reviews/<report>/ · judge_calibration.json
               nli_calibration.json (old classifier) · protocol_lock.json
  cache/{key}/ paper.md · tables/*.csv · figures/ · card.json · digests.jsonl   (cache/hf = model weights)
               source/ = raw PDF / LaTeX / XML; no prompt references it
  runs/{idea}/ code + results.json      traces/{id}/ summary.json …      reports/
  logs/        codex transcripts · *_failures.jsonl
~/holdout/     encrypted test set (outside the project)
~/.config/research-pipeline/   institutional browser session (outside the project)
```

---

## 10. State tracker

`state/STATE.json`, written only through `scripts/state.py` (locked, atomic):

| Field | Holds |
|---|---|
| `current_stage` | `0-setup`, `3.1-mining`, `3.1-limitations`, `3.1-seeds`, `3.1-gate`, `3.2`, `3.3-evolve`, `3.3-select`, `3.4`, `3.5`, `3.6`, `audit` |
| `run_status` | `running` · `human` · `done` |
| `next_action` | `{type, spec}` — type sets the next step's effort |
| `budgets` | PIPELINE.md §7 (limitation 16, seed_generations 25, evolution 4, successes 4, engineering 2, ablation 1, review 1, meta 1, discovery 150) |
| `ideas` | id, origin (seed/evolved/refined), parent, revision, novelty, status, claims, traces |
| `claims` | text, cited DOI, type, span, judge label/confidence/reason, status |
| `activity`, `jobs` | dashboard: what is happening now, running jobs |
| `ingested`, `traces`, `best`, `pending_human`, `log` | as named |

Idea statuses — none mean deletion: `seed`, `not_novel`, `rejected_human`, `evaluating`, `engineering`,
`good`, `bad`, `infeasible`, `best`, `superseded`, `pruned_unsupported`.
Never prune `traces/`: the Evolver reads every trace, Good and Bad, and the failure log is a
deliverable.

---

## 11. Prompts

| Group | Prompts |
|---|---|
| Execution and extraction (Codex) | card, implement, summarise, report, audit, spec_check, read_paper, decompose_abstracts, judge_claim, tool_add, tool_repair |
| Ideation (Opus) | mechanism_queries, transfer, limitations, limitation_verify, seed_ideas, novelty_check, blind_derivation, evolve, ablation_plan, rebuttal_plan |
| Judgment — the evidence standards (Opus) | baseline, subset_design, subset_critic, fullset_critic, ablation_critic, selector, meta_review |
| Orchestration and review | step, review |

The seven judgment prompts encode the evidence standards that make irreversible calls, so they
are written with the researcher rather than generated. A prompt may be marked `status: DRAFT`
while that conversation is unfinished; `max_call.sh` refuses to run one, and the orchestrator
opens a human gate instead. All thirty are currently final — `./bioto check` reports any that
are not.

---

## 12. Test status (2026-10-10)

| Component | Tested how |
|---|---|
| Stage V span check, `verify.py` | real paper spans; fabricated quote struck |
| Codex claim judge | SciFact calibration (375 pairs: supported precision 1.00, 55/55, Wilson lower bound 0.935, recall 0.367); 3 synthetic claims correct |
| Ingestion: arXiv LaTeX, Europe PMC XML, PDF | real papers; metadata + references resolved |
| Crossref step | Springer paper resolved via `crossref_pdf` |
| `source/` migration | 3 entries moved; `paper.md` re-extraction identical |
| Discovery (OpenAlex, arXiv, S2) + failure logs | real queries; cross-field hits |
| Structure index | fixture; 20k vault sample; a real decomposition round (anchor match 100% on 9 records) |
| Novelty critic loop | not yet run live |
| ScholarPeer, Sonnet backend | real reduced run (k=1, N_QA=4): 12 calls, ~4 min, validated |
| ScholarPeer, Gemini backend | mock incl. no-grounding fallback; real run stopped by the 20/day free quota |
| Retro harness | setup, dry-run, judge and cutoff tests |
| `compare_results` gate / vs-published / win-tie-loss | synthetic multi-dataset results |
| `dossier.py` attribution | synthetic EMA + label-smoothing case flagged automatically |
| `leakage_split.py` (MMseqs2) | 20 synthetic families recovered; planted leak caught |
| `holdout.py` | full lock → verify → score cycle in a sandboxed home |
| `protocol_lock.py` | gamed evaluator detected |
| `verify_refs.py` | "real DOI, wrong paper" detected |
| Tool registry + catcher | 4/4 fixtures pass; search, invoke + history, catcher on 4 sources |
| `codex_run.sh` + paper reader | real Codex call; both quoted spans verified |
| Driver flags, model pin, cache reuse | two tiny real Claude calls |
| Institutional access | `login.py --check` passed on a paywalled Nature PDF (IP-based); Wiley TDM verified |
| Dashboard | headless-browser screenshots, desktop + mobile |
| **Not yet run for real** | `driver.sh` end to end; a `max_call.sh` verdict; the novelty loop |

---

## 13. First run checklist

1. Check `./bioto check` is clean (it reports any prompt still marked `status: DRAFT`).
2. Target paper, code, data in `inputs/`; `config/problem.json` from the example.
3. Lock the test set after the Stage 0 splits (`holdout.py`, by hand).
4. Optional: build the structure-index vault (`idea_index.py vault-download`, then `build --source vault`; ~1.9 h, ~6.5 GB). Your call when.
5. `./serve.sh`, then `MAX_STEPS=5 ./driver.sh`; check the dashboard and `state/usage.jsonl`
   after each step before letting it run long.

Open engineering items: an Elsevier institutional
token (`ELSEVIER_INSTTOKEN`, from the IISc library); a possible "supported with inference"
judge label after the first run.
