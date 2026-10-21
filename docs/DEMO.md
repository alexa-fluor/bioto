# Running the demo on a new machine

The demo exercises Bioto's own idea-generation machinery (mining, limitation extraction, seed ideas
with the novelty critic, claim verification) on a ready-made problem, with no GPU. See
`examples/oligomer-slice/README.md` for what it is and is not.

## Steps

```bash
git clone <repo-url> && cd <repo>
./install.sh                 # creates .venv and installs the core packages
claude                       # sign in once (the account whose credits you want to use), then exit
codex                        # sign in once, then exit
./bioto demo                 # checks prerequisites, sets everything up, runs a one-turn Claude test
./bioto serve                # second terminal: live progress page
./bioto run --steps 8 --max-usd 15
```

`./bioto demo --check` reports what is missing without changing anything.

## Safety and cost

* `--max-usd` stops before the next step once Claude spend (from `state/usage.jsonl`) reaches the
  amount. Codex is billed to its own plan and is not counted.
* The run ends at a human gate that asks whether the seed ideas are biophysically plausible:
  `./bioto gate` shows the question.
* Look at `./bioto status` and `state/usage.jsonl` after the first batch before running longer.
* Stopping: `./bioto stop`. Resuming: run the same `./bioto run` again.

## Where the results appear

`state/artifacts/` (limitations, seed ideas, novelty scores), `state/STATE.json` (every claim with its
verification status), `state/usage.jsonl` (cost per step).

## If something fails

| Message | Meaning |
|---|---|
| "Not logged in" | run `claude` once in a terminal and sign in |
| "`--approve-for-me` option is gone" | this Codex version is too new; install the one the pipeline was built for |
| "a headless Claude step could NOT run the pipeline's command" | permissions on this machine; the message includes the denial details to send to the maintainer |
| "could not fetch the target paper" | no internet, or no email in `.env` |
