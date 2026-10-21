#!/usr/bin/env python
"""
Colab launcher: run an experiment on a Colab GPU. Same contract as scripts/kaggle_run.py, so
the orchestrator treats the two backends identically (config/compute.json picks between them).

  colab_run.py submit <job> --code DIR --entry script.py [--data DIR] [--args "..."]
                      [--gpu T4|L4|G4|A100|H100] [--high-mem] [--max-hours H] [--dry-run]
  colab_run.py status <job>          session state as JSON
  colab_run.py fetch  <job>          re-download this job's outputs
  colab_run.py stop   <job>          release the VM now
  colab_run.py quota                 compute units, and any session still holding a VM
  colab_run.py auth                  what to run to authenticate (interactive, human only)

Built on Google's own `colab` CLI (`pip install google-colab-cli`), whose `new`/`exec`/
`download`/`stop` commands this drives. Facts below are from that CLI's bundled agent guide
(`colab skill`) and its `--help`, verified against v0.7.4.

WHY NOT `colab run`: that single command is new + exec + stop, which tears the VM down before
anything can be copied off it — results and checkpoints die with the machine. So this does the
four steps itself and downloads the outputs while the VM is still alive.

DRIVER INTEGRATION, identical to the Kaggle path: `submit` forks a detached local poller and
registers THAT pid through `state.py job <job> running --kind colab`, so driver.sh's wait loop
(which only knows local pids) sees the job as alive until the results are on disk.

THINGS THAT BITE, each handled below:
  * `--timeout` on `colab exec` defaults to **30 seconds**. A training run needs it set to the
    real budget or the kernel is cut off mid-epoch.
  * An idle VM keeps burning compute units, so the session is stopped in a `finally`, on every
    path including a crash of this poller.
  * An unrecognised `--gpu` value silently falls back to A100, which then usually fails. Only
    the five documented variants are accepted here.
  * Accelerators are tier-gated and most accounts get CPU only; a 400 from `colab new` means no
    entitlement, which is reported as such rather than as a generic failure.
  * Session state is kept in a project-local file via the global `--config` flag, so a run here
    never disturbs the user's own `~/.config/colab-cli/sessions.json`.
  * Authentication is an interactive browser flow. It cannot be done unattended; `auth` prints
    what the human must run once.

The entry script contract matches the Kaggle one, so the same experiment code runs on either:
  * cwd is a scratch dir; write ALL results and checkpoints there, and resume from a checkpoint
    if one is present when it starts.
  * the code directory is on PYTHONPATH and at env COLAB_CODE_DIR; data at COLAB_DATA_DIR.
  * a non-zero exit fails the job (CPython exit semantics propagate through `colab exec`).
  * no credentials are ever uploaded: keys.env, .env*, *.key and the usual junk are excluded.
"""
import argparse, fnmatch, json, os, re, shutil, subprocess, sys, tarfile, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, now, logger, log_failure  # noqa: E402

log = logger("colab")
SESSIONS = ROOT / "state" / "colab_sessions.json"
USAGE = ROOT / "state" / "colab_usage.json"
GPUS = ("T4", "L4", "G4", "A100", "H100")          # exactly what the CLI documents
EXCLUDE = [".git", "__pycache__", "*.key", "*.env", ".env*", "keys.env", "*.pyc",
           ".ipynb_checkpoints", ".venv", "venv"]
REMOTE = "/content"


def die(msg, code=1):
    log("ERROR: " + msg)
    sys.exit(code)


def colab_exe():
    """The CLI lives next to the interpreter when pip-installed into a venv, so look there
    before PATH — a user with several environments otherwise gets whichever came first."""
    cand = Path(sys.executable).parent / "colab"
    if cand.exists():
        return str(cand)
    found = shutil.which("colab")
    if not found:
        die("the Colab CLI is not installed.\n"
            "  install:  pip install google-colab-cli\n"
            "  then:     colab sessions      (one-time browser sign-in)\n"
            "  or switch config/compute.json to another backend")
    return found


