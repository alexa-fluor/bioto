#!/usr/bin/env python
"""
Calibrate the NLI thresholds on pairs YOU labelled (PIPELINE.md 6).

  python scripts/calibrate.py template          writes calibration/README.md + an example file
  python scripts/calibrate.py run [--dry-run]   scores calibration/labelled_pairs.jsonl,
                                                writes state/nli_calibration.json
  python scripts/calibrate.py run --judge codex [--dry-run]
                                                runs the Codex judge (scripts/judge.py) over every
                                                pair, writes state/judge_calibration.json:
                                                per-label precision/recall, confusion matrix,
                                                supported precision + Wilson 95% lower bound,
                                                false-supported list, prompt sha256. No thresholds:
                                                the judge emits labels, so this only MEASURES it.

Policy - asymmetric, as specified:
  t_supported     a false "supported" admits a fabricated premise and costs weeks.
                  Point estimate = lowest threshold with ZERO false-supported on your set.
                  50 pairs is a thin sample, so we bootstrap that threshold and use its
                  90th percentile: stricter than the point estimate, recall is the price.
                  Floored at 0.5 so easy negatives can't drag it to nothing.
  t_contradicted  only a signal that gets surfaced to you; best-F1, floored at 0.5.

Read the printed errors, not just the numbers: every false-supported pair is a
failure mode the pipeline will repeat unattended.
"""
import argparse, json, math, random, sys
from collections import Counter
from common import ROOT, now, logger

log = logger("calibrate")
DIR = ROOT / "calibration"
PAIRS = DIR / "labelled_pairs.jsonl"
OUT = ROOT / "state" / "nli_calibration.json"
JOUT = ROOT / "state" / "judge_calibration.json"
GOLD = {"supported", "not_addressed", "contradicted"}

README = """# NLI calibration set

Write `labelled_pairs.jsonl`: one JSON object per line, ~50 lines, from papers you know.

```json
{"id": "p01", "premise": "<verbatim span from the paper>", "hypothesis": "<a claim>",
 "gold": "supported|not_addressed|contradicted", "doi": "10.x/y", "kind": "<free tag>"}
```

What makes the set useful is the mix, not the size:

| Share | Kind | Why |
|---|---|---|
| ~20 | `supported`: honest paraphrases, incl. number restated in words | measures recall |
| ~20 | `not_addressed`: **hard negatives**: same paper, same topic, plausible claim the span does NOT make (wrong dataset, wrong metric, wrong direction of effect, stronger quantifier, causal for correlational) | this is the observed failure, "real paper, fabricated claim". Easy negatives teach nothing |
| ~10 | `contradicted`: span states the opposite, or a different number | contradiction signal |

Rules: the premise must be a real verbatim span (<~350 words; the model's limit is
512 tokens for premise + claim together). Label by what the span says, not by what
the paper says elsewhere. Tag hard negatives in `kind` so errors can be read by type.
Include some out-of-field papers (stat.ML, cond-mat): the pipeline mines across fields.
"""

EXAMPLE = [
    {"id": "ex1", "premise": "Across all 12 held-out families, the model attained a mean Spearman correlation of 0.48 with measured stability.",
     "hypothesis": "The model's predictions correlate moderately with stability on held-out families.",
     "gold": "supported", "doi": "10.0000/example", "kind": "paraphrase"},
    {"id": "ex2", "premise": "Across all 12 held-out families, the model attained a mean Spearman correlation of 0.48 with measured stability.",
     "hypothesis": "The model outperforms all baselines on held-out families.",
     "gold": "not_addressed", "doi": "10.0000/example", "kind": "hard_negative:comparative"},
    {"id": "ex3", "premise": "Across all 12 held-out families, the model attained a mean Spearman correlation of 0.48 with measured stability.",
     "hypothesis": "The model attained a mean Spearman correlation of 0.62 on held-out families.",
     "gold": "contradicted", "doi": "10.0000/example", "kind": "wrong_number"},
]


def wilson_low(k, n, z=1.96):
    if n == 0:
        return 0.0
    p = k / n
    d = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def zero_fp_threshold(rows):
    neg = [r["p"]["entailment"] for r in rows if r["gold"] != "supported"]
    return round(max(neg) + 1e-4, 4) if neg else 0.5


def best_f1_contra(rows):
    best, bt = -1, 0.5
    for t in sorted({r["p"]["contradiction"] for r in rows}):
        tp = sum(1 for r in rows if r["p"]["contradiction"] >= t and r["gold"] == "contradicted")
        fp = sum(1 for r in rows if r["p"]["contradiction"] >= t and r["gold"] != "contradicted")
        fn = sum(1 for r in rows if r["p"]["contradiction"] < t and r["gold"] == "contradicted")
        f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0
        if f1 > best:
            best, bt = f1, t
    return max(0.5, round(bt, 4))


def predict(p, ts, tc):
    if p["entailment"] >= ts:
        return "supported"
    if p["contradiction"] >= tc:
        return "contradicted"
    return "not_addressed"


def load_rows():
    if not PAIRS.exists():
        sys.exit(f"{PAIRS} not found - run `calibrate.py template` and write your labelled pairs")
    rows = [json.loads(l) for l in PAIRS.read_text().splitlines() if l.strip()]
    bad = [r.get("id") for r in rows if r.get("gold") not in GOLD or not r.get("premise")
           or not r.get("hypothesis")]
    if bad:
        sys.exit(f"malformed rows (gold must be one of {sorted(GOLD)}): {bad}")
    if any(r["id"].startswith("ex") for r in rows):
        log("WARNING: example rows (ex*) are in your set - remove them")
    return rows


