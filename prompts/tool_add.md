Add one tool to the pipeline's registry. The capability needed, the chosen candidate (from
state/tool_candidates/), and the resource budget follow. You have no other context.

0. Free-to-use gate FIRST. The tool and every model weight it needs must be free to use with an
   open licence (candidate `license_status: open`). If it is `unknown`, read the licence file
   yourself and decide; if it is `restricted` (non-commercial-only, research-only, proprietary),
   needs a paid API, a paid account, or a licence key, stop and report status infeasible with the
   reason. Record the licence you verified in the entry's `license` field.
1. Resource gate: estimate VRAM/RAM/disk. Must fit the GPU budget given below (local card, or
   Kaggle's 16 GB when that is the backend) or run on CPU; otherwise stop and report status
   infeasible with the estimate.
2. Install in an isolated environment, never the pipeline env. Use whichever manager this
   machine has - `micromamba`, `mamba` or `conda` if one is on PATH (bioconda packages need it),
   otherwise a plain `python -m venv .venvs/tool-<id>` plus pip. Do NOT hard-code a path under
   `$HOME`: resolve the manager with `command -v`, and if none exists and the tool is only
   available through conda, stop with status infeasible naming that as the reason.
   Weights/caches under ./cache/ (HF_HOME is set). No root.
3. Write tools/adapters/<id>.py exposing the contract: CLI args for inputs, `--out <dir>`,
   writes outputs there, prints one JSON line summary, non-zero exit on failure. It invokes the
   tool through whatever environment step 2 created (e.g. `micromamba run -n tool-<id> ...` or
   `.venvs/tool-<id>/bin/python`), discovered at runtime rather than assumed.
   See tools/adapters/_template_esm2.py for the shape, and tools/adapters/seqstandards.py for a
   pure-pip adapter with a known-answer fixture.
4. Fixture with a KNOWN-CORRECT answer under tests/fixtures/<id>/ — from the tool's own test suite,
   its paper's reported example, or a textbook biological fact (e.g. a known destabilising
   mutation, a known contact). Shape checks are not validation. Add `--validate` that exits 0
   only if the output matches within a stated tolerance.
5. Write state/tool_entries/<id>.json: {id, purpose (one line), tags, inputs, outputs,
   invoke (template with {placeholders}), resources {gpu_gb, runtime_est}, validate (command),
   validated_on, license, source}. Do NOT edit tools/registry.json — the orchestrator registers
   it with `registry.py add`, which re-runs your fixture.
Final message: JSON {status: ok|infeasible|failed, entry_path, fixture_result, notes}.
