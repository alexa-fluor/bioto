#!/usr/bin/env python
"""
The only way the orchestrator touches state/STATE.json. Opus calls this instead of
emitting JSON token by token (WORKFLOW.md 5d-bis): cheaper, and no silent corruption.

  state.py init  [--project NAME] [--if-missing] [--force]
                                             fresh workspace from state/STATE.template.json
  state.py get   <path>                      dotted path, e.g. budgets.evolution_rounds
  state.py set   <path> <json-value>         value parsed as JSON, falls back to string
  state.py stage <stage> [--next TYPE] [--spec TEXT]
  state.py log   <message> [--actor NAME]
  state.py budget <name> [--inc N]           refuses to exceed max; exit 3 if exhausted
  state.py idea add  --id h3 --origin seed|evolved --statement TEXT [--novelty 0.8] [--parent h1]
  state.py idea status <id> <status> [--reason TEXT]
  state.py claim add --id c1 --text T --doi D --type quantitative|methodological|inspiration
                     [--span S] [--evidence text|table|figure] [--idea h3]
  state.py human <file> <question>           blocks the run, shows the gate on the dashboard
  state.py resume                            clears the gate after the verdict is read
  state.py summary                           compact view for a fresh session
  state.py brief                             state + current stage card (what driver.sh feeds each step)
  state.py activity <actor> <what> [--target] dashboard: what is happening right now
  state.py job <name> running|done|failed [--pid N --kind K]   register / end a running job

Budgets (state.budgets): `seed_generations` {used, max 25} bounds the 3.1c critic loop - every candidate
seed idea written (initial, expand, refine or post-discard) costs 1; `state.py budget seed_generations
--inc 1` exits 3 when spent and the stage proceeds with the accepted seeds. `not_novel` marks a seed the
Novelty Checker refined away or discarded (reason recorded, idea kept).

Idea statuses never mean deletion. Ideas and traces are never removed by this tool.
"""
import argparse, json, shutil, sys
from common import locked_state, read_state, append_log, ROOT, now, set_activity, end_job

TEMPLATE = ROOT / "state" / "STATE.template.json"
STATE_PATH = ROOT / "state" / "STATE.json"


def init(project=None, if_missing=False, force=False):
    """Create a fresh STATE.json. Refuses to clobber a run in progress unless --force:
    STATE.json is the only record of which ideas were tried and why, and the pipeline
    never deletes one of those."""
    if STATE_PATH.exists():
        if if_missing:
            print(json.dumps({"created": False, "reason": "state/STATE.json already exists"}))
            return
        if not force:
            sys.exit("state/STATE.json exists. Back it up and pass --force to start over - it holds "
                     "every idea, claim and verdict of the current run.")
        backup = STATE_PATH.with_suffix(f".json.bak-{now().replace(':', '')}")
        shutil.copy2(STATE_PATH, backup)
        print(f"  [state] previous workspace saved to {backup.relative_to(ROOT)}", file=sys.stderr)
    if not TEMPLATE.exists():
        sys.exit(f"missing {TEMPLATE.relative_to(ROOT)}")
    s = json.loads(TEMPLATE.read_text())
    if project:
        s["project"] = project
    s["updated"] = now()
    s["activity"]["since"] = now()
    for d in ("artifacts", "verdicts", "needs_human", "dossiers", "discovery", "reviews",
              "tool_candidates", "tool_entries"):
        (ROOT / "state" / d).mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(s, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"created": True, "project": s["project"],
                      "stage": s["current_stage"], "next": s["next_action"]["type"]}, indent=2))

IDEA_STATUSES = {"seed", "rejected_human", "evaluating", "engineering", "good", "bad",
                 "infeasible", "best", "superseded", "pruned_unsupported", "not_novel"}
CLAIM_TYPES = {"quantitative", "methodological", "inspiration"}
EVIDENCE = {"text", "table", "figure", "figure+caption"}


def walk(obj, path, create=False):
    parts = path.split(".")
    for p in parts[:-1]:
        if isinstance(obj, list):
            obj = obj[int(p)]
        else:
            if p not in obj and create:
                obj[p] = {}
            obj = obj[p]
    return obj, parts[-1]


def parse_value(v):
    try:
        return json.loads(v)
    except json.JSONDecodeError:
        return v


