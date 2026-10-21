#!/usr/bin/env python
"""
Build calibration/labelled_pairs.jsonl from SciFact (Wadden et al. 2020, AllenAI) so the
NLI thresholds are calibrated on expert-written claims, not on pairs we labelled ourselves.

  python scripts/build_calibration.py [--n-supported 150] [--n-not-addressed 150]
                                      [--n-hard 100] [--n-contradicted 75]

Pairs: premise = rationale sentence(s) joined verbatim, hypothesis = the claim.
  supported / contradicted   from SUPPORT / CONTRADICT evidence sets
  not_addressed              hard negatives, never random text:
    scifact:same_abstract_nonrationale  non-rationale sentence of the SAME abstract, max token overlap
    scifact:nei_cited                   cited abstract of a claim with no evidence, closest 1-2 sentences
Dev split is consumed first, then train. Deterministic (seed 0).
Rows already in the file whose kind does not start with "scifact:" are kept (never delete user rows).
Known noise: a non-rationale sentence can occasionally still entail the claim (annotators
mark minimal rationales); this only makes the threshold stricter, never looser.
License: SciFact is CC BY-NC 2.0 (academic use, keep attribution) - see calibration/SOURCE.md.
"""
import argparse, collections, json, random, re, sys, tarfile, urllib.request
from common import ROOT, logger, now

log = logger("build_calibration")
URL = "https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz"
DIR = ROOT / "cache" / "scifact"
OUT = ROOT / "calibration" / "labelled_pairs.jsonl"
WANT = ("corpus.jsonl", "claims_dev.jsonl", "claims_train.jsonl")
STOP = set("the a an of in on to and or for with by is are was were be been that this these those "
           "as at from it its than then which who not no can may also has have had their there "
           "into between more most less".split())
MAX_WORDS, MAX_TOK = 350, 480


def fetch():
    DIR.mkdir(parents=True, exist_ok=True)
    tgz = DIR / "data.tar.gz"
    if not tgz.exists():
        log(f"downloading {URL}")
        urllib.request.urlretrieve(URL, tgz)
    if not all((DIR / "data" / w).exists() for w in WANT):
        with tarfile.open(tgz) as t:
            for m in t.getmembers():  # extract only the three plain files we need, by basename
                if m.isfile() and m.name.startswith("data/") and m.name.count("/") == 1 \
                        and m.name.split("/")[-1] in WANT:
                    (DIR / "data").mkdir(exist_ok=True)
                    (DIR / m.name).write_bytes(t.extractfile(m).read())


def load(name):
    return [json.loads(l) for l in (DIR / "data" / name).read_text().splitlines() if l.strip()]


def toks(s):
    return {w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in STOP and len(w) > 1}


def overlap(claim_t, sent):
    t = toks(sent)
    return len(claim_t & t) / (len(t) ** 0.5 or 1)  # mild length normalisation


