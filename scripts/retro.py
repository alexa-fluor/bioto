#!/usr/bin/env python
"""
Retrospective ideation test harness. EVALUATION ONLY - this is NOT a pipeline stage and nothing in
the pipeline reads its outputs. It measures whether our §3.1 ideation (mining -> limitations -> seeds,
stopped at the human gate) reaches research directions that humans later took.

A "pair" = baseline paper A + a later paper B that improved on A with a new mechanism. We run ONLY
stage 3.1 on A with a literature cutoff = the day before B's publication, then an independent judge
(Gemini, a different model family from the idea generator) compares our seeds with B's mechanism
(IdeaScientist's retrospective protocol).

  python scripts/retro.py setup  <pairs.json>
      pairs.json = [{"name": "...", "baseline_doi": "...", "later_doi": "...",
                     "later_date": "YYYY-MM-DD", "problem_note": "problem + metric, NO hint of B's method"}]
      -> eval/retro/<name>/: isolated lightweight workspace (own state/, logs/, config/problem.json;
         shared symlinked cache/; symlinked keys.env - secrets are never copied)
  python scripts/retro.py run    <name> [--max-steps N] [--dry-run]
      -> in the workspace: PIPELINE_CUTOFF=<later_date - 1 day> STOP_AT_STAGE=3.1-gate MAX_STEPS=N ./driver.sh
  python scripts/retro.py judge  <name>
      -> eval/retro/<name>/judgement.json + a row in eval/retro/results.jsonl
  python scripts/retro.py report
      -> markdown table over all judged pairs

Costs: `run` spends Opus orchestrator steps (the full §3.1 chain, roughly 20-60 fresh sessions) plus Codex
reads and Gemini-free discovery - it draws on the user's Claude allowance, so it is never started
implicitly (use --dry-run to inspect). `judge` makes ~3-6 Gemini Flash calls (1 for B's mechanism,
1 per seed) and no Claude calls.

Design rules: B is ingested into the SHARED cache WITHOUT a cutoff (judge only), but the workspace's
scripts enforce PIPELINE_CUTOFF on every ingest / ask_paper read, so the generator cannot see B. Judge
input is B's markdown only, never a PDF, and never our novelty scores. Seeds judged = idea JSONs whose
status in the workspace STATE.json is `seed`.
"""
import argparse, datetime as dt, json, os, pathlib, re, shutil, subprocess, sys
from common import ROOT, now

EVAL = ROOT / "eval" / "retro"
RESULTS = EVAL / "results.jsonl"
COPY = ["driver.sh", "CLAUDE.md", "prompts", "schemas", "scripts", "docs", "tools"]
LEVELS = ["unrelated", "related_direction", "close_variant", "same_mechanism"]
HIT_LEVEL = "close_variant"
BUDGETS = {"limitation_rounds": {"used": 0, "max": 16}, "evolution_rounds": {"used": 0, "max": 4},
           "successes": {"used": 0, "target": 4}, "engineering_rounds": {"used": 0, "max": 2},
           "ablation_refinement": {"used": 0, "max": 1}, "review_rounds": {"used": 0, "max": 1},
           "meta_refinement": {"used": 0, "max": 1}, "discovery_per_round": {"used": 0, "max": 150},
           "seed_generations": {"used": 0, "max": 25}}
MAX_B_CHARS = 60_000

MECH_SCHEMA = {"type": "object", "required": ["mechanism", "key_steps"], "properties": {
    "mechanism": {"type": "string"}, "key_steps": {"type": "array", "items": {"type": "string"}}}}
SEED_SCHEMA = {"type": "object", "required": ["level", "shared_steps", "missing_steps", "rationale"], "properties": {
    "level": {"type": "string", "enum": LEVELS},
    "shared_steps": {"type": "array", "items": {"type": "string"}},
    "missing_steps": {"type": "array", "items": {"type": "string"}},
    "rationale": {"type": "string"}}}


def die(msg):
    sys.exit(f"retro: {msg}")


def pair_of(name):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        die(f"bad workspace name {name!r}")
    p = EVAL / name / "pair.json"
    if not p.exists():
        die(f"no workspace {name} (run setup first)")
    return json.loads(p.read_text())


