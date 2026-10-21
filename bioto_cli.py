#!/usr/bin/env python
"""
`bioto` - one entry point for the whole pipeline.

Everything here is a thin front end over the scripts that do the work; no logic lives in this
file. Its job is that a new user has ONE command to learn instead of eleven shell scripts and
fourteen script subcommands, and that the common answers come back as readable text rather than
raw JSON.

  bioto check                 is this machine ready?            (offline, starts no model)
  bioto doctor                can experiments actually run here?
  bioto setup                 guided setup in your browser (no files to edit by hand)
  bioto demo                  set up the ready-made literature-only demo (see examples/oligomer-slice)
  bioto init --project NAME   fresh workspace
  bioto status                where the run is, in English
  bioto run [--steps N] [--max-usd D]   run the pipeline; stop after N steps or D dollars of Claude spend
  bioto watch                 run unattended, adjudicating gates under AUTONOMY.md
  bioto stop                  stop after the current step
  bioto serve                 dashboard at http://localhost:8000
  bioto gate                  show the question the pipeline is blocked on, and how to answer
  bioto ingest DOI...         fetch and cache papers
  bioto ask DOI QUESTION...   ask one cached paper, without it entering the orchestrator context
  bioto deps                  what is installed, what is missing, and the exact fix
  bioto install NAME|missing  install it (codex, jq, mmseqs2, colab, kaggle, ml, ...)
  bioto tools [search WORDS]  the dynamic action space
  bioto compare NEW [BEST]    the deterministic result gate
  bioto jobs                  what is running

`bioto <command> --help` is the underlying script's own help. Anything not wrapped here is
still available as `python scripts/<name>.py`; this file is a convenience, not a gatekeeper.
"""
import json, os, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent
PY = sys.executable
STATE = ROOT / "state" / "STATE.json"

BOLD, DIM, RED, YEL, GRN, OFF = "\033[1m", "\033[2m", "\033[31m", "\033[33m", "\033[32m", "\033[0m"
if not sys.stdout.isatty() or os.getenv("NO_COLOR"):
    BOLD = DIM = RED = YEL = GRN = OFF = ""


def run(args, **kw):
    """Run a child process, inheriting stdio so long-running commands stream."""
    return subprocess.run(args, cwd=ROOT, **kw).returncode


def script(name, *args):
    return run([PY, str(ROOT / "scripts" / name), *args])


def sh(name, *args):
    p = ROOT / name
    if not os.access(p, os.X_OK):
        os.chmod(p, 0o755)
    return run([str(p), *args])


def state():
    if not STATE.exists():
        sys.exit(f"no workspace yet - run: {BOLD}bioto init{OFF}")
    return json.loads(STATE.read_text())


