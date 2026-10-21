#!/usr/bin/env python
"""
Ingestion service (PIPELINE.md 5). Called on demand; never a batch phase.

  python scripts/ingest.py <doi|arxiv_id> [...]     resolve -> extract -> cache/{key}/
  python scripts/ingest.py --refs <doi> [--limit 30] the paper AND its references (seed warm start)

Every source ends as the same layout, so downstream code never branches on origin:
  cache/{key}/paper.md   tables/*.csv   tables/_check.json   figures/   extract.json
Raw downloads (paper.pdf, source.tar.gz, fulltext*.xml) live in cache/{key}/source/ and are never
given to a model: models read only paper.md, tables/*.csv and figures/*.png.
  python scripts/ingest.py --migrate-sources        one-off: move raw files of old cache entries
                                                    into source/ and fix record.json paths

  PDF          -> extract.py (docling + pdfplumber cross-check + pymupdf figures)
  arXiv LaTeX  -> main .tex flattened to markdown, tabulars parsed to CSV
  Crossref XML -> JATS if the root is <article>, else logged and the next source is tried
  Crossref PDF -> extract.py
  Wiley TDM PDF -> extract.py
  Europe PMC   -> JATS XML: sections, captions, <table> -> CSV (publisher-typeset numbers)

Under env PIPELINE_CUTOFF=YYYY-MM-DD (retrospective tests) a paper published after the cutoff - or
with no known date - is refused, even if cached (logged as fetch failure "after cutoff").
Idempotent: a cached paper.md is a cache hit. Records the key in STATE.json "ingested".
Papers that cannot be fetched or parsed are appended to logs/fetch_failures.jsonl (informational).
"""
import argparse, gzip, io, json, pathlib, re, subprocess, sys, tarfile
from common import ROOT, CACHE, logger, safe_key, locked_state, append_log, log_failure, blocked_by_cutoff, cutoff

log = logger("ingest")
PY = sys.executable


# ------------------------------------------------------------------- LaTeX path
def latex_to_md(tex: str) -> str:
    tex = re.sub(r"(?<!\\)%.*", "", tex)
    m = re.search(r"\\begin\{document\}(.*)\\end\{document\}", tex, re.S)
    body = m.group(1) if m else tex
    for lvl, cmd in ((2, "section"), (3, "subsection"), (4, "subsubsection")):
        body = re.sub(rf"\\{cmd}\*?\{{([^}}]*)\}}", lambda x: "\n" + "#" * lvl + " " + x.group(1) + "\n", body)
    body = re.sub(r"\\(cite[pt]?|citep|citet|label|ref|eqref|autoref)\{[^}]*\}", "", body)
    body = re.sub(r"\\(textbf|textit|emph|texttt)\{([^}]*)\}", r"\2", body)
    body = re.sub(r"\\begin\{abstract\}", "\n## Abstract\n", body)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip() + "\n"


def flatten_inputs(text, files, depth=0):
    if depth > 5:
        return text
    def sub(m):
        name = m.group(1)
        for cand in (name, name + ".tex"):
            for k, v in files.items():
                if k.endswith(cand):
                    return flatten_inputs(v, files, depth + 1)
        return ""
    return re.sub(r"\\(?:input|include)\{([^}]+)\}", sub, text)


def tabular_to_rows(tab: str):
    tab = re.sub(r"\\(hline|toprule|midrule|bottomrule|cline\{[^}]*\}|cmidrule(\([^)]*\))?\{[^}]*\})", "", tab)
    rows = []
    for line in re.split(r"\\\\", tab):
        line = line.strip()
        if not line:
            continue
        cells = [re.sub(r"\\multicolumn\{\d+\}\{[^}]*\}\{([^}]*)\}", r"\1", c).strip()
                 for c in re.split(r"(?<!\\)&", line)]
        cells = [re.sub(r"[{}$]|\\(textbf|mathbf|underline|bf)", "", c).strip() for c in cells]
        rows.append(cells)
    return rows


