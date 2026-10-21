"""
Stage V - claim verification (PIPELINE.md 6).

  python scripts/verify.py claim <claim_id> [--judge codex|nli]
  python scripts/verify.py all [--idea h3] [--judge codex|nli]   every unverified claim, batched
  python scripts/verify.py pair "<premise>" "<hypothesis>"       raw NLI scores, no state

Per claim, in order - each step can end it:
  1. source ingested?            no -> ingest; unavailable -> "unverifiable" (never load-bearing)
  2. evidence policy             quantitative claim on figure evidence -> struck
  3. span verbatim in source?    no -> struck (fabricated or misattributed quote)
  4. judge(span, claim)          default: Codex in a fresh ephemeral session per batch
        supported       -> "supported"
        contradicted    -> "contradicted" (SURFACED, not dropped)
        not_addressed   -> "struck"
        error           -> "unverified" (judge failed; rerun `verify.py all`)
     The Codex judge refuses to run until state/judge_calibration.json exists
     (`calibrate.py run --judge codex`); a changed prompt triggers a warning.
     --judge nli keeps the old local classifier (thresholds: state/nli_calibration.json).

Struck claims are reported with the ideas that cite them. This script never changes
an idea's status: whether an idea depends on a claim is Opus's call (irreversible).
"""
import argparse, json, subprocess, sys
from common import ROOT, CACHE, logger, locked_state, read_state, append_log, now, safe_key
from spans import find_span

log = logger("verify")
CALIB = ROOT / "state" / "nli_calibration.json"
JCALIB = ROOT / "state" / "judge_calibration.json"
STATUS = {"supported": "supported", "contradicted": "contradicted", "not_addressed": "struck",
          "error": "unverified"}
FIG_NOTE = "supported via figure+caption - lower confidence (PIPELINE.md 6)"


def thresholds():
    import nli
    if not CALIB.exists():
        return None
    c = json.loads(CALIB.read_text())
    if c.get("model") != nli.MODEL_ID:
        log(f"calibration was for {c.get('model')}, not {nli.MODEL_ID} - treating as uncalibrated")
        return None
    return c


def judge_calibration():
    """Refuse to trust the Codex judge before its measurement exists; warn if the prompt moved."""
    import judge
    if not JCALIB.exists():
        sys.exit("state/judge_calibration.json missing: the Codex judge is not trusted until measured.\n"
                 "  create it with: python scripts/calibrate.py run --judge codex")
    c = json.loads(JCALIB.read_text())
    if c.get("prompt_sha256") != judge.prompt_hash():
        log("WARNING: prompts/judge_claim.md changed since calibration - re-run "
            "`calibrate.py run --judge codex`; precision figures no longer apply")
    return c


def decide(probs, cal):
    top = max(probs, key=probs.get)
    label = {"entailment": "supported", "neutral": "not_addressed",
             "contradiction": "contradicted"}[top]
    if cal is None:
        return label, "uncalibrated"
    if probs["entailment"] >= cal["t_supported"]:
        return "supported", "supported"
    if probs["contradiction"] >= cal["t_contradicted"]:
        return "contradicted", "contradicted"
    return "not_addressed", "struck"


def ensure_ingested(doi):
    key = safe_key(doi)
    if (CACHE / key / "paper.md").exists():
        return key
    subprocess.run([sys.executable, str(ROOT / "scripts" / "ingest.py"), doi],
                   capture_output=True, text=True)
    return key if (CACHE / key / "paper.md").exists() else None


def precheck(c):
    """Steps 1-3. Returns (final_result, None) if the claim ends here, else (None, span_match)."""
    r = {"verified_at": now()}
    if not c.get("span"):
        return r | {"status": "struck", "reason": "no span supplied"}, None
    if c.get("claim_type") == "quantitative" and (c.get("evidence_source") or "").startswith("figure"):
        return r | {"status": "struck", "reason": "quantitative claim on figure-derived evidence"}, None
    key = ensure_ingested(c["cited_doi"])
    if not key:
        return r | {"status": "unverifiable", "reason": "full text unavailable; cannot be load-bearing"}, None
    m = find_span(key, c["span"])
    if not m["found"]:
        return r | {"status": "struck", "reason": m["reason"], "span_check": m}, None
    return None, m


def fig_methodological(c):
    return c.get("claim_type") == "methodological" and (c.get("evidence_source") or "").startswith("figure")


