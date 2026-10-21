#!/usr/bin/env python
"""
Resolve a DOI / arXiv id to the best available machine-readable full text.

Order matters: open sources first. They are free, legal, higher quality than any
PDF extraction, and they cost the publisher nothing.

  1. arXiv            LaTeX source  -> zero extraction error
  2. bioRxiv/medRxiv  full text
  3. Europe PMC       OA full text XML
  4. Unpaywall        legal OA copy elsewhere (author MS, repository deposit)
  5. Crossref         text-mining links registered by the publisher (XML preferred over PDF),
                      plain requests: relies on the institutional network's IP-based access
  6. Wiley TDM        Wiley DOIs only (or Crossref member 311), needs WILEY_API_KEY; PDF via the
                      TDM API with the campus IP
  7. publisher        citation_pdf_url meta tag + authenticated Playwright session
  8. unavailable      -> caller must mark any claim from it as non-load-bearing

Raw downloads (PDF, tarball, XML) live in cache/<key>/source/ so nothing downstream can hand a
PDF to a model by accident; models only ever read paper.md, tables/*.csv and figures/*.png.

Usage:  python scripts/resolve.py <doi|arxiv_id> [--out cache/] [--after try_crossref]
  --after <step>  re-run only the steps AFTER <step> on an existing record (used by ingest.py when
                  a resolved source turns out to be unusable)
Prints a JSON record to stdout. Never raises on a failed source; it moves on.
"""
import json, os, re, sys, time, pathlib, argparse, urllib.parse
import requests
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "keys.env")

EMAIL = os.getenv("UNPAYWALL_EMAIL") or os.getenv("NCBI_EMAIL") or ""
NCBI_KEY = os.getenv("NCBI_API_KEY", "")
UA = f"research-pipeline/0.1 (mailto:{EMAIL})"
HEADERS = {"User-Agent": UA}
TIMEOUT = 30


def log(msg):
    print(f"  [resolve] {msg}", file=sys.stderr)


