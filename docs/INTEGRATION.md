# Using Bioto with other tools

Everything is a plain command or a JSON file, so Bioto can be driven from a shell script, a
Makefile, a notebook or another program. No private API to learn.

## Command line

`./bioto help` lists every command. Each wraps a script in `scripts/` that can also be run directly
(`python scripts/<name>.py --help`).

## Python

The scripts are importable modules. Example: the deterministic result gate, with no model involved.

```python
import sys; sys.path.insert(0, "scripts")
import compare_results            # table / gate / vs-published
```

## Data formats in and out

| Direction | Format | Where |
|---|---|---|
| in | DOI / arXiv ID, FASTA, GenBank/EMBL, SBOL3, CSV | `./bioto ingest`, `seq_standards`, `sbol3_io` tools |
| in | iGEM RFC-style part checks | `igem_rfc` tool |
| out | JSON with a published schema per artefact | `schemas/*.json` (24 files) |
| out | `state/STATE.json`, the single source of truth | read-only for outside programs |
| out | Markdown report with verified claims | `reports/` |

## Adding any free tool (the dynamic tool registry)

Bioto never preloads tools. It searches, checks, then registers new ones on demand.

```bash
./bioto tools                       # what is registered now
./bioto tools search <words>        # search the registered tools
python scripts/tool_catcher.py "predict promoter strength"   # search bio.tools, HuggingFace, GitHub, bioconda
```

A new tool is accepted only if all of these hold, and `registry.py add` re-runs the fixture to prove it:

1. **Free**: open licence, no paid API or account (candidates are labelled `open`/`restricted`/`unknown`; unknown ones get their licence file read).
2. **Fits**: within the GPU budget of this machine, or runs on CPU. No root access.
3. **Installs in isolation**: its own environment, never the pipeline's.
4. **Proven**: a fixture with an independently known correct answer.

Anything that fails a rule is recorded as infeasible with the reason, not silently skipped.
Contract and template: `prompts/tool_add.md`, `tools/adapters/`.

## Calling a registered tool

```bash
python scripts/registry.py show seq_standards
python scripts/registry.py invoke seq_standards <key>=<value> ...
```

Every call is logged to `tools/history.jsonl`; a tool that fails twice in a row is quarantined.
