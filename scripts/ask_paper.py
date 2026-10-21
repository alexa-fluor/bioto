#!/usr/bin/env python
"""
Isolated paper reader (IdeaScientist's paper-reader, on Codex): Opus asks 1-5 concrete
questions of one cached paper; full text never enters Opus's context.

  python scripts/ask_paper.py <doi|key> "goal 1" ["goal 2" ...]

Codex reads cache/<key>/paper.md in an ephemeral session and returns, per goal, an answer,
a locator and a verbatim span. Every span is string-matched here (spans.py); an answer
whose span is not in the paper is marked unverified - never silently trusted.
Digests accumulate in cache/<key>/digests.jsonl and answered goals are reused, not re-asked.
"""
import json, subprocess, sys
from common import ROOT, CACHE, safe_key, blocked_by_cutoff, codex_argv
from spans import find_span


def main():
    ident, goals = sys.argv[1], sys.argv[2:6]
    if not goals:
        sys.exit("give 1-5 goals")
    key = ident if (CACHE / ident).exists() else safe_key(ident)
    paper = CACHE / key / "paper.md"
    if blocked_by_cutoff(key):                       # PIPELINE_CUTOFF: shared cache may hold later papers
        print(json.dumps({"paper_key": key, "access": "after_cutoff", "answers": []})); return
    if not paper.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "ingest.py"), ident], capture_output=True)
    if not paper.exists():
        print(json.dumps({"paper_key": key, "access": "unavailable", "answers": []})); return
    store = CACHE / key / "digests.jsonl"
    prior = [json.loads(l) for l in store.read_text().splitlines()] if store.exists() else []
    known = {a["goal"]: a for a in prior}
    new = [g for g in goals if g not in known]
    if new:
        name = f"read_{key[:40]}_{len(prior)}"
        task = (f"PAPER: {paper}\nTABLES: {CACHE / key / 'tables'}\nPAPER_KEY: {key}\nGOALS:\n"
                + "\n".join(f"- {g}" for g in new))
        subprocess.run(codex_argv(name, "prompts/read_paper.md",
                        "--schema", "schemas/digest.schema.json", "--ephemeral", "--effort", "low",
                        "--what", f"Reading paper {key[:30]} for {len(new)} question(s)", "--", task),
                       cwd=ROOT, capture_output=True)
        out = ROOT / "runs" / "_codex" / f"{name}.out"
        try:
            dig = json.loads(out.read_text())
        except Exception:
            dig = {"answers": [{"goal": g, "status": "not_found", "answer": None, "locator": None,
                                "verbatim": None} for g in new]}
        with open(store, "a") as f:
            for a in dig.get("answers", []):
                if a.get("verbatim"):
                    a["span_verified"] = find_span(key, a["verbatim"])["found"]
                    if not a["span_verified"]:
                        a["status"] = "unverified"
                else:
                    a["span_verified"] = False
                known[a["goal"]] = a
                f.write(json.dumps(a, ensure_ascii=False) + "\n")
    print(json.dumps({"paper_key": key, "answers": [known.get(g, {"goal": g, "status": "not_found"})
                                                     for g in goals]}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
