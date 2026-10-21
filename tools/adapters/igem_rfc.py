#!/usr/bin/env python
"""
iGEM/BBF RFC assembly-standard compliance. Registered tool `igem_rfc` (PIPELINE.md 5b).

A sequence a design produces is only useful to another team if it can actually be assembled,
and that is a property of the RFC it claims to follow: the flanking prefix/suffix carry fixed
restriction sites, so the same sites occurring *inside* a part make it un-assemblable. This
checks that mechanically instead of by eye.

  python tools/adapters/igem_rfc.py standards
  python tools/adapters/igem_rfc.py check --seq ATGAAAGGTTAA  [--standard RFC10] [--out dir/]
  python tools/adapters/igem_rfc.py check --in parts.fasta --standard RFC10 --out dir/
  python tools/adapters/igem_rfc.py flank --seq ATG... --standard RFC10 --out dir/
  python tools/adapters/igem_rfc.py --validate

`check`  -> every forbidden and discouraged site with its enzyme, recognition sequence,
            1-based position and strand; `compliant` is false if any FORBIDDEN site is present.
            Exit 1 when a sequence is non-compliant, so it works as a gate in a pipeline.
`flank`  -> the part wrapped in that standard's prefix and suffix: what you would order.
            A part beginning with ATG gets the shortened prefix, whose final base is supplied
            by the A of the start codon so the XbaI site is still formed.
`standards` -> what is known, and how well: each entry carries its source and whether its
            flanking sequences have been verified against the published standard.

Both strands are scanned. Most of these recognition sites are palindromic, but SapI (GCTCTTC)
is not, and a forward-only scan silently passes a part that cannot be cut. That is the single
most likely bug here, so the fixture tests exactly it.

NOT included, deliberately: fetching a part from the iGEM Registry. Both public endpoints are
gated against automated clients (parts.igem.org returns 403; SynBioHub redirects to a login),
so a `fetch` subcommand could not be validated and would fail in someone else's hands. To add
it later: implement `fetch`, give it a recorded fixture, and register through `registry.py add`,
which re-runs that fixture and refuses on failure.
"""
import argparse, json, pathlib, re, sys

COMP = str.maketrans("ACGTacgtNn", "TGCAtgcaNn")

# Enzyme recognition sites. Palindromic unless noted; scanning both strands covers the rest.
ENZ = {"EcoRI": "GAATTC", "XbaI": "TCTAGA", "SpeI": "ACTAGT", "PstI": "CTGCAG",
       "NotI": "GCGGCCGC", "PvuII": "CAGCTG", "XhoI": "CTCGAG", "AvrII": "CCTAGG",
       "NheI": "GCTAGC", "SapI": "GCTCTTC",          # SapI is NOT palindromic
       "BglII": "AGATCT", "BamHI": "GGATCC", "AgeI": "ACCGGT", "NgoMIV": "GCCGGC"}

STANDARDS = {
    "RFC10": {
        "name": "BioBrick assembly standard 10 (BBF RFC[10])",
        # Verified against parts.igem.org Help:Assembly_standard_10 / Help:Prefix-Suffix and
        # cross-checked against the iGEM SynBioHub prefix record and two iGEM team protocols.
        "prefix": "GAATTCGCGGCCGCTTCTAGAG",
        "prefix_coding": "GAATTCGCGGCCGCTTCTAG",
        "suffix": "TACTAGTAGCGGCCGCTGCAG",
        "forbidden": ["EcoRI", "XbaI", "SpeI", "PstI", "NotI"],
        "discouraged": ["PvuII", "XhoI", "AvrII", "NheI", "SapI"],
        "flanks_verified": True,
        "source": "https://parts.igem.org/Help:Assembly_standard_10",
        "note": "The prefix carries EcoRI, NotI and XbaI; the suffix SpeI, NotI and PstI. A part "
                "starting with ATG uses prefix_coding, whose trailing G is supplied by the start "
                "codon. The 8 bp scar contains an in-frame stop, so RFC10 is unsuitable for "
                "protein fusions - RFC25 exists for that.",
    },
    "RFC12": {
        "name": "BglBrick assembly standard (BBF RFC[12])",
        "prefix": None, "prefix_coding": None, "suffix": None,
        "forbidden": ["EcoRI", "BglII", "BamHI", "XhoI"],
        "discouraged": [],
        "flanks_verified": False,
        "source": "https://parts.igem.org/Help:Standards",
        "note": "Enzyme set only. The flanking sequences are not reproduced here because they "
                "were not verified against the published RFC; `check` therefore scans for "
                "forbidden sites but `flank` refuses. Add them with a source and set "
                "flanks_verified.",
    },
    "RFC25": {
        "name": "Freiburg fusion-protein standard (BBF RFC[25])",
        "prefix": None, "prefix_coding": None, "suffix": None,
        "forbidden": ["EcoRI", "XbaI", "SpeI", "PstI", "NotI", "AgeI", "NgoMIV"],
        "discouraged": ["PvuII", "XhoI", "AvrII", "NheI", "SapI"],
        "flanks_verified": False,
        "source": "https://parts.igem.org/Help:Standards",
        "note": "RFC10's sites plus AgeI and NgoMIV, which give the 6 bp in-frame scar that "
                "makes protein fusions possible. Flanks unverified, as RFC12.",
    },
}


