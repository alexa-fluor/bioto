# Job queue
Agents never execute experiments. They write `queue/<job>.json`; `runner.sh` (started by the researcher) validates and runs it.
Schema (filename stem must equal `job`; `[A-Za-z0-9_.-]+`):
- `job`: name. `cmd`: argv ARRAY (never a string). `cmd[0]` = `python` or the pipeline python's absolute path;
  `cmd[1]` = a `.py` file inside `runs/`, `scripts/` or `tools/`. No `..`, no shell metacharacters in any arg.
- `cwd`: relative to project root, must stay inside it. `env`: optional object (no PATH/LD_*/PYTHON*).
- `max_hours`: float, default 6 (job is killed and marked failed after this). `log`: optional, default `logs/<job>.log` (must be under logs/ or runs/).
Flow: queue/ -> queue/running/ -> queue/done/ (or queue/rejected/ with `<job>.reason`). Exit code goes in `queue/done/<job>.exit`.
Stop: `touch state/RUNNER_STOP`. Start: `nohup ./runner.sh > logs/runner_run.log 2>&1 &`.