# ------------------------------------------------------------------------ setup
def setup_one(pair):
    for k in ("name", "baseline_doi", "later_doi", "later_date", "problem_note"):
        if not pair.get(k):
            die(f"pair missing {k!r}: {pair}")
    name = pair["name"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        die(f"bad workspace name {name!r}")
    dt.date.fromisoformat(pair["later_date"])
    ws = EVAL / name
    if ws.exists():
        die(f"{ws} exists - remove it first (workspaces are never overwritten)")
    for d in ("config", "logs", "runs", ".claude", "state/needs_human", "state/verdicts",
              "state/artifacts/ideas", "state/artifacts/novelty"):
        (ws / d).mkdir(parents=True)
    for item in COPY:
        src = ROOT / item
        if src.is_dir():
            shutil.copytree(src, ws / item, ignore=shutil.ignore_patterns("__pycache__", "history.jsonl"))
        else:
            shutil.copy2(src, ws / item)
    for item in ("config/effort.json", "config/orchestrator.settings.json", ".claude/settings.json"):
        shutil.copy2(ROOT / item, ws / item)         # the latter: permission allowlist for `claude -p`
    (ws / "cache").symlink_to(ROOT / "cache")
    if (ROOT / "keys.env").exists():
        (ws / "keys.env").symlink_to(ROOT / "keys.env")
    problem = {"target_paper_doi": pair["baseline_doi"], "problem_note": pair["problem_note"],
               "published_sota": {}, "novelty_accept": 0.4,
               "retrospective": {"note": "stage 3.1 only; literature cutoff enforced via PIPELINE_CUTOFF"}}
    (ws / "config" / "problem.json").write_text(json.dumps(problem, indent=2) + "\n")
    spec = ("Retrospective ideation test (stage 0 is skipped). Ingest the target paper in config/problem.json "
            "(`ingest.py`), card it, then write problem-shaped mechanism queries (round 1) per docs/stages/3.1-mining.md. "
            "A literature cutoff is enforced by the scripts; never try to bypass it.")
    state = {"project": name, "current_stage": "3.1-mining", "run_status": "running", "updated": now(),
             "next_action": {"type": "mechanism_queries", "spec": spec}, "budgets": BUDGETS,
             "ideas": [], "traces": [], "claims": [], "ingested": [], "best": {"idea_id": None, "metrics": None,
             "code_path": None}, "pending_human": None,
             "log": [{"t": now(), "actor": "retro", "msg": "retrospective workspace created"}]}
    (ws / "state" / "STATE.json").write_text(json.dumps(state, indent=2) + "\n")
    (ws / "pair.json").write_text(json.dumps(pair, indent=2) + "\n")
    print(f"created {ws.relative_to(ROOT)}")


def cmd_setup(a):
    pairs = json.loads(pathlib.Path(a.pairs).read_text())
    names = [p.get("name") for p in pairs]
    if len(set(names)) != len(names):
        die("duplicate pair names")
    for p in pairs:
        setup_one(p)


# -------------------------------------------------------------------------- run
def cutoff_of(pair):
    return (dt.date.fromisoformat(pair["later_date"]) - dt.timedelta(days=1)).isoformat()


def cmd_run(a):
    pair = pair_of(a.name)
    ws = EVAL / a.name
    env = {"PIPELINE_CUTOFF": cutoff_of(pair), "STOP_AT_STAGE": "3.1-gate", "MAX_STEPS": str(a.max_steps)}
    print(f"cd {ws} && " + " ".join(f"{k}={v}" for k, v in env.items()) + " ./driver.sh")
    if a.dry_run:
        return
    sys.exit(subprocess.run(["./driver.sh"], cwd=ws, env={**os.environ, **env}).returncode)


# ------------------------------------------------------------------------ judge
def read_b(pair):
    """B's markdown from the shared cache, ingested without any cutoff. Never PDF."""
    from common import safe_key
    key = safe_key(pair["later_doi"])
    paper = ROOT / "cache" / key / "paper.md"
    if not paper.exists():
        env = {k: v for k, v in os.environ.items() if k != "PIPELINE_CUTOFF"}
        subprocess.run([sys.executable, str(ROOT / "scripts" / "ingest.py"), pair["later_doi"]],
                       env=env, capture_output=True, cwd=ROOT)
    if not paper.exists():
        die(f"B ({pair['later_doi']}) has no paper.md in the cache and could not be ingested")
    return paper.read_text()[:MAX_B_CHARS]


def load_seeds(ws):
    state = json.loads((ws / "state" / "STATE.json").read_text())
    status = {i["id"]: i["status"] for i in state.get("ideas", [])}
    seeds = []
    for f in sorted((ws / "state" / "artifacts" / "ideas").glob("*.json")):
        idea = json.loads(f.read_text())
        if status.get(idea["id"], "seed") == "seed":
            seeds.append({k: idea.get(k) for k in ("id", "title", "statement", "components", "mapping")}
                         | {"inspiration": (idea.get("source_inspiration") or {}).get("mechanism")})
    return seeds


def cmd_judge(a):
    import gemini
    pair = pair_of(a.name)
    ws = EVAL / a.name
    seeds = load_seeds(ws)
    if not seeds:
        die("no seed ideas to judge")
    b_text = read_b(pair)
    m = gemini.generate(
        "Below is the full text of a research paper. State its CENTRAL MECHANISM - the new method that "
        "distinguishes it from prior work - in ONE sentence, then list the 3-6 consequential steps that "
        "make that mechanism work (the steps a re-implementer could not skip). Use only the paper text.\n\n"
        f"PAPER:\n{b_text}", schema=MECH_SCHEMA, temperature=0.1, caller="retro_mechanism")["json"]
    rows = []
    for s in seeds:
        j = gemini.generate(
            "You are an independent judge comparing a proposed research idea with the mechanism of a published "
            "paper. Decide how far the IDEA reaches the PAPER's central mechanism, ignoring jargon and framing. "
            "Levels: same_mechanism = same central mechanism and its consequential steps; close_variant = same "
            "core principle with a different instantiation or one consequential step missing/changed; "
            "related_direction = same broad area or aim but a different mechanism; unrelated = otherwise. "
            "List which consequential steps the idea shares and which it lacks. Be strict: do not give credit "
            "for merely addressing the same problem.\n\n"
            f"PAPER CENTRAL MECHANISM: {m['mechanism']}\nPAPER CONSEQUENTIAL STEPS:\n"
            + "\n".join(f"- {k}" for k in m["key_steps"])
            + f"\n\nPROPOSED IDEA:\n{json.dumps(s, ensure_ascii=False)}",
            schema=SEED_SCHEMA, temperature=0.1, caller="retro_seed")["json"]
        rows.append({"id": s["id"], "title": s["title"], **j})
    best = max(rows, key=lambda r: LEVELS.index(r["level"]))
    out = {"name": a.name, "baseline_doi": pair["baseline_doi"], "later_doi": pair["later_doi"],
           "cutoff": cutoff_of(pair), "judged_at": now(), "b_mechanism": m["mechanism"],
           "b_key_steps": m["key_steps"], "n_seeds": len(rows),
           "hit_at_n": any(LEVELS.index(r["level"]) >= LEVELS.index(HIT_LEVEL) for r in rows),
           "best_level": best["level"], "best_seed": best["id"], "per_seed": rows}
    (ws / "judgement.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    EVAL.mkdir(parents=True, exist_ok=True)
    with open(RESULTS, "a") as f:
        f.write(json.dumps({k: out[k] for k in ("name", "baseline_doi", "later_doi", "judged_at", "n_seeds",
                                                "hit_at_n", "best_level", "best_seed")}
                           | {"levels": {r["id"]: r["level"] for r in rows}}) + "\n")
    print(json.dumps({k: out[k] for k in ("n_seeds", "hit_at_n", "best_level", "best_seed")}
                     | {"levels": {r["id"]: r["level"] for r in rows}}, indent=2))


# ----------------------------------------------------------------------- report
def cmd_report(_):
    if not RESULTS.exists():
        die("no results yet")
    latest = {}
    for l in RESULTS.read_text().splitlines():
        r = json.loads(l)
        latest[r["name"]] = r                      # re-judging replaces the earlier row
    print("| pair | baseline A | later B | seeds | hit@N | best level | best seed |")
    print("|---|---|---|---|---|---|---|")
    for r in latest.values():
        print(f"| {r['name']} | {r['baseline_doi']} | {r['later_doi']} | {r['n_seeds']} | "
              f"{'yes' if r['hit_at_n'] else 'no'} | {r['best_level']} | {r['best_seed']} |")
    hits = sum(r["hit_at_n"] for r in latest.values())
    print(f"\nhit@N_seed: {hits}/{len(latest)} pairs (hit = any seed >= {HIT_LEVEL})")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup"); s.add_argument("pairs")
    r = sub.add_parser("run"); r.add_argument("name"); r.add_argument("--max-steps", type=int, default=60)
    r.add_argument("--dry-run", action="store_true", help="print the command only")
    j = sub.add_parser("judge"); j.add_argument("name")
    sub.add_parser("report")
    a = ap.parse_args()
    {"setup": cmd_setup, "run": cmd_run, "judge": cmd_judge, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