def ok(premise, claim, n_tokens):
    return 0 < len(premise.split()) <= MAX_WORDS and n_tokens(premise, claim) <= MAX_TOK


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-supported", type=int, default=150)
    ap.add_argument("--n-not-addressed", type=int, default=150)
    ap.add_argument("--n-hard", type=int, default=100)
    ap.add_argument("--n-contradicted", type=int, default=75)
    a = ap.parse_args()
    fetch()
    from nli import n_tokens
    corpus = {d["doc_id"]: d for d in load("corpus.jsonl")}
    rng = random.Random(0)
    target = {"supported": a.n_supported, "contradicted": a.n_contradicted,
              "hard": a.n_hard, "nei": a.n_not_addressed - a.n_hard}
    got = collections.defaultdict(list)

    def add(bucket, cid, premise, claim, gold, doc, kind):
        if len(got[bucket]) < target[bucket] and ok(premise, claim, n_tokens):
            got[bucket].append({"id": f"sf_{bucket}_{cid}_{doc}", "premise": premise, "hypothesis": claim,
                                "gold": gold, "doi": f"scifact:{doc}", "kind": kind})
            return True
        return False

    for split in ("dev", "train"):
        claims = load(f"claims_{split}.jsonl")
        rng.shuffle(claims)
        for c in claims:
            ct = toks(c["claim"])
            ev = c.get("evidence") or {}
            if not ev:
                for doc in c.get("cited_doc_ids", [])[:1]:
                    sents = corpus[doc]["abstract"]
                    best = None
                    for i in range(len(sents)):
                        for j in (i, i + 1):  # 1 or 2 consecutive sentences
                            if j < len(sents):
                                s = " ".join(sents[i:j + 1])
                                sc = overlap(ct, s)
                                if best is None or sc > best[0]:
                                    best = (sc, s)
                    if best and best[0] > 0:
                        add("nei", f"{split}{c['id']}", best[1], c["claim"], "not_addressed",
                            doc, "scifact:nei_cited")
                continue
            for doc, sets in ev.items():
                doc = int(doc)
                sents = corpus[doc]["abstract"]
                labels = {s["label"] for s in sets}
                if len(labels) > 1:
                    continue  # mixed evidence in one abstract is ambiguous
                label = labels.pop()
                rationale = {i for s in sets for i in s["sentences"]}
                premise = " ".join(sents[i] for i in sets[0]["sentences"])
                if label == "SUPPORT":
                    add("supported", f"{split}{c['id']}", premise, c["claim"], "supported", doc, "scifact:support")
                else:
                    add("contradicted", f"{split}{c['id']}", premise, c["claim"], "contradicted", doc,
                        "scifact:contradict")
                cand = sorted(((overlap(ct, s), i) for i, s in enumerate(sents) if i not in rationale),
                              reverse=True)
                if cand and cand[0][0] > 0:
                    add("hard", f"{split}{c['id']}", sents[cand[0][1]], c["claim"], "not_addressed", doc,
                        "scifact:same_abstract_nonrationale")
    for k, v in target.items():
        if len(got[k]) < v:
            log(f"WARNING: only {len(got[k])}/{v} for {k}")

    rows = [r for k in ("supported", "contradicted", "hard", "nei") for r in got[k]]
    kept = []
    if OUT.exists():
        kept = [l for l in OUT.read_text().splitlines() if l.strip()
                and not json.loads(l).get("kind", "").startswith("scifact:")]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(kept + [json.dumps(r, ensure_ascii=False) for r in rows]) + "\n")
    cnt = collections.Counter((r["gold"], r["kind"]) for r in rows)
    log(f"wrote {len(rows)} scifact rows (+{len(kept)} kept user rows) to {OUT}")
    lines = "\n".join(f"| {g} | {k} | {n} |" for (g, k), n in sorted(cnt.items()))
    (ROOT / "calibration" / "SOURCE.md").write_text(f"""# Calibration set source

`labelled_pairs.jsonl` is generated by `scripts/build_calibration.py` from **SciFact**
(Wadden et al., 2020, "Fact or Fiction: Verifying Scientific Claims", EMNLP; AllenAI;
https://github.com/allenai/scifact). Claims are expert-written biomedical statements labelled
against rationale sentences of cited abstracts. Premise = rationale sentence(s), verbatim;
hypothesis = the claim. `not_addressed` pairs are hard negatives (same or cited abstract,
highest token overlap with the claim, not a rationale). Dev split used first, then train; seed 0.
Negatives are not human-verified as non-entailing (annotators mark minimal rationales), so a few
may be label noise; that makes the derived threshold more conservative.

Generated: {now()}  (user-written rows kept untouched: {len(kept)})

| gold | kind | n |
|---|---|---|
{lines}

License: CC BY-NC 2.0 - academic, non-commercial use; keep this attribution.
Citation: David Wadden, Shanchuan Lin, Kyle Lo, Lucy Lu Wang, Madeleine van Zuylen, Arman Cohan,
Hannaneh Hajishirzi. 2020. Fact or Fiction: Verifying Scientific Claims. EMNLP 2020.
""")


if __name__ == "__main__":
    main()