def colab(*args, capture=True, timeout=None, check=False):
    """One `colab` invocation with our own session file. --config is global and must come
    before the subcommand."""
    cmd = [colab_exe(), "--config", str(SESSIONS), *[str(a) for a in args]]
    r = subprocess.run(cmd, capture_output=capture, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, cwd=ROOT)
    if check and r.returncode != 0:
        raise RuntimeError(f"colab {' '.join(str(a) for a in args[:2])} failed "
                           f"(exit {r.returncode}): {strip(r.stderr or r.stdout)[-400:]}")
    return r


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip(s):
    return ANSI.sub("", s or "").strip()


# ---------------------------------------------------------------- bookkeeping
def run_dir(job):
    return ROOT / "runs" / job


def meta(job):
    p = run_dir(job) / "colab.json"
    if not p.exists():
        die(f"no {p.relative_to(ROOT)}: job '{job}' was never submitted")
    return json.loads(p.read_text())


def jlog(job):
    p = ROOT / "logs" / f"colab_{job}.log"
    p.parent.mkdir(exist_ok=True)
    def w(msg):
        with open(p, "a") as f:
            f.write(f"{now()} {msg}\n")
    return w


def usage_rw(fn):
    USAGE.parent.mkdir(exist_ok=True)
    recs = json.loads(USAGE.read_text()) if USAGE.exists() else []
    fn(recs)
    USAGE.write_text(json.dumps(recs, indent=2) + "\n")
    return recs


def state_cli(*args):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "state.py"), *args],
                   cwd=ROOT, check=False, stdout=subprocess.DEVNULL)


# ---------------------------------------------------------------- packaging
def excluded(name):
    return any(fnmatch.fnmatch(name, pat) for pat in EXCLUDE)


def make_tar(src: Path, dst: Path, label):
    """Tar a directory, dropping secrets and junk. Returns (n_files, bytes)."""
    n = [0]
    def filt(ti: tarfile.TarInfo):
        base = os.path.basename(ti.name)
        if excluded(base) or any(excluded(p) for p in ti.name.split("/")):
            return None
        if ti.isfile():
            n[0] += 1
        return ti
    with tarfile.open(dst, "w:gz") as t:
        t.add(src, arcname=label, filter=filt)
    size = dst.stat().st_size
    if size > 512 * 1024 ** 2:
        die(f"{label} packs to {size/1e6:.0f} MB; keep the uploaded tree small "
            f"(exclude data you can download on the VM instead)")
    return n[0], size


BOOTSTRAP = '''\
# generated by scripts/colab_run.py - runs ON the Colab VM, not locally
import json, os, shlex, subprocess, sys, tarfile, time
REMOTE, JOB, ENTRY, ARGS = {remote!r}, {job!r}, {entry!r}, {args!r}
HAS_DATA = {has_data!r}

work = os.path.join(REMOTE, "work")
code = os.path.join(REMOTE, "code")
os.makedirs(work, exist_ok=True)
for name, dest in [("code.tar.gz", code)] + ([("data.tar.gz", os.path.join(REMOTE, "data"))] if HAS_DATA else []):
    src = os.path.join(REMOTE, name)
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(src) as t:
        t.extractall(REMOTE)
    print("[bootstrap] unpacked", name, flush=True)

env = dict(os.environ)
env["COLAB_CODE_DIR"] = code
env["PYTHONPATH"] = code + os.pathsep + env.get("PYTHONPATH", "")
if HAS_DATA:
    env["COLAB_DATA_DIR"] = os.path.join(REMOTE, "data")

try:
    import torch
    print("[bootstrap] torch", torch.__version__, "cuda", torch.cuda.is_available(),
          torch.cuda.get_device_name(0) if torch.cuda.is_available() else "", flush=True)
except Exception as e:
    print("[bootstrap] torch unavailable:", e, flush=True)

cmd = [sys.executable, os.path.join(code, ENTRY)] + shlex.split(ARGS)
print("[bootstrap] run", cmd, flush=True)
t0 = time.time()
rc = subprocess.call(cmd, cwd=work, env=env)
print("[bootstrap] entry exit", rc, "after", round(time.time() - t0, 1), "s", flush=True)

out = os.path.join(REMOTE, "outputs.tar.gz")
with tarfile.open(out, "w:gz") as t:
    t.add(work, arcname="output")
print("[bootstrap] packed outputs", os.path.getsize(out), "bytes", flush=True)
print("__COLAB_RESULT__" + json.dumps({{"rc": rc, "seconds": round(time.time() - t0, 1)}}), flush=True)
sys.exit(rc)
'''


