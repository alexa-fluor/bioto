#!/usr/bin/env python
"""
Guided setup in the browser, so nobody has to hand-edit .env, problem.json or STEER.md.

  ./bioto setup            opens http://127.0.0.1:<port>/ with a step-by-step form

Writes exactly three things, and only after the user presses Save:
  .env                    keys and the user's email (existing values are kept unless replaced)
  config/problem.json     built from plain-language answers (refused once protocol_lock.json exists)
  inputs/STEER.md         the user's goal in their own words

Anything it replaces is first copied to <name>.bak-<timestamp>. Stdlib only. Listens on
127.0.0.1 only; every request needs the one-time token printed in the URL, and a Host/Origin
check blocks other web pages from talking to it. Secret values are never sent back to the page.
"""
import argparse, json, os, pathlib, platform, re, secrets, shutil, subprocess, sys, threading
import time, urllib.parse, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.getenv("BIOTO_SETUP_ROOT") or HERE.parent).resolve()

# plain name -> (key used in problem.json, "max"/"min")
METRICS = {
    "Pearson correlation": ("pearson", "max"),
    "Spearman correlation": ("spearman", "max"),
    "R squared": ("r2", "max"),
    "RMSE (error, lower is better)": ("rmse", "min"),
    "MAE (error, lower is better)": ("mae", "min"),
    "AUROC": ("auroc", "max"),
    "AUPRC": ("auprc", "max"),
    "Accuracy": ("accuracy", "max"),
    "F1 score": ("f1", "max"),
    "MCC": ("mcc", "max"),
}
ENV_KEYS = ["UNPAYWALL_EMAIL", "NCBI_EMAIL", "NCBI_API_KEY", "SEMANTIC_SCHOLAR_KEY",
            "KAGGLE_USERNAME", "KAGGLE_KEY", "GEMINI_API_KEY", "WILEY_API_KEY"]
SECRET = {"NCBI_API_KEY", "SEMANTIC_SCHOLAR_KEY", "KAGGLE_KEY", "GEMINI_API_KEY", "WILEY_API_KEY"}
COMPUTE_WORDS = {"1": "No extra cost: the improved method must run about as fast as the original.",
                 "2": "Up to about 2x the original's running cost is acceptable for a real gain.",
                 "3": "Up to about 3x the original's running cost is acceptable for a real gain."}


# ------------------------------------------------------------------ pure helpers (tested)
def normalise_doi(text):
    """DOI, doi.org URL, 'arXiv:1234.5678' or an arxiv.org URL -> a bare DOI, or None."""
    t = (text or "").strip()
    t = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", t, flags=re.I)
    t = re.sub(r"^doi:\s*", "", t, flags=re.I)
    m = re.search(r"arxiv(?:\.org)?[:./ ]*(?:abs/|pdf/)?(\d{4}\.\d{4,5})(?:v\d+)?", t, flags=re.I)
    if m:
        return f"10.48550/arXiv.{m.group(1)}"
    return t if re.match(r"^10\.\d{4,9}/\S+$", t) else None


def read_env(path):
    out = {}
    if path.exists():
        for line in path.read_text().splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$", line)
            if m and not line.lstrip().startswith("#"):
                out[m.group(1)] = m.group(2).strip("'\"")
    return out


def merge_env(existing_text, updates):
    """Set KEY=value in place, keeping every comment; append keys that are not there yet.
    Empty values are ignored so a blank box never wipes a saved key."""
    lines = existing_text.splitlines()
    for k, v in updates.items():
        if k not in ENV_KEYS or not str(v).strip() or re.search(r"[\r\n]", str(v)):
            continue
        v = str(v).strip()
        pat = re.compile(rf"^\s*{k}\s*=")
        for i, line in enumerate(lines):
            if pat.match(line):
                lines[i] = f"{k}={v}"
                break
        else:
            lines.append(f"{k}={v}")
    return "\n".join(lines) + "\n"


