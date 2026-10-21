#!/usr/bin/env python
"""
Kaggle launcher: run an experiment on Kaggle's 16 GB GPU when it does not fit the local 3050.

  kaggle_run.py submit <job> --code DIR --entry script.py [--data DIR] [--args "..."]
                       [--gpu t4|p100] [--resume-from JOB] [--force] [--dry-run]
  kaggle_run.py status <job>          kernel status as JSON
  kaggle_run.py fetch  <job>          kernel output -> runs/<job>/output/
  kaggle_run.py wait   <job> [--poll 120]   block until finished, then fetch
  kaggle_run.py quota                 GPU hours used in the trailing 7 days vs ~30 h/week, plus any
                                      job still marked running (POSSIBLY STILL RUNNING)
  submit --max-hours H (default 6): runaway guard, see `runaway` below.

DRIVER INTEGRATION. driver.sh only knows local PIDs (STATE.json jobs[].pid). `submit` forks a
detached local poller (`_poll`), registers THAT pid via `state.py job <job> running --kind kaggle`,
and the poller polls the kernel, fetches the output, then calls `state.py job <job> finished`
(or `failed`). jobs_running() therefore sees the job as alive until the results are on disk.
Poller progress goes to logs/kaggle_<job>.log; failures also to logs/kaggle_failures.jsonl.

ENTRY-SCRIPT CONTRACT (12 h session cap; Kaggle kills kernels at 12 h):
  * the entry runs with cwd=/kaggle/working and must write ALL results and checkpoints there;
    only /kaggle/working is returned by `fetch`.
  * the entry must checkpoint periodically and, on start, resume from a checkpoint if found.
  * code dataset dir: env KAGGLE_CODE_DIR; data dataset dir: env KAGGLE_DATA_DIR (if --data).
  * `--resume-from JOB` uploads runs/JOB/output/ (that job's fetched /kaggle/working) as an extra
    private dataset and exposes it as env KAGGLE_RESUME_DIR; the entry copies its checkpoint from
    there into /kaggle/working and continues. A timed-out kernel still returns its working dir.
  * a non-zero exit code of the entry fails the kernel (-> job marked failed).
  * agents never run on Kaggle; no keys are ever uploaded (keys.env, *.env, *.key, .git, __pycache__
    are filtered from every dataset).

Credentials: ~/.kaggle/kaggle.json or KAGGLE_USERNAME/KAGGLE_KEY (read from keys.env if absent
from the environment). Values are never printed or logged.
"""
import argparse, fcntl, fnmatch, json, os, re, shlex, shutil, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, now, logger, log_failure  # noqa: E402

log = logger("kaggle")
QUOTA = ROOT / "state" / "kaggle_quota.json"
WEEKLY_CAP_S = 30 * 3600
EXCLUDE = [".git", "__pycache__", "*.key", "*.env", ".env*", "keys.env", "*.pyc", ".ipynb_checkpoints"]
ACC = {"t4": "NvidiaTeslaT4", "p100": "NvidiaTeslaP100"}
DONE = {"COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED"}


def die(msg, code=1):
    log("ERROR: " + msg)
    sys.exit(code)


# ---------------------------------------------------------------- credentials / API
def load_credentials():
    """Fill the Kaggle credential env vars from keys.env if not already in the environment.

    The kaggle client >= 2.x authenticates with a single KAGGLE_API_TOKEN (the token copied
    from https://www.kaggle.com/settings/api) and IGNORES the legacy KAGGLE_USERNAME/KAGGLE_KEY
    pair - supplying only the legacy pair makes every write and kernels call fail with a bare
    401, while unauthenticated reads still appear to succeed. keys.env predates that change and
    stores the token as KAGGLE_KEY, so the token is mirrored into KAGGLE_API_TOKEN here.
    """
    p = ROOT / "keys.env"
    if p.exists():
        for line in p.read_text().splitlines():
            m = re.match(r"\s*(?:export\s+)?(KAGGLE_USERNAME|KAGGLE_KEY|KAGGLE_API_TOKEN)\s*=\s*(.*?)\s*$", line)
            if m and m[2] and not os.getenv(m[1]):
                os.environ[m[1]] = m[2].strip("'\"")
    if not os.getenv("KAGGLE_API_TOKEN") and os.getenv("KAGGLE_KEY"):
        os.environ["KAGGLE_API_TOKEN"] = os.environ["KAGGLE_KEY"]