def ingest_latex(path, outdir):
    raw = path.read_bytes()
    files = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
            for mbr in tf.getmembers():
                if mbr.isfile() and mbr.name.endswith(".tex"):
                    files[mbr.name] = tf.extractfile(mbr).read().decode("utf-8", "replace")
    except tarfile.TarError:
        data = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
        if data[:5] == b"%PDF-":
            (outdir / "source" / "paper.pdf").write_bytes(data)
            return "pdf"
        files["main.tex"] = data.decode("utf-8", "replace")
    main = next((v for v in files.values() if "\\documentclass" in v), None)
    if not main:
        raise RuntimeError("no \\documentclass in arXiv source")
    tex = flatten_inputs(main, files)
    (outdir / "paper.md").write_text(latex_to_md(tex), encoding="utf-8")

    import csv
    tdir = outdir / "tables"; tdir.mkdir(exist_ok=True)
    tables = []
    for i, t in enumerate(re.findall(r"\\begin\{tabular\*?\}(?:\{[^}]*\})+(.*?)\\end\{tabular\*?\}", tex, re.S)):
        rows = tabular_to_rows(t)
        if len(rows) < 2:
            continue
        p = tdir / f"table_{i:02d}.csv"
        with open(p, "w", newline="") as f:
            csv.writer(f).writerows(rows)
        ragged = len({len(r) for r in rows}) > 1
        tables.append({"idx": i, "path": str(p.relative_to(outdir)), "rows": len(rows),
                       "cols": max(map(len, rows)), "ragged": ragged})
    (tdir / "_check.json").write_text(json.dumps({
        "verdict": "latex_source - numbers are the authors' own; ragged rows usually mean "
                   "multicolumn/multirow, check those tables",
        "ragged_tables": [t["idx"] for t in tables if t["ragged"]]}, indent=2))
    caps = re.findall(r"\\caption\{((?:[^{}]|\{[^{}]*\})*)\}", tex)
    return {"tables": tables, "captions": [{"idx": i, "caption": c} for i, c in enumerate(caps)]}


# --------------------------------------------------------------- JATS XML path
def ingest_jats(path, outdir):
    from lxml import etree
    import pandas as pd
    root = etree.parse(str(path)).getroot()
    txt = lambda el: re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""
    out = []
    title = root.find(".//article-title")
    out.append(f"# {txt(title)}\n")
    ab = root.find(".//abstract")
    if ab is not None:
        out.append("## Abstract\n\n" + txt(ab) + "\n")

    def walk(sec, lvl):
        t = sec.find("title")
        if t is not None:
            out.append("#" * min(lvl, 6) + " " + txt(t) + "\n")
        for ch in sec:
            if ch.tag == "p":
                out.append(txt(ch) + "\n")
            elif ch.tag == "sec":
                walk(ch, lvl + 1)
    body = root.find(".//body")
    for sec in (body if body is not None else []):
        if sec.tag == "sec":
            walk(sec, 2)
        elif sec.tag == "p":
            out.append(txt(sec) + "\n")

    tdir = outdir / "tables"; tdir.mkdir(exist_ok=True)
    tables, caps = [], []
    for i, tw in enumerate(root.iter("table-wrap")):
        cap = txt(tw.find("caption"))
        caps.append({"idx": i, "caption": f"{txt(tw.find('label'))} {cap}".strip()})
        tb = tw.find(".//table")
        if tb is None:
            continue
        try:
            df = pd.read_html(io.StringIO(etree.tostring(tb, encoding="unicode")))[0]
            p = tdir / f"table_{i:02d}.csv"
            df.to_csv(p, index=False)
            tables.append({"idx": i, "path": str(p.relative_to(outdir)),
                           "rows": int(df.shape[0]), "cols": int(df.shape[1])})
        except Exception as e:
            log(f"table {i} unparsed: {e}")
    for i, fg in enumerate(root.iter("fig")):
        caps.append({"idx": f"fig{i}", "caption": f"{txt(fg.find('label'))} {txt(fg.find('caption'))}".strip()})
        out.append(f"\n> **{txt(fg.find('label'))}** {txt(fg.find('caption'))}\n")
    (outdir / "paper.md").write_text("\n".join(out), encoding="utf-8")
    (tdir / "_check.json").write_text(json.dumps({
        "verdict": "jats_xml - tables come from publisher markup, no extraction step"}, indent=2))
    return {"tables": tables, "captions": caps}


# ------------------------------------------------------------------------- main
def xml_root_tag(path):
    from lxml import etree
    try:
        return etree.QName(etree.parse(str(path)).getroot()).localname
    except Exception as e:
        return f"unparseable ({str(e)[:80]})"


RAW = ("paper.pdf", "source.tar.gz", "fulltext.xml", "fulltext_crossref.xml")


def migrate_sources():
    """One-off: move raw downloads of every cache entry into source/ and rewrite record.json paths."""
    moved = entries = 0
    for rp in sorted(CACHE.glob("*/record.json")):
        d = rp.parent
        rec = json.loads(rp.read_text())
        (d / "source").mkdir(exist_ok=True)
        for name in RAW:
            if (d / name).exists():
                (d / name).rename(d / "source" / name)
                moved += 1
        res = rec.get("resolved")
        if res and res.get("path"):
            res["path"] = str(d / "source" / pathlib.Path(res["path"]).name)
            rp.write_text(json.dumps(rec, indent=2))
        entries += 1
        log(f"{d.name}: ok, paper.md {'present' if (d / 'paper.md').exists() else 'MISSING'}")
    print(json.dumps({"entries": entries, "files_moved": moved}))