def build_problem(a):
    """Plain-language answers -> problem.json. Raises ValueError with a sentence a biologist
    can act on."""
    doi = normalise_doi(a.get("doi", ""))
    if not doi:
        raise ValueError("The paper's DOI looks wrong. Example: 10.1038/s41586-021-03819-2")
    label = a.get("metric")
    if label == "other":
        key = re.sub(r"[^a-z0-9_]+", "_", (a.get("custom_metric") or "").lower()).strip("_")
        direction = "min" if a.get("custom_direction") == "min" else "max"
        if not key:
            raise ValueError("Please name the score you want to improve.")
    elif label in METRICS:
        key, direction = METRICS[label]
    else:
        raise ValueError("Please choose the score you want to improve.")
    named = [n.strip() for n in re.split(r"[,\n]", a.get("datasets") or "") if n.strip()]
    names = [re.sub(r"[^A-Za-z0-9_.-]+", "_", n) for n in named] or ["main"]
    sota = {}
    for n in names:
        raw = (a.get("published") or {}).get(n, "")
        if str(raw).strip():
            try:
                sota[f"{n}/{key}" if named else key] = float(raw)
            except ValueError:
                raise ValueError(f"The published score for {n} must be a number, e.g. 0.54")
    if not sota:
        raise ValueError("Please enter the paper's published score for at least one dataset. "
                         "That number is what Bioto tries to beat.")
    guard, gdir = {}, {}
    gm = a.get("guard_metric")
    if gm and gm != "none" and gm in METRICS:
        gk, gd = METRICS[gm]
        if gk != key:
            guard[gk], gdir[gk] = 0.02, gd
    try:
        pct = float(a.get("identity") or 30)
        if not 10 <= pct <= 100:
            raise ValueError
    except ValueError:
        raise ValueError("Sequence identity must be a percentage between 10 and 100 (30 is typical).")
    metrics = [key] + [k for k in guard if k != key]
    return {
        "_comment": "Written by `bioto setup` from plain-language answers. Hash-locked after the baseline reproduces.",
        "target_paper_doi": doi,
        "codebase": (a.get("code_dir") or "inputs/code/").strip(),
        "dataset": {"source": (a.get("data_source") or "").strip() or None,
                    "path": (a.get("data_dir") or "data/").strip(), "n_items": None},
        "benchmark": {"datasets": names, "metrics": metrics},
        "primary_metric": key,  # plain key: the gate averages it across datasets when results are dataset/metric
        "direction": direction,
        "metric_directions": {key: direction, **gdir},
        "guard_metrics": guard,
        "guard_directions": gdir,
        "min_seeds": 3,
        "novelty_accept": 0.4,
        "noise_rule": "mean_gt_std",
        "tie_tolerance": 0.0,
        "published_sota": sota,
        "published_source": (a.get("published_source") or "as reported in the target paper").strip(),
        "split": {"criterion": "sequence identity (MMseqs2)", "min_id": round(pct / 100, 2),
                  "reason": "Test proteins must not be near-copies of training proteins; otherwise the score "
                            "measures memorisation, not generalisation.",
                  "published_split_leakage_check": None},
        "acceptable_tradeoffs": COMPUTE_WORDS.get(str(a.get("cost")), COMPUTE_WORDS["2"]),
        "compute": {"local_gpu_gb": None, "kaggle_gpu_gb": 16, "kaggle_hours_per_week": 30},
    }


def build_steer(a):
    g = lambda k: (a.get(k) or "").strip()
    if not g("goal"):
        raise ValueError("Please describe, in your own words, what you want improved.")
    return ("# Research problem\n\n"
            "Written by `bioto setup` from the researcher's own answers.\n\n"
            f"## The goal\n\n{g('goal')}\n\n"
            f"## Why this paper and benchmark\n\n{g('why') or '(not given)'}\n\n"
            f"## What I think is the opening\n\n{g('opening') or '(not given)'}\n\n"
            "## Hard limits\n\nNothing touching pathogen enhancement, toxins or select agents. "
            "Report both the published split and the clean split.\n")


def backup(path):
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))


def locked():
    return (ROOT / "state" / "protocol_lock.json").exists()


def save_all(a):
    """Validate EVERYTHING first, then write, so a mistake never leaves half a setup behind."""
    problem = build_problem(a)
    steer = build_steer(a)
    if locked():
        raise ValueError("This project's evaluation is already locked, so the problem can no longer "
                         "be changed here. Start a new project folder instead.")
    written = []
    env_path = ROOT / ".env"
    base = env_path.read_text() if env_path.exists() else (
        (ROOT / ".env.example").read_text() if (ROOT / ".env.example").exists() else "")
    backup(env_path)
    env_path.write_text(merge_env(base, a.get("env") or {}))
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass
    written.append(".env")
    for rel, body in (("config/problem.json", json.dumps(problem, indent=2) + "\n"),
                      ("inputs/STEER.md", steer)):
        p = ROOT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        backup(p)
        p.write_text(body)
        written.append(rel)
    return written


# ------------------------------------------------------------------ machine facts
def probe():
    env = {**read_env(ROOT / "keys.env"), **read_env(ROOT / ".env")}
    has = lambda b: shutil.which(b) is not None
    gpu = has("nvidia-smi")
    kaggle = bool(env.get("KAGGLE_KEY") or os.getenv("KAGGLE_API_TOKEN") or os.getenv("KAGGLE_KEY"))
    items = [
        {"name": "Claude Code", "ok": has("claude"),
         "fix": "Install from claude.com/claude-code, then type  claude  once in a terminal to sign in."},
        {"name": "Codex CLI", "ok": has("codex"),
         "fix": "Run  npm i -g @openai/codex , then type  codex  once to sign in."},
        {"name": "jq", "ok": has("jq"), "fix": "Run  brew install jq  (Mac) or  sudo apt install jq  (Linux)."},
        {"name": "MMseqs2 (prevents inflated scores)", "ok": has("mmseqs"),
         "fix": "Run  ./bioto install mmseqs2"},
    ]
    return {"items": items, "gpu": gpu, "kaggle": kaggle, "root": str(ROOT), "locked": locked(),
            "os": platform.system(),
            "env": {k: ("set" if env.get(k) else ("" )) for k in ENV_KEYS if k in SECRET},
            "plain": {k: env.get(k, "") for k in ENV_KEYS if k not in SECRET},
            "has_problem": (ROOT / "config" / "problem.json").exists()}