def revcomp(s):
    return s.translate(COMP)[::-1]


def find_sites(seq, enzymes):
    """All matches of each enzyme's site on BOTH strands. Positions are 1-based on the
    sequence as given. Overlapping matches are reported (lookahead), because two sites can
    overlap and silently dropping one understates the problem."""
    seq = seq.upper()
    hits = []
    for name in enzymes:
        site = ENZ[name]
        for strand, pat in (("+", site), ("-", revcomp(site))):
            if strand == "-" and pat == site:
                continue                      # palindromic: the + scan already found it
            for m in re.finditer(f"(?={re.escape(pat)})", seq):
                hits.append({"enzyme": name, "site": site, "start": m.start() + 1,
                             "end": m.start() + len(site), "strand": strand})
    return sorted(hits, key=lambda h: (h["start"], h["enzyme"]))


def read_fasta(path):
    recs, name, buf = [], None, []
    for line in pathlib.Path(path).read_text().splitlines():
        if line.startswith(">"):
            if name:
                recs.append((name, "".join(buf)))
            name, buf = line[1:].split()[0], []
        elif line.strip():
            buf.append(line.strip())
    if name:
        recs.append((name, "".join(buf)))
    return recs


def check_one(name, seq, std_key):
    std = STANDARDS[std_key]
    illegal = find_sites(seq, std["forbidden"])
    disc = find_sites(seq, std["discouraged"])
    return {"id": name, "length": len(seq), "standard": std_key,
            "compliant": not illegal,
            "illegal": illegal, "discouraged": disc,
            "has_prefix": bool(std["prefix"]) and seq.upper().startswith(
                (std["prefix"], std["prefix_coding"])),
            "has_suffix": bool(std["suffix"]) and seq.upper().endswith(std["suffix"])}


def cmd_standards(_):
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "note"} | {"note": v["note"]}
                      for k, v in STANDARDS.items()}, indent=2))


def cmd_check(a):
    if a.standard not in STANDARDS:
        sys.exit(f"unknown standard {a.standard!r}; one of {sorted(STANDARDS)} "
                 f"(see `standards` for what each checks)")
    if bool(a.seq) == bool(a.infile):
        sys.exit("give exactly one of --seq or --in")
    recs = [("sequence", a.seq)] if a.seq else read_fasta(a.infile)
    if not recs:
        sys.exit(f"no sequences in {a.infile}")
    out = [check_one(n, s, a.standard) for n, s in recs]
    bad = [c for c in out if not c["compliant"]]
    payload = {"standard": a.standard, "standard_name": STANDARDS[a.standard]["name"],
               "source": STANDARDS[a.standard]["source"],
               "n_sequences": len(out), "n_non_compliant": len(bad), "results": out}
    if a.out:
        d = pathlib.Path(a.out); d.mkdir(parents=True, exist_ok=True)
        stem = pathlib.Path(a.infile).stem if a.infile else "sequence"
        (d / f"{stem}.rfc.json").write_text(json.dumps(payload, indent=2))
        payload["out"] = str(d / f"{stem}.rfc.json")
    print(json.dumps(payload, indent=2))
    sys.exit(1 if bad else 0)


