> **Superseded.** The published page now lives in the team wiki repository as
> `src/contents/software.tsx` (built from the wiki's own components), with its figures in
> `src/assets/figures/23-27-bioto-*.svg` and its screenshots in `src/assets/software/`. This file is the
> plain-text outline it was written from; edit the wiki page, not this file, for anything published.

# Wiki "Software" page: draft (paste into the team wiki, then fill the [brackets])

Structure follows iGEM's example Software page and answers each of the six judging questions
under its own heading, as the 2025 winners did. Plain language first, detail below.

---

## Bioto: an autonomous research agent that generates and tests new ideas

**In one paragraph.** You give Bioto a published computational-biology paper, its code and its
benchmark. It finds where the method is weak, tests improvements, and reports a gain only if it
survives honest checks: no near-identical proteins shared between training and testing, no lucky
random seed, and every sentence of the report backed by a quote that is mechanically verified.
It stops and asks you before any important decision.

**Why we built it.** [Two or three sentences: the problem YOUR team hit, e.g. a published score that
would not reproduce or a split that leaked. Winners such as BiGEM, MESA Designer and CASPER all
open with the need that produced the tool.]

**Who it is for.** Wet-lab scientists and iGEM teams who use published models but cannot easily
tell whether a reported improvement is real. No coding is needed beyond [four] terminal commands.

### Try it in five minutes
1. `./install.sh`
2. `./bioto setup`: a form in your browser asks plain questions; nothing to edit by hand. [screenshot]
3. `./bioto check`
4. `./bioto run --steps 5`
5. Open the live page: `./bioto serve`. [screenshot]  [2–5 min video on Video Universe]

### How it answers the judging questions

| Question | Our answer |
|---|---|
| **Standards** | SBOL3 read/write/validate, GenBank/EMBL/FASTA, iGEM RFC checks, all as registered tools. [state honestly that the core pipeline targets protein-ML papers] |
| **Validation** | Claim judge calibrated on 375 expert-labelled SciFact pairs (supported precision 1.00, 55/55). Leakage audit recovered 20 planted families and found 65.6% leakage in a standard benchmark split. [add: one full worked run and its report] |
| **Useful to other projects** | Works on any paper with released code and a benchmark. Parts (literature retrieval, claim verification, leakage audit) are usable on their own. [add a worked example another team can reproduce] |
| **Integration** | One command-line tool; JSON schemas for every output; a dynamic tool registry that adds any free, open-licence tool after proving it on a known answer. See `docs/INTEGRATION.md`. |
| **User-friendly** | Browser setup form, plain-English `status` and `gate`, live progress page, Docker image [once tested]. |
| **Documented for extension** | Architecture diagrams (`docs/ARCHITECTURE.md`), one contract per stage, 30 prompts, 24 schemas, smoke tests, CI on every push. |

### Design choices and trade-offs
* **A fresh AI session for every step**, with everything saved on disk. Trade-off: slightly more
  setup, but runs are resumable, auditable and far cheaper than one long conversation.
* **Cheap models do, strong models decide.** Numbers never pass through a language model; a plain
  script compares results.
* **Slow and strict over fast and flattering.** The claim judge has low recall by design.
* **Needs two paid assistant logins.** We say so up front. [alternative if you add one]

### Architecture
[Paste the diagrams from `docs/ARCHITECTURE.md`.]

### What did not work
See `docs/WHAT_DIDNT_WORK.md` (Kaggle login trap, Apple GPU, leaky splits, and more).

### Install, deploy, API
`SETUP.md`, `docs/INTEGRATION.md`. Code and licence (MIT): [GitLab link]. Large files: [Zenodo DOI].
