#!/usr/bin/env python
"""
Tool catcher - finds tools that are NOT yet registered (iBioGenie-style dynamic action space).

iBioGenie never preloads tools: it discovers, inspects, and invokes on demand, and adds
validated new tools to its action space automatically. This is the "discover" half for
tools we don't have yet; registry.py is inspect/invoke; prompts/tool_add.md is the add.

  python scripts/tool_catcher.py "<capability, problem-shaped>" [--n 8]
      e.g. "predict protein stability change upon mutation"
           "detect coevolving residue pairs from MSA"

Searches bio.tools (curated bioinformatics registry, EDAM operations), HuggingFace
models, GitHub, and bioconda. Writes state/tool_candidates/<slug>.json - one compact
record per candidate for Opus to choose from. Nothing is installed here.
Failures are logged to logs/toolsearch_failures.jsonl and never stop the search.
"""
import argparse, json, re, urllib.parse
import requests
from common import ROOT, logger, log_failure, now

log = logger("catcher")
OUT = ROOT / "state" / "tool_candidates"
H = {"User-Agent": "research-pipeline/0.1"}


# Free-to-use gate. Mechanical, not a judgement: a candidate is only "free" when its licence is a
# recognised open one. Unknown or proprietary is never silently treated as usable.
OPEN = ("mit", "apache", "bsd", "isc", "gpl", "lgpl", "agpl", "mpl", "unlicense", "cc0", "cc-by",
        "artistic", "zlib", "bsl-1.0", "eupl", "osl", "python", "creative commons")
CLOSED = ("proprietary", "commercial", "non-commercial", "noncommercial", "cc-by-nc", "cc-by-nd",
          "research use only", "academic use only")


def license_status(lic):
    """'open' | 'restricted' | 'unknown'. Restricted wins over open (e.g. cc-by-nc)."""
    t = (lic or "").strip().lower()
    if not t or t in ("other", "noassertion", "none", "unknown"):
        return "unknown"
    if any(c in t for c in CLOSED):
        return "restricted"
    return "open" if any(o in t for o in OPEN) else "unknown"


def biotools(q, n):
    r = requests.get("https://bio.tools/api/t/", headers=H, timeout=30,
                     params={"q": q, "format": "json", "sort": "score"})
    r.raise_for_status()
    return [{"source": "bio.tools", "name": t.get("name"), "id": t.get("biotoolsID"),
             "url": t.get("homepage"), "license": t.get("license"),
             "kind": ", ".join(t.get("toolType") or []),
             "operations": sorted({o["term"] for f in t.get("function") or [] for o in f.get("operation") or []}),
             "summary": (t.get("description") or "")[:300]}
            for t in r.json().get("list", [])[:n]]


def huggingface(q, n):
    r = requests.get("https://huggingface.co/api/models", headers=H, timeout=30,
                     params={"search": q, "limit": n, "sort": "downloads"})
    r.raise_for_status()
    return [{"source": "huggingface", "name": m["id"], "id": m["id"],
             "url": f"https://huggingface.co/{m['id']}", "downloads": m.get("downloads"),
             "kind": m.get("pipeline_tag") or "model", "license": None, "summary": ""}
            for m in r.json()]


def github(q, n):
    r = requests.get("https://api.github.com/search/repositories", headers=H, timeout=30,
                     params={"q": q, "sort": "stars", "per_page": n})
    r.raise_for_status()
    return [{"source": "github", "name": it["full_name"], "id": it["full_name"],
             "url": it["html_url"], "stars": it.get("stargazers_count"),
             "license": (it.get("license") or {}).get("spdx_id"),
             "updated": (it.get("pushed_at") or "")[:10], "kind": "repo",
             "summary": (it.get("description") or "")[:300]}
            for it in r.json().get("items", [])]


def bioconda(names):
    """Installability check for candidate names - conda packages install without root."""
    hits = {}
    for nm in names:
        key = re.sub(r"[^a-z0-9-]", "", nm.lower().split("/")[-1])
        if not key:
            continue
        try:
            r = requests.get(f"https://api.anaconda.org/package/bioconda/{key}", headers=H, timeout=15)
            if r.ok:
                hits[nm] = f"bioconda::{key} {r.json().get('latest_version', '')}".strip()
        except requests.RequestException:
            pass
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("capability"); ap.add_argument("--n", type=int, default=8)
    a = ap.parse_args()
    q = a.capability
    found = []
    for name, fn in (("bio.tools", biotools), ("huggingface", huggingface), ("github", github)):
        try:
            got = fn(q, a.n)
            if not got:
                log_failure("toolsearch", source=name, query=q, error="zero results")
            found += got
        except Exception as e:
            log(f"{name} failed: {e}")
            log_failure("toolsearch", source=name, query=q, error=str(e)[:300])
    conda = bioconda([c["name"] for c in found if c["source"] in ("bio.tools", "github")])
    for c in found:
        c["conda"] = conda.get(c["name"])
        c["license_status"] = license_status(c.get("license"))
    OUT.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")[:60]
    dst = OUT / f"{slug}.json"
    dst.write_text(json.dumps({"capability": q, "searched_at": now(), "candidates": found}, indent=2))
    print(json.dumps({"written": str(dst.relative_to(ROOT)), "n": len(found),
                      "by_source": {s: sum(c["source"] == s for c in found)
                                    for s in ("bio.tools", "huggingface", "github")},
                      "conda_installable": list(conda.values()),
                      "license_open": sum(c["license_status"] == "open" for c in found),
                      "license_unknown_or_restricted": sum(c["license_status"] != "open" for c in found)}, indent=2))


if __name__ == "__main__":
    main()
