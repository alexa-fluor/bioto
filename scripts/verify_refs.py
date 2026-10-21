#!/usr/bin/env python
"""
Reference verification (ScientistTwo CoE audit I3) for a report's bibliography.

  python scripts/verify_refs.py reports/report_v1.md

Every DOI / arXiv id in the report must (1) resolve in OpenAlex or Crossref, and
(2) carry a title in the report that matches the resolved title. A reference that
resolves to a different paper is the "real DOI, wrong paper" hallucination.
Exit 1 if any reference fails. Claims citing these papers are checked separately by verify.py.
"""
import difflib, json, re, sys, urllib.parse
import requests
from common import logger

log = logger("refs")
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>\])]+)", re.I)
ARX = re.compile(r"arXiv[:\s]*(\d{4}\.\d{4,5})", re.I)


def resolve(doi):
    for url in (f"https://api.openalex.org/works/doi:{urllib.parse.quote(doi)}",
                f"https://api.crossref.org/works/{urllib.parse.quote(doi)}"):
        try:
            r = requests.get(url, timeout=20)
            if r.ok:
                j = r.json()
                return j.get("title") or (j.get("message", {}).get("title") or [None])[0]
        except requests.RequestException:
            pass
    return None


def main(path):
    text = open(path).read()
    ids = {d.rstrip(".,;") for d in DOI.findall(text)} | {f"10.48550/arXiv.{a}" for a in ARX.findall(text)}
    rows = []
    for d in sorted(ids):
        title = resolve(d)
        line = next((l for l in text.splitlines() if d.lower() in l.lower() or d.split("arXiv.")[-1] in l), "")
        sim = difflib.SequenceMatcher(None, (title or "").lower(), line.lower()).find_longest_match(
            0, len(title or ""), 0, len(line)).size / max(len(title or "x"), 1)
        rows.append({"id": d, "resolves": bool(title), "resolved_title": title,
                     "title_in_report_matches": sim > 0.6,
                     "ok": bool(title) and sim > 0.6})
    bad = [r for r in rows if not r["ok"]]
    print(json.dumps({"n_refs": len(rows), "failed": bad}, indent=2))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1])