def safe_key(ident: str) -> str:
    """Filesystem-safe cache key for a DOI or arXiv id."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", ident.strip().lower())


def get(url, **kw):
    kw.setdefault("headers", HEADERS)
    kw.setdefault("timeout", TIMEOUT)
    for attempt in range(4):
        try:
            r = requests.get(url, **kw)
        except requests.RequestException as e:
            log(f"request failed: {e}")
            return None
        if r.status_code == 200:
            return r
        # rate limits and server hiccups are transient; silently returning None here
        # turned a 429 into "paper has no references" with no warning
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(float(r.headers.get("Retry-After", 2 ** (attempt + 1))))
            continue
        if r.status_code not in (404,):
            log(f"HTTP {r.status_code} from {url[:80]}")
        return None


def is_pdf(content: bytes) -> bool:
    """HTTP 200 does not mean PDF. Publishers return cookie walls and error pages."""
    return content[:5] == b"%PDF-"


# ---------------------------------------------------------------- source 1: arXiv
ARXIV_RE = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?$")


def try_arxiv(ident, outdir):
    m = ARXIV_RE.search(ident)
    if not m and "arxiv" not in ident.lower():
        return None
    aid = m.group(1) if m else None
    if not aid:
        return None
    log(f"trying arXiv e-print {aid}")
    r = get(f"https://arxiv.org/e-print/{aid}")
    if not r or len(r.content) < 1000:
        return None
    p = outdir / "source.tar.gz"
    p.write_bytes(r.content)
    return {"source": "arxiv_latex", "path": str(p), "quality": "best"}


# -------------------------------------------------------------- source 2: bioRxiv
def try_biorxiv(doi, outdir):
    if not doi or "/" not in doi:
        return None
    log("trying bioRxiv/medRxiv")
    for server in ("biorxiv", "medrxiv"):
        r = get(f"https://api.biorxiv.org/details/{server}/{doi}")
        if not r:
            continue
        try:
            coll = r.json().get("collection") or []
        except ValueError:
            continue
        if not coll:
            continue
        pdf = get(f"https://www.{server}.org/content/{doi}v{coll[-1].get('version','1')}.full.pdf")
        if pdf and is_pdf(pdf.content):
            p = outdir / "paper.pdf"
            p.write_bytes(pdf.content)
            return {"source": f"{server}_pdf", "path": str(p), "quality": "good"}
    return None


# ----------------------------------------------------------- source 3: Europe PMC
def try_europepmc(doi, outdir):
    if not doi:
        return None
    log("trying Europe PMC open access")
    r = get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": f'DOI:"{doi}"', "format": "json", "resultType": "core"})
    if not r:
        return None
    try:
        hits = r.json().get("resultList", {}).get("result", [])
    except ValueError:
        return None
    if not hits:
        return None
    h = hits[0]
    if h.get("isOpenAccess") != "Y" or not h.get("pmcid"):
        return None
    full = get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{h['pmcid']}/fullTextXML")
    if not full or len(full.content) < 2000:
        return None
    p = outdir / "fulltext.xml"
    p.write_bytes(full.content)
    return {"source": "europepmc_xml", "path": str(p), "quality": "good",
            "pmcid": h["pmcid"]}


# ------------------------------------------------------------ source 4: Unpaywall
def try_unpaywall(doi, outdir):
    if not doi or not EMAIL:
        return None
    log("trying Unpaywall")
    r = get(f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi)}",
            params={"email": EMAIL})
    if not r:
        return None
    try:
        loc = r.json().get("best_oa_location") or {}
    except ValueError:
        return None
    url = loc.get("url_for_pdf")
    if not url:
        return None
    pdf = get(url)
    if pdf and is_pdf(pdf.content):
        p = outdir / "paper.pdf"
        p.write_bytes(pdf.content)
        return {"source": "unpaywall", "path": str(p), "quality": "good",
                "host": loc.get("host_type")}
    return None


# ------------------------------------------------------------ source 5: Crossref
_CROSSREF_MEMBER = {}       # doi -> Crossref member id, filled by try_crossref for later steps


def try_crossref(doi, outdir):
    """Publisher-registered text-mining links. Tried text-mining first, then unspecified
    (similarity-checking is for plagiarism tools, not us); within each, XML before PDF."""
    if not doi or not EMAIL:
        return None
    log("trying Crossref text-mining links")
    r = get(f"https://api.crossref.org/works/{urllib.parse.quote(doi)}", params={"mailto": EMAIL})
    if not r:
        return None
    try:
        msg = r.json().get("message", {})
        links = msg.get("link") or []
        _CROSSREF_MEMBER[doi] = str(msg.get("member") or "")
    except ValueError:
        return None
    app_rank = {"text-mining": 0, "unspecified": 1}
    links = [l for l in links if l.get("URL") and l.get("intended-application", "unspecified") in app_rank]
    xml_types = ("xml",)
    links.sort(key=lambda l: (app_rank[l.get("intended-application", "unspecified")],
                              0 if any(t in l.get("content-type", "") for t in xml_types) else 1))
    for l in links:
        resp = get(l["URL"])
        if not resp:
            continue
        body = resp.content
        if is_pdf(body):
            p = outdir / "paper.pdf"
            p.write_bytes(body)
            return {"source": "crossref_pdf", "path": str(p), "quality": "ok", "url": l["URL"]}
        head = body[:500].lstrip().lower()
        if len(body) > 2000 and head.startswith(b"<") and b"<html" not in body[:2000].lower() and b"<!doctype html" not in head:
            p = outdir / "fulltext_crossref.xml"
            p.write_bytes(body)
            return {"source": "crossref_xml", "path": str(p), "quality": "ok", "url": l["URL"]}
    return None


# ------------------------------------------------- source 6: Wiley TDM API
WILEY_PREFIXES = ("10.1002/", "10.1111/", "10.1113/", "10.1046/", "10.1034/")


def try_wiley_tdm(doi, outdir):
    """Wiley text-and-data-mining API. Only for Wiley DOIs; skipped silently without a key."""
    key = os.getenv("WILEY_API_KEY")
    if not doi or not key:
        return None
    if not (doi.lower().startswith(WILEY_PREFIXES) or _CROSSREF_MEMBER.get(doi) == "311"):
        return None
    log("trying Wiley TDM API")
    r = get(f"https://api.wiley.com/onlinelibrary/tdm/v1/articles/{urllib.parse.quote(doi, safe='')}",
            headers={**HEADERS, "Wiley-TDM-Client-Token": key}, allow_redirects=True)
    time.sleep(1)                               # Wiley asks TDM clients to keep a modest rate
    if r and is_pdf(r.content):
        p = outdir / "paper.pdf"
        p.write_bytes(r.content)
        return {"source": "wiley_tdm", "path": str(p), "quality": "good"}
    return None


# ------------------------------------------- source 7: publisher citation_pdf_url
def try_publisher_meta(doi, outdir):
    """The citation_pdf_url meta tag works on a surprising number of publisher pages.
    Tried before Playwright because it needs no browser and no session."""
    if not doi:
        return None
    log("trying publisher citation_pdf_url")
    r = get(f"https://doi.org/{doi}", allow_redirects=True)
    if not r:
        return None
    m = re.search(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)',
                  r.text, re.I)
    if not m:
        return None
    pdf = get(m.group(1))
    if pdf and is_pdf(pdf.content):
        p = outdir / "paper.pdf"
        p.write_bytes(pdf.content)
        return {"source": "publisher_meta", "path": str(p), "quality": "ok"}
    return None


# ------------------------------------- source 8: authenticated Playwright session
BROWSER_PROFILE = pathlib.Path(os.getenv(
    "PIPELINE_BROWSER_PROFILE",
    pathlib.Path.home() / ".config" / "research-pipeline" / "browser-profile"))


def try_playwright(doi, outdir):
    """Reuses the profile scripts/login.py created. Without a login, skipped."""
    if not doi or not BROWSER_PROFILE.exists():
        return None
    log("trying publisher via authenticated browser session")
    from playwright.sync_api import sync_playwright
    prefix = os.getenv("INSTITUTION_PROXY_PREFIX", "")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(BROWSER_PROFILE), headless=os.getenv("PIPELINE_HEADED") != "1")
        try:
            page = ctx.new_page()
            page.goto(prefix + f"https://doi.org/{doi}", wait_until="domcontentloaded",
                      timeout=45000)
            page.wait_for_timeout(2500)
            html = page.content()
            cands = re.findall(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']'
                               r'([^"\']+)', html, re.I)
            # fallback: anchors that look like a PDF link, same host first
            cands += [urllib.parse.urljoin(page.url, h) for h in
                      re.findall(r'href=["\']([^"\']*(?:/pdf|\.pdf)[^"\']*)["\']', html, re.I)][:5]
            for url in cands:
                r = ctx.request.get(url, timeout=60000)
                if r.ok and is_pdf(r.body()):
                    pth = outdir / "paper.pdf"
                    pth.write_bytes(r.body())
                    return {"source": "publisher_session", "path": str(pth), "quality": "ok"}
        finally:
            ctx.close()
    return None


# ------------------------------------------------- metadata + structured refs
def fetch_openalex(doi):
    """References come from here, NOT parsed out of the PDF: structured, no OCR
    damage, and each one carries its own DOI for the next ingestion hop."""
    if not doi:
        return {}
    r = get(f"https://api.openalex.org/works/doi:{urllib.parse.quote(doi)}",
            params={"mailto": EMAIL} if EMAIL else None)
    if not r:
        return {}
    try:
        w = r.json()
    except ValueError:
        return {}
    return {
        "title": w.get("title"),
        "year": w.get("publication_year"),
        "publication_date": w.get("publication_date"),
        # BOTH levels need the `or {}` form: OpenAlex returns primary_location.source as an
        # explicit null for some records (arXiv preprints among them), and `.get("source", {})`
        # returns that null rather than the default, so a plain .get chain raises.
        "venue": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
        "is_oa": (w.get("open_access") or {}).get("is_oa"),
        "cited_by_count": w.get("cited_by_count"),
        "referenced_works": w.get("referenced_works", []),
        "concepts": [c.get("display_name") for c in (w.get("concepts") or [])[:8]],
    }


def openalex_ids_to_dois(ids, limit=60):
    """Turn OpenAlex work IDs into DOIs, batched, so references can be ingested."""
    out = []
    ids = [i.rsplit("/", 1)[-1] for i in ids[:limit]]
    for i in range(0, len(ids), 50):
        batch = "|".join(ids[i:i + 50])
        r = get("https://api.openalex.org/works",
                params={"filter": f"openalex_id:{batch}", "per-page": 50,
                        "select": "id,doi,title", "mailto": EMAIL})
        if not r:
            continue
        try:
            for w in r.json().get("results", []):
                if w.get("doi"):
                    out.append({"doi": w["doi"].replace("https://doi.org/", ""),
                                "title": w.get("title")})
        except ValueError:
            pass
        time.sleep(0.2)
    return out


def add_metadata(rec):
    """arXiv ids have no DOI in the record, but arXiv registers 10.48550/arXiv.<id>."""
    doi = rec.get("doi")
    if not doi:
        m = ARXIV_RE.search(rec["id"])
        doi = f"10.48550/arXiv.{m.group(1)}" if m else None
    rec["metadata"] = fetch_openalex(doi) if doi else {}
    refs = rec["metadata"].pop("referenced_works", [])
    rec["references"] = openalex_ids_to_dois(refs) if refs else []


# ------------------------------------------------------------------------ main
STEPS = (("try_arxiv", None), ("try_biorxiv", "doi"), ("try_europepmc", "doi"),
         ("try_unpaywall", "doi"), ("try_crossref", "doi"), ("try_wiley_tdm", "doi"),
         ("try_publisher_meta", "doi"),
         ("try_playwright", "doi"))


def run_steps(rec, outdir, after=None):
    """Try sources in order (optionally only those after step `after`); first hit wins."""
    names = [n for n, _ in STEPS]
    src = outdir / "source"
    src.mkdir(exist_ok=True)
    for name, kind in STEPS[names.index(after) + 1 if after else 0:]:
        arg = rec["id"] if kind is None else rec["doi"]
        if arg is None:
            continue
        try:
            got = globals()[name](arg, src)
        except Exception as e:                  # a dead source must not kill the run
            log(f"{name} errored: {e}")
            got = None
        rec["attempts"].append({"source": name, "hit": bool(got)})
        if got:
            rec["resolved"] = got
            return


def resolve(ident, cache_root):
    key = safe_key(ident)
    outdir = cache_root / key
    rec_path = outdir / "record.json"

    if rec_path.exists():                       # idempotent: cache hit
        rec = json.loads(rec_path.read_text())
        if not (rec.get("metadata") or {}).get("title"):   # earlier fetch failed transiently
            add_metadata(rec)
            rec_path.write_text(json.dumps({k: v for k, v in rec.items() if k != "cache_hit"}, indent=2))
        rec["cache_hit"] = True
        return rec

    outdir.mkdir(parents=True, exist_ok=True)
    doi = ident if "/" in ident else None

    rec = {"id": ident, "doi": doi, "key": key, "cache_hit": False,
           "resolved": None, "attempts": []}

    run_steps(rec, outdir)

    # Metadata is a bonus, the full text is the point. A bad response shape from OpenAlex must
    # not discard a download that already succeeded - without this, the next run finds a cache
    # directory with no record.json and fetches the whole paper again.
    try:
        add_metadata(rec)
    except Exception as e:
        log(f"metadata lookup failed ({e}); keeping the resolved full text")
        rec.setdefault("metadata", {})
        rec.setdefault("references", [])
        rec["metadata_error"] = str(e)[:200]

    if not rec["resolved"]:
        rec["note"] = ("no machine-readable full text; any claim citing this paper "
                       "CANNOT be load-bearing")

    rec_path.write_text(json.dumps(rec, indent=2))
    return rec


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("ident", help="DOI or arXiv id")
    ap.add_argument("--out", default=str(ROOT / "cache"))
    ap.add_argument("--after")
    a = ap.parse_args()
    if a.after:
        d = pathlib.Path(a.out) / safe_key(a.ident)
        rec = json.loads((d / "record.json").read_text())
        rec["resolved"] = None
        run_steps(rec, d, a.after)
        (d / "record.json").write_text(json.dumps(rec, indent=2))
        sys.exit(0)
    out = resolve(a.ident, pathlib.Path(a.out))
    print(json.dumps({k: v for k, v in out.items() if k != "references"} |
                     {"n_references": len(out.get("references", []))}, indent=2))