def find(seq, id_):
    for x in seq:
        if x.get("id") == id_:
            return x
    sys.exit(f"no entry with id {id_!r}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    it = sub.add_parser("init"); it.add_argument("--project")
    it.add_argument("--if-missing", action="store_true", help="no-op if a workspace already exists")
    it.add_argument("--force", action="store_true", help="back up and replace an existing workspace")
    g = sub.add_parser("get"); g.add_argument("path", nargs="?")
    st = sub.add_parser("set"); st.add_argument("path"); st.add_argument("value")
    sg = sub.add_parser("stage"); sg.add_argument("stage")
    sg.add_argument("--next"); sg.add_argument("--spec")
    lg = sub.add_parser("log"); lg.add_argument("msg"); lg.add_argument("--actor", default="orchestrator")
    bd = sub.add_parser("budget"); bd.add_argument("name"); bd.add_argument("--inc", type=int, default=0)

    idea = sub.add_parser("idea"); isub = idea.add_subparsers(dest="icmd", required=True)
    ia = isub.add_parser("add")
    for f in ("--id", "--statement"):
        ia.add_argument(f, required=True)
    ia.add_argument("--origin", choices=["seed", "evolved", "refined"], required=True)
    ia.add_argument("--novelty", type=float); ia.add_argument("--parent")
    ist = isub.add_parser("status"); ist.add_argument("id"); ist.add_argument("status")
    ist.add_argument("--reason")

    cl = sub.add_parser("claim"); csub = cl.add_subparsers(dest="ccmd", required=True)
    ca = csub.add_parser("add")
    for f in ("--id", "--text", "--doi"):
        ca.add_argument(f, required=True)
    ca.add_argument("--type", choices=sorted(CLAIM_TYPES), required=True)
    ca.add_argument("--span"); ca.add_argument("--evidence", choices=sorted(EVIDENCE))
    ca.add_argument("--idea")

    hm = sub.add_parser("human"); hm.add_argument("file"); hm.add_argument("question")
    sub.add_parser("resume")
    sub.add_parser("summary")
    sub.add_parser("brief", help="what a fresh orchestrator session reads first")
    ac = sub.add_parser("activity", help="what is happening now (dashboard)")
    ac.add_argument("actor", choices=["opus", "codex", "nli", "script", "you", "idle"])
    ac.add_argument("what"); ac.add_argument("--target")
    jb = sub.add_parser("job"); jb.add_argument("name"); jb.add_argument("status")
    jb.add_argument("--pid", type=int); jb.add_argument("--kind")
    a = ap.parse_args()

    if a.cmd == "init":
        init(a.project, a.if_missing, a.force)
        return
    if a.cmd == "activity":
        set_activity(a.actor, a.what, a.target)
        return
    if a.cmd == "job":
        if a.status == "running":
            set_activity("script", f"{a.kind or 'job'} {a.name} running", a.name,
                         job={"name": a.name, "kind": a.kind, "pid": a.pid,
                              "status": "running", "started": now()})
        else:
            end_job(a.name, a.status)
        return

    if a.cmd == "get":
        s = read_state()
        if a.path:
            obj, k = walk(s, a.path)
            s = obj[int(k)] if isinstance(obj, list) else obj[k]
        print(json.dumps(s, indent=2, ensure_ascii=False))
        return

    if a.cmd == "brief":
        s = read_state()
        stage = s["current_stage"]
        card = next((c for c in sorted((ROOT / "docs" / "stages").glob("*.md"), key=lambda c: -len(c.stem))
                     if stage.startswith(c.stem)), None)
        print("## State\n" + json.dumps({
            "stage": stage, "run_status": s["run_status"], "next_action": s.get("next_action"),
            "pending_human": s.get("pending_human"),
            "budgets": {k: f"{v['used']}/{v.get('max', v.get('target'))}" for k, v in s["budgets"].items()},
            "ideas": [f"{i['id']} [{i['status']}] nov={i.get('novelty_score')} {i['statement'][:80]}"
                      for i in s["ideas"]],
            "best": s.get("best"),
            "running_jobs": [j for j in s.get("jobs", []) if j.get("status") == "running"],
            "claims": {st: sum(c.get("status") == st for c in s.get("claims", []))
                       for st in ("supported", "struck", "contradicted", "uncalibrated", "unverified")},
            "last_log": [l["msg"] for l in s.get("log", [])[-6:]]}, indent=1, ensure_ascii=False))
        print("\n## Stage contract: " + (str(card.relative_to(ROOT)) if card else "none - see PIPELINE.md"))
        if card:
            print(card.read_text())
        return

    if a.cmd == "summary":
        s = read_state()
        print(json.dumps({
            "stage": s["current_stage"], "run_status": s["run_status"],
            "next_action": s.get("next_action"), "pending_human": s.get("pending_human"),
            "budgets": {k: f"{v['used']}/{v.get('max', v.get('target'))}"
                        for k, v in s["budgets"].items()},
            "ideas": [f"{i['id']} [{i['status']}] {i['statement'][:90]}" for i in s["ideas"]],
            "activity": s.get("activity"), "running_jobs": [j for j in s.get("jobs", []) if j.get("status") == "running"],
            "best": s.get("best"), "n_claims": len(s.get("claims", [])),
            "n_traces": len(s.get("traces", [])), "last_log": s.get("log", [])[-5:],
        }, indent=2, ensure_ascii=False))
        return

    with locked_state() as s:
        if a.cmd == "set":
            obj, k = walk(s, a.path, create=True)
            if isinstance(obj, list):
                obj[int(k)] = parse_value(a.value)
            else:
                obj[k] = parse_value(a.value)
            append_log(s, f"set {a.path}")

        elif a.cmd == "stage":
            s["current_stage"] = a.stage
            s["next_action"] = {"type": a.next, "spec": a.spec} if a.next else None
            append_log(s, f"stage -> {a.stage}" + (f" (next: {a.next})" if a.next else ""))

        elif a.cmd == "log":
            append_log(s, a.msg, a.actor)

        elif a.cmd == "budget":
            b = s["budgets"][a.name]
            cap = b.get("max", b.get("target"))
            if b["used"] + a.inc > cap and "max" in b:
                append_log(s, f"budget {a.name} exhausted ({b['used']}/{cap})")
                print(json.dumps({"exhausted": True, **b}))
                sys.exit(3)
            b["used"] += a.inc
            print(json.dumps({"exhausted": b["used"] >= cap, **b}))

        elif a.cmd == "idea" and a.icmd == "add":
            if any(i["id"] == a.id for i in s["ideas"]):
                sys.exit(f"idea {a.id} exists - ideas are never overwritten")
            s["ideas"].append({"id": a.id, "origin": a.origin, "parent": a.parent,
                               "novelty_score": a.novelty, "status": "seed",
                               "statement": a.statement, "grounded_claims": [],
                               "trace_ids": [], "verdict": None, "verdict_reason": None})
            append_log(s, f"idea {a.id} added ({a.origin})")

        elif a.cmd == "idea" and a.icmd == "status":
            if a.status not in IDEA_STATUSES:
                sys.exit(f"unknown status {a.status}; allowed: {sorted(IDEA_STATUSES)}")
            i = find(s["ideas"], a.id)
            i["status"] = a.status
            if a.reason:
                i["verdict_reason"] = a.reason
            append_log(s, f"idea {a.id} -> {a.status}" + (f": {a.reason}" if a.reason else ""))

        elif a.cmd == "claim" and a.ccmd == "add":
            if a.type == "quantitative" and a.evidence and a.evidence.startswith("figure"):
                sys.exit("quantitative claims may not rest on figure-derived evidence (PIPELINE.md 6)")
            if any(c["id"] == a.id for c in s["claims"]):
                sys.exit(f"claim {a.id} exists")
            s["claims"].append({"id": a.id, "text": a.text, "cited_doi": a.doi,
                                "claim_type": a.type, "evidence_source": a.evidence,
                                "span": a.span, "idea": a.idea, "status": "unverified",
                                "nli_label": None, "nli_confidence": None})
            if a.idea:
                find(s["ideas"], a.idea)["grounded_claims"].append(a.id)
            append_log(s, f"claim {a.id} added")

        elif a.cmd == "human":
            (ROOT / "state" / "needs_human" / f"{a.file}.md").write_text(a.question + "\n")
            s["run_status"] = "human"
            s["pending_human"] = {"file": a.file, "question": a.question}
            append_log(s, f"HUMAN GATE: {a.file}")

        elif a.cmd == "resume":
            pend = s.get("pending_human")
            if pend and not (ROOT / "state" / "verdicts" / f"{pend['file']}.md").exists():
                sys.exit(f"no verdict yet at state/verdicts/{pend['file']}.md")
            s["run_status"] = "running"
            s["pending_human"] = None
            append_log(s, "human gate cleared")


if __name__ == "__main__":
    main()
