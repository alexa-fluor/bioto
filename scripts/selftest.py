#!/usr/bin/env python
"""
Does this checkout work on this machine? Run it after install, and whenever something
behaves oddly. Offline, read-only, and it starts no model: every check is a fact about
the local setup, not about the research.

  python scripts/selftest.py              full report
  python scripts/selftest.py --quiet      only problems (what install.sh calls)
  python scripts/selftest.py --full       also run the registered tools' known-answer
                                          fixtures (slow: loads models)

Exit 0 when nothing is broken. A missing OPTIONAL dependency is reported as a skip, not a
failure: a literature-only or Kaggle-only machine is a supported configuration.
"""
import argparse, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT  # noqa: E402

PASS, FAIL, SKIP, WARN = "pass", "FAIL", "skip", "warn"
results = []


def record(status, name, detail=""):
    results.append((status, name, detail))
    return status == PASS


def check_python():
    v = sys.version_info
    ok = v >= (3, 10)
    record(PASS if ok else FAIL, f"python {v.major}.{v.minor}.{v.micro}",
           "" if ok else "the pipeline needs >= 3.10")


def check_imports():
    core = {"requests": "literature retrieval", "dotenv": "reading .env",
            "jsonschema": "validating every artifact", "pandas": "tables",
            "numpy": "arrays", "lxml": "JATS XML full text", "feedparser": "arXiv feed",
            "Bio": "sequence formats (biopython)"}
    optional = {"torch": "local model inference (ml extra)",
                "transformers": "NLI judge + structure index (ml extra)",
                "docling": "PDF to markdown (extract extra)",
                "pymupdf": "figure extraction (extract extra)",
                "pdfplumber": "second-opinion table extraction (extract extra)",
                "kaggle": "experiments on Kaggle's GPU (kaggle extra)",
                "colab_cli": "experiments on a Colab GPU (colab extra)",
                "playwright": "institutional full text (browser extra)",
                "sbol3": "SBOL3 read/write (standards extra)",
                "scipy": "metrics (ml extra)"}
    for mod, why in core.items():
        record(PASS if importlib.util.find_spec(mod) else FAIL, f"import {mod}",
               "" if importlib.util.find_spec(mod) else f"required for {why}; run ./install.sh")
    for mod, why in optional.items():
        record(PASS if importlib.util.find_spec(mod) else SKIP, f"import {mod}",
               "" if importlib.util.find_spec(mod) else f"not installed - {why}")


def check_tools():
    for exe, why, hard in (("claude", "the orchestrator; install from claude.com/claude-code", True),
                           ("codex", "implementation agent; npm i -g @openai/codex", True),
                           ("jq", "driver.sh reads state with it", True),
                           ("mmseqs", "homology-aware splits and leakage checks", False),
                           ("git", "version control", False)):
        found = shutil.which(exe)
        if found:
            record(PASS, f"{exe} on PATH")
        else:
            record(FAIL if hard else SKIP, f"{exe} on PATH", f"missing - {why}")


def check_exec_bits():
    """A clone whose entry points lost +x fails with a PermissionError traceback from inside
    subprocess, which reads like a crash rather than a one-command fix. Cheap to check."""
    need = ["bioto", "install.sh", "driver.sh", "runner.sh", "serve.sh", "supervise.sh",
            "scripts/_env.sh", "scripts/codex_run.sh", "scripts/doctor.sh",
            "scripts/gpu_launch.sh", "scripts/max_call.sh"]
    missing = [f for f in need if (ROOT / f).exists() and not os.access(ROOT / f, os.X_OK)]
    absent = [f for f in need if not (ROOT / f).exists()]
    if absent:
        return record(FAIL, "entry points", f"missing files: {absent}")
    if missing:
        return record(FAIL, "entry points executable",
                      f"not executable: {' '.join(missing)} -> fix with: chmod +x {' '.join(missing)}")
    record(PASS, f"{len(need)} entry points executable")


def check_schemas():
    import jsonschema
    n = bad = 0
    for p in sorted((ROOT / "schemas").rglob("*.json")):
        n += 1
        try:
            s = json.loads(p.read_text())
            jsonschema.Draft202012Validator.check_schema(s)
        except Exception as e:
            bad += 1
            record(FAIL, f"schema {p.relative_to(ROOT)}", str(e)[:120])
    if not bad:
        record(PASS, f"{n} schemas valid")


def check_prompts():
    """A DRAFT prompt is a deliberate human gate, not an error - but it must be visible,
    because max_call.sh refuses to run one and the step will stop."""
    # anchored exactly as max_call.sh greps it (`^status: DRAFT`), so a prompt that merely
    # describes the DRAFT rule in prose - like step.md - is not mistaken for one.
    drafts = [p.name for p in sorted((ROOT / "prompts").glob("*.md"))
              if any(l.startswith("status: DRAFT") for l in p.read_text().splitlines())]
    n = len(list((ROOT / "prompts").glob("*.md")))
    if drafts:
        record(WARN, f"{n} prompts, {len(drafts)} still DRAFT", ", ".join(drafts))
    else:
        record(PASS, f"{n} prompts, none DRAFT")