# ---------------------------------------------------------------- commands
def cmd_submit(a):
    job = a.job_name
    if not re.fullmatch(r"[A-Za-z0-9._-]+", job):
        die("job_name must match [A-Za-z0-9._-]+")
    if a.gpu and a.gpu not in GPUS:
        die(f"--gpu must be one of {', '.join(GPUS)} (an unrecognised value silently "
            f"falls back to A100 in the CLI, which then usually fails)")
    code = Path(a.code).resolve()
    if not (code / a.entry).is_file():
        die(f"entry {a.entry} not found in {code}")
    rd = run_dir(job)
    if (rd / "colab.json").exists() and not a.dry_run:
        die(f"job '{job}' already submitted; pick a new job name")

    stage = rd / "_stage"
    if not a.dry_run:
        rd.mkdir(parents=True, exist_ok=True)
    stage.mkdir(parents=True, exist_ok=True)
    nfiles, size = make_tar(code, stage / "code.tar.gz", "code")
    log(f"code: {nfiles} files, {size/1e6:.1f} MB")
    if a.data:
        dn, ds = make_tar(Path(a.data).resolve(), stage / "data.tar.gz", "data")
        log(f"data: {dn} files, {ds/1e6:.1f} MB")
    boot = stage / "bootstrap.py"
    boot.write_text(BOOTSTRAP.format(remote=REMOTE, job=job, entry=a.entry, args=a.args,
                                     has_data=bool(a.data)))

    plan = {"job": job, "gpu": a.gpu, "high_mem": a.high_mem, "entry": a.entry, "args": a.args,
            "max_hours": a.max_hours, "code_files": nfiles, "code_mb": round(size / 1e6, 1),
            "session_state": str(SESSIONS.relative_to(ROOT)),
            "steps": [f"colab new -s {job}" + (f" --gpu {a.gpu}" if a.gpu else " (CPU)")
                      + (" --high-mem" if a.high_mem else ""),
                      f"colab upload <code.tar.gz> {REMOTE}/code.tar.gz",
                      f"colab exec -s {job} -f bootstrap.py --timeout {a.max_hours*3600:.0f}",
                      f"colab download {REMOTE}/outputs.tar.gz runs/{job}/output.tar.gz",
                      f"colab stop -s {job}"]}
    if a.dry_run:
        shutil.rmtree(stage, ignore_errors=True)
        print(json.dumps(plan, indent=2))
        return

    (rd / "colab.json").write_text(json.dumps(
        {**{k: plan[k] for k in ("job", "gpu", "high_mem", "entry", "args", "max_hours")},
         "submitted": now()}, indent=2))
    usage_rw(lambda r: r.append({"job": job, "gpu": a.gpu, "seconds": 0, "submitted": now()}))

    lf = open(ROOT / "logs" / f"colab_{job}.log", "a")
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_poll", job],
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                         start_new_session=True, close_fds=True)
    state_cli("job", job, "running", "--pid", str(p.pid), "--kind", "colab")
    jlog(job)(f"submitted, poller pid {p.pid}")
    print(json.dumps({"job": job, "gpu": a.gpu or "cpu", "poller_pid": p.pid,
                      "log": f"logs/colab_{job}.log"}))