def username():
    load_credentials()
    if os.getenv("KAGGLE_USERNAME"):
        return os.environ["KAGGLE_USERNAME"]
    p = Path.home() / ".kaggle" / "kaggle.json"
    try:
        return json.loads(p.read_text())["username"]
    except (OSError, KeyError, ValueError):
        die("no Kaggle credentials: set KAGGLE_USERNAME/KAGGLE_KEY in keys.env or create ~/.kaggle/kaggle.json")


def api():
    load_credentials()
    from kaggle.api.kaggle_api_extended import KaggleApi
    a = KaggleApi()
    a.authenticate()
    return a


def slug(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")


# ---------------------------------------------------------------- paths / bookkeeping
def run_dir(job):
    return ROOT / "runs" / job


def meta(job):
    p = run_dir(job) / "kaggle.json"
    if not p.exists():
        die(f"no {p.relative_to(ROOT)}: job '{job}' was never submitted")
    return json.loads(p.read_text())


def jlog(job):
    p = ROOT / "logs" / f"kaggle_{job}.log"
    p.parent.mkdir(exist_ok=True)
    def w(msg):
        with open(p, "a") as f:
            f.write(f"{now()} {msg}\n")
    return w


def quota_rw(fn):
    """Locked read-modify-write of state/kaggle_quota.json. fn(list_of_records) mutates in place."""
    QUOTA.parent.mkdir(exist_ok=True)
    lock = QUOTA.with_suffix(".lock")
    lock.touch(exist_ok=True)
    with open(lock) as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        recs = json.loads(QUOTA.read_text()) if QUOTA.exists() else []
        fn(recs)
        tmp = QUOTA.with_suffix(".tmp")
        tmp.write_text(json.dumps(recs, indent=2) + "\n")
        os.replace(tmp, QUOTA)
    return recs


def week_of(dt):
    y, w, _ = dt.isocalendar()
    return f"{y}-W{w:02d}"


def used_trailing_7d():
    if not QUOTA.exists():
        return 0.0
    cut = datetime.now(timezone.utc) - timedelta(days=7)
    tot = 0.0
    for r in json.loads(QUOTA.read_text()):
        t = datetime.strptime(r["submitted"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if t >= cut:
            tot += r.get("gpu_seconds", 0)
    return tot


def state_cli(*args):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "state.py"), *args],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)


# ---------------------------------------------------------------- datasets
MAX_STAGE_BYTES = int(1.5 * 1024**3)
SKIP_DIRS = {"_stage", "_kstage", "cache", "logs", ".claude", ".git", "state", "__pycache__"}
KEEP_RUN = "runs/baseline_ba_ddg"
KEEP_RUN_SUBDIRS = {"attempt_4", "attempt_5"}  # small; entry copies them for resume


def _stage_ignore(src, dst):
    src, dst = Path(src), Path(dst).resolve()

    def ign(d, names):
        d = Path(d)
        rel = d.relative_to(src).as_posix()
        out = []
        for n in names:
            p = (d / n).resolve()
            relp = n if rel == "." else f"{rel}/{n}"
            if any(fnmatch.fnmatch(n, e) for e in EXCLUDE) or n.endswith(".pdf"):
                out.append(n)
            elif p == dst or dst in p.parents:
                out.append(n)  # never copy the staging dir into itself
            elif (d / n).is_dir() and n in SKIP_DIRS:
                out.append(n)
            elif rel == "." and n == "runs":
                continue  # handled below: only the baseline run dir survives
            elif rel == "runs" and (d / n).is_dir() and relp != KEEP_RUN:
                out.append(n)
            elif rel == "runs" and not (d / n).is_dir():
                out.append(n)
            elif rel == KEEP_RUN and (d / n).is_dir() and n not in KEEP_RUN_SUBDIRS:
                out.append(n)
            elif rel == KEEP_RUN and n.endswith(".log"):
                out.append(n)
        return out
    return ign


