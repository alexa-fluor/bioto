#!/usr/bin/env python
"""
Claim judge: does a verbatim span establish a claim? Codex ("Luna"), fresh session per batch.

  python scripts/judge.py items.json [--batch 20]     items = [{"id","premise","claim"}, ...]
  as a library:  from judge import judge; judge(items) -> {id: {label, confidence, reason}}

Design rules:
  - The judge sees ONLY (premise, claim) pairs: no paper, idea or pipeline context. The model
    that wrote the claims (Opus) never judges them.
  - Every batch is its own --ephemeral Codex session, so nothing leaks between checks.
  - Items are shuffled deterministically inside a batch (seeded by batch content) so a
    claim's position cannot bias its label; ids are preserved and checked on return.
  - A batch that fails (rc, bad JSON, missing/duplicate ids) is retried once, then its
    items come back label "error" - never a silent default.
  - At most MAX_ITEMS items and MAX_WORDS words per call; batches are split to fit.
Labels: supported | contradicted | not_addressed | error. The prompt's sha256 is what
state/judge_calibration.json is pinned to (see calibrate.py).
"""
import argparse, hashlib, json, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from common import ROOT, logger, codex_argv

log = logger("judge")
PROMPT = ROOT / "prompts" / "judge_claim.md"
SCHEMA = ROOT / "schemas" / "judge_claim.schema.json"
MAX_ITEMS, MAX_WORDS, WORKERS = 20, 12000, 4
LABELS = {"supported", "contradicted", "not_addressed"}


def prompt_hash():
    return hashlib.sha256(PROMPT.read_bytes()).hexdigest()


def _words(it):
    return len(it["premise"].split()) + len(it["claim"].split())


def make_batches(items, batch):
    batch = min(batch, MAX_ITEMS)
    out, cur, w = [], [], 0
    for it in items:
        if cur and (len(cur) >= batch or w + _words(it) > MAX_WORDS):
            out.append(cur); cur, w = [], 0
        cur.append(it); w += _words(it)
    return out + ([cur] if cur else [])


def _call(name, items):
    """One Codex call -> {id: judgement}, or raises."""
    # Short per-call ids: the model once rewrote a long id while copying it, failing a whole batch.
    payload = json.dumps([{"id": str(n), "premise": i["premise"], "claim": i["claim"]}
                          for n, i in enumerate(items, 1)], ensure_ascii=False, indent=1)
    out = ROOT / "runs" / "_codex" / f"{name}.out"
    out.unlink(missing_ok=True)
    r = subprocess.run(
        codex_argv(name, str(PROMPT), "--schema", str(SCHEMA),
         "--ephemeral", "--effort", "medium", "--what", f"Judging {len(items)} claims against their spans",
         "--", payload), capture_output=True, text=True, cwd=ROOT)
    res = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {"rc": -1}
    if res.get("rc") != 0 or not out.exists():
        raise RuntimeError(f"codex rc={res.get('rc')} (see logs/codex_{name}.log)")
    got = json.loads(out.read_text())["judgements"]
    ids = [g["id"] for g in got]
    want = {str(n) for n in range(1, len(items) + 1)}
    if len(ids) != len(set(ids)) or set(ids) != want:
        raise RuntimeError(f"id mismatch: missing {sorted(want - set(ids))}, extra {sorted(set(ids) - want)}")
    for g in got:
        if g["label"] not in LABELS:
            raise RuntimeError(f"bad label {g['label']!r}")
    return {items[int(g["id"]) - 1]["id"]: {"label": g["label"], "confidence": g["confidence"], "reason": g["reason"]}
            for g in got}


def _run_batch(args):
    n, items = args
    seed = hashlib.sha256("|".join(i["id"] for i in items).encode()).hexdigest()
    items = sorted(items, key=lambda i: i["id"])
    random.Random(seed).shuffle(items)
    tag = seed[:8]
    err = None
    for attempt in (1, 2):
        try:
            return _call(f"judge_{tag}_{attempt}", items)
        except Exception as e:  # noqa: BLE001 - any failure is retried once, then reported
            err = str(e)
            log(f"batch {n} attempt {attempt} failed: {err}")
    return {i["id"]: {"label": "error", "confidence": None, "reason": f"judge failed: {err}"}
            for i in items}


def judge(items, batch=20):
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate item ids")
    batches = make_batches(items, batch)
    log(f"{len(items)} items in {len(batches)} Codex call(s)")
    res = {}
    with ThreadPoolExecutor(max_workers=min(WORKERS, max(1, len(batches)))) as ex:
        for part in ex.map(_run_batch, enumerate(batches, 1)):
            res.update(part)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("items", help='JSON file: [{"id","premise","claim"}, ...]')
    ap.add_argument("--batch", type=int, default=20)
    a = ap.parse_args()
    print(json.dumps(judge(json.load(open(a.items)), a.batch), indent=2))


if __name__ == "__main__":
    main()