def finish_codex(c, m, j):
    status = STATUS[j["label"]]
    reason = j["reason"]
    if status == "supported" and fig_methodological(c):
        reason = f"{FIG_NOTE}; {reason}"
    return {"verified_at": now(), "status": status, "judge": "codex", "judge_label": j["label"],
            "judge_confidence": j["confidence"], "judge_reason": j["reason"],
            "span_location": m["location"], "reason": reason}


def finish_nli(c, m, cal):
    import nli
    r = {"verified_at": now(), "judge": "nli", "nli_model": nli.MODEL_ID}
    try:
        probs = nli.score([(c["span"], c["text"])])[0]
    except ValueError as e:
        return r | {"status": "needs_shorter_span", "reason": str(e)}
    label, status = decide(probs, cal)
    if status == "uncalibrated":
        reason = "no calibration yet - run scripts/calibrate.py"
    elif status == "supported" and fig_methodological(c):
        reason = FIG_NOTE
    else:
        reason = None
    conf = probs[{"supported": "entailment", "not_addressed": "neutral",
                  "contradicted": "contradiction"}[label]]
    return r | {"status": status, "nli_label": label, "nli_confidence": conf, "nli_probs": probs,
                "judge_label": label, "judge_confidence": conf, "judge_reason": reason,
                "span_location": m["location"], "reason": reason,
                "threshold": None if cal is None else {k: cal[k] for k in ("t_supported", "t_contradicted")}}


def run(claim_ids, which="codex"):
    s = read_state()
    cal = judge_calibration() if which == "codex" else thresholds()
    claims = {c["id"]: c for c in s["claims"]}
    for cid in claim_ids:
        if cid not in claims:
            sys.exit(f"no claim {cid}")
    results, pending = {}, {}
    for cid in claim_ids:
        done, m = precheck(claims[cid])
        if done:
            results[cid] = done
        else:
            pending[cid] = m
    if which == "codex" and pending:
        import judge
        out = judge.judge([{"id": k, "premise": claims[k]["span"], "claim": claims[k]["text"]}
                           for k in pending])
        for k, m in pending.items():
            results[k] = finish_codex(claims[k], m, out[k])
    else:
        for k, m in pending.items():
            results[k] = finish_nli(claims[k], m, cal)
    for cid in claim_ids:
        log(f"{cid}: {results[cid]['status']}")
    with locked_state() as s:
        for c in s["claims"]:
            if c["id"] in results:
                if which == "codex":   # drop stale classifier scores from an earlier nli run
                    for f in ("nli_model", "nli_label", "nli_confidence", "nli_probs", "threshold"):
                        c.pop(f, None)
                c.update(results[c["id"]])
        append_log(s, f"verified {len(results)} claims ({which}): " + ", ".join(
            f"{k}={v['status']}" for k, v in results.items()), "verify")
    struck = [k for k, v in results.items() if v["status"] in ("struck", "unverifiable")]
    contra = [k for k, v in results.items() if v["status"] == "contradicted"]
    errors = [k for k, v in results.items() if v["status"] == "unverified"]
    affected = sorted({claims[k].get("idea") for k in struck + contra if claims[k].get("idea")})
    print(json.dumps({"results": results, "struck": struck, "contradicted_SURFACE_TO_USER": contra,
                      "judge_errors_rerun": errors, "ideas_citing_struck_or_contradicted": affected,
                      "judge": which, "calibrated": cal is not None}, indent=2))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("claim"); c.add_argument("id")
    al = sub.add_parser("all"); al.add_argument("--idea")
    for sp in (c, al):
        sp.add_argument("--judge", choices=["codex", "nli"], default="codex")
    p = sub.add_parser("pair"); p.add_argument("premise"); p.add_argument("hypothesis")
    a = ap.parse_args()
    if a.cmd == "pair":
        import nli
        print(json.dumps(nli.score([(a.premise, a.hypothesis)])[0]))
    elif a.cmd == "claim":
        run([a.id], a.judge)
    else:
        ids = [c["id"] for c in read_state()["claims"]
               if c.get("status") in (None, "unverified", "uncalibrated")
               and (not a.idea or c.get("idea") == a.idea)]
        run(ids, a.judge) if ids else print(json.dumps({"results": {}, "note": "nothing to verify"}))


if __name__ == "__main__":
    main()