def stage(src, dst):
    """Copy src -> dst, dropping secrets/junk/self. Aborts if staged size > 1.5 GB."""
    src = Path(src).resolve()
    if not src.is_dir():
        die(f"not a directory: {src}")
    if dst.exists():
        shutil.rmtree(dst)
    total = [0]

    def cp(s, d, **kw):
        total[0] += os.path.getsize(s)
        if total[0] > MAX_STAGE_BYTES:
            raise RuntimeError("staged size exceeds 1.5 GB")
        return shutil.copy2(s, d, **kw)
    try:
        shutil.copytree(src, dst, ignore=_stage_ignore(src, dst), symlinks=False, copy_function=cp)
    except Exception as e:
        shutil.rmtree(dst, ignore_errors=True)
        die(f"staging {src} aborted: {e}")
    files = sorted(str(p.relative_to(dst)) for p in dst.rglob("*") if p.is_file())
    bad = [f for f in files if any(fnmatch.fnmatch(Path(f).name, p) for p in EXCLUDE)]
    assert not bad, bad
    print(f"staged {src.name}: {len(files)} files, {total[0]/1e6:.1f} MB", file=sys.stderr)
    return files


def push_dataset(a, user, dslug, title, folder, job, dry):
    (folder / "dataset-metadata.json").write_text(json.dumps(
        {"title": title[:50].ljust(6, "_"), "id": f"{user}/{dslug}", "licenses": [{"name": "other"}]}))
    if dry:
        return
    try:
        exists = any(d.ref == f"{user}/{dslug}" for d in a.dataset_list(mine=True, search=dslug))
    except Exception:  # listing is a convenience; fall back to try-create
        exists = False
    notes = f"{job} {now()}"
    if exists:
        a.dataset_create_version(str(folder), notes, quiet=True, dir_mode="zip")
    else:
        try:
            a.dataset_create_new(str(folder), public=False, quiet=True, dir_mode="zip")
        except Exception as e:  # already exists but search missed it
            if "already" not in str(e).lower():
                raise
            a.dataset_create_version(str(folder), notes, quiet=True, dir_mode="zip")
    for _ in range(60):  # kernel push fails if the dataset is not ready yet
        st = str(a.dataset_status(f"{user}/{dslug}")).lower()
        if "ready" in st:
            return
        time.sleep(5)
    die(f"dataset {user}/{dslug} not ready after 5 min")


WRAPPER = '''\
# generated by scripts/kaggle_run.py - do not edit
import os, shlex, subprocess, sys
ENTRY = {entry!r}
ARGS = {args!r}
SLUGS = {slugs!r}   # env var -> dataset slug

def find_dir(slug):
    for root, dirs, _ in os.walk("/kaggle/input"):
        if os.path.basename(root) == slug:
            return root
    return None

env = dict(os.environ)
for var, s in SLUGS.items():
    d = find_dir(s)
    print(var, "->", d, flush=True)
    if d:
        env[var] = d
code = env["KAGGLE_CODE_DIR"]
env["PYTHONPATH"] = code + os.pathsep + env.get("PYTHONPATH", "")
os.makedirs("/kaggle/working", exist_ok=True)
cmd = [sys.executable, os.path.join(code, ENTRY)] + shlex.split(ARGS)
print("RUN", cmd, flush=True)
rc = subprocess.call(cmd, cwd="/kaggle/working", env=env)
print("entry exit code", rc, flush=True)
sys.exit(rc)
'''


