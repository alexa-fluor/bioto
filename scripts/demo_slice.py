#!/usr/bin/env python
"""
One-command setup for the ready-made demo in examples/oligomer-slice/.

  ./bioto demo                 set everything up, then print the exact run command
  ./bioto demo --check         only check prerequisites; change nothing
  ./bioto demo --skip-probe    skip the one-turn Claude permission test (it costs a few cents)
  ./bioto demo --force         replace an existing workspace / problem file (the old ones are backed up)

What it does, in order, stopping at the first problem with a plain-English fix:
  1. prerequisites: Claude Code, Codex CLI (and its flags), jq, git, an email address in .env
  2. installs the demo's problem.json and STEER.md (backing up any existing ones)
  3. clones the four code bases at pinned commits into inputs/code/
  4. starts a fresh workspace at Stage 3.1 and writes the Stage 0 skip into its log
  5. fetches the three papers
  6. runs ONE tiny Claude step with the driver's exact flags, to prove a headless session may run
     the pipeline's commands on this machine
It never starts the pipeline itself.
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.getenv("BIOTO_SETUP_ROOT") or HERE.parent).resolve()
EX = ROOT / "examples" / "oligomer-slice"
sys.path.insert(0, str(HERE))

PAPERS = [("10.48550/arXiv.2410.09543", "BA-DDG, the target method", True),
          ("10.48550/arXiv.2508.10629", "EBM-DDG, the number to beat", False),
          ("10.1038/s41467-025-67609-4", "SPURS, the inspiration", False)]
REPOS = [("BA-DDG", "https://github.com/aim-uofa/BA-DDG.git", "dd677025c0fd504c69e094118633ea2a88359067"),
         ("ProtBFF", "https://github.com/Dianzhuo-Wang/ProtBFF.git", "b1c77bc932ec47650a05e5c536774a75a4e719f5"),
         ("SPURS", "https://github.com/luo-group/SPURS.git", "45cf3d40431f32ee503e2956df08fd3eb0517250"),
         ("Prompt-DDG", "https://github.com/LirongWu/Prompt-DDG.git", "912249ea8b69b5291f613c9c1133ca3e36da26ed")]
STAGE_SPEC = ("DEMO literature-only slice (see the log entry). Target problem: config/problem.json and "
              "inputs/STEER.md. Papers are cached under cache/ (BA-DDG 10.48550_arxiv.2410.09543, EBM-DDG "
              "10.48550_arxiv.2508.10629, SPURS 10.1038_s41467-025-67609-4); code under inputs/code/. Do Stage "
              "3.1a mechanism mining per docs/stages/3.1-mining.md, then 3.1b limitations, then 3.1c seeds with "
              "the novelty critic. Run NO experiments and launch NO jobs. Stop at 3.1-gate.")
SKIP_NOTE = ("DEMO SLICE: this workspace deliberately SKIPS Stage 0 baseline reproduction (hardware-bound, "
             "hours). Published numbers in config/problem.json stand in for the baseline. Scope: Stage 3.1 only "
             "(mining, limitations, seeds + novelty critic). NO experiments are run. Everything produced is "
             "therefore a literature-level result, not a validated improvement, and any report must say so.")


def say(msg=""):
    print(msg, flush=True)


def die(msg, code=2):
    say(f"\nSTOP: {msg}")
    sys.exit(code)


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, **kw)


def safe_key(ident):
    return re.sub(r"[^A-Za-z0-9._-]", "_", ident.strip().lower())


# ------------------------------------------------------------------ 1. prerequisites
def prerequisites():
    problems = []
    for tool, fix in (("claude", "Install Claude Code (claude.com/claude-code), then run `claude` once to sign in."),
                      ("codex", "Run `npm i -g @openai/codex`, then `codex` once to sign in."),
                      ("jq", "Run `brew install jq` (Mac) or `sudo apt install jq` (Linux)."),
                      ("git", "Install git.")):
        if not shutil.which(tool):
            problems.append(f"{tool} is not installed. {fix}")
    if shutil.which("codex"):
        r = run(["codex", "exec", "--help"])
        if "--approve-for-me" not in (r.stdout + r.stderr):
            problems.append("This Codex version no longer has the `--approve-for-me` option that "
                            "scripts/codex_run.sh uses (the pipeline was built against Codex 0.161). "
                            "Install that version, e.g. `npm i -g @openai/codex@0.161`, or tell the maintainer.")
    return problems


def ensure_email(check_only):
    from setup_gui import read_env, merge_env
    env_path = ROOT / ".env"
    have = (read_env(env_path).get("UNPAYWALL_EMAIL") or read_env(ROOT / "keys.env").get("UNPAYWALL_EMAIL")
            or os.getenv("UNPAYWALL_EMAIL"))
    if have:
        return None
    if check_only:
        return "No email address set. Add UNPAYWALL_EMAIL=you@example.edu to .env (free paper services ask for one)."
    if not sys.stdin.isatty():
        return "No email address set. Add UNPAYWALL_EMAIL=you@example.edu to .env and run again."
    email = input("Your email (used only to identify this program to free paper services): ").strip()
    if not re.match(r".+@.+\..+", email):
        return "That does not look like an email address."
    base = env_path.read_text() if env_path.exists() else (
        (ROOT / ".env.example").read_text() if (ROOT / ".env.example").exists() else "")
    env_path.write_text(merge_env(base, {"UNPAYWALL_EMAIL": email, "NCBI_EMAIL": email}))
    os.chmod(env_path, 0o600)
    say("  saved to .env")
    return None


# ------------------------------------------------------------------ 2-5. setup steps
def backup(path):
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))


def install_inputs(force):
    pairs = [(EX / "problem.json", ROOT / "config" / "problem.json"), (EX / "STEER.md", ROOT / "inputs" / "STEER.md")]
    for src, dst in pairs:
        if dst.exists() and dst.read_bytes() != src.read_bytes():
            if not force:
                die(f"{dst.relative_to(ROOT)} already exists and differs from the demo's. Re-run with --force to "
                    f"replace it (the old file is kept as a backup), or use a fresh clone.")
            backup(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        say(f"  installed {dst.relative_to(ROOT)}")


def clone_repos():
    base = ROOT / "inputs" / "code"
    base.mkdir(parents=True, exist_ok=True)
    for name, url, sha in REPOS:
        d = base / name
        if d.exists() and any(d.iterdir()):
            say(f"  {name}: already present")
            continue
        d.mkdir(parents=True, exist_ok=True)
        steps = [["git", "init", "-q"], ["git", "remote", "add", "origin", url],
                 ["git", "fetch", "-q", "--depth", "1", "origin", sha], ["git", "checkout", "-q", "FETCH_HEAD"]]
        ok = all(subprocess.run(c, cwd=d, capture_output=True, text=True).returncode == 0 for c in steps)
        if not ok:  # pinned commit unavailable: fall back to the default branch, and say so
            shutil.rmtree(d, ignore_errors=True)
            r = run(["git", "clone", "-q", "--depth", "1", url, str(d)])
            if r.returncode != 0:
                die(f"could not clone {url}: {r.stderr.strip()[:200]}")
            say(f"  {name}: cloned the default branch (pinned commit {sha[:7]} not fetchable)")
        else:
            say(f"  {name}: cloned at {sha[:7]}")


def ingest_papers():
    failed_required = []
    for doi, why, required in PAPERS:
        key = safe_key(doi)
        if (ROOT / "cache" / key / "paper.md").exists():
            say(f"  {why}: already cached")
            continue
        run([sys.executable, str(HERE / "ingest.py"), doi])
        if (ROOT / "cache" / key / "paper.md").exists():
            say(f"  {why}: fetched")
        elif required:
            failed_required.append(doi)
        else:
            say(f"  {why}: NOT fetched ({doi}). The run continues without it; see logs/fetch_failures.jsonl")
    if failed_required:
        die("could not fetch the target paper " + ", ".join(failed_required) + ". Check your internet "
            "connection and the email in .env, then run `./bioto demo` again (finished steps are skipped).")


def pristine(cur):
    """install.sh creates an empty workspace; that one is safe to replace without --force."""
    return (cur.get("current_stage") == "0-setup" and not cur.get("ideas") and not cur.get("claims")
            and not cur.get("jobs") and not cur.get("traces")
            and all(e.get("actor") in (None, "init", "ingest") for e in cur.get("log") or []))


def start_workspace(force):
    state = ROOT / "state" / "STATE.json"
    if state.exists():
        cur = json.loads(state.read_text())
        if pristine(cur):
            force = True
        if not force:
            die(f"a workspace already exists (project {cur.get('project')!r}, stage {cur.get('current_stage')}). "
                "Re-run with --force to back it up and start the demo workspace, or use a fresh clone.")
    py = sys.executable
    args = ["--force"] if state.exists() else []
    r = run([py, str(HERE / "state.py"), "init", "--project", "demo-literature-slice", *args])
    if r.returncode != 0:
        die("could not create the workspace: " + (r.stderr or r.stdout)[-300:])
    run([py, str(HERE / "state.py"), "log", SKIP_NOTE, "--actor", "you"])
    r = run([py, str(HERE / "state.py"), "stage", "3.1-mining", "--next", "mechanism_queries", "--spec", STAGE_SPEC])
    if r.returncode != 0:
        die("could not set the starting stage: " + (r.stderr or r.stdout)[-300:])
    say("  workspace ready at stage 3.1-mining (Stage 0 skip recorded in the log)")


# ------------------------------------------------------------------ 6. permission probe
def probe():
    """One tiny headless step with the driver's flags: can it run the pipeline's own command?"""
    env = {**os.environ}
    sys_env = ROOT / "scripts" / "_env.sh"
    out = subprocess.run(["bash", "-c", f'source "{sys_env}" >/dev/null 2>&1; echo "$PATH"'],
                         capture_output=True, text=True, cwd=ROOT)
    if out.returncode == 0 and out.stdout.strip():
        env["PATH"] = out.stdout.strip().splitlines()[-1]
    model = os.getenv("PIPELINE_MODEL") or "claude-sonnet-5-5"
    cmd = ["claude", "-p", "--model", model, "--settings", "config/orchestrator.settings.json",
           "--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config",
           "--exclude-dynamic-system-prompt-sections", "--tools", "Bash,Read,Write,Edit,Glob,Grep",
           "--output-format", "json"]
    prompt = ("Run exactly this shell command: python scripts/state.py summary . "
              "Then reply with only the value of its \"stage\" field.")
    r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, cwd=ROOT, env=env, timeout=300)
    try:
        d = json.loads(r.stdout)
    except ValueError:
        die("the Claude probe returned nothing readable: " + (r.stdout or r.stderr)[:300])
    text = str(d.get("result"))
    if d.get("is_error"):
        die(f"Claude Code answered with an error: {text[:200]}\nIf it says 'Not logged in', run `claude` once "
            "in a terminal and sign in with the account that has your credits.")
    if "3.1-mining" not in text:
        die("a headless Claude step could NOT run the pipeline's command. It said: " + text[:300] +
            "\nPermission denials: " + json.dumps(d.get("permission_denials"))[:300] +
            "\nThe demo would stall on its first step. Please send this message to the maintainer.")
    say(f"  probe passed (cost ${d.get('total_cost_usd', 0):.3f}): a headless step can run the pipeline")


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only check prerequisites")
    ap.add_argument("--skip-probe", action="store_true")
    ap.add_argument("--skip-checks", action="store_true", help="skip the Claude/Codex/jq/git checks (testing)")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    say("\n[1/6] Checking this computer")
    problems = [] if a.skip_checks else prerequisites()
    mail = ensure_email(a.check)
    if mail:
        problems.append(mail)
    if problems:
        say("\nNot ready yet:")
        for p in problems:
            say("  - " + p)
        sys.exit(2)
    say("  everything needed is installed")
    if a.check:
        say("\nReady. Run `./bioto demo` to set the demo up.")
        return

    say("\n[2/6] Installing the demo's problem and brief");  install_inputs(a.force)
    say("\n[3/6] Fetching the code bases (pinned versions)");  clone_repos()
    say("\n[4/6] Starting a fresh workspace at Stage 3.1");    start_workspace(a.force)
    say("\n[5/6] Fetching the three papers");                  ingest_papers()
    say("\n[6/6] Testing that a headless Claude step can run the pipeline")
    if a.skip_probe:
        say("  skipped (--skip-probe)")
    else:
        probe()

    say("""
Ready. The pipeline has NOT been started. To run it:

  ./bioto serve                       (in a second terminal) live progress at http://localhost:8000/dashboard.html
  ./bioto run --steps 8 --max-usd 15  first batch: stops after 8 steps or $15 of Claude spend, whichever is first
  ./bioto status                      where it is, in English
  ./bioto gate                        what it is waiting for you to decide

Check ./bioto status and state/usage.jsonl after the first batch before running longer.""")


if __name__ == "__main__":
    main()