def run_job(job):
    """new -> upload -> exec -> download -> stop. The VM is released in `finally`, because an
    idle Colab session keeps consuming compute units."""
    jl = jlog(job)
    m = meta(job)
    rd, stage = run_dir(job), run_dir(job) / "_stage"
    started = time.time()
    created = False
    try:
        args = ["new", "-s", job]
        if m.get("gpu"):
            args += ["--gpu", m["gpu"]]
        if m.get("high_mem"):
            args += ["--high-mem"]
        jl(f"allocating: {' '.join(args)}")
        r = colab(*args, timeout=900)
        if r.returncode != 0:
            err = strip(r.stderr or r.stdout)
            if "400" in err or "quota" in err.lower() or "entitle" in err.lower():
                raise RuntimeError(
                    f"Colab refused a {m.get('gpu') or 'CPU'} runtime. Accelerators are "
                    f"tier-gated: a 400 here means this account has no entitlement or no "
                    f"compute units left. Try --gpu T4, or CPU, or top up at `colab pay`. "
                    f"Original: {err[-300:]}")
            raise RuntimeError(f"colab new failed: {err[-400:]}")
        created = True
        jl("session allocated")

        for name in ("code.tar.gz", "data.tar.gz"):
            src = stage / name
            if src.exists():
                colab("upload", str(src), f"{REMOTE}/{name}", "-s", job, timeout=1800, check=True)
                jl(f"uploaded {name}")

        secs = float(m.get("max_hours", 6)) * 3600
        jl(f"executing entry, timeout {secs:.0f}s")
        r = colab("exec", "-s", job, "-f", str(stage / "bootstrap.py"),
                  "--timeout", f"{secs:.0f}", capture=True, timeout=secs + 600)
        out = strip(r.stdout)
        (rd / "run.log").write_text((r.stdout or "") + "\n--- stderr ---\n" + (r.stderr or ""))
        result = {}
        for line in out.splitlines():
            if line.startswith("__COLAB_RESULT__"):
                try:
                    result = json.loads(line[len("__COLAB_RESULT__"):])
                except ValueError:
                    pass
        jl(f"entry finished rc={result.get('rc', r.returncode)}")

        try:
            colab("download", f"{REMOTE}/outputs.tar.gz", str(rd / "output.tar.gz"),
                  "-s", job, timeout=1800, check=True)
            with tarfile.open(rd / "output.tar.gz") as t:
                t.extractall(rd, filter="data")
            (rd / "output.tar.gz").unlink()
            jl(f"outputs unpacked into {rd.relative_to(ROOT)}/output/")
        except Exception as e:
            jl(f"OUTPUT RETRIEVAL FAILED: {e}")
            raise RuntimeError(f"the job ran but its outputs could not be retrieved: {e}")

        rc = result.get("rc", r.returncode)
        if rc != 0:
            raise RuntimeError(f"entry script exited {rc}; see runs/{job}/run.log")
        return True, None
    except Exception as e:
        return False, str(e)
    finally:
        elapsed = int(time.time() - started)
        usage_rw(lambda recs: [x.update(seconds=elapsed, ended=now())
                               for x in recs if x["job"] == job])
        if created:
            s = colab("stop", "-s", job, timeout=300)
            jl("session stopped" if s.returncode == 0
               else f"WARNING: stop failed ({strip(s.stderr)[-200:]}) - "
                    f"check `colab sessions`, an idle VM burns compute units")
        shutil.rmtree(stage, ignore_errors=True)


def cmd_poll(a):
    job = a.job_name
    time.sleep(10)                       # let submit register our pid first
    ok, err = False, None
    try:
        ok, err = run_job(job)
    except BaseException as e:           # noqa: BLE001 - must still mark the job
        err = repr(e)
    if ok:
        state_cli("job", job, "finished")
        jlog(job)("DONE")
    else:
        log_failure("colab", job=job, stage="run", error=(err or "unknown")[:2000])
        state_cli("job", job, "failed")
        jlog(job)(f"FAILED: {err}")
        sys.exit(1)


def cmd_status(a):
    r = colab("status", "-s", a.job_name, timeout=120)
    print(json.dumps({"job": a.job_name, "exit": r.returncode,
                      "status": strip(r.stdout) or strip(r.stderr)}, indent=2))


