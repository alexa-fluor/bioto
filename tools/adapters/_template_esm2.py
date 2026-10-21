#!/usr/bin/env python
"""
ESM-2 per-residue + mean-pooled embeddings (Stage 0 precompute; never reloaded in the loop).

  python tools/adapters/esm2.py --fasta in.fasta --out dir/ [--model facebook/esm2_t33_650M_UR50D]
  python tools/adapters/esm2.py --validate tests/fixtures/2_proteins.fasta

Output: dir/<id>.pt = {"per_residue": [L, D] fp16, "mean": [D] fp32}, dir/manifest.json
Validation (known-correct answer): mask 15% of residues in real proteins; ESM-2 650M
recovers well over half. A silently broken pipeline (wrong tokenizer, wrong dtype,
off-by-one on BOS) drops to ~5% (chance) - which an embedding-shape check would miss.
"""
import argparse, json, os, pathlib, random, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
os.environ.setdefault("HF_HOME", str(ROOT / "cache" / "hf"))


def read_fasta(p):
    seqs, k = {}, None
    for l in open(p):
        l = l.strip()
        if l.startswith(">"):
            k = l[1:].split()[0].replace("|", "_")
            seqs[k] = ""
        elif k:
            seqs[k] += l
    return seqs


def load(model_id):
    import torch
    from transformers import AutoTokenizer, EsmForMaskedLM
    tok = AutoTokenizer.from_pretrained(model_id)
    m = EsmForMaskedLM.from_pretrained(model_id, dtype=torch.float16).cuda().eval()
    return tok, m


def embed(a):
    import torch
    tok, m = load(a.model)
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    man = {}
    for k, s in read_fasta(a.fasta).items():
        if len(s) > a.max_len:
            man[k] = {"skipped": f"length {len(s)} > {a.max_len}"}; continue
        enc = tok(s, return_tensors="pt").to("cuda")
        with torch.no_grad():
            h = m.esm(**enc).last_hidden_state[0, 1:-1]          # drop BOS/EOS
        torch.save({"per_residue": h.half().cpu(), "mean": h.float().mean(0).cpu()}, out / f"{k}.pt")
        man[k] = {"len": len(s), "dim": h.shape[-1]}
    (out / "manifest.json").write_text(json.dumps({"model": a.model, "items": man}, indent=2))
    print(json.dumps({"n": len(man), "out": str(out)}))


def validate(a):
    import torch
    tok, m = load(a.model)
    rng = random.Random(0)
    hit = tot = 0
    for s in read_fasta(a.validate).values():
        ids = tok(s, return_tensors="pt")["input_ids"].cuda()
        pos = rng.sample(range(1, len(s) + 1), max(1, int(0.15 * len(s))))
        masked = ids.clone(); masked[0, pos] = tok.mask_token_id
        with torch.no_grad():
            pred = m(input_ids=masked).logits[0].argmax(-1)
        hit += int((pred[pos] == ids[0, pos]).sum()); tot += len(pos)
    acc = hit / tot
    ok = acc >= 0.5
    print(json.dumps({"masked_recovery": round(acc, 3), "n_masked": tot, "pass": ok,
                      "expect": ">= 0.5 (chance ~0.05)"}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--fasta"); ap.add_argument("--out"); ap.add_argument("--validate")
    ap.add_argument("--model", default="facebook/esm2_t33_650M_UR50D")
    ap.add_argument("--max-len", type=int, default=1022)
    a = ap.parse_args()
    validate(a) if a.validate else embed(a)
