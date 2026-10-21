"""
Shared plumbing for every script: paths, keys, logging, and the ONLY sanctioned way
to read/write state/STATE.json (locked, atomic). Nothing here makes a decision.
"""
import contextlib, fcntl, json, os, pathlib, re, sys, tempfile
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / "state" / "STATE.json"
CACHE = ROOT / "cache"

# Lives OUTSIDE the workspace on purpose: it holds institutional session cookies.
BROWSER_PROFILE = pathlib.Path(os.getenv(
    "PIPELINE_BROWSER_PROFILE",
    pathlib.Path.home() / ".config" / "research-pipeline" / "browser-profile"))

try:
    from dotenv import load_dotenv
    # `.env` is the conventional name and what .env.example copies to; `keys.env` is the
    # original one and still honoured. Neither overrides a variable already in the
    # environment, so CI and one-off `KEY=... python ...` invocations win.
    for _envfile in (".env", "keys.env"):
        load_dotenv(ROOT / _envfile, override=False)
except ImportError:
    pass


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def logger(tag):
    def log(msg):
        print(f"  [{tag}] {msg}", file=sys.stderr)
    return log


def safe_key(ident: str) -> str:
    """Filesystem-safe cache key for a DOI or arXiv id. Must match resolve.py."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", ident.strip().lower())


@contextlib.contextmanager
def locked_state():
    """Read-modify-write STATE.json under an exclusive lock, written atomically.
    A crash mid-write leaves the previous file intact rather than half a JSON."""
    lock = STATE.with_suffix(".lock")
    lock.touch(exist_ok=True)
    with open(lock) as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        s = json.loads(STATE.read_text())
        yield s
        s["updated"] = now()
        fd, tmp = tempfile.mkstemp(dir=STATE.parent, prefix=".STATE.", suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(s, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, STATE)


def read_state():
    return json.loads(STATE.read_text())


def append_log(s, msg, actor="orchestrator"):
    s.setdefault("log", []).append({"t": now(), "actor": actor, "msg": msg})


def codex_argv(*args):
    """Argv for a scripts/codex_run.sh call.

    Invoked through `bash` on purpose: the executable bit is lost by a zip download, by some
    CI checkouts and by any filesystem without permission bits, and a missing +x otherwise
    surfaces as a bare PermissionError traceback from deep inside subprocess. Also checks the
    Codex CLI itself, so "you have not installed codex" does not look like a crash.
    """
    import shutil
    if not shutil.which("codex"):
        raise SystemExit(
            "the Codex CLI is required for this step but is not on PATH.\n"
            "  install:  npm i -g @openai/codex    then:  codex login\n"
            "  check:    python scripts/selftest.py\n"
            "Codex writes all code and judges every claim; the pipeline has no fallback for it "
            "by design - the model that writes claims must not be the one that rules on them.")
    return ["bash", str(ROOT / "scripts" / "codex_run.sh"), *args]


def log_failure(kind, **fields):
    """Append-only failure record for the researcher's own knowledge (logs/<kind>_failures.jsonl).
    Purely informational: nothing in the pipeline reads it or changes course because of it."""
    p = ROOT / "logs" / f"{kind}_failures.jsonl"
    p.parent.mkdir(exist_ok=True)
    with open(p, "a") as f:
        f.write(json.dumps({"t": now(), **fields}, ensure_ascii=False) + "\n")


def set_activity(actor, what, target=None, job=None):
    """What the pipeline is doing RIGHT NOW - read by the dashboard. actor: opus|codex|nli|script|you."""
    with locked_state() as s:
        s["activity"] = {"actor": actor, "what": what, "target": target, "since": now()}
        if job:
            s.setdefault("jobs", [])
            s["jobs"] = [j for j in s["jobs"] if j.get("name") != job.get("name")] + [job]


def end_job(name, status):
    with locked_state() as s:
        for j in s.get("jobs", []):
            if j.get("name") == name:
                j.update(status=status, ended=now())
        s["jobs"] = s.get("jobs", [])[-30:]


def cutoff():
    """PIPELINE_CUTOFF=YYYY-MM-DD (retrospective tests, scripts/retro.py); None = no cutoff."""
    return os.getenv("PIPELINE_CUTOFF") or None


def paper_date_end(key):
    """Latest date (YYYY-MM-DD) a cached paper could have been published, or None if unknown.
    Partial dates round UP (year -> Dec 31, arXiv YYMM -> month end) so a cutoff never lets an
    uncertain paper through. Sources: arXiv id, record.json metadata publication_date, then year."""
    import calendar
    m = re.match(r"^(?:arxiv[:_])?(\d{2})(\d{2})\.\d{4,5}(?:v\d+)?$", key.strip().lower())
    if m:
        y, mo = 2000 + int(m[1]), int(m[2])
        if 1 <= mo <= 12:
            return f"{y}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"
    try:
        md = json.loads((CACHE / key / "record.json").read_text()).get("metadata") or {}
    except (OSError, ValueError):
        return None
    d = str(md.get("publication_date") or "")
    if re.match(r"^\d{4}-\d{2}-\d{2}", d):
        return d[:10]
    return f"{int(md['year'])}-12-31" if md.get("year") else None


def blocked_by_cutoff(key):
    """None if the paper may be used under the active cutoff, else the reason. Unknown date =
    excluded: a retrospective test must not leak the future through missing metadata."""
    c = cutoff()
    if not c:
        return None
    d = paper_date_end(key)
    if d is None:
        return f"publication date unknown (cutoff {c})"
    return f"published {d} is after cutoff {c}" if d > c else None
