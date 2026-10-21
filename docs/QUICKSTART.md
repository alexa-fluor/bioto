# Quickstart for life scientists

No computer-science background needed. About 20 minutes, most of it waiting for installs.

## What Bioto does, in plain words

You give it **one published paper** (a DOI) whose method you want to improve, plus that paper's
released code and benchmark dataset. Bioto then:

1. reads the paper and finds where the method is weak,
2. proposes new ideas and tests them on your benchmark,
3. checks that a gain is real (not noise, not train/test leakage),
4. writes a short report in which **every claim is checked against a quote from its source**.

You stay in control: whenever it needs a decision it stops and asks you (`./bioto gate`).
Nothing is changed in your data or the original paper's code.

**It is not** a wet-lab tool and it does not design organisms. Anything touching pathogen
enhancement, toxins or select agents is stopped and handed to a human by design.

## What you need

| | Notes |
|---|---|
| A Mac or Linux computer | A GPU is **not** required; experiments run on Kaggle's free GPU |
| Python 3.10+ | Check with `python3 --version` |
| A Claude Code and a Codex CLI login | The two AI assistants Bioto drives (paid plans) |
| A free Kaggle account | Only needed to run experiments without a local GPU |

## Steps

```bash
./install.sh          # 1. installs everything it can; prints what it can't
./bioto setup         # 2. opens a guided form in your browser (see below)
./bioto check         # 3. green "ok" lines = ready; any FAIL tells you the fix
./bioto serve         # 4. open http://localhost:8000/dashboard.html to watch progress
./bioto run --steps 5 # 5. first run: 5 steps, so you can watch what happens
```

**You never edit a settings file.** `./bioto setup` opens a page with seven short screens:

1. **Welcome**: shows which programs are installed and how to fix any that are missing.
2. **You**: your email (for free journal-access services).
3. **Computer**: uses your graphics card, or helps you get a free Kaggle one.
4. **Paper**: paste the DOI or arXiv link; it finds the title so you can confirm it is the right paper. Pick the folders holding the paper's code and data.
5. **Goal**: say in your own words what you want improved.
6. **Score**: choose the score the paper reports (Pearson, AUROC, RMSE...) and type the published number to beat.
7. **Save**: it writes the settings for you and keeps backups of anything it replaces.

Keys are stored only on your computer and are never shown back on the page. Once a run has
started the problem is locked (by design, so results can't be quietly changed), and the page
will say so.

## Everyday commands

| I want to… | Run |
|---|---|
| see where the run is, in English | `./bioto status` |
| see what it is waiting on from me | `./bioto gate` |
| answer and continue | write the verdict file `gate` names, then `./bioto resume` |
| stop safely | `./bioto stop` |
| add papers to its reading list | `./bioto ingest <DOI>` |
| ask a paper a question | `./bioto ask <DOI> "what split did they use?"` |

## Something went wrong?

* `./bioto check` first. It is offline and changes nothing.
* The table in `SETUP.md` §7 lists every known symptom with its fix.
* A step that fails twice does **not** loop: it opens a gate and waits for you.

## Words you will see

| Term | Meaning |
|---|---|
| Baseline | The published result you must first reproduce; it is the number to beat |
| Leakage | Test proteins nearly identical to training proteins, which inflates scores. Bioto measures it with MMseqs2 |
| Gate | A point where the pipeline stops and asks a human |
| Claim | One factual sentence in the report; shown only if a verbatim source quote supports it |
| Seed | A random start; results must hold across several, so one lucky run is not reported as a win |
