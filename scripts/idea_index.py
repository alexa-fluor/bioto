#!/usr/bin/env python
"""
Structure index: every paper reduced to (problem definition, challenge, intuition), embedded,
searchable by MEANING - so "non-additive effects of combining many local changes, learned from
sparse data" finds analogues in any field, which keyword search (discover.py) cannot.

  python scripts/idea_index.py vault-download [--splits corpus,train,val,test] [--max-parts N]
  python scripts/idea_index.py build [--source vault|local|all] [--batch 256] [--limit N]
                                     [--splits corpus,...] [--index-dir D] [--vault-dir D]
  python scripts/idea_index.py decompose --round N [--no-index]   # Codex, abstracts -> structure
  python scripts/idea_index.py add --from-discovery state/discovery/round_N.jsonl
  python scripts/idea_index.py add --from-cache <key>             # reads cache/<key>/card.json
  python scripts/idea_index.py query "<challenge text>" [--k 30] [--source vault|local|all]
                                     [--before YYYY-MM-DD] [--exclude-cats a,b] [--include-cats a,b]

Sources
  vault  Svalbard Idea Vault (HuggingFace Jerry999/SvalbardIdeaVault, CC-BY-4.0), 2.67M arXiv
         papers decomposed by IdeaScientist (arXiv:2610.04074). Attribution is required: this
         docstring and cache/idea_index/manifest.json carry it. arXiv-only (mostly cs/physics),
         so it complements our biology sources rather than replacing them.
  local  our own decompositions: discovery abstracts (decompose) and ingested full texts (card).

Design rules
- Embed text = problem_definition + "\\n" + intuition, BAAI/bge-small-en-v1.5, fp16, L2-normalised,
  cosine = dot product. Queries carry bge's instruction prefix; documents do not.
- Streaming and shard-by-shard: a crash loses at most one shard; re-running resumes. Vault shard
  i holds the i-th block of the record stream; the manifest stores raw lines consumed.
- proposal_masked is never copied: meta stays small. Embeddings (float16) are searched in
  per-shard chunks, so VRAM holds one shard at a time (<< 1.5 GB); CPU is the fallback.
- --before (default: env PIPELINE_CUTOFF) is a HARD filter on record date, inclusive, for retrospective tests. Local records
  only know their year, so they are dated YYYY-12-31: uncertain means excluded, never leaked.
- Only decompositions whose anchor sentence is verbatim in the abstract are ever indexed.
- Files per shard: emb_X.npy, meta_X.jsonl, aux_X.npz (date, byte offsets), side_X.json (ids, cats).
"""
import argparse, glob, io, json, os, pathlib, subprocess, sys, time
import numpy as np
from common import ROOT, CACHE, logger, now, log_failure, set_activity, cutoff, codex_argv

os.environ.setdefault("HF_HOME", str(ROOT / "cache" / "hf"))
log = logger("idea_index")

REPO = "Jerry999/SvalbardIdeaVault"
MODEL_ID = "BAAI/bge-small-en-v1.5"
DIM = 384
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
ATTRIBUTION = ("Vault records: Svalbard Idea Vault, https://huggingface.co/datasets/Jerry999/SvalbardIdeaVault, "
               "CC-BY-4.0; decompositions by IdeaScientist, arXiv:2610.04074. Embeddings: BAAI/bge-small-en-v1.5.")
INDEX = pathlib.Path(os.environ.get("IDEA_INDEX_DIR") or CACHE / "idea_index")
VAULT = CACHE / "vault"
SHARD = 50_000
DISC = ROOT / "state" / "discovery"

_model = None


