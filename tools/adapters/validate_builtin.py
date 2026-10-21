#!/usr/bin/env python
"""Fixture checks for tools that live in scripts/ rather than adapters/.
  mmseqs   20 synthetic families (~90% id within, random between) -> exactly 20 clusters
  nli      3 hand-built pairs -> supported / not_addressed / contradicted by argmax
  idea_index  6 hand-written records, 3 problem structures -> a paraphrased query of each
              structure returns its two matching records as the top 2
"""
import json, pathlib, subprocess, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

def mmseqs():
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, str(ROOT / "scripts/leakage_split.py"), "cluster",
                            str(ROOT / "tests/fixtures/20_families.fasta"), "--out", d],
                           capture_output=True, text=True, check=True)
        n = json.loads(r.stdout)["n_clusters"]
    return {"n_clusters": n, "expect": 20, "pass": n == 20}

def nli():
    import nli as m
    rows = [json.loads(l) for l in open(ROOT / "tests/fixtures/nli_3_pairs.jsonl")]
    lab = {"entailment": "supported", "neutral": "not_addressed", "contradiction": "contradicted"}
    got = [lab[max(p, key=p.get)] for p in m.score([(r["premise"], r["hypothesis"]) for r in rows])]
    return {"got": got, "expect": [r["gold"] for r in rows], "pass": got == [r["gold"] for r in rows]}

def idea_index():
    import idea_index as m
    qs = {"A": "Combining many local modifications behaves non-additively; infer the interaction structure from few measurements.",
          "B": "Work out which pairs of variables are truly directly linked as opposed to merely correlated via others.",
          "C": "A predictor must keep working in a new environment whose input statistics shifted, with no labels there."}
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        m.build_vault([str(ROOT / "tests/fixtures/idea_index/records.jsonl")], d, batch=8)
        got = {k: sorted(h["id"] for h in m.query(q, k=2, index_dir=d)) for k, q in qs.items()}
    expect = {k: [k + "1", k + "2"] for k in qs}
    return {"got": got, "expect": expect, "pass": got == expect}

if __name__ == "__main__":
    out = {"mmseqs": mmseqs, "nli": nli, "idea_index": idea_index}[sys.argv[1]]()
    print(json.dumps(out)); sys.exit(0 if out["pass"] else 1)
