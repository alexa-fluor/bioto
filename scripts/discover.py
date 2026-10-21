#!/usr/bin/env python
"""
Discovery (PIPELINE.md 3.1): titles + abstracts only. Nothing is downloaded here.

  python scripts/discover.py <queries.json> --round N [--max 150]

queries.json is written by Opus (Mechanism Miner) - problem-SHAPED, cross-field:
  [{"q": "higher-order interactions beyond pairwise energy models",
    "sources": ["openalex", "arxiv", "s2"],          # default: all three
    "arxiv_cats": ["cs.LG", "stat.ML", "cond-mat.stat-mech", "physics.bio-ph", "q-bio.BM"],
    "per_source": 25,
    "before": "2020-01-01"}]                          # optional publication-date cutoff (inclusive)

A query may also use the structure index (scripts/idea_index.py), which matches problem
STRUCTURE rather than vocabulary: {"q": "...", "sources": ["index"], "k": 30, "before": null}.
Its hits carry "[structure] <problem_definition> <intuition>" as the abstract; vault ids are
arXiv:<id> so ingest.py can fetch them. `--before YYYY-MM-DD` applies a cutoff to ALL sources
(retrospective tests with a literature cutoff); a query's own "before" overrides it. Without --before,
env PIPELINE_CUTOFF (scripts/retro.py) is the default.

Writes state/discovery/round_N.jsonl - one compact record per paper for Opus to read
(id, title, year, venue, field, abstract <=1200 chars) - deduplicated against every
earlier round and everything already ingested, capped at --max (the 150 budget).
Every source failure (HTTP error, exception, zero results) is appended to
logs/discovery_failures.jsonl for your information; it never changes the path.
"""
import argparse, json, os, re, time, urllib.parse
import requests
from common import ROOT, logger, read_state, safe_key, log_failure, cutoff

log = logger("discover")
OUT = ROOT / "state" / "discovery"
EMAIL = os.getenv("UNPAYWALL_EMAIL", "")
S2_KEY = os.getenv("SEMANTIC_SCHOLAR_KEY", "")
HEAD = {"User-Agent": f"research-pipeline/0.1 (mailto:{EMAIL})"}
DEFAULT_CATS = ["cs.LG", "stat.ML", "cs.AI", "cond-mat.stat-mech", "physics.bio-ph", "q-bio.BM"]


def norm_title(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())[:120]


def openalex(q, n, before=None):
    r = requests.get("https://api.openalex.org/works", headers=HEAD, timeout=30, params={
        "search": q, "per-page": n, "mailto": EMAIL,
        "select": "id,doi,title,publication_year,primary_location,abstract_inverted_index,primary_topic",
        **({"filter": f"to_publication_date:{before}"} if before else {})})
    if not r.ok:
        log_failure("discovery", source="openalex", query=q, error=f"HTTP {r.status_code}")
    out = []
    for w in r.json().get("results", []) if r.ok else []:
        inv = w.get("abstract_inverted_index") or {}
        pos = sorted((i, word) for word, idx in inv.items() for i in idx)
        out.append({"doi": (w.get("doi") or "").replace("https://doi.org/", "") or None,
                    "title": w.get("title"), "year": w.get("publication_year"),
                    "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                    "field": ((w.get("primary_topic") or {}).get("field") or {}).get("display_name"),
                    "abstract": " ".join(word for _, word in pos), "src": "openalex"})
    return out


def arxiv(q, n, cats, before=None):
    import feedparser
    cat = " OR ".join(f"cat:{c}" for c in cats)
    # exact-phrase search on a whole mechanism description returns nothing; AND the content words
    stop = {"a", "an", "the", "of", "in", "for", "and", "or", "to", "on", "with", "by", "beyond"}
    words = [w for w in re.findall(r"[A-Za-z0-9]+", q.replace("-", " ")) if w.lower() not in stop]
    terms = " AND ".join(f"all:{w}" for w in words[:6])
    sq = f"({terms}) AND ({cat})" if cats else terms
    if before:
        sq += f" AND submittedDate:[190001010000 TO {before.replace('-', '')}2359]"
    url = "http://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": sq, "max_results": n, "sortBy": "relevance"})
    feed = feedparser.parse(requests.get(url, headers=HEAD, timeout=60).text)
    time.sleep(3)                                   # arXiv asks for 3 s between calls
    out = []
    for e in feed.entries:
        aid = e.id.rsplit("/", 1)[-1]
        out.append({"doi": None, "arxiv": re.sub(r"v\d+$", "", aid), "title": e.title.replace("\n", " "),
                    "year": int(e.published[:4]), "venue": "arXiv",
                    "field": e.get("arxiv_primary_category", {}).get("term"),
                    "abstract": e.summary.replace("\n", " "), "src": "arxiv"})
    return out


