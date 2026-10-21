#!/usr/bin/env python
"""
Protocol-immutability audit (ScientistTwo App. B, audit I2) - structural, not a prompt.

ScientistTwo's AutoSOTA comparison shows the failure this blocks: a "+2.25%" that came
from editing how the evaluator displays activations, with the model untouched. A list
of prohibitions in a prompt did not stop it; a hash does.

  python scripts/protocol_lock.py lock  <eval files/dirs...>   at Stage 0, after baseline reproduction
  python scripts/protocol_lock.py check                         after EVERY run (inside ACoder); exit 1 = violated

Locks: the evaluation code you name, data/train + data/val (+ test_manifest.json), and
config/problem.json. Any change -> the run that caused it is a spec violation.
"""
import argparse, hashlib, json, pathlib, sys
from common import ROOT, now

LOCK = ROOT / "state" / "protocol_lock.json"
DEFAULT = ["data/train", "data/val", "data/test_manifest.json", "config/problem.json"]


def files_of(paths):
    for p in paths:
        p = ROOT / p
        if p.is_file():
            yield p
        elif p.is_dir():
            yield from sorted(x for x in p.rglob("*") if x.is_file())


def digest(paths):
    out = {}
    for f in files_of(paths):
        out[str(f.relative_to(ROOT))] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("lock"); l.add_argument("eval_paths", nargs="+")
    sub.add_parser("check")
    a = ap.parse_args()
    if a.cmd == "lock":
        if LOCK.exists():
            sys.exit(f"{LOCK} exists - the protocol is locked once. Remove it by hand to re-lock.")
        paths = a.eval_paths + [p for p in DEFAULT if (ROOT / p).exists()]
        LOCK.write_text(json.dumps({"locked_at": now(), "paths": paths, "sha256": digest(paths)}, indent=2))
        print(json.dumps({"locked_files": len(json.loads(LOCK.read_text())["sha256"])}))
        return
    lk = json.loads(LOCK.read_text())
    cur = digest(lk["paths"])
    changed = sorted(k for k in lk["sha256"] if cur.get(k) != lk["sha256"][k])
    added = sorted(set(cur) - set(lk["sha256"]))
    ok = not changed and not added
    print(json.dumps({"protocol_intact": ok, "changed_or_deleted": changed, "added": added}, indent=2))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