# ---------------------------------------------------------------- embedding
def load_model():
    global _model
    if _model is None:
        import torch
        from transformers import AutoTokenizer, AutoModel
        try:
            tok = AutoTokenizer.from_pretrained(MODEL_ID, local_files_only=True)
            mod = AutoModel.from_pretrained(MODEL_ID, local_files_only=True)
        except Exception:
            tok, mod = AutoTokenizer.from_pretrained(MODEL_ID), AutoModel.from_pretrained(MODEL_ID)
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        mod = mod.to(dev).eval()
        if dev == "cuda":
            mod = mod.half()
        _model = (tok, mod, dev)
    return _model


def embed(texts, batch=256, prefix=""):
    """-> float16 [n, 384], L2-normalised. Length-sorted batches keep padding (and VRAM) small."""
    import torch
    tok, mod, dev = load_model()
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    out = np.zeros((len(texts), DIM), dtype=np.float16)
    for s in range(0, len(order), batch):
        idx = order[s:s + batch]
        enc = tok([prefix + texts[i] for i in idx], padding=True, truncation=True, max_length=512,
                  return_tensors="pt").to(dev)
        with torch.inference_mode():
            h = mod(**enc).last_hidden_state[:, 0].float()      # bge pools the CLS token
            h = torch.nn.functional.normalize(h, dim=-1)
        out[idx] = h.cpu().numpy().astype(np.float16)
    return out


def embed_text(r):
    return (r.get("problem_definition") or "").strip() + "\n" + (r.get("intuition") or "").strip()


# ---------------------------------------------------------------- shard io
def read_manifest(d):
    p = d / "manifest.json"
    if p.exists():
        return json.loads(p.read_text())
    return {"model": MODEL_ID, "dims": DIM, "dtype": "float16", "normalised": True,
            "query_prefix": QUERY_PREFIX, "shard_size": SHARD, "attribution": ATTRIBUTION,
            "counts": {}, "shards": [], "vault_lines_consumed": 0, "built_at": None}


def write_manifest(d, m):
    m["built_at"] = now()
    m["counts"] = {}
    for sh in m["shards"]:
        m["counts"][sh["source"]] = m["counts"].get(sh["source"], 0) + sh["n"]
    atomic_write(d / "manifest.json", json.dumps(m, indent=2).encode())


def atomic_write(path, data: bytes):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def date_int(s):
    """YYYYMMDD; partial dates (the vault has bare years) round UP to period end so a
    --before cutoff never lets an uncertain record through. 0 = unknown."""
    parts = str(s or "").strip()[:10].split("-")
    try:
        y = int(parts[0]); mo = int(parts[1]) if len(parts) > 1 else 12; d = int(parts[2]) if len(parts) > 2 else 31
        return y * 10000 + mo * 100 + d if 1000 <= y <= 9999 else 0
    except ValueError:
        return 0


def cats_of(c):
    if isinstance(c, str):
        c = c.split()
    return [x for x in (c or []) if x]


def write_shard(d, name, source, recs, emb):
    """Meta is written LAST among the per-shard files; the manifest is updated after the caller returns."""
    buf, offs, pos = io.BytesIO(), [], 0
    for r in recs:
        line = (json.dumps(r, ensure_ascii=False) + "\n").encode()
        offs.append(pos); pos += len(line); buf.write(line)
    for fname, data in (
            (f"emb_{name}.npy", None), (f"aux_{name}.npz", None),
            (f"side_{name}.json", json.dumps({"ids": [r["id"] for r in recs],
                                              "cats": [r["categories"] for r in recs]}).encode()),
            (f"meta_{name}.jsonl", buf.getvalue())):
        p = d / fname
        if fname.startswith("emb_"):
            tmp = d / f"emb_{name}.tmp.npy"; np.save(tmp, emb); os.replace(tmp, p)
        elif fname.startswith("aux_"):
            tmp = d / f"aux_{name}.tmp.npz"
            np.savez(tmp, date=np.array([date_int(r["date"]) for r in recs], dtype=np.int32),
                     off=np.array(offs, dtype=np.int64))
            os.replace(tmp, p)
        else:
            atomic_write(p, data)