def s2(q, n, before=None):
    h = dict(HEAD, **({"x-api-key": S2_KEY} if S2_KEY else {}))
    r = requests.get("https://api.semanticscholar.org/graph/v1/paper/search", headers=h, timeout=30,
                     params={"query": q, "limit": min(n, 100),
                             "fields": "title,abstract,externalIds,year,venue,fieldsOfStudy",
                             **({"publicationDateOrYear": f":{before}"} if before else {})})
    time.sleep(1.1)
    if not r.ok:
        log_failure("discovery", source="s2", query=q, error=f"HTTP {r.status_code}")
    out = []
    for p in r.json().get("data", []) if r.ok else []:
        ex = p.get("externalIds") or {}
        out.append({"doi": ex.get("DOI"), "arxiv": ex.get("ArXiv"), "title": p.get("title"),
                    "year": p.get("year"), "venue": p.get("venue"),
                    "field": ", ".join(p.get("fieldsOfStudy") or []),
                    "abstract": p.get("abstract") or "", "src": "s2"})
    return out


def index(q, k, before):
    import idea_index                                  # heavy imports (torch) only when used
    out = []
    for h in idea_index.query(q, k=k, before=before):
        pd, tail = h["problem_definition"], h["intuition"]
        rec = {"doi": None, "title": h["title"], "year": int(h["date"][:4]) if h["date"] else None,
               "field": ", ".join(h["categories"][:2]) or None,
               "abstract": f"[structure] {pd} {tail}".strip(), "src": "index"}
        if h["source"] == "vault":
            rec |= {"arxiv": h["id"], "venue": "arXiv"}
        elif h["id"].lower().startswith("arxiv:"):
            rec |= {"arxiv": h["id"][6:], "venue": None}
        else:
            rec |= {"doi": h["id"] if h["id"].startswith("10.") else None, "venue": None}
        out.append(rec)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("queries"); ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--max", type=int, default=150)
    ap.add_argument("--before", default=cutoff(),
                    help="YYYY-MM-DD publication cutoff applied to every source (default: env PIPELINE_CUTOFF)")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    seen_p = OUT / "seen.json"
    seen = set(json.loads(seen_p.read_text())) if seen_p.exists() else set()
    seen |= set(read_state().get("ingested", []))

    pool, per_query = [], {}
    for qd in json.loads(open(a.queries).read()):
        q, n = qd["q"], qd.get("per_source", 25)
        before = qd.get("before") or a.before
        got = []
        for src in qd.get("sources", ["openalex", "arxiv", "s2"]):
            try:
                got += {"openalex": lambda: openalex(q, n, before), "s2": lambda: s2(q, n, before),
                        "arxiv": lambda: arxiv(q, n, qd.get("arxiv_cats", DEFAULT_CATS), before),
                        "index": lambda: index(q, qd.get("k", n), before)}[src]()
            except Exception as e:
                log(f"{src} failed for {q!r}: {e}")
                log_failure("discovery", source=src, query=q, error=str(e)[:300])
                continue
            if not any(g.get("src") == src for g in got):
                log_failure("discovery", source=src, query=q, error="zero results")
        for g in got:
            g["query"] = q
        per_query[q] = len(got)
        pool += got

    out, keys = [], set()
    for p in pool:
        if not p.get("abstract") or (len(p["abstract"]) < 200 and p.get("src") != "index"):
            continue                                  # no abstract -> nothing to select on
        ident = p.get("doi") or (f"arXiv:{p['arxiv']}" if p.get("arxiv") else None)
        k_id = safe_key(ident) if ident else None
        k_t = norm_title(p["title"])
        if k_t in keys or (k_id and k_id in keys) or k_t in seen or (k_id and k_id in seen):
            continue
        keys |= {k_t} | ({k_id} if k_id else set())
        out.append({"id": ident or k_t, "title": p["title"], "year": p.get("year"),
                    "venue": p.get("venue"), "field": p.get("field"), "query": p["query"],
                    "abstract": p["abstract"][:1200]})
        if len(out) >= a.max:
            break

    dst = OUT / f"round_{a.round}.jsonl"
    dst.write_text("".join(json.dumps(o, ensure_ascii=False) + "\n" for o in out))
    seen_p.write_text(json.dumps(sorted(seen | keys)))
    print(json.dumps({"written": str(dst.relative_to(ROOT)), "n": len(out), "raw_hits": len(pool),
                      "per_query": per_query}, indent=2))


if __name__ == "__main__":
    main()
