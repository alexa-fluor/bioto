#!/usr/bin/env python
"""
Verbatim span check: does this exact text occur in the cached source?

This catches the observed failure "real paper, real DOI, fabricated quote" before
the classifier ever runs. Normalisation only undoes extraction artefacts (ligatures,
line-break hyphens, quote styles, whitespace) - it never fuzzes wording.

  python scripts/spans.py <cache_key|doi> "<span>"
"""
import json, re, sys, unicodedata
from common import CACHE, safe_key

LIGS = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl"}
PUNCT = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-",
         "—": "-", "−": "-", " ": " ", " ": " ", "­": ""}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    for a, b in {**LIGS, **PUNCT}.items():
        s = s.replace(a, b)
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", s)       # line-break hyphenation
    s = re.sub(r"[*_`]", "", s)                         # markdown emphasis from docling
    return re.sub(r"\s+", " ", s).strip().lower()


def source_texts(key):
    d = CACHE / key
    if (d / "paper.md").exists():
        yield "paper.md", (d / "paper.md").read_text(encoding="utf-8")
    for t in sorted((d / "tables").glob("*.csv")) if (d / "tables").exists() else []:
        yield f"tables/{t.name}", t.read_text(encoding="utf-8").replace(",", " ")


def find_span(key_or_doi, span):
    key = key_or_doi if (CACHE / key_or_doi).exists() else safe_key(key_or_doi)
    if not (CACHE / key / "paper.md").exists():
        return {"found": False, "reason": "not_ingested", "key": key}
    n = norm(span)
    if len(n) < 25:
        return {"found": False, "reason": "span_too_short_to_be_evidence", "key": key}
    for where, text in source_texts(key):
        nt = norm(text)
        i = nt.find(n)
        if i >= 0:
            return {"found": True, "key": key, "location": where,
                    "context": nt[max(0, i - 150): i + len(n) + 150]}
    return {"found": False, "reason": "span_not_in_source", "key": key}


if __name__ == "__main__":
    print(json.dumps(find_span(sys.argv[1], sys.argv[2]), indent=2))