# ---------------------------------------------------------------- commands
def cmd_submit(a_):
    job = a_.job_name
    if not re.fullmatch(r"[A-Za-z0-9._-]+", job):
        die("job_name must match [A-Za-z0-9._-]+")
    used = used_trailing_7d()
    if used > WEEKLY_CAP_S and not a_.force:
        die(f"trailing-7-day GPU use is {used/3600:.1f} h, over the 30 h/week budget; use --force to override")
    code = Path(a_.code).resolve()
    if not (code / a_.entry).is_file():
        die(f"entry {a_.entry} not found in {code}")
    user = username()
    rd = run_dir(job)
    if (rd / "kaggle.json").exists() and not a_.dry_run:
        die(f"job '{job}' already submitted; pick a new job name")
    sd = rd / "_stage"
    base = slug(job)
    ksl = f"{user}/{base}"
    ds = {"KAGGLE_CODE_DIR": (f"{base}-code", code)}
    if a_.data:
        ds["KAGGLE_DATA_DIR"] = (f"{base}-data", Path(a_.data).resolve())
    if a_.resume_from:
        prev = run_dir(a_.resume_from) / "output"
        if not prev.is_dir() or not any(prev.iterdir()):
            die(f"--resume-from {a_.resume_from}: {prev} missing/empty (fetch it first)")
        ds["KAGGLE_RESUME_DIR"] = (f"{slug(a_.resume_from)}-out", prev)

    staged = {}
    for var, (dslug, src) in ds.items():
        staged[var] = stage(src, sd / dslug)
    wrapdir = sd / "kernel"
    wrapdir.mkdir(parents=True, exist_ok=True)
    (wrapdir / "main.py").write_text(WRAPPER.format(
        entry=a_.entry, args=a_.args, slugs={v: s for v, (s, _) in ds.items()}))
    kmeta = {"id": ksl, "title": base[:50].ljust(6, "_"), "code_file": "main.py", "language": "python",
             "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
             "dataset_sources": [f"{user}/{s}" for s, _ in ds.values()],
             "competition_sources": [], "kernel_sources": [], "model_sources": []}
    (wrapdir / "kernel-metadata.json").write_text(json.dumps(kmeta, indent=2))

    if a_.dry_run:
        print(json.dumps({"kernel_metadata": kmeta, "accelerator": ACC[a_.gpu],
                          "datasets": {s: {"env": v, "files": staged[v]} for v, (s, _) in ds.items()},
                          "stage_dir": str(sd)}, indent=2))
        return

    jl = jlog(job)
    a = api()
    try:
        for var, (dslug, _) in ds.items():
            log(f"uploading dataset {user}/{dslug} ({len(staged[var])} files)")
            jl(f"dataset {user}/{dslug} {len(staged[var])} files")
            push_dataset(a, user, dslug, dslug, sd / dslug, job, False)
        resp = a.kernels_push(str(wrapdir), acc=ACC[a_.gpu])
    except Exception as e:
        log_failure("kaggle", job=job, slug=ksl, stage="submit", error=str(e)[:2000])
        jl(f"SUBMIT FAILED: {e}")
        die(f"Kaggle rejected the submission: {e}")
    if getattr(resp, "error", None):
        log_failure("kaggle", job=job, slug=ksl, stage="submit", error=str(resp.error)[:2000])
        jl(f"SUBMIT FAILED: {resp.error}")
        die(f"Kaggle rejected the kernel: {resp.error}")
    url = getattr(resp, "url", None) or f"https://www.kaggle.com/code/{ksl}"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "kaggle.json").write_text(json.dumps({
        "job": job, "kernel": ksl, "url": str(url), "datasets": [f"{user}/{s}" for s, _ in ds.values()],
        "submitted": now(), "entry": a_.entry, "args": a_.args, "gpu": a_.gpu,
        "resume_from": a_.resume_from, "max_hours": a_.max_hours}, indent=2))
    shutil.rmtree(sd, ignore_errors=True)
    t = datetime.now(timezone.utc)
    quota_rw(lambda recs: recs.append({"job": job, "kernel": ksl, "gpu_seconds": 0,
                                       "week": week_of(t), "submitted": now()}))
    # detached poller; its PID is what driver.sh's jobs_running() watches
    lf = open(ROOT / "logs" / f"kaggle_{job}.log", "a")
    p = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_poll", job],
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=lf, stderr=lf,
                         start_new_session=True, close_fds=True)
    state_cli("job", job, "running", "--pid", str(p.pid), "--kind", "kaggle")
    jl(f"submitted {ksl} url={url} poller_pid={p.pid}")
    print(json.dumps({"job": job, "kernel": ksl, "url": str(url), "poller_pid": p.pid}))


def kstatus(job):
    r = api().kernels_status(meta(job)["kernel"])
    st = getattr(r.status, "name", str(r.status)).split(".")[-1]
    return {"kernel": meta(job)["kernel"], "status": st, "failure_message": r.failure_message or ""}