def cmd_fetch(a):
    job = a.job_name
    rd = run_dir(job)
    r = colab("download", f"{REMOTE}/outputs.tar.gz", str(rd / "output.tar.gz"), "-s", job,
              timeout=1800)
    if r.returncode != 0:
        die(f"download failed (the VM may already be released): {strip(r.stderr)[-300:]}")
    with tarfile.open(rd / "output.tar.gz") as t:
        t.extractall(rd, filter="data")
    (rd / "output.tar.gz").unlink()
    print(json.dumps({"output": str((rd / "output").relative_to(ROOT))}))


def cmd_stop(a):
    r = colab("stop", "-s", a.job_name, timeout=300)
    print(json.dumps({"job": a.job_name, "stopped": r.returncode == 0,
                      "detail": strip(r.stdout or r.stderr)[-300:]}))


def cmd_quota(_):
    out = {"local_record": {}, "colab_usage": None, "sessions": None}
    recs = json.loads(USAGE.read_text()) if USAGE.exists() else []
    cut = datetime.now(timezone.utc) - timedelta(days=7)
    tot = 0
    for r in recs:
        try:
            t = datetime.strptime(r["submitted"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError):
            continue
        if t >= cut:
            tot += r.get("seconds", 0)
    out["local_record"] = {"jobs": len(recs), "trailing_7d_vm_hours": round(tot / 3600, 2)}
    u = colab("usage", timeout=120)
    out["colab_usage"] = strip(u.stdout) or strip(u.stderr) or "unavailable"
    s = colab("sessions", timeout=120)
    out["sessions"] = strip(s.stdout) or strip(s.stderr) or "none"
    print(json.dumps(out, indent=2))
    live = [r for r in recs if not r.get("ended")]
    print("\n=== SESSIONS THAT MAY STILL HOLD A VM ===")
    print("none" if not live else "\n".join(
        f"{r['job']}: submitted {r['submitted']} -> colab stop -s {r['job']}" for r in live))


def cmd_auth(_):
    print(f"""Colab authentication is an interactive browser flow; it cannot be done unattended.

Run this once yourself, approve in the browser, and paste the code back:

    {colab_exe()} --config {SESSIONS.relative_to(ROOT)} sessions

That prints a Google sign-in URL and waits for the authorization code. Once it returns a
session list (even an empty one), this machine is authenticated and `bioto run` can submit
Colab jobs on its own.

If you prefer Application Default Credentials (better for a headless box), the CLI's own
guide gives:

    gcloud auth application-default login --scopes=openid,\\
https://www.googleapis.com/auth/cloud-platform,\\
https://www.googleapis.com/auth/userinfo.email,\\
https://www.googleapis.com/auth/colaboratory

then pass --auth=adc. Accelerators are tier-gated: Colab Pro or Pro+ with compute units
remaining is what makes a GPU runtime allocatable.""")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit"); s.add_argument("job_name")
    s.add_argument("--code", required=True); s.add_argument("--entry", required=True)
    s.add_argument("--data"); s.add_argument("--args", default="")
    s.add_argument("--gpu", default="T4", help=f"one of {', '.join(GPUS)}, or empty for CPU")
    s.add_argument("--high-mem", action="store_true", help="needs Colab Pro or Pro+")
    s.add_argument("--max-hours", type=float, default=6.0,
                   help="execution timeout; the CLI's own default is 30 SECONDS, so this is "
                        "always passed explicitly")
    s.add_argument("--dry-run", action="store_true")
    for n in ("status", "fetch", "stop", "_poll"):
        p = sub.add_parser(n); p.add_argument("job_name")
    sub.add_parser("quota"); sub.add_parser("auth")
    a = ap.parse_args()
    {"submit": cmd_submit, "status": cmd_status, "fetch": cmd_fetch, "stop": cmd_stop,
     "_poll": cmd_poll, "quota": cmd_quota, "auth": cmd_auth}[a.cmd](a)


if __name__ == "__main__":
    main()
