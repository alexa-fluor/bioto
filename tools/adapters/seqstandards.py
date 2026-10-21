#!/usr/bin/env python
"""
Sequence-standard I/O: GenBank, EMBL, FASTA, SwissProt, GFF-adjacent annotation records.
Registered tool `seq_standards` (PIPELINE.md 5b). Biopython does the parsing; this adapter
gives it the registry's contract so an idea can ask for annotated sequence in a standard
format without anything upstream knowing which format that was.

  python tools/adapters/seqstandards.py read    --in rec.gb  [--format genbank] --out dir/
  python tools/adapters/seqstandards.py convert --in rec.gb  --to fasta --out dir/
  python tools/adapters/seqstandards.py fetch   --acc NC_000913.3 --db nucleotide --out dir/
  python tools/adapters/seqstandards.py --validate

`read`    -> dir/<id>.json   records, each with id, name, description, length, molecule type,
                             topology, organism, and every annotated feature with its exact
                             location and qualifiers. CDS features carry their translation.
`convert` -> dir/<id>.<ext>  same records in the requested standard format.
`fetch`   -> NCBI Entrez by accession (needs NCBI_EMAIL; NCBI_API_KEY raises the rate limit).
             This is the GenBank arm of the dynamic action space: an idea that needs an
             annotated reference sequence gets it here instead of a hand-made parser.

Formats are whatever Biopython's SeqIO supports; the common synthetic-biology ones are
genbank, embl, fasta, fasta-2line, tab, swiss, imgt. `--format` is only needed for `read`
when the extension is ambiguous.

Why a known-answer fixture and not a shape check: a silently mis-parsed feature coordinate
is the same failure class as a mis-extracted table - it corrupts everything downstream and
reports no error. `--validate` parses a 12-nt GenBank record whose single CDS must come back
at 1..12 on the + strand translating to MKG, a fact anyone can verify against the codon table.
"""
import argparse, json, os, pathlib, sys

EXT = {"genbank": "gb", "embl": "embl", "fasta": "fasta", "fasta-2line": "fasta",
       "swiss": "dat", "imgt": "imgt", "tab": "tsv"}
FIXTURE = pathlib.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "seqstandards" / "mkg.gb"


def _seqio():
    try:
        from Bio import SeqIO
        return SeqIO
    except ImportError:
        sys.exit("biopython is required: pip install biopython (it is a core dependency, "
                 "so ./install.sh covers it)")


def guess_format(path, given=None):
    if given:
        return given
    s = pathlib.Path(path).suffix.lower().lstrip(".")
    return {"gb": "genbank", "gbk": "genbank", "genbank": "genbank", "embl": "embl",
            "fa": "fasta", "fasta": "fasta", "fna": "fasta", "faa": "fasta",
            "dat": "swiss"}.get(s, "fasta")


def describe(rec):
    """One record -> plain JSON. Locations are kept as the standard's own 1-based inclusive
    coordinates so they can be compared with the source file by eye."""
    feats = []
    for f in rec.features:
        q = {k: (v[0] if isinstance(v, list) and len(v) == 1 else v) for k, v in f.qualifiers.items()}
        feats.append({"type": f.type,
                      "start": int(f.location.start) + 1,        # BioPython is 0-based half-open
                      "end": int(f.location.end),
                      "strand": {1: "+", -1: "-", None: "."}.get(f.location.strand, "."),
                      "location": str(f.location),
                      "qualifiers": q})
    ann = rec.annotations or {}
    return {"id": rec.id, "name": rec.name, "description": rec.description,
            "length": len(rec.seq), "molecule_type": ann.get("molecule_type"),
            "topology": ann.get("topology"), "organism": ann.get("organism"),
            "accessions": ann.get("accessions"), "keywords": ann.get("keywords"),
            "n_features": len(feats), "features": feats,
            "sequence": str(rec.seq)}


def cmd_read(a):
    SeqIO = _seqio()
    fmt = guess_format(a.infile, a.format)
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    recs = [describe(r) for r in SeqIO.parse(a.infile, fmt)]
    if not recs:
        sys.exit(f"no records parsed from {a.infile} as {fmt!r}")
    stem = pathlib.Path(a.infile).stem
    p = out / f"{stem}.json"
    p.write_text(json.dumps({"source": a.infile, "format": fmt, "n_records": len(recs),
                             "records": recs}, indent=2))
    print(json.dumps({"out": str(p), "format": fmt, "n_records": len(recs),
                      "ids": [r["id"] for r in recs[:20]]}))