def cmd_status(a_):
    print(json.dumps(kstatus(a_.job_name)))


def fetch(job):
    out = run_dir(job) / "output"
    out.mkdir(parents=True, exist_ok=True)
    a = api()
    k = meta(job)["kernel"]
    files, tok = [], None
    while True:  # paginated
        fs, tok = a.kernels_output(k, path=str(out), force=True, quiet=True, page_token=tok)
        files += fs or []
        if not tok:
            break
    return out, files


def cmd_fetch(a_):
    out, files = fetch(a_.job_name)
    log(f"{len(files)} files -> {out}")
    print(json.dumps({"output": str(out), "files": len(files)}))


def cmd_wait(a_):
    code = poll(a_.job_name, a_.poll, set_state=False)
    sys.exit(0 if code == "COMPLETE" else 1)


def runaway(job, m, elapsed_h, jl):
    """Kernel exceeded --max-hours. The kaggle client 2.2.4 has NO cancel/stop call for kernels
    (KaggleApi has kernels_push/status/output/logs/delete/... but nothing like kernels_cancel;
    `kaggle kernels --help` lists no stop command), so we cannot stop it from here. Say so loudly;
    the researcher must stop it in the browser. Returns the failure reason."""
    url = m.get("url") or f"https://www.kaggle.com/code/{m['kernel']}"
    reason = "exceeded --max-hours"
    stopper = next((n for n in ("kernels_cancel", "kernel_cancel", "kernels_stop", "kernel_stop")
                    if hasattr(api(), n)), None)
    stopped = False
    if stopper:
        try:
            getattr(api(), stopper)(m["kernel"])
            stopped = True
        except Exception as e:
            jl(f"{stopper} failed: {e}")
    if stopped:
        msg = f"RUNAWAY: {job} exceeded {m.get('max_hours', 6.0)} h ({elapsed_h:.2f} h); stop requested via {stopper}"
    else:
        msg = (f"RUNAWAY: {job} exceeded {m.get('max_hours', 6.0)} h ({elapsed_h:.2f} h) and the kaggle API "
               f"CANNOT cancel a kernel. STOP IT MANUALLY IN THE BROWSER NOW: {url} "
               f"(Session options -> Stop Session), otherwise it keeps eating GPU quota until Kaggle's 12 h cap.")
    log(msg)
    jl(msg)
    log_failure("kaggle", job=job, slug=m["kernel"], stage="runaway", reason=reason,
                elapsed_hours=round(elapsed_h, 3), cancelled=stopped, url=url)
    secs = int(elapsed_h * 3600)  # conservative: count the whole time since submit
    quota_rw(lambda recs: [r.update(gpu_seconds=secs, ended=now(), runaway=True) for r in recs if r["job"] == job])
    return reason