def check_workspace():
    st = ROOT / "state" / "STATE.json"
    if not st.exists():
        return record(SKIP, "workspace", "no state/STATE.json yet - run: python scripts/state.py init")
    try:
        s = json.loads(st.read_text())
    except Exception as e:
        return record(FAIL, "workspace", f"state/STATE.json is not valid JSON: {e}")
    tmpl = json.loads((ROOT / "state" / "STATE.template.json").read_text())
    missing_keys = sorted(set(tmpl) - set(s))
    missing_budgets = sorted(set(tmpl["budgets"]) - set(s.get("budgets", {})))
    detail = f"stage={s.get('current_stage')} status={s.get('run_status')} ideas={len(s.get('ideas', []))}"
    if missing_keys or missing_budgets:
        return record(FAIL, "workspace", f"{detail}; missing keys {missing_keys} "
                                         f"missing budgets {missing_budgets} (compare with STATE.template.json)")
    stale = [j["name"] for j in s.get("jobs", []) if j.get("status") == "running"]
    if stale:
        return record(WARN, "workspace", f"{detail}; jobs still marked running: {', '.join(stale)}"
                                         " - close them with `state.py job <name> failed` if they are gone")
    record(PASS, "workspace", detail)


def check_problem():
    p = ROOT / "config" / "problem.json"
    if not p.exists():
        return record(WARN, "config/problem.json", "absent - copy config/problem.example.json and "
                                                   "fill it in; Stage 0 gates on it")
    try:
        c = json.loads(p.read_text())
    except Exception as e:
        return record(FAIL, "config/problem.json", f"invalid JSON: {e}")
    need = ["primary_metric", "direction", "benchmark", "metric_directions", "min_seeds", "split"]
    miss = [k for k in need if k not in c]
    if miss:
        return record(FAIL, "config/problem.json", f"missing required keys: {miss}")
    pm = c["primary_metric"]
    metrics = c.get("benchmark", {}).get("metrics", [])
    bare = pm.rsplit("/", 1)[-1]
    if metrics and bare not in metrics:
        return record(FAIL, "config/problem.json",
                      f"primary_metric {pm!r} is not in benchmark.metrics {metrics}")
    record(PASS, "config/problem.json", f"primary_metric={pm}")


def check_compare_results():
    """The deterministic gate, on synthetic numbers: the one component whose silent breakage
    would corrupt every verdict downstream (numbers never pass through a model)."""
    cfg = {"primary_metric": "spearman", "direction": "max",
           "metric_directions": {"spearman": "max", "rmse": "min"},
           "guard_metrics": {"rmse": 0.0}, "guard_directions": {"rmse": "min"},
           "min_seeds": 3, "noise_rule": "mean_gt_std", "tie_tolerance": 0.0,
           "benchmark": {"datasets": ["d"], "metrics": ["spearman", "rmse"]}, "published_sota": {}}
    def res(idea, sp, rm):
        return {"idea_id": idea, "split": "val", "seeds": [0, 1, 2], "config": {},
                "per_seed": [{"seed": s, "metrics": {"spearman": v, "rmse": r}}
                             for s, v, r in zip((0, 1, 2), sp, rm)]}
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        (d / "problem.json").write_text(json.dumps(cfg))
        cases = [
            # name,                 new spearman,          new rmse,       expect exit
            ("clear win",           (0.70, 0.71, 0.72),    (1.0, 1.0, 1.0), 0),
            ("within seed noise",   (0.61, 0.52, 0.68),    (1.0, 1.0, 1.0), 1),
            ("guard regression",    (0.70, 0.71, 0.72),    (1.2, 1.2, 1.2), 1),
        ]
        base = res("base", (0.60, 0.60, 0.60), (1.0, 1.0, 1.0))
        (d / "base.json").write_text(json.dumps(base))
        env = dict(os.environ, PIPELINE_PROBLEM=str(d / "problem.json"))
        for name, sp, rm, want in cases:
            (d / "new.json").write_text(json.dumps(res("new", sp, rm)))
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "compare_results.py"),
                                "gate", str(d / "new.json"), str(d / "base.json")],
                               capture_output=True, text=True, env=env)
            if r.returncode != want:
                return record(FAIL, "compare_results gate",
                              f"case {name!r}: exit {r.returncode}, expected {want}. "
                              f"{(r.stderr or r.stdout)[-200:]}")
        record(PASS, "compare_results gate", "3 synthetic cases (win / noise / guard) correct")