def ingest_one(ident):
    key = safe_key(ident)
    outdir = CACHE / key
    if cutoff() and (outdir / "paper.md").exists():          # cached: refuse before any cache hit
        why = blocked_by_cutoff(key)
        if why:
            log_failure("fetch", id=ident, error="after cutoff", detail=why)
            return {"key": key, "ok": False, "error": "after cutoff: " + why}
    if (outdir / "paper.md").exists() and (outdir / "extract.json").exists():
        return {"key": key, "cache_hit": True}

    r = subprocess.run([PY, str(ROOT / "scripts" / "resolve.py"), ident],
                       capture_output=True, text=True)
    if r.returncode != 0:
        log_failure("fetch", id=ident, error="resolve.py crashed: " + r.stderr[-300:])
        return {"key": key, "ok": False, "error": r.stderr[-500:]}
    rec = json.loads((outdir / "record.json").read_text())
    why = blocked_by_cutoff(key)
    if why:                                                  # resolved but not extracted or used
        log_failure("fetch", id=ident, title=(rec.get("metadata") or {}).get("title"),
                    error="after cutoff", detail=why)
        return {"key": key, "ok": False, "error": "after cutoff: " + why}
    res = rec.get("resolved")
    if not res:
        log_failure("fetch", id=ident, title=(rec.get("metadata") or {}).get("title"),
                    attempts=[a["source"] for a in rec.get("attempts", [])],
                    error="no full text from any source")
        return {"key": key, "ok": False, "load_bearing": False,
                "error": "unavailable from every source"}

    src = res["source"]
    if src == "crossref_xml":
        root = xml_root_tag(pathlib.Path(res["path"]))
        if root != "article":
            log_failure("fetch", id=ident, source=src, error=f"unsupported crossref xml: {root}")
            subprocess.run([PY, str(ROOT / "scripts" / "resolve.py"), ident, "--after", "try_crossref"],
                           capture_output=True, text=True)
            rec = json.loads((outdir / "record.json").read_text())
            res = rec.get("resolved")
            if not res:
                log_failure("fetch", id=ident, title=(rec.get("metadata") or {}).get("title"),
                            attempts=[a["source"] for a in rec.get("attempts", [])],
                            error="no full text from any source")
                return {"key": key, "ok": False, "load_bearing": False,
                        "error": "unavailable from every source"}
            src = res["source"]
    try:
        if src == "arxiv_latex":
            m = ingest_latex(pathlib.Path(res["path"]), outdir)
            if m == "pdf":
                res.update(source="arxiv_pdf", path=str(outdir / "source" / "paper.pdf"))
                (outdir / "record.json").write_text(json.dumps(rec, indent=2))
                src = "arxiv_pdf"
        elif src == "europepmc_xml":
            m = ingest_jats(pathlib.Path(res["path"]), outdir)
        elif src == "crossref_xml":
            m = ingest_jats(pathlib.Path(res["path"]), outdir)
        if src.endswith("pdf") or src in ("unpaywall", "wiley_tdm", "publisher_meta", "publisher_session"):
            r = subprocess.run([PY, str(ROOT / "scripts" / "extract.py"), key],
                               capture_output=True, text=True)
            if r.returncode != 0:
                return {"key": key, "ok": False, "error": r.stderr[-500:]}
        else:
            manifest = {"key": key, "source": src, "n_tables": len(m["tables"]),
                        "tables": m["tables"], "captions": m["captions"], "figures": [],
                        "markdown_chars": len((outdir / "paper.md").read_text())}
            (outdir / "extract.json").write_text(json.dumps(manifest, indent=2))
    except Exception as e:
        log_failure("fetch", id=ident, source=src, error=f"extraction failed: {e}"[:300])
        return {"key": key, "ok": False, "error": f"{src}: {e}"}

    with locked_state() as s:
        if key not in s["ingested"]:
            s["ingested"].append(key)
            append_log(s, f"ingested {ident} via {src}", "ingest")
    return {"key": key, "ok": True, "source": src, "title": rec["metadata"].get("title")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--refs", help="ingest this paper and its OpenAlex references")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--migrate-sources", action="store_true")
    a = ap.parse_args()
    if a.migrate_sources:
        return migrate_sources()
    ids = list(a.ids)
    if a.refs:
        ids.append(a.refs)
    results = []
    for i in ids:
        results.append(ingest_one(i))
        log(json.dumps(results[-1]))
    if a.refs:
        rec = json.loads((CACHE / safe_key(a.refs) / "record.json").read_text())
        for ref in rec.get("references", [])[:a.limit]:
            results.append(ingest_one(ref["doi"]))
            log(json.dumps(results[-1]))
    ok = sum(1 for r in results if r.get("ok") or r.get("cache_hit"))
    print(json.dumps({"requested": len(results), "available": ok,
                      "unavailable": [r["key"] for r in results
                                      if not (r.get("ok") or r.get("cache_hit"))]}, indent=2))


if __name__ == "__main__":
    main()