def poll(job, interval, set_state):
    """Poll until terminal; fetch output; update quota; (optionally) flip job state."""
    jl = jlog(job)
    m = meta(job)
    t0, started = time.time(), None
    try:
        sub_t = datetime.strptime(m["submitted"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, ValueError):
        sub_t = datetime.now(timezone.utc)
    max_h = float(m.get("max_hours", 6.0))
    st = {"status": "UNKNOWN", "failure_message": ""}
    while True:
        try:
            st = kstatus(job)
        except Exception as e:  # transient network error: log, keep polling (not a retry of the job)
            jl(f"status error (will keep polling): {e}")
            time.sleep(interval)
            continue
        if st["status"] == "RUNNING" and started is None:
            started = time.time()
        jl(f"status {st['status']}")
        if st["status"] in DONE:
            break
        el_h = (datetime.now(timezone.utc) - sub_t).total_seconds() / 3600
        if el_h > max_h:
            runaway(job, m, el_h, jl)
            if set_state:
                state_cli("job", job, "failed")
            return "RUNAWAY"
        time.sleep(interval)
    secs = int(time.time() - (started or t0)) if started or st["status"] != "ERROR" else 0
    quota_rw(lambda recs: [r.update(gpu_seconds=secs, ended=now()) for r in recs if r["job"] == job])
    err = None
    try:
        out, files = fetch(job)
        jl(f"fetched {len(files)} files -> {out}")
    except Exception as e:
        err = f"fetch failed: {e}"
        jl(err)
    if st["status"] != "COMPLETE" or err:
        text = err or st["failure_message"] or f"kernel ended {st['status']}"
        # the kernel log (best effort) is in the fetched output as <slug>.log; keep it
        log_failure("kaggle", job=job, slug=m["kernel"], stage="run", status=st["status"], error=text[:4000])
        jl(f"FAILED: {text}")
        if set_state:
            state_cli("job", job, "failed")
    else:
        jl(f"finished in {secs}s GPU")
        if set_state:
            state_cli("job", job, "finished")
    return st["status"] if not err else "ERROR"


def cmd_poll(a_):  # internal: the detached poller
    time.sleep(15)  # let `submit` register our PID before we can flip the job state
    try:
        poll(a_.job_name, 60, set_state=True)
    except BaseException as e:
        jlog(a_.job_name)(f"POLLER CRASHED: {e!r}")
        log_failure("kaggle", job=a_.job_name, slug=meta(a_.job_name)["kernel"], stage="poller", error=repr(e))
        state_cli("job", a_.job_name, "failed")
        raise


def cmd_quota(_):
    recs = json.loads(QUOTA.read_text()) if QUOTA.exists() else []
    used = used_trailing_7d()
    wk = week_of(datetime.now(timezone.utc))
    out = {"trailing_7d_gpu_hours": round(used / 3600, 3),
           "remaining_of_30h": round(max(0, WEEKLY_CAP_S - used) / 3600, 3),
           "this_iso_week": wk,
           "this_week_gpu_hours": round(sum(r["gpu_seconds"] for r in recs if r["week"] == wk) / 3600, 3),
           "jobs": len(recs)}
    try:  # Kaggle's own accounting, best effort (covers usage outside this pipeline)
        q = api().quota_view().gpu_quota
        out["kaggle_reported"] = {"used_h": round(q.time_used.total_seconds() / 3600, 2),
                                  "allowed_h": round(q.total_time_allowed.total_seconds() / 3600, 2)}
    except Exception as e:
        out["kaggle_reported"] = f"unavailable: {str(e)[:100]}"
    print(json.dumps(out, indent=2))
    # safety net: jobs with no end time (a finished/failed poll sets "ended"; legacy records
    # without it count as finished once gpu_seconds > 0)
    live = [r for r in recs if not r.get("ended") and not r.get("gpu_seconds")]
    print("\n=== POSSIBLY STILL RUNNING ===")
    if not live:
        print("none")
    for r in live:
        t = datetime.strptime(r["submitted"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        h = (datetime.now(timezone.utc) - t).total_seconds() / 3600
        url = f"https://www.kaggle.com/code/{r['kernel']}"
        try:
            url = json.loads((run_dir(r["job"]) / "kaggle.json").read_text()).get("url") or url
        except (OSError, ValueError):
            pass
        print(f"{r['job']}: running {h:.2f} h since {r['submitted']}  {url}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit"); s.add_argument("job_name")
    s.add_argument("--code", required=True); s.add_argument("--entry", required=True)
    s.add_argument("--data"); s.add_argument("--args", default="")
    s.add_argument("--gpu", choices=list(ACC), default="t4"); s.add_argument("--resume-from")
    s.add_argument("--max-hours", type=float, default=6.0,
                   help="runaway guard: if the kernel is still non-terminal this long after submit, "
                        "try to stop it and mark the job failed (default 6.0; Kaggle's own cap is 12)")
    s.add_argument("--force", action="store_true"); s.add_argument("--dry-run", action="store_true")
    for n in ("status", "fetch", "wait", "_poll"):
        p = sub.add_parser(n); p.add_argument("job_name")
        if n == "wait":
            p.add_argument("--poll", type=int, default=120)
    sub.add_parser("quota")
    a = ap.parse_args()
    {"submit": cmd_submit, "status": cmd_status, "fetch": cmd_fetch, "wait": cmd_wait,
     "_poll": cmd_poll, "quota": cmd_quota}[a.cmd](a)


if __name__ == "__main__":
    main()
