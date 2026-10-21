# Setup

Works on Linux and macOS, with or without a GPU. Three commands:

```bash
git clone <this repo> && cd bioto
./install.sh
./bioto setup         # guided form in your browser; writes .env, problem.json and STEER.md for you
```

Then check what the machine can do:

```bash
python scripts/selftest.py
```

`selftest.py` is the ground truth for "is my setup working". It is offline, read-only, starts no
model, and separates **FAIL** (broken) from **skip** (an optional dependency you may not need).

---

## 0. Let it install the rest

`./bioto check` names what is missing; `./bioto deps` adds the exact fix for each, and
`./bioto install missing` runs them:

```bash
./bioto deps                 # status + the command that would fix each gap
./bioto install missing      # asks before each; --yes to skip the prompts
./bioto install mmseqs2      # or one at a time
```

It picks the recipe your machine can actually use (brew, apt, conda, pip, npm), prints every
command before running it, and **never runs sudo** — anything needing root is printed for you
instead. Claude Code's installer and Colab's sign-in need a human, so those are printed too,
never attempted.

## 1. What you must have

| | Why | Cost |
|---|---|---|
| Python ≥ 3.10 | everything | — |
| `jq` | `driver.sh` reads state with it | `brew install jq` / `apt install jq` |
| **Claude Code** | the orchestrator and every irreversible judgment | [claude.com/claude-code](https://claude.com/claude-code) |
| **Codex CLI** | writes all code, reads papers, judges claims | `npm i -g @openai/codex` |
| An email address | Unpaywall needs one in the request; it is the best source of legal open-access full text | free |

Everything else is optional and degrades gracefully. `selftest.py` tells you which stage each
missing piece disables.

**macOS note:** the local job runner (`runner.sh`) needs bash ≥ 4 for associative arrays, and
macOS ships 3.2 — `brew install bash` if you want it. The orchestrator, supervisor, dashboard and
the Kaggle compute route all run fine on stock bash 3.2, and `scripts/_env.sh` shims the missing
`timeout` and `setsid`.

## 2. Where experiments run

`config/compute.json` decides, and `backend: "auto"` resolves it for you:

```bash
python scripts/compute.py resolve     # which backend, and why
scripts/doctor.sh                     # can it actually run a job right now?
```

| Backend | When `auto` picks it | What you get |
|---|---|---|
| `local_gpu` | torch reports a CUDA device | unlimited local runs; `scripts/gpu_launch.sh` |
| `kaggle` | no CUDA, but Kaggle credentials exist | 16 GB, ~30 GPU-h/week, free; `scripts/kaggle_run.py` |
| `colab` | no CUDA and no Kaggle, but the Colab CLI is signed in | T4/L4/A100/H100 against your compute units; `scripts/colab_run.py` |
| `cpu` | none of the above | everything except experiments |

Kaggle and Colab can both be configured. `auto` names one for unattended steps and the other
stays available through its own launcher — they run concurrently, so a fold grid can be split
across both with identical seeds.

### No GPU? Use Kaggle — this is a first-class route, not a fallback

Put a Kaggle API token in `.env` (`KAGGLE_USERNAME`, `KAGGLE_KEY` from
[kaggle.com/settings/api](https://www.kaggle.com/settings/api)) and the pipeline routes experiments
to a Kaggle kernel automatically. `scripts/doctor.sh` then checks credentials, the client and your
quota instead of looking for a GPU, so `launch` steps proceed normally.

Four things to know, learned the hard way and encoded in the scripts:

1. **Clients ≥ 2.x authenticate with `KAGGLE_API_TOKEN` and silently ignore the legacy
   username/key pair.** With only the legacy pair, every write returns a bare 401 while
   *unauthenticated* reads still succeed — which looks like a key-scope problem and is not.
   `kaggle_run.py` mirrors `KAGGLE_KEY` onto `KAGGLE_API_TOKEN` for you.
2. **The API has no cancel call.** A hung kernel burns quota until Kaggle's 12 h cap or you stop
   it in the browser. So submit *small checkpointed units*, one fold per kernel, always with
   `--max-hours` (default 6, never above 8).
3. **Kaggle is throughput, not speed.** A T4 is not faster than a mid-range local card; it has
   16 GB and runs *concurrently* with your own GPU. Split a grid across both with identical seeds.
4. **Check after every batch:** `python scripts/kaggle_run.py quota` flags anything under
   `POSSIBLY STILL RUNNING`.

### Colab Pro

Google ships an official CLI, and it is what makes Colab automatable:

```bash
./bioto install colab          # pip install google-colab-cli
python scripts/colab_run.py auth   # one-time browser sign-in — a human has to do this
```

Then `scripts/colab_run.py submit <job> --code DIR --entry script.py --gpu T4` provisions a
runtime, uploads the code, runs the entry, downloads the outputs and releases the VM. Four
things to know:

1. **Accelerators are tier-gated.** A GPU runtime needs Pro or Pro+ with compute units
   remaining; most free accounts get CPU only. A `400` at allocation means no entitlement, and
   the launcher says so rather than reporting a generic failure.
2. **An idle session keeps burning compute units.** Every job stops its VM in a `finally`, on
   every path including a crash. `python scripts/colab_run.py quota` lists anything still
   holding one.
3. **`colab run` is not used**, despite being the obvious command. It is new + exec + stop in
   one, which tears the VM down before results can be copied off it. The launcher does the four
   steps itself so outputs come back.
4. **The CLI's execution timeout defaults to 30 seconds.** `--max-hours` is always passed
   explicitly; a training job would otherwise be cut off mid-epoch.

An Apple Silicon Mac has MPS, which the pipeline deliberately does **not** use as a training
backend: the protein models here need CUDA kernels, and a silent MPS run would not be comparable
to a published CUDA baseline. `compute.py` says so in its reasons rather than quietly choosing it.

## 3. Your research problem

`./bioto setup` does all of this through a form in your browser (no hand-editing). The manual route
below is for people who prefer files.

```bash
cp config/problem.example.json config/problem.json   # then fill it in
cp inputs/STEER.example.md     inputs/STEER.md       # the brief, in your own words
```

The pipeline's input is **a paper + its runnable code + its benchmark**, not a prose description
(`inputs/README.md`). A reproducible baseline is mandatory: without a number to beat, the
critic loop has nothing to compare against.

`config/problem.json` is hash-locked by `protocol_lock.py` after the baseline reproduces, and the
autonomous orchestrator is denied write access to it. Get it right before Stage 0 finishes;
changing it later is a detected spec violation, by design.

## 4. Running

Everything goes through one command. `./bioto` works straight from a checkout; after
`pip install -e .` it is on your PATH as `bioto`.

```bash
./bioto init --project my-project   # fresh workspace
./bioto serve                       # dashboard, http://localhost:8000/dashboard.html
./bioto run --steps 5               # first run: watch every step
./bioto status                      # where the run is, in English
./bioto stop                        # stop after the current step
```

When the pipeline needs a decision from you it stops and says so:

```bash
./bioto gate      # the question, and exactly how to answer it
./bioto resume    # after you have written the verdict file
```

Unattended, with human gates adjudicated by fresh thin sessions under `AUTONOMY.md`:

```bash
nohup ./bioto watch > logs/supervise_run.log 2>&1 &
touch state/SUPERVISOR_STOP     # to stop
```

The underlying scripts are unchanged and still work directly (`./driver.sh`,
`python scripts/state.py ...`) — `bioto` is a convenience, not a gatekeeper.

**Do not babysit a run from a long-lived interactive session.** On the first real run the four
driver steps cost $6.26 total, while one long-lived context re-sent on every tick dominated the
bill. The fresh-session design is the cost control; `supervise.sh` preserves it.

## 5. Optional extras

```bash
pip install -e ".[ml]"          # torch, transformers: NLI judge, structure index, local training
pip install -e ".[extract]"     # docling, pymupdf, pdfplumber: PDF -> markdown + tables
pip install -e ".[standards]"   # pysbol3: SBOL3 read/write
pip install -e ".[browser]"     # playwright: institutional full text
pip install -e ".[all]"         # everything (~3 GB)
```

| Extra | Unlocks | Without it |
|---|---|---|
| `ml` | local NLI judge, structure index, local training | Codex judges claims (the default anyway); discovery is keyword-only |
| `extract` | full text from PDFs | arXiv LaTeX, Europe PMC XML and bioRxiv still work — often better |
| `standards` | `sbol3_io` registered tool (SBOL3 read/write/validate) | GenBank/EMBL/FASTA still work (`seq_standards`, biopython is core), and so does `igem_rfc`, which is pure stdlib |
| `browser` | paywalled full text via your library session | those papers become non-load-bearing, which is recorded, not hidden |
| `vault` | 2.67M-paper structure index (~1.9 h, ~6.5 GB) | discovery works; cross-field search is keyword-only |

`mmseqs2` is not pip-installable. It powers homology-aware splits and leakage checks — the single
most important guard against a beautiful number that means nothing. Get it with
`./install.sh --micromamba`, or `conda install -c bioconda mmseqs2`.

## 6. The claim judge needs calibrating once

`verify.py` **refuses** the Codex claim judge until a calibration file exists, because an
unmeasured judge silently admits fabricated premises:

```bash
python scripts/build_calibration.py          # builds 375 pairs from SciFact
python scripts/calibrate.py run --judge codex
```

Re-run after any edit to `prompts/judge_claim.md` — `verify.py` compares its sha256 and warns.
Reference measurement: supported precision 1.00 (55/55), Wilson 95% lower bound 0.935, recall
0.367. Low recall is deliberate; see `calibration/README.md`.

## 7. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `bioto: no Python environment with the pipeline's dependencies` | `./install.sh`, or `export BIOTO_PYTHON=/path/to/python`, or `export BIOTO_ENV=myenv` |
| `needs bash >= 4` | only `runner.sh`; `brew install bash` or use the Kaggle route |
| `doctor: FAIL kaggle_credentials` | token not in `.env`; see §2 |
| `doctor: FAIL compute_backend ... backend is cpu` | no CUDA and no Kaggle token. Ideation still runs; experiments cannot |
| `state/judge_calibration.json missing` | §6 |
| A step fails twice in a row | the driver opens a human gate instead of burning allowance in a loop. Read `state/needs_human/<name>.md`, write `state/verdicts/<name>.md`, then `state.py resume` |
| `jobs still marked running` in selftest | a job died without being closed: `python scripts/state.py job <name> failed` |
| Kaggle 403 on dataset creation | transient; re-submit immediately. Not a gate |

The dashboard will not work from `file://` — the page fetches JSON, which the browser blocks.
Use `./serve.sh`.

## 8. Layout

Everything durable is on disk, so a fresh session loses nothing and a run is resumable.

```
config/     problem.json (yours) · compute.json (this machine) · effort.json · models.json
prompts/    30 agent prompts            schemas/   output contracts for every artifact
scripts/    orchestration, ingestion, verification, comparison, compute
tools/      registry.json + adapters/  tests/fixtures/  known-answer fixtures
docs/stages/  one contract card per pipeline stage
inputs/     your paper + code (untracked)       data/   your benchmark (untracked)
state/      STATE.json, artifacts, verdicts, usage (untracked; template is tracked)
cache/      ingested papers as paper.md + tables/*.csv (untracked)
runs/ logs/ reports/   experiments and their outputs (untracked)
```

A fresh clone is under 1 MB. The 5 GB a working checkout reaches is all workspace — one
researcher's run, not source.