def human_age(iso):
    import datetime
    if not iso:
        return "unknown"
    try:
        t = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return iso
    secs = (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()
    for n, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if secs >= n:
            return f"{int(secs // n)}{unit} ago"
    return "just now"


# ---------------------------------------------------------------- commands
def cmd_status(argv):
    s = state()
    stage, status = s["current_stage"], s["run_status"]
    colour = {"running": GRN, "human": YEL, "done": BOLD}.get(status, "")
    print(f"\n{BOLD}{s.get('project', 'project')}{OFF}   stage {BOLD}{stage}{OFF}   "
          f"status {colour}{status}{OFF}   updated {human_age(s.get('updated'))}\n")

    act = s.get("activity") or {}
    if act.get("what"):
        print(f"  {BOLD}now{OFF}        {act['what']}  {DIM}({act.get('actor')}, "
              f"{human_age(act.get('since'))}){OFF}")
    nxt = s.get("next_action") or {}
    if nxt.get("type"):
        spec = (nxt.get("spec") or "").strip().replace("\n", " ")
        print(f"  {BOLD}next{OFF}       {nxt['type']}" + (f"  {DIM}{spec[:100]}"
              f"{'...' if len(spec) > 100 else ''}{OFF}" if spec else ""))

    jobs = [j for j in s.get("jobs", []) if j.get("status") == "running"]
    if jobs:
        print(f"  {BOLD}running{OFF}    " + ", ".join(
            f"{j['name']} ({j.get('kind')}, pid {j.get('pid')}, {human_age(j.get('started'))})"
            for j in jobs))

    ideas = s.get("ideas", [])
    if ideas:
        by = {}
        for i in ideas:
            by[i["status"]] = by.get(i["status"], 0) + 1
        print(f"  {BOLD}ideas{OFF}      {len(ideas)}: " + ", ".join(f"{v} {k}" for k, v in sorted(by.items())))
    claims = s.get("claims", [])
    if claims:
        by = {}
        for c in claims:
            by[c.get("status", "unverified")] = by.get(c.get("status", "unverified"), 0) + 1
        bad = by.get("contradicted", 0)
        line = ", ".join(f"{v} {k}" for k, v in sorted(by.items()))
        print(f"  {BOLD}claims{OFF}     {len(claims)}: {line}"
              + (f"   {RED}<- contradicted claims always go to you{OFF}" if bad else ""))

    spent = [(k, v) for k, v in s.get("budgets", {}).items()
             if v.get("used", 0) >= (v.get("max") or v.get("target") or 1e9)]
    if spent:
        print(f"  {YEL}budgets spent{OFF}  " + ", ".join(
            f"{k} {v['used']}/{v.get('max', v.get('target'))}" for k, v in spent))

    if status == "human":
        f = (s.get("pending_human") or {}).get("file", "?")
        print(f"\n  {YEL}{BOLD}BLOCKED{OFF} on you: {f}     run {BOLD}bioto gate{OFF} to see it\n")
    else:
        log = s.get("log", [])[-3:]
        if log:
            print(f"\n  {DIM}recent:{OFF}")
            for l in log:
                print(f"    {DIM}{human_age(l['t']):>9}  {l['msg'][:96]}{OFF}")
        print()
    return 0


def cmd_gate(argv):
    s = state()
    pend = s.get("pending_human")
    if not pend:
        print(f"{GRN}No gate pending.{OFF} The pipeline is not waiting on you.")
        return 0
    name = pend["file"]
    qf = ROOT / "state" / "needs_human" / f"{name}.md"
    vf = ROOT / "state" / "verdicts" / f"{name}.md"
    print(f"\n{YEL}{BOLD}The pipeline is blocked on: {name}{OFF}\n")
    print(qf.read_text().strip() if qf.exists() else "(question file missing)")
    print(f"\n{BOLD}To answer{OFF}, write your decision and reasoning to:")
    print(f"    {vf.relative_to(ROOT)}")
    print(f"{BOLD}then{OFF}  bioto resume  &&  bioto run\n")
    print(f"{DIM}state.py resume refuses to clear the gate until that verdict file exists: the"
          f"\nreasoning behind an irreversible decision is part of the record, not optional.{OFF}\n")
    if vf.exists():
        print(f"{GRN}A verdict already exists{OFF} at {vf.relative_to(ROOT)} - "
              f"run {BOLD}bioto resume{OFF} to continue.\n")
    return 0


def cmd_tools(argv):
    if argv and argv[0] in ("search", "show", "invoke", "index", "validate", "add", "repair-queue"):
        return script("registry.py", *argv)
    return script("registry.py", "index")


def cmd_run(argv):
    env = dict(os.environ)
    rest = []
    it = iter(argv)
    for a in it:
        if a in ("--steps", "-n"):
            env["MAX_STEPS"] = next(it, "5")
        elif a == "--max-usd":
            env["MAX_USD"] = next(it, "")
        else:
            rest.append(a)
    p = ROOT / "driver.sh"
    if not os.access(p, os.X_OK):
        os.chmod(p, 0o755)
    return subprocess.run([str(p), *rest], cwd=ROOT, env=env).returncode


def cmd_stop(argv):
    (ROOT / "state" / "STOP").touch()
    print(f"{GRN}Stop requested.{OFF} The driver exits after the current step "
          f"(delete state/STOP to re-enable).")
    return 0


def cmd_serve(argv):
    env = dict(os.environ)
    it = iter(argv)
    for a in it:
        if a == "--port":
            env["PORT"] = next(it, "8000")
        elif a == "--lan":
            env["BIND"] = "0.0.0.0"
    p = ROOT / "serve.sh"
    if not os.access(p, os.X_OK):
        os.chmod(p, 0o755)
    return subprocess.run([str(p)], cwd=ROOT, env=env).returncode


def cmd_compare(argv):
    if not argv:
        sys.exit("usage: bioto compare <new results.json> [<baseline results.json>]\n"
                 "       one file -> a table; two -> the strictly-better gate")
    return script("compare_results.py", "gate" if len(argv) > 1 else "table", *argv)


def cmd_jobs(argv):
    s = state()
    jobs = s.get("jobs", [])
    if not jobs:
        print("no jobs recorded")
        return 0
    print(f"{BOLD}{'job':<42}{'kind':<10}{'status':<10}{'pid':<9}started{OFF}")
    for j in jobs[-20:]:
        st = j.get("status", "?")
        c = {"running": GRN, "failed": RED}.get(st, "")
        print(f"{j.get('name', '?')[:41]:<42}{str(j.get('kind')):<10}{c}{st:<10}{OFF}"
              f"{str(j.get('pid') or '-'):<9}{human_age(j.get('started'))}")
    return 0


def cmd_help(argv):
    print(__doc__.strip())
    print(f"\n{DIM}project root: {ROOT}{OFF}")
    return 0


COMMANDS = {
    "check":    lambda a: script("selftest.py", *a),
    "doctor":   lambda a: sh("scripts/doctor.sh", *a),
    "deps":     lambda a: script("deps.py", *(a or ["list"])),
    "install":  lambda a: script("deps.py", "install", *(a or ["missing"])),
    "colab":    lambda a: script("colab_run.py", *(a or ["quota"])),
    "compute":  lambda a: script("compute.py", *(a or ["resolve"])),
    "setup":    lambda a: script("setup_gui.py", *a),
    "demo":     lambda a: script("demo_slice.py", *a),
    "init":     lambda a: script("state.py", "init", *a),
    "status":   cmd_status,
    "run":      cmd_run,
    "watch":    lambda a: sh("supervise.sh", *a),
    "stop":     cmd_stop,
    "resume":   lambda a: script("state.py", "resume", *a),
    "serve":    cmd_serve,
    "gate":     cmd_gate,
    "jobs":     cmd_jobs,
    "ingest":   lambda a: script("ingest.py", *a),
    "ask":      lambda a: script("ask_paper.py", *a),
    "discover": lambda a: script("discover.py", *a),
    "verify":   lambda a: script("verify.py", *(a or ["all"])),
    "tools":    cmd_tools,
    "compare":  cmd_compare,
    "state":    lambda a: script("state.py", *a),
    "kaggle":   lambda a: script("kaggle_run.py", *(a or ["quota"])),
    "help":     cmd_help,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        return cmd_help(argv[1:])
    cmd, rest = argv[0], argv[1:]
    if cmd not in COMMANDS:
        near = [c for c in COMMANDS if c.startswith(cmd[:3])]
        print(f"{RED}unknown command {cmd!r}{OFF}"
              + (f" - did you mean: {', '.join(near)}?" if near else ""), file=sys.stderr)
        print(f"run {BOLD}bioto help{OFF} for the list", file=sys.stderr)
        return 2
    return COMMANDS[cmd](rest) or 0


if __name__ == "__main__":
    sys.exit(main())