def cmd_convert(a):
    SeqIO = _seqio()
    src = guess_format(a.infile, a.format)
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    recs = list(SeqIO.parse(a.infile, src))
    if not recs:
        sys.exit(f"no records parsed from {a.infile} as {src!r}")
    # GenBank/EMBL writers need molecule_type; a FASTA source has none to give.
    if a.to in ("genbank", "embl"):
        for r in recs:
            r.annotations.setdefault("molecule_type", a.molecule_type)
    p = pathlib.Path(a.out) / f"{pathlib.Path(a.infile).stem}.{EXT.get(a.to, a.to)}"
    n = SeqIO.write(recs, p, a.to)
    print(json.dumps({"out": str(p), "from": src, "to": a.to, "n_records": n}))


def cmd_fetch(a):
    SeqIO = _seqio()
    from Bio import Entrez
    email = os.getenv("NCBI_EMAIL") or os.getenv("UNPAYWALL_EMAIL")
    if not email:
        sys.exit("NCBI requires an email: set NCBI_EMAIL in .env (see .env.example)")
    Entrez.email = email
    if os.getenv("NCBI_API_KEY"):
        Entrez.api_key = os.getenv("NCBI_API_KEY")
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    p = out / f"{a.acc}.gb"
    with Entrez.efetch(db=a.db, id=a.acc, rettype="gb", retmode="text") as h:
        p.write_text(h.read())
    recs = [describe(r) for r in SeqIO.parse(p, "genbank")]
    if not recs:
        sys.exit(f"NCBI returned no parseable GenBank for {a.acc!r} in db {a.db!r}")
    (out / f"{a.acc}.json").write_text(json.dumps({"source": f"ncbi:{a.db}:{a.acc}",
                                                   "records": recs}, indent=2))
    print(json.dumps({"out": str(p), "json": str(out / f"{a.acc}.json"),
                      "id": recs[0]["id"], "length": recs[0]["length"],
                      "n_features": recs[0]["n_features"]}))


def validate():
    """Known answer, verifiable against the codon table: ATG AAA GGT TAA -> MKG, CDS 1..12 (+).
    Also round-trips through FASTA and back to prove no base is lost or reordered."""
    import tempfile
    SeqIO = _seqio()
    if not FIXTURE.exists():
        print(json.dumps({"pass": False, "error": f"missing fixture {FIXTURE}"}))
        sys.exit(1)
    recs = list(SeqIO.parse(FIXTURE, "genbank"))
    got = describe(recs[0]) if recs else {}
    cds = [f for f in got.get("features", []) if f["type"] == "CDS"]
    checks = {
        "one_record": len(recs) == 1,
        "length_12": got.get("length") == 12,
        "sequence": got.get("sequence", "").upper() == "ATGAAAGGTTAA",
        "one_cds": len(cds) == 1,
        "cds_span_1_12": bool(cds) and (cds[0]["start"], cds[0]["end"]) == (1, 12),
        "cds_plus_strand": bool(cds) and cds[0]["strand"] == "+",
        "translation_MKG": bool(cds) and cds[0]["qualifiers"].get("translation") == "MKG",
        "organism": got.get("organism") == "synthetic construct",
    }
    with tempfile.TemporaryDirectory() as d:
        fa = pathlib.Path(d) / "rt.fasta"
        SeqIO.write(recs, fa, "fasta")
        back = list(SeqIO.parse(fa, "fasta"))
        checks["fasta_roundtrip"] = (len(back) == 1
                                     and str(back[0].seq).upper() == "ATGAAAGGTTAA")
    ok = all(checks.values())
    print(json.dumps({"checks": checks, "pass": ok,
                      "expect": "12 nt, CDS 1..12 (+), translation MKG, FASTA round-trip lossless"}))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--validate", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("read"); r.add_argument("--in", dest="infile", required=True)
    r.add_argument("--format"); r.add_argument("--out", required=True)
    c = sub.add_parser("convert"); c.add_argument("--in", dest="infile", required=True)
    c.add_argument("--format"); c.add_argument("--to", required=True, choices=sorted(EXT))
    c.add_argument("--out", required=True)
    c.add_argument("--molecule-type", default="DNA",
                   help="used only when writing genbank/embl from a format that carries none")
    f = sub.add_parser("fetch"); f.add_argument("--acc", required=True)
    f.add_argument("--db", default="nucleotide"); f.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.validate:
        validate(); return
    if not a.cmd:
        ap.error("one of --validate, read, convert, fetch is required")
    {"read": cmd_read, "convert": cmd_convert, "fetch": cmd_fetch}[a.cmd](a)


if __name__ == "__main__":
    main()