def check_spans():
    """Span verification underpins every claim: a fabricated quote must not pass."""
    from spans import norm
    pairs = [("The  model  reached 0.48", "the model reached 0.48"),
             ("ﬁne-tuning", "fine-tuning"),
             ("inter-\nface residues", "interface residues"),
             ("“quoted”", '"quoted"')]
    for raw, want in pairs:
        if norm(raw) != want:
            return record(FAIL, "spans.norm", f"norm({raw!r}) == {norm(raw)!r}, expected {want!r}")
    record(PASS, "spans.norm", "extraction artefacts normalised, wording untouched")


def check_compute():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute.py"), "resolve"],
                       capture_output=True, text=True)
    try:
        info = json.loads(r.stdout)
    except Exception:
        return record(FAIL, "compute backend", (r.stderr or r.stdout)[-200:])
    if info["usable"]:
        record(PASS, f"compute backend = {info['backend']}", "; ".join(info["reasons"]))
    else:
        record(WARN, f"compute backend = {info['backend']}",
               "; ".join(info["blockers"]) + " (non-experimental stages still run)")


def check_keys():
    """Names only - a value is never read, printed or logged here."""
    import common  # noqa: F401  (loads .env / keys.env)
    # Nothing here is required to install or to run this check; each line says what is lost.
    # Reported as a skip rather than a warning when absent, so a deliberately minimal setup
    # does not look broken.
    optional = {"UNPAYWALL_EMAIL": "best source of legal open-access full text",
                "NCBI_EMAIL": "GenBank fetch by accession (seq_standards)",
                "NCBI_API_KEY": "10 req/s instead of 3",
                "SEMANTIC_SCHOLAR_KEY": "discovery without 429s",
                "KAGGLE_KEY": "experiments when there is no local GPU",
                "GEMINI_API_KEY": "retrospective evaluation harness only"}
    have = [k for k in optional if os.getenv(k)]
    miss = [k for k in optional if not os.getenv(k)]
    if not (ROOT / ".env").exists() and not (ROOT / "keys.env").exists():
        return record(SKIP, "credentials", "no .env yet - copy .env.example; all of it is optional")
    record(PASS if not miss else SKIP, f"credentials: {len(have)}/{len(optional)} set",
           ("not set: " + ", ".join(f"{k} ({optional[k]})" for k in miss)) if miss else "")


def check_fixtures(full):
    reg = json.loads((ROOT / "tools" / "registry.json").read_text())
    tools = reg.get("tools", [])
    if not full:
        unusable = [t["id"] for t in tools
                    if not t.get("validated_at") or t.get("status") == "needs_repair"]
        detail = f"{len(tools)} registered"
        if unusable:
            return record(WARN, "tool registry", f"{detail}; unusable: {', '.join(unusable)}")
        return record(PASS, "tool registry", detail + " (--full re-runs their fixtures)")
    # A failing fixture is reported, not fatal: registry.py already refuses to invoke a tool
    # whose fixture did not pass, so the pipeline cannot use a broken one. Most failures here
    # are an absent optional dependency (mmseqs2 not installed, model weights not downloaded),
    # which must not look like a broken checkout.
    sys.path.insert(0, str(ROOT / "scripts"))
    from registry import argv_of
    for t in tools:
        r = subprocess.run(argv_of(t["validate"]), cwd=ROOT, capture_output=True, text=True)
        if r.returncode == 0:
            record(PASS, f"fixture {t['id']}")
            continue
        out = (r.stderr or r.stdout or "").strip()
        # the LAST line of a traceback is the exception; the first is the word "Traceback"
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        why = lines[-1] if lines else "no output"
        record(WARN, f"fixture {t['id']}",
               f"{why[:150]} -> unusable until repaired (registry.py repair-queue)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true", help="print only problems")
    ap.add_argument("--full", action="store_true", help="also run tool fixtures (slow)")
    a = ap.parse_args()

    check_python(); check_imports(); check_tools(); check_exec_bits()
    check_schemas(); check_prompts()
    check_workspace(); check_problem(); check_compare_results(); check_spans()
    check_compute(); check_keys(); check_fixtures(a.full)

    fails = [r for r in results if r[0] == FAIL]
    warns = [r for r in results if r[0] == WARN]
    width = max(len(n) for _, n, _ in results) + 2
    for status, name, detail in results:
        if a.quiet and status in (PASS, SKIP):
            continue
        mark = {PASS: "  ok ", FAIL: "FAIL ", SKIP: "skip ", WARN: "warn "}[status]
        print(f"{mark}{name.ljust(width)}{detail}")
    if not a.quiet or fails or warns:
        print(f"\n{len(results) - len(fails) - len(warns)} ok, {len(warns)} warnings, {len(fails)} failures")
    if fails:
        print("\nFix the FAIL lines before running the pipeline; ./install.sh covers most of them.")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