def run_codex(dry):
    import judge
    rows = load_rows()
    counts = Counter(r["gold"] for r in rows)
    log(f"{len(rows)} pairs: {dict(counts)}")
    res = judge.judge([{"id": r["id"], "premise": r["premise"], "claim": r["hypothesis"]}
                       for r in rows])
    labels = sorted(GOLD)
    pred = {r["id"]: res[r["id"]]["label"] for r in rows}
    conf = Counter((r["gold"], pred[r["id"]]) for r in rows)
    per = {}
    for lab in labels:
        tp = conf[(lab, lab)]
        n_pred = sum(n for (g, p), n in conf.items() if p == lab)
        n_gold = counts[lab]
        per[lab] = {"precision": round(tp / n_pred, 3) if n_pred else None,
                    "recall": round(tp / n_gold, 3) if n_gold else None,
                    "n_pred": n_pred, "n_gold": n_gold}
    n_pred = per["supported"]["n_pred"]
    tp = conf[("supported", "supported")]
    fs = [r for r in rows if pred[r["id"]] == "supported" and r["gold"] != "supported"]
    by_kind = Counter(r.get("kind") for r in rows if pred[r["id"]] != r["gold"])
    report = {
        "judge": "codex", "calibrated_at": now(), "prompt_sha256": judge.prompt_hash(),
        "n": len(rows), "counts": dict(counts), "n_errors_judge_failed": sum(
            1 for p in pred.values() if p == "error"),
        "supported_precision": per["supported"]["precision"],
        "supported_precision_wilson95_low": round(wilson_low(tp, n_pred), 3),
        "supported_recall": per["supported"]["recall"],
        "per_label": per,
        "confusion_gold_x_pred": {f"{g}->{p}": n for (g, p), n in sorted(conf.items())},
        "errors_by_kind": dict(by_kind.most_common()),
        "false_supported": [{"id": r["id"], "gold": r["gold"], "claim": r["hypothesis"],
                             "premise": r["premise"].strip()[:200],
                             "reason": res[r["id"]]["reason"]} for r in fs],
    }
    print(json.dumps(report, indent=2))
    if (report["supported_precision_wilson95_low"] or 0) < 0.95:
        log("Wilson lower bound on 'supported' precision < 0.95: read false_supported before trusting it")
    if not dry:
        JOUT.write_text(json.dumps(report, indent=2))
        (ROOT / "state" / "judge_calibration_items.json").write_text(json.dumps(
            {r["id"]: {"gold": r["gold"], "kind": r.get("kind")} | res[r["id"]] for r in rows},
            indent=1))
        log(f"wrote {JOUT}")


def run(dry):
    rows = load_rows()
    counts = Counter(r["gold"] for r in rows)
    log(f"{len(rows)} pairs: {dict(counts)}")

    import nli
    probs = nli.score([(r["premise"], r["hypothesis"]) for r in rows])
    for r, p in zip(rows, probs):
        r["p"] = p

    t_point = zero_fp_threshold(rows)
    rng = random.Random(0)
    boots = sorted(zero_fp_threshold([rng.choice(rows) for _ in rows]) for _ in range(1000))
    # floor 0.5: never accept a claim the model thinks is more likely NOT entailed
    t_sup = min(0.999, max(0.5, t_point, boots[int(0.9 * len(boots))]))
    t_con = best_f1_contra(rows)

    pos = [r for r in rows if r["gold"] == "supported"]
    pred_sup = [r for r in rows if r["p"]["entailment"] >= t_sup]
    tp = sum(1 for r in pred_sup if r["gold"] == "supported")
    conf = Counter((r["gold"], predict(r["p"], t_sup, t_con)) for r in rows)
    errors = sorted([{"id": r["id"], "gold": r["gold"], "pred": predict(r["p"], t_sup, t_con),
                      "kind": r.get("kind"), "p": r["p"]}
                     for r in rows if predict(r["p"], t_sup, t_con) != r["gold"]],
                    key=lambda e: (e["pred"] != "supported", -e["p"]["entailment"]))

    report = {
        "model": nli.MODEL_ID, "calibrated_at": now(), "n": len(rows), "counts": dict(counts),
        "t_supported": t_sup, "t_supported_point": t_point,
        "t_supported_bootstrap_p50_p90": [boots[500], boots[900]], "t_contradicted": t_con,
        "supported_precision": round(tp / len(pred_sup), 3) if pred_sup else None,
        "supported_precision_wilson95_low": round(wilson_low(tp, len(pred_sup)), 3),
        "supported_recall": round(tp / len(pos), 3) if pos else None,
        "confusion_gold_x_pred": {f"{g}->{p}": n for (g, p), n in sorted(conf.items())},
        "errors": errors,
    }
    print(json.dumps(report, indent=2))
    if report["supported_recall"] is not None and report["supported_recall"] < 0.3:
        log("recall on 'supported' < 30%: nearly every claim will need a manual check. "
            "Look at the errors - if true paraphrases score low, spans may be too long or noisy.")
    if not dry:
        OUT.write_text(json.dumps(report, indent=2))
        log(f"wrote {OUT}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("template")
    r = sub.add_parser("run"); r.add_argument("--dry-run", action="store_true")
    r.add_argument("--judge", choices=["nli", "codex"], default="nli")
    a = ap.parse_args()
    if a.cmd == "template":
        DIR.mkdir(exist_ok=True)
        (DIR / "README.md").write_text(README)
        (DIR / "labelled_pairs.example.jsonl").write_text(
            "\n".join(json.dumps(e) for e in EXAMPLE) + "\n")
        print(f"wrote {DIR}/README.md and labelled_pairs.example.jsonl")
    else:
        run_codex(a.dry_run) if a.judge == "codex" else run(a.dry_run)


if __name__ == "__main__":
    main()
