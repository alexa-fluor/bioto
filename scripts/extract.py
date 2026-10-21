#!/usr/bin/env python
"""
Extract a resolved paper into the structures the pipeline reads.

  paper.md          markdown full text            (docling)
  tables/*.csv      one per table, cross-validated (docling vs pdfplumber)
  tables/_check.json  agreement report             <- read this before trusting a table
  figures/*.png     images + caption pairing       (pymupdf + docling)
  extract.json      manifest

Design rules enforced here:
  * numbers never pass through a language model - tables land as CSV
  * two independent extractors are diffed; disagreement is flagged, not hidden
  * references are NOT parsed from the PDF (resolve.py gets them from OpenAlex)

Raw PDFs are read from cache/<key>/source/ (never handed to a model; only paper.md, tables and
figures are).

Usage:  python scripts/extract.py <cache_key>
"""
import json, sys, pathlib, argparse, warnings
warnings.filterwarnings("ignore")

ROOT = pathlib.Path(__file__).resolve().parent.parent


def log(m):
    print(f"  [extract] {m}", file=sys.stderr)


def docling_pass(pdf, outdir):
    from docling.document_converter import DocumentConverter
    log("docling converting (first run downloads layout models)")
    doc = DocumentConverter().convert(str(pdf)).document

    (outdir / "paper.md").write_text(doc.export_to_markdown(), encoding="utf-8")

    tdir = outdir / "tables"; tdir.mkdir(exist_ok=True)
    tables = []
    for i, t in enumerate(doc.tables):
        try:
            df = t.export_to_dataframe()
            p = tdir / f"table_{i:02d}.csv"
            df.to_csv(p, index=False)
            tables.append({"idx": i, "path": str(p.relative_to(outdir)),
                           "rows": int(df.shape[0]), "cols": int(df.shape[1])})
        except Exception as e:
            log(f"docling table {i} failed: {e}")

    captions = []
    for i, pic in enumerate(getattr(doc, "pictures", [])):
        cap = ""
        try:
            cap = pic.caption_text(doc) or ""
        except Exception:
            pass
        captions.append({"idx": i, "caption": cap})

    return {"tables": tables, "captions": captions,
            "n_md_chars": len((outdir / "paper.md").read_text(encoding="utf-8"))}


def pdfplumber_pass(pdf):
    """Second opinion. Cross-extractor agreement is the strongest validation signal
    available and it costs nothing - no model is involved."""
    import pdfplumber
    shapes = []
    with pdfplumber.open(str(pdf)) as d:
        for pno, page in enumerate(d.pages):
            for t in page.extract_tables() or []:
                if not t or len(t) < 2:
                    continue
                cols = max(len(r) for r in t)
                # pdfplumber reports single-column text blocks as tables. Verified
                # on a real paper: every 1-col hit was a paragraph, not a table.
                if cols < 2:
                    continue
                shapes.append({"page": pno, "rows": len(t), "cols": cols})
    return shapes


def cross_check(dl_tables, pp_shapes):
    """Compare table counts and shapes. Disagreement -> flag for human eyes."""
    rep = {"docling_n": len(dl_tables), "pdfplumber_n": len(pp_shapes),
           "count_agrees": len(dl_tables) == len(pp_shapes), "shape_mismatches": []}
    pp_sorted = sorted(pp_shapes, key=lambda s: (s["rows"], s["cols"]))
    dl_sorted = sorted(dl_tables, key=lambda s: (s["rows"], s["cols"]))
    for a, b in zip(dl_sorted, pp_sorted):
        if abs(a["cols"] - b["cols"]) > 0 or abs(a["rows"] - b["rows"]) > 1:
            rep["shape_mismatches"].append({"docling": [a["rows"], a["cols"]],
                                            "pdfplumber": [b["rows"], b["cols"]]})
    # Direction matters. docling finding FEWER tables may mean it missed real data,
    # which is the dangerous case. Finding more usually means pdfplumber under-detected.
    if rep["count_agrees"] and not rep["shape_mismatches"]:
        rep["verdict"] = "agree"
    elif len(dl_tables) < len(pp_shapes):
        rep["verdict"] = ("POSSIBLE MISSED TABLES - docling found fewer than pdfplumber. "
                          "Inspect before trusting; this is the dangerous direction")
    else:
        rep["verdict"] = ("minor - docling found more than pdfplumber "
                          "(pdfplumber under-detects borderless tables). Usually fine")
    return rep


def figures_pass(pdf, outdir):
    import pymupdf
    fdir = outdir / "figures"; fdir.mkdir(exist_ok=True)
    out, doc = [], pymupdf.open(str(pdf))
    for pno in range(len(doc)):
        for i, img in enumerate(doc[pno].get_images(full=True)):
            try:
                pix = pymupdf.Pixmap(doc, img[0])
                if pix.width < 150 or pix.height < 150:      # skip logos, rules
                    continue
                if pix.n - pix.alpha >= 4:
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                p = fdir / f"p{pno:03d}_{i}.png"
                pix.save(str(p))
                out.append({"page": pno, "path": str(p.relative_to(outdir)),
                            "w": pix.width, "h": pix.height})
            except Exception:
                continue
    doc.close()
    return out


def main(key, cache_root):
    outdir = cache_root / key
    rec_path = outdir / "record.json"
    if not rec_path.exists():
        sys.exit(f"no record.json in {outdir} - run resolve.py first")
    rec = json.loads(rec_path.read_text())
    res = rec.get("resolved")
    if not res:
        sys.exit("paper has no machine-readable full text; nothing to extract")

    src = pathlib.Path(res["path"])
    if not src.exists() and (outdir / "source" / src.name).exists():   # raw files live in source/
        src = outdir / "source" / src.name
    if src.suffix != ".pdf":
        log(f"source is {res['source']}, not a PDF - markdown/XML handled upstream")
        manifest = {"key": key, "source": res["source"], "skipped": True}
        (outdir / "extract.json").write_text(json.dumps(manifest, indent=2))
        return manifest

    dl = docling_pass(src, outdir)
    pp = pdfplumber_pass(src)
    check = cross_check(dl["tables"], pp)
    (outdir / "tables" / "_check.json").write_text(json.dumps(check, indent=2))
    figs = figures_pass(src, outdir)

    manifest = {"key": key, "source": res["source"],
                "markdown_chars": dl["n_md_chars"],
                "n_tables": len(dl["tables"]), "n_figures": len(figs),
                "n_captions": len(dl["captions"]),
                "table_check": check["verdict"],
                "tables": dl["tables"], "figures": figs,
                "captions": dl["captions"]}
    (outdir / "extract.json").write_text(json.dumps(manifest, indent=2))
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("key")
    ap.add_argument("--cache", default=str(ROOT / "cache"))
    a = ap.parse_args()
    m = main(a.key, pathlib.Path(a.cache))
    print(json.dumps({k: v for k, v in m.items()
                      if k not in ("tables", "figures", "captions")}, indent=2))
