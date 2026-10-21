# Architecture

How the pieces fit, for someone who wants to extend or reuse this. Diagrams are Mermaid, so
they render in the repository browser and stay diffable. The methodology behind the choices is
`PIPELINE.md`; the operational detail is `WORKFLOW.md`; the per-stage contracts are
`docs/stages/*.md`.

The design is not ours alone. The stage structure and its critic loop follow **ScientistTwo**
(Nam et al., arXiv:2609.19644); the dynamic tool registry follows **iBioGenie** (Chen et al.
2026); the proposal-blind derivation, innovator fields and structure index follow
**IdeaScientist** (arXiv:2610.04074); the literature-aware reviewer follows **ScholarPeer**
(Goyal et al., arXiv:2601.22638). What is ours is the biology rigor layered on top —
homology-aware splits, verbatim claim verification, and the structural guarantees in §3.

One sentence first, because it explains every other decision: **everything durable lives on
disk, and each step of reasoning runs in a brand-new model session that reads it.** There is no
long-lived agent holding context. That makes a run resumable, auditable, and roughly 50x cheaper
than babysitting it from one conversation.

---

## Figures

Standalone SVGs (regenerate with `python docs/diagrams/build_diagrams.py`; PNG copies via
`docs/diagrams/render_png.sh`). Each states one claim in its title. The Mermaid diagrams below show
the same mechanisms in text-diffable form.

![Control plane: every step runs in a fresh session, everything durable lives on disk](diagrams/01-control-plane.svg)

![Research loop: a critic accepts, refines within a budget, or prunes](diagrams/02-research-loop.svg)

