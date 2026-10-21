#!/usr/bin/env python
"""
Homology-aware splits for sequence data (PIPELINE.md 7b, rule 1). Random splits on
proteins leak: a test sequence 90% identical to a training one is not a test.

  python scripts/leakage_split.py cluster <all.fasta> --out data/splits
         [--min-id 0.3] [--cov 0.8] [--frac 0.8 0.1 0.1] [--seed 0] [--nucl]
      MMseqs2 clusters at --min-id; WHOLE clusters go to train/val/test.
      Writes train.ids val.ids test.ids clusters.tsv split_report.json

  python scripts/leakage_split.py check <train.fasta> <eval.fasta> [--max-id 0.3] [--cov 0.8]
      Searches eval vs train at high sensitivity. Any hit >= max-id is leakage.
      Exit 1 on leakage. Run this on EVERY split the pipeline produces or inherits,
      including the target paper's own published split - many published splits leak.

The identity threshold is a domain decision (30% is the usual protein-function bar;
stability/mutational datasets often need family-level grouping instead). Record the
choice and its reason in config/problem.json -> split.
"""
import argparse, json, random, shutil, subprocess, sys, tempfile, pathlib
from collections import defaultdict
from common import logger

log = logger("split")


def mmseqs():
    exe = shutil.which("mmseqs")
    if not exe:
        sys.exit("mmseqs not on PATH - micromamba install -n pipeline -c bioconda mmseqs2")
    return exe


def fasta_ids(p):
    return [l[1:].split()[0] for l in open(p) if l.startswith(">")]


def cluster(a):
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [mmseqs(), "easy-cluster", a.fasta, f"{tmp}/res", f"{tmp}/t",
               "--min-seq-id", str(a.min_id), "-c", str(a.cov), "--cov-mode", "0", "-v", "1"]
        if a.nucl:
            cmd += ["--dbtype", "2"]
        subprocess.run(cmd, check=True)
        shutil.copy(f"{tmp}/res_cluster.tsv", out / "clusters.tsv")

    groups = defaultdict(list)
    for line in open(out / "clusters.tsv"):
        rep, mem = line.split()
        groups[rep].append(mem)
    reps = sorted(groups)
    random.Random(a.seed).shuffle(reps)
    n = sum(len(v) for v in groups.values())
    target = {"test": a.frac[2] * n, "val": a.frac[1] * n}
    assign, fill = {}, {"test": 0, "val": 0, "train": 0}
    for r in reps:
        k = "test" if fill["test"] < target["test"] else "val" if fill["val"] < target["val"] else "train"
        assign[r] = k
        fill[k] += len(groups[r])
    for k in ("train", "val", "test"):
        ids = [m for r in reps if assign[r] == k for m in groups[r]]
        (out / f"{k}.ids").write_text("\n".join(ids) + "\n")
    sizes = sorted((len(v) for v in groups.values()), reverse=True)
    rep = {"n_sequences": n, "n_clusters": len(groups), "min_id": a.min_id, "cov": a.cov,
           "seed": a.seed, "sizes": fill, "largest_clusters": sizes[:5],
           "warning": ("one cluster holds >10% of the data - fractions will be lumpy; "
                       "consider a lower identity or stratifying")
           if sizes and sizes[0] > 0.1 * n else None}
    (out / "split_report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))


def check(a):
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [mmseqs(), "easy-search", a.eval, a.train, f"{tmp}/hits.m8", f"{tmp}/t",
               "-s", "7.5", "--min-seq-id", str(a.max_id), "-c", str(a.cov), "-v", "1",
               "--format-output", "query,target,fident,qcov,tcov,evalue"]
        if a.nucl:
            cmd += ["--search-type", "3"]
        subprocess.run(cmd, check=True)
        hits = [l.split("\t") for l in open(f"{tmp}/hits.m8") if l.strip()]
    leaked = sorted({h[0] for h in hits})
    n_eval = len(fasta_ids(a.eval))
    worst = sorted(hits, key=lambda h: -float(h[2]))[:10]
    rep = {"eval_sequences": n_eval, "leaked_sequences": len(leaked),
           "leak_fraction": round(len(leaked) / max(n_eval, 1), 4), "max_id": a.max_id,
           "worst_pairs": [{"eval": h[0], "train": h[1], "identity": float(h[2]),
                            "qcov": float(h[3])} for h in worst],
           "verdict": "clean" if not leaked else "LEAKAGE"}
    print(json.dumps(rep, indent=2))
    sys.exit(1 if leaked else 0)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cluster"); c.add_argument("fasta"); c.add_argument("--out", required=True)
    c.add_argument("--min-id", type=float, default=0.3); c.add_argument("--cov", type=float, default=0.8)
    c.add_argument("--frac", type=float, nargs=3, default=[0.8, 0.1, 0.1])
    c.add_argument("--seed", type=int, default=0); c.add_argument("--nucl", action="store_true")
    k = sub.add_parser("check"); k.add_argument("train"); k.add_argument("eval")
    k.add_argument("--max-id", type=float, default=0.3); k.add_argument("--cov", type=float, default=0.8)
    k.add_argument("--nucl", action="store_true")
    a = ap.parse_args()
    cluster(a) if a.cmd == "cluster" else check(a)


if __name__ == "__main__":
    main()
