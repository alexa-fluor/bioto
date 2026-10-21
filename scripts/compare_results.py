#!/usr/bin/env python
"""
Deterministic result comparison - the hard gate in 3.4 and 3.6. No model involved.
Numbers never pass through a language model: this reads the cells, Opus reads this output.

  python scripts/compare_results.py table <results.json>                mean ± std per metric
  python scripts/compare_results.py gate  <new results.json> <best results.json>
  python scripts/compare_results.py vs-published <results.json>        full-set critic input

Holistic benchmark (ScientistTwo 3.2): metrics may be keyed "dataset/metric". Each gets a
win/tie/loss cell (tie = within the larger seed std); "<metric>@mean" is the per-seed
average across datasets and is what primary_metric resolves to when no plain key exists.
The full-set critic compares against the ORIGINAL published SOTA (paper Table 1:
"Is it better than the original SOTA result?"), the subset critic against the reproduced
baseline - so both comparisons exist here. Published numbers live in
config/problem.json -> published_sota {"dataset/metric": value}.

Gate rule comes from config/problem.json:
  primary_metric, direction ("max"|"min"), guard_metrics {name: max_allowed_regression},
  min_seeds (default 3), noise_rule:
     "mean"         paper-literal: better mean is enough
     "mean_gt_std"  (default) delta must also exceed the larger of the two seed stds
Exit code 0 = strictly better, 1 = not, 2 = incomparable (different split/metric/too few seeds).
"""
import argparse, json, os, pathlib, statistics, sys
from common import ROOT

PROBLEM = pathlib.Path(os.getenv("PIPELINE_PROBLEM", ROOT / "config" / "problem.json"))


def load(p):
    r = json.loads(open(p).read())
    by_metric = {}
    for s in r["per_seed"]:
        for k, v in s["metrics"].items():
            by_metric.setdefault(k, []).append(v)
    groups = {}
    for k, v in by_metric.items():
        if "/" in k:
            groups.setdefault(k.rsplit("/", 1)[1], []).append(v)
    for metric, lists in groups.items():
        if len(lists) > 1 and len({len(x) for x in lists}) == 1:
            by_metric[f"{metric}@mean"] = [statistics.fmean(col) for col in zip(*lists)]
    return r, {k: {"mean": statistics.fmean(v), "std": statistics.stdev(v) if len(v) > 1 else 0.0,
                   "n": len(v), "values": v} for k, v in by_metric.items()}


def direction(cfg, key):
    metric = key.rsplit("/", 1)[-1].split("@")[0]
    d = cfg.get("metric_directions", {}).get(metric) or (
        cfg["direction"] if metric == cfg["primary_metric"].split("@")[0] else
        cfg.get("guard_directions", {}).get(metric, cfg["direction"]))
    return 1 if d == "max" else -1


def wtl(mn, mb, cfg):
    """Win/tie/loss per dataset x metric, as ScientistTwo's own reports tabulate it."""
    cells, tally = {}, {"win": 0, "tie": 0, "loss": 0}
    for k in sorted(set(mn) & set(mb)):
        if "@" in k:
            continue
        d = direction(cfg, k) * (mn[k]["mean"] - mb[k]["mean"])
        tol = max(mn[k]["std"], mb[k]["std"], cfg.get("tie_tolerance", 0.0))
        res = "win" if d > tol else "loss" if d < -tol else "tie"
        cells[k] = {"delta": round(d, 5), "result": res}
        tally[res] += 1
    return {"tally": tally, "cells": cells}


def resolve_primary(m, pm):
    return pm if pm in m else f"{pm}@mean" if f"{pm}@mean" in m else pm


def table(p):
    r, m = load(p)
    return {"idea_id": r["idea_id"], "split": r["split"], "seeds": r["seeds"],
            "metrics": {k: f"{v['mean']:.4f} ± {v['std']:.4f} (n={v['n']})" for k, v in m.items()}}