![Evidence path: verbatim quote plus a different model's judgement; numbers never touch a model](diagrams/03-evidence-path.svg)

![Dynamic tools: any free tool joins after four gates](diagrams/04-dynamic-tools.svg)

![Researcher journey: one browser form replaces three hand-written files](diagrams/05-researcher-journey.svg)

---

## 1. Control plane

Three unattended processes. None of them reasons; they decide *when* to call something that does.

```mermaid
flowchart TB
    subgraph disk["state/ — the only durable memory"]
        STATE["STATE.json<br/>stage · ideas · claims · budgets · jobs"]
        ART["artifacts/ · verdicts/ · needs_human/<br/>dossiers/ · usage.jsonl"]
    end

    SUP["supervise.sh<br/>keeps the driver alive<br/>zero tokens"]
    DRV["driver.sh<br/>one step = one FRESH session"]
    RUN["runner.sh<br/>validates and runs queued jobs"]

    SUP -->|"restarts if down"| DRV
    SUP -->|"run_status = human"| GATE["fresh thin session<br/>AUTONOMY.md + the one gate file"]
    GATE -->|"writes verdicts/NAME.md"| ART

    DRV -->|"reads state.py brief<br/>~500 tokens"| STATE
    DRV -->|"effort.json + models.json<br/>pick effort and model"| STEP["claude -p<br/>Opus 5 orchestrator"]
    STEP -->|"ONE step, then exits"| STATE
    STEP -->|"cost per step"| ART

    STEP -->|"all code, reading, claim judging"| CDX["codex_run.sh → Codex<br/>output only via runs/_codex/NAME.out"]
    STEP -->|"3 highest-stakes verdicts"| MAX["max_call.sh<br/>separate max-effort session"]
    STEP -->|"peer review"| SP["scholarpeer.py → Sonnet 5.5<br/>fresh session per call, web search"]
    STEP -->|"writes queue/JOB.json<br/>never executes an experiment"| RUN
    RUN -->|"registers the real pid"| STATE
    DRV -->|"next_action = wait<br/>poll pids in bash, no model"| DRV
```

Why it is shaped like this:

- **Fresh session per step.** The prompt cache is keyed on content, not session, so a new
  session reads the stable prefix from cache; `--continue` would re-read a growing history every
  turn and degrade as it fills.
- **Agents never execute experiments.** They write a job descriptor; `runner.sh` validates it as
  untrusted input (argv array only, no shell metacharacters, script must live under
  `runs/`, `scripts/` or `tools/`, path confined to the project) and runs it.
- **Codex transcripts never enter Claude's context.** One wrapper, one output file.
- **Two consecutive failed steps open a human gate** instead of burning allowance in a loop.

## 2. Research loop

ScientistTwo's stages. Every stage has the same shape — **critic → accept | refine (bounded) |
prune** — and the orchestrator owns that control flow; agents only answer one question each.

```mermaid
flowchart LR
    S0["0-setup<br/>baseline reproduced<br/>protocol locked"]

    subgraph gen["3.1 generate"]
        M["mining<br/>cross-field queries"] --> L["limitations<br/>max 16 rounds"]
        L --> SD["seeds + novelty critic<br/>N_seed = 10"]
        SD --> HG{{"human gate<br/>biophysical plausibility"}}
    end

    subgraph ev["3.2 / 3.3 evaluate and refine"]
        AC["ACoder per idea<br/>subset critic → full-set critic"]
        EVO["evolver<br/>reads ALL traces, Good and Bad"]
        SEL["selector<br/>→ h_best"]
    end

    ABL["3.4 ablation critic<br/>attribution AND pruning"]
    REV["3.5 report + ScholarPeer review<br/>score below 8 → rebuttal"]
    META["3.6 meta-review"]
    AUD["audits<br/>I1 scores · I2 protocol · I3 refs · I4 method-code"]

    S0 --> M
    HG --> AC
    AC --> EVO
    EVO -->|"max 4 rounds, stop at 4 successes"| AC
    AC --> SEL --> ABL
    ABL -->|"Refine + strictly better<br/>→ re-plan ablations"| ABL
    ABL --> REV --> META
    META -->|"Refine + strictly better<br/>→ re-run 3.4 and 3.5"| ABL
    META -->|"Accept"| AUD
```

The two loop-backs are not decoration. Without them a refinement ships the **superseded**
idea's attribution verdict — the single most valuable check in the pipeline, silently voided.
Each is bounded to one re-execution.

## 3. Evidence path

Two independent guarantees, because a prompt-level rule is not a guarantee once an agent has a
shell.

```mermaid
flowchart TB
    subgraph claims["Stage V — no claim without verified evidence"]
        C["claim + cited DOI"] --> ING["ingest.py<br/>arXiv LaTeX → EuropePMC XML → Unpaywall<br/>→ Crossref → Wiley TDM → browser session"]
        ING --> MD["cache/KEY/paper.md + tables/*.csv<br/>raw PDF stays in source/, no prompt reads it"]
        MD --> SPAN["Codex quotes a span"]
        SPAN --> PROOF["spans.py<br/>is it VERBATIM?"]
        PROOF -->|"no"| STRUCK["struck: fabricated or misattributed"]
        PROOF -->|"yes"| JUDGE["judge.py — Codex, ephemeral,<br/>sees ONLY span + claim"]
        JUDGE --> V{"label"}
        V -->|"supported"| OK["usable"]
        V -->|"not_addressed"| STRUCK
        V -->|"contradicted"| HUM["always surfaced to the human"]
    end

    subgraph numbers["Numbers never pass through a language model"]
        RES["results.json<br/>written by the experiment script"] --> CMP["compare_results.py<br/>gate · vs-published · win/tie/loss"]
        CMP --> OPUS["the critic reads this output,<br/>never a log"]
        LOCK["protocol_lock.py<br/>sha256 of eval code + data + problem.json"] -->|"checked after EVERY run"| OPUS
        LEAK["leakage_split.py<br/>MMseqs2 homology audit"] --> OPUS
    end
```

- The model that **writes** claims never judges them: a different family, in an isolated
  session, with no provenance. This targets the observed failure — real paper, real DOI,
  fabricated claim — which checking that a citation *exists* does not catch.
- The judge refuses to run until it has been **measured** on 375 expert-labelled SciFact pairs,
  and warns if its prompt changed since. Precision on `supported` is tuned to 1.00 and recall
  sacrificed, because a false `supported` costs weeks and a false `not_addressed` costs one
  manual check.
- The protocol lock is structural, not a rule in a prompt. ScientistTwo's own AutoSOTA
  comparison shows the failure it blocks: a reported +2.25% that came from editing how the
  evaluator displays activations, with the model untouched. A list of prohibitions in a prompt
  did not stop that; a hash does.

## 4. Who decides what

Two rules generated every assignment: **automate reversible decisions, escalate irreversible
ones**, and **cheap models execute, never select**.

| Role | Model | Why there |
|---|---|---|
| Orchestrator; every irreversible judgment — pruning, selection, attribution | **Opus 5** (`claude-opus-5`) | an accepted attribution or a pruned idea cannot be undone |
| Plumbing steps of the same orchestrator — ingest, discover, launch, collect, report assembly | **Opus 5.5** (`claude-opus-5-5`) | same role, cheaper routing; kept off biological content because its safety classifier can refuse legitimate life-science work |
| **All** code, experiments, mechanism cards, trace summaries, paper reading, **claim judging** | **Codex** | execution is verifiable; and a different model family must judge the claims Opus wrote |
| Peer reviewer (ScholarPeer, with web search) | **Sonnet 5.5** | a review that cannot search the literature cannot judge novelty or missing baselines |
| Retrospective evaluation judge; optional review backend | **Gemini Flash** | independent of the idea generator; free tier is enough |

Two things this table is easy to misread:

- **Opus never writes code — neither does Sonnet.** Codex is the only author of code, scripts,
  patches and documentation. Opus instructs and decides; it authors nothing but judgements
  (verdicts, specs, gate decisions). Sonnet appears in exactly one place, the reviewer.
- **The Opus 5 / Opus 5.5 split is not "biology versus code".** Both run *the orchestrator*,
  making decisions; the split is only which steps carry biological content
  (`config/models.json`). `max_call.sh` verdicts and `supervise.sh` gate sessions are pinned to
  `claude-opus-5` for the same reason.

Delegation from the orchestrator goes through `scripts/codex_run.sh` and nothing else: the
driver launches it with `--tools "Bash,Read,Write,Edit,Glob,Grep"`, so it has no agent-spawning
tool and cannot hand work to a Claude subagent.

**Gemini is not part of a research run.** It is reached only by `scripts/gemini.py`, from
`scripts/retro.py` — the retrospective evaluation harness, which measures the pipeline rather
than running it — and from the optional `scholarpeer.py --backend gemini`. Its value there is
precisely that it touches nothing else: judging whether our seed ideas reached a later paper's
mechanism is not a judgement the idea generator's own family should make.

## 5. Compute, per machine

```mermaid
flowchart LR
    CFG["config/compute.json<br/>backend: auto"] --> RES["compute.py resolve"]
    RES -->|"torch sees CUDA"| LG["local_gpu<br/>gpu_launch.sh"]
    RES -->|"no CUDA + Kaggle token"| KG["kaggle<br/>kaggle_run.py submit<br/>16 GB · ~30 GPU-h/week"]
    RES -->|"neither"| CPU["cpu<br/>ideation, literature, review only"]
    LG --> DOC["doctor.sh<br/>preflight before any launch step"]
    KG --> DOC
    CPU --> DOC
    DOC -->|"FAIL"| HG2["human gate, with the failing check named"]
```

Deliberately separate from `problem.json`, which describes the research problem and is
hash-locked. Hardware is a property of the machine, not of the science. A GPU-less machine is a
supported configuration, not a degraded one.

## 6. Dynamic action space

Tools are never preloaded into a model's context — discovered, inspected, invoked on demand
(~10 tokens per tool for the index), after iBioGenie's dynamic action space.

```mermaid
flowchart LR
    NEED["an idea needs tool T"] --> SRCH["registry.py search"]
    SRCH -->|"registered"| INV["registry.py invoke<br/>every run logged to history.jsonl"]
    SRCH -->|"not registered"| CATCH["tool_catcher.py<br/>bio.tools · HuggingFace · GitHub · bioconda"]
    CATCH --> PICK["Opus picks"] --> GATE2{"fits the VRAM budget?"}
    GATE2 -->|"no"| INF["status infeasible<br/>+ BACKLOG.md entry"]
    GATE2 -->|"yes"| ADD["prompts/tool_add.md → Codex<br/>isolated env + adapter + known-answer fixture"]
    ADD --> REG["registry.py add<br/>RE-RUNS the fixture, refuses on failure"]
    REG --> INV
    INV -->|"2 consecutive failures"| QUAR["quarantined for repair"]
```

**Every adapter ships a fixture whose correct answer is known independently**, because an
unvalidated tool that runs and produces subtly wrong output is the same failure class as a
mis-parsed table: it corrupts everything downstream and reports no error. Shape checks are not
validation.

Registered today, each with its fixture: homology clustering (MMseqs2), the NLI claim
classifier, UniProt and AlphaFold DB fetchers, the problem-structure index, and three standards
adapters — `seq_standards` (GenBank/EMBL/FASTA/SwissProt + NCBI), `sbol3_io` (SBOL3 read, write,
validate), `igem_rfc` (RFC10/12/25 assembly-standard compliance).

## 7. Extending it

| You want to | Do this |
|---|---|
| Run it on your own problem | `config/problem.json` + `inputs/` — see `inputs/README.md`. Nothing else is problem-specific |
| Add a tool | `prompts/tool_add.md` is the contract. Fixture with a known answer is mandatory; `registry.py add` enforces it |
| Add a data standard | Copy `tools/adapters/igem_rfc.py`: pure-stdlib adapter, fixture declaring hand-checked answers in a readable file, then `registry.py add` |
| Change a judgment standard | the 7 judgment prompts in `prompts/`. `max_call.sh` refuses any still marked `status: DRAFT`, so a half-agreed standard cannot make an irreversible call |
| Add a pipeline stage | a card in `docs/stages/`, a `next_action` type in `config/effort.json` and `config/models.json`, and a schema in `schemas/` |
| Swap a model | `config/models.json`. Keep the family split: whoever writes claims must not judge them |
| Check your setup | `python scripts/selftest.py` — offline, read-only, starts no model |

Two invariants to preserve if you change anything: **numbers never pass through a language
model**, and **no claim without a verbatim span a different model family marked supported**.
Everything else is negotiable.
