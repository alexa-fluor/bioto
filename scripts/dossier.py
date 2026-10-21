#!/usr/bin/env python
"""
Briefings for the three `max`-effort calls (WORKFLOW.md 5d-bis). The main session runs
this, then fills the few prose sections; the spawned critic reads only the dossier.

  python scripts/dossier.py attribution <idea_id> --baseline B/results.json
         --candidate C/results.json [--ablation A1/results.json ...]
  python scripts/dossier.py selector <results.json ...>

The attribution dossier's "WHAT ELSE CHANGED" section is computed, not written:
every config key that differs between baseline and candidate, training-level knobs
flagged. A hand-written list is where EMA and label smoothing go missing - and those
are exactly what the Ablation Critic exists to catch.
"""
import argparse, json, re
from common import ROOT, read_state, now
from compare_results import table, load

OUT = ROOT / "state" / "dossiers"
TRAINING_LEVEL = re.compile(
    r"ema|smooth|lr|learning_rate|sched|warmup|epoch|step|width|hidden|dim|layer|depth|"
    r"dropout|decay|batch|optim|augment|mixup|cutmix|precision|amp|clip|ensemble|seed|"
    r"pretrain|checkpoint|embed|data|split|loss|temperature|patience|early", re.I)


def flat(d, pre=""):
    out = {}
    for k, v in (d or {}).items():
        key = f"{pre}{k}"
        out.update(flat(v, key + ".") if isinstance(v, dict) else {key: v})
    return out


def config_diff(a, b):
    fa, fb = flat(a), flat(b)
    rows = []
    for k in sorted(set(fa) | set(fb)):
        if fa.get(k, "<absent>") != fb.get(k, "<absent>"):
            rows.append((k, fa.get(k, "<absent>"), fb.get(k, "<absent>"),
                         bool(TRAINING_LEVEL.search(k))))
    return rows


def md_metrics(t):
    return "\n".join(f"| {k} | {v} |" for k, v in t["metrics"].items())


def attribution(a):
    s = read_state()
    idea = next((i for i in s["ideas"] if i["id"] == a.idea), {})
    rb, _ = load(a.baseline); rc, _ = load(a.candidate)
    diff = config_diff(rb["config"], rc["config"])
    tl = [d for d in diff if d[3]]
    prior = [l["msg"] for l in s.get("log", []) if a.idea in l["msg"] and "ablation" in l["msg"].lower()]

    abl = []
    for p in a.ablation or []:
        ra, _ = load(p)
        switched = [f"{k}: {x} -> {y}" for k, x, y, _ in config_diff(rc["config"], ra["config"])]
        abl.append(f"| {ra['idea_id']} | {'; '.join(switched) or '(identical config!)'} | "
                   + " · ".join(f"{k}={v}" for k, v in table(p)["metrics"].items()) + " |")

    md = f"""# Attribution dossier - idea {a.idea}
_generated {now()} by scripts/dossier.py; prose sections filled by the main session_

## Proposed mechanism
{idea.get('statement', '<FILL: precise statement>')}

## Origin
parent: {idea.get('parent')} · origin: {idea.get('origin')} · traces: {', '.join(idea.get('trace_ids', [])) or '-'}
<FILL: which failure it evolved from, one line>

## Baseline  ({a.baseline})
| metric | mean ± std |
|---|---|
{md_metrics(table(a.baseline))}

## Main result  ({a.candidate})
| metric | mean ± std |
|---|---|
{md_metrics(table(a.candidate))}

## Ablation table
| run | what was switched vs candidate | metrics |
|---|---|---|
{chr(10).join(abl) or '| - | NO ABLATIONS SUPPLIED | - |'}

## !! WHAT ELSE CHANGED vs baseline !!  (computed from results.json configs)
{len(diff)} keys differ, {len(tl)} look training-level.

| key | baseline | candidate | training-level? |
|---|---|---|---|
{chr(10).join(f"| {k} | {x} | {y} | {'**YES**' if t else ''} |" for k, x, y, t in diff) or '| - | - | - | - |'}

Two-direction check required (PIPELINE.md 7b.4): is there a run with the mechanism
WITHOUT the training-level changes, and one with the training-level changes WITHOUT
the mechanism? {'Check the ablation table above.' if abl else 'NO - there are no ablations.'}

## Prior ablation rounds
{chr(10).join('- ' + p for p in prior) or 'none'}

## Question
Is the gain attributable to the proposed mechanism, or to the training-level
changes above? Answer Good or Refine, with reasoning.
"""
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"attribution_{a.idea}.md"
    p.write_text(md)
    print(json.dumps({"dossier": str(p.relative_to(ROOT)), "keys_changed": len(diff),
                      "training_level_changed": [d[0] for d in tl], "n_ablations": len(abl)}, indent=2))


def selector(a):
    s = read_state()
    ideas = {i["id"]: i for i in s["ideas"]}
    blocks = []
    for p in a.results:
        t = table(p)
        i = ideas.get(t["idea_id"], {})
        blocks.append(f"## {t['idea_id']} - {i.get('statement', '')}\n"
                      f"status: {i.get('status')} · split: {t['split']} · seeds: {t['seeds']}\n\n"
                      + "\n".join(f"- {k}: {v}" for k, v in t["metrics"].items())
                      + f"\n\ntrace: <FILL one line>\n")
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"selector_{now()[:10]}.md"
    p.write_text("# Selector dossier\nEvery Good idea, full-set metrics, variance.\n\n"
                 + "\n".join(blocks) + "\n## Question\nWhich idea is h_best, and why?\n")
    print(json.dumps({"dossier": str(p.relative_to(ROOT))}))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    at = sub.add_parser("attribution"); at.add_argument("idea")
    at.add_argument("--baseline", required=True); at.add_argument("--candidate", required=True)
    at.add_argument("--ablation", nargs="*")
    se = sub.add_parser("selector"); se.add_argument("results", nargs="+")
    a = ap.parse_args()
    attribution(a) if a.cmd == "attribution" else selector(a)


if __name__ == "__main__":
    main()