def gate(new_p, best_p):
    cfg = json.loads(PROBLEM.read_text())
    sign = 1 if cfg["direction"] == "max" else -1
    rule, min_seeds = cfg.get("noise_rule", "mean_gt_std"), cfg.get("min_seeds", 3)
    rn, mn = load(new_p); rb, mb = load(best_p)
    pm = resolve_primary(mn, cfg["primary_metric"])
    out = {"new": table(new_p), "best": table(best_p), "rule": rule, "reasons": [],
           "win_tie_loss": wtl(mn, mb, cfg)}

    if rn["split"] != rb["split"]:
        out["reasons"].append(f"split differs: {rn['split']} vs {rb['split']}")
    if pm not in mn or pm not in mb:
        out["reasons"].append(f"primary metric {pm} missing")
    if out["reasons"]:
        out["verdict"] = "incomparable"; return out, 2
    if mn[pm]["n"] < min_seeds or mb[pm]["n"] < min_seeds:
        out["verdict"] = "incomparable"
        out["reasons"].append(f"fewer than {min_seeds} seeds"); return out, 2
    if set(rn["seeds"]) != set(rb["seeds"]):
        out["reasons"].append("WARNING: different seed sets - comparison is weaker")

    delta = sign * (mn[pm]["mean"] - mb[pm]["mean"])
    noise = max(mn[pm]["std"], mb[pm]["std"])
    out["primary"] = {"metric": pm, "delta_in_good_direction": round(delta, 5),
                      "noise_floor": round(noise, 5)}
    ok = delta > 0 and (rule == "mean" or delta > noise)
    if delta <= 0:
        out["reasons"].append("primary metric not better")
    elif not ok:
        out["reasons"].append(f"gain {delta:.4f} within seed noise {noise:.4f}")

    for g, tol in cfg.get("guard_metrics", {}).items():
        gdir = 1 if cfg.get("guard_directions", {}).get(g, cfg["direction"]) == "max" else -1
        g = resolve_primary(mn, g)
        if g in mn and g in mb:
            reg = gdir * (mb[g]["mean"] - mn[g]["mean"])
            if reg > tol:
                ok = False
                out["reasons"].append(f"guard {g} regressed by {reg:.4f} > {tol}")
    out["verdict"] = "strictly_better" if ok else "not_better"
    return out, 0 if ok else 1


def vs_published(p):
    cfg = json.loads(PROBLEM.read_text())
    pub = cfg.get("published_sota") or {}
    r, m = load(p)
    cells, tally = {}, {"win": 0, "tie": 0, "loss": 0, "not_reported": 0}
    for k, v in pub.items():
        if k.startswith("_") or v is None:
            continue
        if k not in m:
            tally["not_reported"] += 1; cells[k] = {"result": "not_reported"}; continue
        d = direction(cfg, k) * (m[k]["mean"] - v)
        tol = max(m[k]["std"], cfg.get("tie_tolerance", 0.0))
        res = "win" if d > tol else "loss" if d < -tol else "tie"
        cells[k] = {"ours": round(m[k]["mean"], 5), "ours_std": round(m[k]["std"], 5),
                    "published": v, "delta": round(d, 5), "result": res}
        tally[res] += 1
    return {"idea_id": r["idea_id"], "split": r["split"], "tally": tally, "cells": cells,
            "note": "published SOTA comes from config/problem.json; protocol differences are "
                    "the baseline adjudicator's call, not this script's"}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("table"); t.add_argument("results")
    g = sub.add_parser("gate"); g.add_argument("new"); g.add_argument("best")
    v = sub.add_parser("vs-published"); v.add_argument("results")
    a = ap.parse_args()
    if a.cmd == "vs-published":
        print(json.dumps(vs_published(a.results), indent=2)); return
    if a.cmd == "table":
        print(json.dumps(table(a.results), indent=2)); return
    out, rc = gate(a.new, a.best)
    print(json.dumps(out, indent=2))
    sys.exit(rc)


if __name__ == "__main__":
    main()