def cmd_flank(a):
    std = STANDARDS.get(a.standard)
    if not std:
        sys.exit(f"unknown standard {a.standard!r}")
    if not std["flanks_verified"]:
        sys.exit(f"{a.standard} flanking sequences are not verified in this adapter, so it "
                 f"refuses to emit them. See `standards` and {std['source']}")
    seq = a.seq.upper()
    coding = seq.startswith("ATG") if a.coding is None else a.coding
    prefix = std["prefix_coding"] if coding else std["prefix"]
    full = prefix + seq + std["suffix"]
    chk = check_one("flanked", seq, a.standard)       # the INSERT is what must be clean
    payload = {"standard": a.standard, "coding": coding, "prefix": prefix,
               "suffix": std["suffix"], "insert_length": len(seq), "length": len(full),
               "insert_compliant": chk["compliant"], "insert_illegal": chk["illegal"],
               "sequence": full}
    if a.out:
        d = pathlib.Path(a.out); d.mkdir(parents=True, exist_ok=True)
        (d / "flanked.fasta").write_text(f">flanked_{a.standard}\n{full}\n")
        (d / "flanked.json").write_text(json.dumps(payload, indent=2))
        payload["out"] = str(d / "flanked.fasta")
    print(json.dumps(payload, indent=2))
    sys.exit(0 if chk["compliant"] else 1)


FIX = pathlib.Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "igem_rfc"


def validate():
    """Compare against hand-counted answers in tests/fixtures/igem_rfc/expected.json."""
    if not (FIX / "parts.fasta").exists():
        print(json.dumps({"pass": False, "error": f"missing fixture dir {FIX}"})); sys.exit(1)
    exp = json.loads((FIX / "expected.json").read_text())
    std = exp["_standard"]
    checks, detail = {}, {}
    for name, seq in read_fasta(FIX / "parts.fasta"):
        want = exp.get(name)
        if want is None:
            checks[f"{name}:declared"] = False
            continue
        got = check_one(name, seq, std)
        strip = lambda hs: [{k: h[k] for k in ("enzyme", "site", "start", "strand")} for h in hs]
        ok_i = strip(got["illegal"]) == want["illegal"]
        ok_d = strip(got["discouraged"]) == want["discouraged"]
        checks[f"{name}:illegal"] = ok_i
        checks[f"{name}:discouraged"] = ok_d
        checks[f"{name}:compliant_flag"] = got["compliant"] == (not want["illegal"])
        if not (ok_i and ok_d):
            detail[name] = {"got_illegal": strip(got["illegal"]),
                            "want_illegal": want["illegal"],
                            "got_discouraged": strip(got["discouraged"]),
                            "want_discouraged": want["discouraged"]}
    # flanking a clean coding part must form exactly one XbaI site, in the prefix
    s = STANDARDS["RFC10"]
    flanked = s["prefix_coding"] + "ATGAAAGGTTAA" + s["suffix"]
    xba = find_sites(flanked, ["XbaI"])
    checks["coding_prefix_forms_one_xbai"] = len(xba) == 1
    checks["xbai_lies_in_prefix"] = bool(xba) and xba[0]["start"] <= len(s["prefix_coding"])
    spe = find_sites(flanked, ["SpeI"])
    checks["suffix_forms_one_spei"] = len(spe) == 1
    # a palindromic site must not be double-counted once per strand
    checks["palindrome_counted_once"] = len(find_sites("GGGGAATTCGGGG", ["EcoRI"])) == 1
    ok = all(checks.values())
    print(json.dumps({"checks": checks, "pass": ok, "mismatches": detail,
                      "expect": "4 fixture parts match hand-counted sites (incl. a reverse-strand "
                                "SapI hit), RFC10 flanks form one XbaI + one SpeI site, palindromes "
                                "counted once"}, indent=2))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--validate", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("standards")
    c = sub.add_parser("check"); c.add_argument("--seq"); c.add_argument("--in", dest="infile")
    c.add_argument("--standard", default="RFC10"); c.add_argument("--out")
    f = sub.add_parser("flank"); f.add_argument("--seq", required=True)
    f.add_argument("--standard", default="RFC10"); f.add_argument("--out")
    f.add_argument("--coding", type=lambda v: v.lower() in ("1", "true", "yes"), default=None,
                   help="force the coding (shortened) prefix; default: inferred from a leading ATG")
    a = ap.parse_args()
    if a.validate:
        validate(); return
    if not a.cmd:
        ap.error("one of --validate, standards, check, flank is required")
    {"standards": cmd_standards, "check": cmd_check, "flank": cmd_flank}[a.cmd](a)


if __name__ == "__main__":
    main()
