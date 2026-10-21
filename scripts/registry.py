#!/usr/bin/env python
"""
Tool registry - dynamic action space (PIPELINE.md 5b, after iBioGenie).

iBioGenie's rules, mechanised: never load every tool into context; discover -> inspect ->
invoke on demand; add new tools only after validation; keep each tool's run and repair
history so later use learns from earlier failures.

  registry.py index                     id + one-line purpose + gpu_gb (what ideation reads; ~10 tok/tool)
  registry.py search <words...>         discover among REGISTERED tools by capability words
  registry.py show <id>                 inspect: full contract + recent history
  registry.py invoke <id> k=v ...       run via its contract; outcome appended to tools/history.jsonl
  registry.py fits <gpu_gb>             resource gate
  registry.py validate <id>             re-run the known-answer fixture
  registry.py add <entry.json>          register a NEW tool: runs its fixture first, refuses on failure
  registry.py repair-queue              tools quarantined after 2 consecutive failures

Not registered yet? -> scripts/tool_catcher.py finds candidates; prompts/tool_add.md has
Codex install + wrap + write a fixture; then `registry.py add`.
A tool with validated_at = null or status "needs_repair" cannot be invoked.
"""
import argparse, json, shlex, subprocess, sys, time
from common import ROOT, now

REG = ROOT / "tools" / "registry.json"
HIST = ROOT / "tools" / "history.jsonl"
REQUIRED = {"id", "purpose", "inputs", "outputs", "invoke", "resources", "validate", "validated_on"}


def load():
    return json.loads(REG.read_text())


def save(reg):
    REG.write_text(json.dumps(reg, indent=2) + "\n")


def get(reg, tid):
    t = next((t for t in reg["tools"] if t["id"] == tid), None)
    if not t:
        sys.exit(f"no tool {tid!r} - try `registry.py search` or scripts/tool_catcher.py")
    return t


def history(tid, n=5):
    if not HIST.exists():
        return []
    rows = [json.loads(l) for l in HIST.read_text().splitlines() if l.strip()]
    return [r for r in rows if r["tool"] == tid][-n:]


def argv_of(cmd):
    """Split a contract command, resolving a leading bare `python`/`python3` to THIS
    interpreter. Entries are written as `python tools/adapters/x.py ...` for readability, but
    a bare `python` is not on PATH at all on macOS and can be python2 elsewhere - so the
    environment that runs the registry is the environment the tool runs in."""
    argv = shlex.split(cmd)
    if argv and argv[0] in ("python", "python3"):
        argv[0] = sys.executable
    return argv


def run_fixture(t):
    r = subprocess.run(argv_of(t["validate"]), cwd=ROOT, capture_output=True, text=True)
    return r.returncode == 0, (r.stdout or r.stderr).strip()[-500:]


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index"); sub.add_parser("repair-queue")
    se = sub.add_parser("search"); se.add_argument("words", nargs="+")
    sh = sub.add_parser("show"); sh.add_argument("id")
    iv = sub.add_parser("invoke"); iv.add_argument("id"); iv.add_argument("kv", nargs="*")
    fi = sub.add_parser("fits"); fi.add_argument("gpu_gb", type=float)
    va = sub.add_parser("validate"); va.add_argument("id")
    ad = sub.add_parser("add"); ad.add_argument("entry")
    a = ap.parse_args()
    reg = load()

    if a.cmd == "index":
        for t in reg["tools"]:
            flag = "" if t.get("validated_at") and t.get("status") != "needs_repair" else "  [UNUSABLE]"
            print(f"{t['id']}: {t['purpose']} (gpu {t['resources'].get('gpu_gb', 0)} GB){flag}")
    elif a.cmd == "search":
        words = [w.lower() for w in a.words]
        scored = sorted(((sum(w in (t["purpose"] + " " + t["id"] + " " + " ".join(t.get("tags", []))).lower()
                              for w in words), t) for t in reg["tools"]), key=lambda x: -x[0])
        hits = [f"{t['id']}: {t['purpose']}" for s, t in scored if s]
        print("\n".join(hits) or "no registered tool matches - run scripts/tool_catcher.py "
                                 f"\"{' '.join(a.words)}\"")
    elif a.cmd == "show":
        t = get(reg, a.id)
        print(json.dumps(t | {"recent_history": history(a.id)}, indent=2))
    elif a.cmd == "fits":
        for t in reg["tools"]:
            if t["resources"].get("gpu_gb", 0) <= a.gpu_gb:
                print(t["id"])
    elif a.cmd == "repair-queue":
        print(json.dumps([{"id": t["id"], "recent_history": history(t["id"])}
                          for t in reg["tools"] if t.get("status") == "needs_repair"], indent=2))
    elif a.cmd == "invoke":
        t = get(reg, a.id)
        if not t.get("validated_at") or t.get("status") == "needs_repair":
            sys.exit(f"{a.id} is unusable (unvalidated or awaiting repair) - see `registry.py repair-queue`")
        args = dict(kv.split("=", 1) for kv in a.kv)
        try:
            cmd = t["invoke"].format(**args)
        except KeyError as e:
            sys.exit(f"missing argument {e} for {a.id}: contract is {t['inputs']} -> {t['invoke']}")
        t0 = time.time()
        r = subprocess.run(argv_of(cmd), cwd=ROOT, capture_output=True, text=True)
        rec = {"t": now(), "tool": a.id, "args": args, "rc": r.returncode,
               "seconds": round(time.time() - t0, 1),
               "error": None if r.returncode == 0 else (r.stderr or r.stdout)[-400:]}
        with open(HIST, "a") as f:
            f.write(json.dumps(rec) + "\n")
        last2 = history(a.id, 2)
        if len(last2) == 2 and all(h["rc"] != 0 for h in last2):
            t["status"] = "needs_repair"; save(reg)
            print(f"{a.id} failed twice in a row -> quarantined; repair via prompts/tool_repair.md",
                  file=sys.stderr)
        print(r.stdout[-3000:])
        sys.exit(r.returncode)
    elif a.cmd == "validate":
        t = get(reg, a.id)
        ok, out = run_fixture(t)
        print(out)
        t["last_validation"] = {"at": now(), "pass": ok, "output": out}
        if ok:
            t["validated_at"] = now()[:10]; t.pop("status", None)
        save(reg)
        sys.exit(0 if ok else 1)
    elif a.cmd == "add":
        e = json.loads(open(a.entry).read())
        missing = REQUIRED - set(e)
        if missing:
            sys.exit(f"entry missing fields: {sorted(missing)}")
        if any(t["id"] == e["id"] for t in reg["tools"]):
            sys.exit(f"{e['id']} already registered")
        ok, out = run_fixture(e)
        print(out)
        if not ok:
            sys.exit("fixture FAILED - not registered. Two failures -> human gate (PIPELINE.md 5b)")
        e.update(validated_at=now()[:10], added_at=now(), last_validation={"at": now(), "pass": True, "output": out})
        reg["tools"].append(e); save(reg)
        print(f"registered {e['id']}")


if __name__ == "__main__":
    main()