def make_meta(source, id_, title, date, cats, url, pd, intu, challenge=None):
    r = {"id": id_, "source": source, "title": title, "date": date, "categories": cats, "url": url,
         "problem_definition": pd, "intuition": intu}
    if challenge:
        r["challenge"] = challenge
    return r


# ---------------------------------------------------------------- vault
def vault_files(vault_dir, splits):
    fs = []
    for sp in splits:
        fs += sorted(glob.glob(str(pathlib.Path(vault_dir) / "records" / sp / "part-*.jsonl*")))
    return fs


def stream_records(files):
    """Yield one raw dict per line without ever holding a file in RAM (.zst or plain .jsonl)."""
    for f in files:
        if f.endswith(".zst"):
            import zstandard
            with open(f, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as rd:
                for line in io.TextIOWrapper(rd, encoding="utf-8"):
                    if line.strip():
                        yield line
        else:
            with open(f, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        yield line


def build_vault(files, index_dir, batch=256, limit=None, shard_size=SHARD):
    index_dir.mkdir(parents=True, exist_ok=True)
    m = read_manifest(index_dir)
    m["shard_size"] = shard_size
    done_lines = m["vault_lines_consumed"]
    vshards = [s for s in m["shards"] if s["source"] == "vault"]
    seen = set()
    for s in vshards:
        seen |= set(json.loads((index_dir / f"side_{s['name']}.json").read_text())["ids"])
    if done_lines:
        log(f"resuming: {len(vshards)} shards, {done_lines} lines already consumed")
    t_start, n_new, lines, recs = time.time(), 0, 0, []
    consumed = done_lines

    def flush():
        nonlocal recs, n_new, consumed
        if not recs:
            return
        emb = embed([embed_text(r) for r in recs], batch)
        name = f"{len(vshards):03d}"
        write_shard(index_dir, name, "vault", recs, emb)
        m["shards"].append({"name": name, "source": "vault", "n": len(recs)}); vshards.append(m["shards"][-1])
        m["vault_lines_consumed"] = consumed
        write_manifest(index_dir, m)
        n_new += len(recs)
        el = time.time() - t_start
        log(f"shard {name}: +{len(recs)} (total new {n_new}, {n_new / el:.0f} rec/s, {el / 60:.1f} min)")
        recs = []

    for line in stream_records(files):
        lines += 1
        if lines <= done_lines:
            continue
        if limit and n_new + len(recs) >= limit:
            break
        consumed += 1
        r = json.loads(line)
        aid = r.get("arxiv_id")
        if not aid or aid in seen or not (r.get("problem_definition") or "").strip():
            continue                                   # no decomposition -> nothing to embed
        seen.add(aid)
        recs.append(make_meta("vault", aid, r.get("title"), r.get("date"), cats_of(r.get("categories")),
                              r.get("arxiv_url") or f"https://arxiv.org/abs/{aid}",
                              r["problem_definition"], r.get("intuition") or ""))
        if len(recs) >= shard_size:
            flush()
    flush()
    return n_new, time.time() - t_start


# ---------------------------------------------------------------- local
def local_url(id_):
    if id_.lower().startswith("arxiv:"):
        return "https://arxiv.org/abs/" + id_[6:]
    return "https://doi.org/" + id_ if id_.startswith("10.") else None


def load_local(index_dir):
    p = index_dir / "meta_local.jsonl"
    return {r["id"]: r for r in map(json.loads, p.open())} if p.exists() else {}


def save_local(index_dir, recs):
    """Rewrites the single local shard (small) atomically, re-embedding only what is new."""
    index_dir.mkdir(parents=True, exist_ok=True)
    m = read_manifest(index_dir)
    recs = list(recs.values())
    emb = embed([embed_text(r) for r in recs]) if recs else np.zeros((0, DIM), np.float16)
    write_shard(index_dir, "local", "local", recs, emb)
    m["shards"] = [s for s in m["shards"] if s["source"] != "local"] + \
                  ([{"name": "local", "source": "local", "n": len(recs)}] if recs else [])
    write_manifest(index_dir, m)


def local_from_discovery(round_file):
    from pathlib import Path
    rf = Path(round_file)
    dec = rf.with_suffix(".decomposed.jsonl")
    if not dec.exists():
        sys.exit(f"{dec} not found - run `idea_index.py decompose --round N` first")
    meta = {r["id"]: r for r in map(json.loads, rf.open())}
    out = []
    for d in map(json.loads, dec.open()):
        r = meta.get(d["id"])
        if not r or not d.get("problem_definition"):
            continue
        yr = r.get("year")
        out.append(make_meta("local", d["id"], r.get("title"), f"{yr}-12-31" if yr else None,
                             [d["field"]] if d.get("field") else [], local_url(d["id"]),
                             d["problem_definition"], d.get("intuition") or "", d.get("challenge")))
    return out, False


def local_from_card(key):
    p = CACHE / key / "card.json"
    if not p.exists():
        sys.exit(f"{p} not found")
    c = json.loads(p.read_text())
    if not c.get("problem_definition"):
        sys.exit(f"{p} has no problem_definition (card predates schemas/card_v2.schema.json)")
    yr = c.get("year")
    return [make_meta("local", c.get("doi") or key, c.get("title"), f"{yr}-12-31" if yr else None,
                      [c["field"]] if c.get("field") else [], local_url(c.get("doi") or key),
                      c["problem_definition"], c.get("intuition") or "", c.get("challenge"))], True


def add_local(index_dir, new, overwrite):
    """Dedupe by id. Full-text decompositions replace an abstract-based one for the same id."""
    cur = load_local(index_dir)
    added = 0
    for r in new:
        if r["id"] not in cur or overwrite:
            added += r["id"] not in cur
            cur[r["id"]] = r
    save_local(index_dir, cur)
    return added, len(cur)


def build_local(index_dir):
    new = []
    for rf in sorted(DISC.glob("round_*.jsonl")):
        if rf.name.endswith(".decomposed.jsonl") or not rf.with_suffix(".decomposed.jsonl").exists():
            continue
        new += local_from_discovery(rf)[0]
    for card in sorted(CACHE.glob("*/card.json")):
        try:
            new += local_from_card(card.parent.name)[0]
        except SystemExit:
            continue
    return add_local(index_dir, new, True) if new else (0, len(load_local(index_dir)))


# ---------------------------------------------------------------- decompose
def decompose(round_n, chunk=50):
    from spans import norm
    rf = DISC / f"round_{round_n}.jsonl"
    recs = [json.loads(l) for l in rf.open() if l.strip()]
    by_id = {r["id"]: r for r in recs}
    good, tot_items = [], 0
    for ci in range(0, len(recs), chunk):
        part = recs[ci:ci + chunk]
        name = f"decompose_r{round_n}_c{ci // chunk}"
        inp = ROOT / "runs" / "_codex" / f"{name}.in.json"
        inp.parent.mkdir(parents=True, exist_ok=True)
        inp.write_text(json.dumps([{"id": r["id"], "title": r["title"], "abstract": r["abstract"]}
                                   for r in part], ensure_ascii=False))
        subprocess.run(codex_argv(name, "prompts/decompose_abstracts.md",
                        "--schema", "schemas/decompose_abstracts.schema.json", "--ephemeral", "--effort", "low",
                        "--what", f"Decomposing {len(part)} abstracts (round {round_n}) into problem structure",
                        "--", f"INPUT: {inp}"), cwd=ROOT, capture_output=True,
                       stdin=subprocess.DEVNULL)               # codex exec otherwise waits on stdin
        try:
            items = json.loads((ROOT / "runs" / "_codex" / f"{name}.out").read_text())["items"]
        except Exception as e:
            log_failure("decompose", round=round_n, chunk=ci // chunk, error=f"no usable Codex output: {e}"[:300])
            continue
        for it in items:
            tot_items += 1
            r = by_id.get(it.get("id"))
            if r is None:
                log_failure("decompose", round=round_n, id=it.get("id"), error="id not in round")
                continue
            if not it.get("problem_definition"):
                continue                                # abstract states no problem: nothing to index
            a = norm(it.get("anchor") or "")
            if len(a) < 25 or a not in norm(r["abstract"]):
                log_failure("decompose", round=round_n, id=r["id"], error="anchor not verbatim in abstract",
                            anchor=(it.get("anchor") or "")[:300])
                continue
            good.append(it)
    dst = DISC / f"round_{round_n}.decomposed.jsonl"
    dst.write_text("".join(json.dumps(g, ensure_ascii=False) + "\n" for g in good))
    return {"records": len(recs), "returned": tot_items, "anchor_verified": len(good),
            "written": str(dst.relative_to(ROOT))}


# ---------------------------------------------------------------- query
def cat_match(cats, pats):
    return any(c == p or c.startswith(p + ".") for c in cats for p in pats)


def query(text, k=30, source="all", before=None, exclude_cats=(), include_cats=(), index_dir=INDEX):
    """-> list of compact dicts, best first. Exact search, one shard on the device at a time."""
    import torch
    m = read_manifest(index_dir)
    shards = [s for s in m["shards"] if source == "all" or s["source"] == source]
    if not shards:
        return []
    q = torch.from_numpy(embed([text], prefix=QUERY_PREFIX)[0].astype(np.float32))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    q = q.to(dev).half() if dev == "cuda" else q
    before = before or cutoff()                         # env PIPELINE_CUTOFF default (scripts/retro.py)
    cutoff_i = date_int(before) if before else None
    best = []                                           # (score, shard_name, row)
    for s in shards:
        n = s["name"]
        e = torch.from_numpy(np.load(index_dir / f"emb_{n}.npy")).to(dev)
        e = e if dev == "cuda" else e.float()
        sc = (e @ q).float()
        keep = torch.ones(len(sc), dtype=torch.bool, device=dev)
        if cutoff_i:
            dt = torch.from_numpy(np.load(index_dir / f"aux_{n}.npz")["date"].astype(np.int64)).to(dev)
            keep &= (dt > 0) & (dt <= cutoff_i)
        if exclude_cats or include_cats:
            cats = json.loads((index_dir / f"side_{n}.json").read_text())["cats"]
            ok = [(not exclude_cats or not cat_match(c, exclude_cats)) and
                  (not include_cats or cat_match(c, include_cats)) for c in cats]
            keep &= torch.tensor(ok, dtype=torch.bool, device=dev)
        sc[~keep] = -2.0
        top = torch.topk(sc, min(k, len(sc)))
        best += [(v, n, i) for v, i in zip(top.values.tolist(), top.indices.tolist()) if v > -1.5]
        del e, sc
    best.sort(key=lambda x: -x[0])
    out = []
    for v, n, i in best[:k]:
        off = np.load(index_dir / f"aux_{n}.npz")["off"][i]
        with open(index_dir / f"meta_{n}.jsonl", "rb") as f:
            f.seek(int(off)); r = json.loads(f.readline())
        out.append({"id": r["id"], "source": r["source"], "title": r["title"], "date": r["date"],
                    "categories": r["categories"], "url": r["url"], "score": round(v, 4),
                    "problem_definition": (r["problem_definition"] or "")[:400],
                    "intuition": (r["intuition"] or "")[:300],
                    **({"challenge": r["challenge"][:300]} if r.get("challenge") else {})})
    return out


# ---------------------------------------------------------------- download
def download(splits, max_parts=None, vault_dir=VAULT):
    from huggingface_hub import HfApi, hf_hub_download
    api = HfApi()
    for sp in splits:
        files = sorted((f for f in api.list_repo_tree(REPO, path_in_repo=f"records/{sp}", repo_type="dataset")
                        if f.path.endswith(".zst")), key=lambda f: f.path)[:max_parts]
        for i, f in enumerate(files, 1):
            dst = vault_dir / f.path
            if dst.exists() and dst.stat().st_size == f.size:
                log(f"{sp} {i}/{len(files)} {dst.name}: complete, skipped")
                continue
            log(f"{sp} {i}/{len(files)} {dst.name}: {f.size / 1e6:.0f} MB")
            hf_hub_download(REPO, f.path, repo_type="dataset", local_dir=str(vault_dir))   # resumes partials


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    common_idx = argparse.ArgumentParser(add_help=False)
    common_idx.add_argument("--index-dir", default=str(INDEX))
    d = sub.add_parser("vault-download"); d.add_argument("--splits", default="corpus,train,val,test")
    d.add_argument("--max-parts", type=int); d.add_argument("--vault-dir", default=str(VAULT))
    b = sub.add_parser("build", parents=[common_idx]); b.add_argument("--source", default="all", choices=["vault", "local", "all"])
    b.add_argument("--batch", type=int, default=256); b.add_argument("--limit", type=int)
    b.add_argument("--splits", default="corpus,train,val,test"); b.add_argument("--vault-dir", default=str(VAULT))
    b.add_argument("--shard-size", type=int, default=SHARD)
    de = sub.add_parser("decompose", parents=[common_idx]); de.add_argument("--round", type=int, required=True)
    de.add_argument("--no-index", action="store_true")
    ad = sub.add_parser("add", parents=[common_idx])
    ad.add_argument("--from-discovery"); ad.add_argument("--from-cache")
    qy = sub.add_parser("query", parents=[common_idx]); qy.add_argument("text"); qy.add_argument("--k", type=int, default=30)
    qy.add_argument("--source", default="all", choices=["vault", "local", "all"]); qy.add_argument("--before")
    qy.add_argument("--exclude-cats", default=""); qy.add_argument("--include-cats", default="")
    a = ap.parse_args()
    idx = pathlib.Path(a.index_dir) if hasattr(a, "index_dir") else INDEX
    split = lambda s: [x for x in s.split(",") if x]

    set_activity("script", f"idea_index {a.cmd}")
    if a.cmd == "vault-download":
        download(split(a.splits), a.max_parts, pathlib.Path(a.vault_dir))
    elif a.cmd == "build":
        res = {}
        if a.source in ("vault", "all"):
            files = vault_files(a.vault_dir, split(a.splits))
            if not files:
                sys.exit("no vault parts found - run vault-download first")
            n, sec = build_vault(files, idx, a.batch, a.limit, a.shard_size)
            res["vault_new"] = n; res["vault_rec_per_s"] = round(n / max(sec, 1e-9), 1)
        if a.source in ("local", "all"):
            res["local_added"], res["local_total"] = build_local(idx)
        print(json.dumps(res | {"counts": read_manifest(idx)["counts"]}))
    elif a.cmd == "decompose":
        res = decompose(a.round)
        if not a.no_index and res["anchor_verified"]:
            res["indexed_new"], res["local_total"] = add_local(idx, local_from_discovery(DISC / f"round_{a.round}.jsonl")[0], False)
        print(json.dumps(res))
    elif a.cmd == "add":
        if a.from_discovery:
            new, ow = local_from_discovery(a.from_discovery)
        elif a.from_cache:
            new, ow = local_from_card(a.from_cache)
        else:
            sys.exit("give --from-discovery or --from-cache")
        added, total = add_local(idx, new, ow)
        print(json.dumps({"added": added, "local_total": total}))
    elif a.cmd == "query":
        res = query(a.text, a.k, a.source, a.before, split(a.exclude_cats), split(a.include_cats), idx)
        print(json.dumps(res, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