def lookup_doi(text):
    doi = normalise_doi(text)
    if not doi:
        return {"ok": False, "error": "That does not look like a DOI."}
    m = re.match(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})$", doi, flags=re.I)
    if m:  # arXiv DOIs are not served by Crossref
        try:
            with urllib.request.urlopen(f"https://export.arxiv.org/api/query?id_list={m.group(1)}", timeout=10) as r:
                xml = r.read().decode("utf-8", "replace")
            t = re.search(r"<entry>.*?<title>(.*?)</title>", xml, flags=re.S)
            y = re.search(r"<published>(\d{4})", xml)
            if t:
                return {"ok": True, "doi": doi, "title": " ".join(t.group(1).split()),
                        "journal": "arXiv", "year": y.group(1) if y else ""}
        except Exception:
            pass
        return {"ok": True, "doi": doi, "title": None}
    try:
        req = urllib.request.Request("https://api.crossref.org/works/" + urllib.parse.quote(doi),
                                     headers={"User-Agent": "bioto-setup (mailto:none)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            m = json.load(r)["message"]
        return {"ok": True, "doi": doi, "title": (m.get("title") or ["(untitled)"])[0],
                "journal": (m.get("container-title") or [""])[0],
                "year": ((m.get("issued") or {}).get("date-parts") or [[None]])[0][0]}
    except Exception:
        # arXiv DOIs are not always in Crossref, and the user may be offline: accept, don't block
        return {"ok": True, "doi": doi, "title": None}


def check_dir(text):
    p = pathlib.Path(os.path.expanduser((text or "").strip()))
    if not p.is_absolute():
        p = ROOT / p
    if not p.is_dir():
        return {"ok": False, "error": "That folder does not exist."}
    n = sum(1 for _ in p.iterdir())
    return {"ok": n > 0, "error": None if n else "That folder is empty.", "items": n}


def pick_folder():
    if platform.system() == "Darwin":
        r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Choose a folder")'],
                           capture_output=True, text=True)
        return r.stdout.strip().rstrip("/") if r.returncode == 0 else ""
    if shutil.which("zenity"):
        r = subprocess.run(["zenity", "--file-selection", "--directory"], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else ""
    return ""


def run_check():
    r = subprocess.run([sys.executable, str(HERE / "selftest.py"), "--quiet"], cwd=ROOT,
                       capture_output=True, text=True, timeout=300)
    return {"ok": r.returncode == 0, "text": (r.stdout + r.stderr).strip() or "Everything checks out."}


# ------------------------------------------------------------------ server
class Handler(BaseHTTPRequestHandler):
    token = ""
    port = 0

    def log_message(self, *a):
        pass

    def _ok_host(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        return host in ("127.0.0.1", "localhost") and (
            origin is None or urllib.parse.urlparse(origin).hostname in ("127.0.0.1", "localhost"))

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _authed(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return self._ok_host() and secrets.compare_digest((q.get("t") or [""])[0], self.token)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        if path == "/":
            return self._send(200, (HERE / "setup.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/api/probe":
            return self._send(200, probe())
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if not self._authed():
            return self._send(403, {"error": "forbidden"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 1_000_000)) or b"{}")
            if path == "/api/doi":
                return self._send(200, lookup_doi(body.get("doi")))
            if path == "/api/dir":
                return self._send(200, check_dir(body.get("path")))
            if path == "/api/pick":
                return self._send(200, {"path": pick_folder()})
            if path == "/api/check":
                return self._send(200, run_check())
            if path == "/api/save":
                return self._send(200, {"ok": True, "written": save_all(body)})
        except ValueError as e:
            return self._send(200, {"ok": False, "error": str(e)})
        except Exception as e:  # never show a traceback to a non-programmer
            return self._send(200, {"ok": False, "error": f"Something unexpected went wrong: {e}"})
        self._send(404, {"error": "not found"})


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=0, help="default: any free port")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    Handler.token = secrets.token_urlsafe(16)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={Handler.token}"
    print(f"\nBioto setup is open in your browser:\n  {url}\n\nWhen you are done, come back here and press Ctrl-C.", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nSetup closed.")


if __name__ == "__main__":
    main()
