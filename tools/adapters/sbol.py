#!/usr/bin/env python
"""
SBOL3 read/write. Registered tool `sbol3_io` (PIPELINE.md 5b). SBOL is the interchange
standard for genetic designs, so this is how a design leaves the pipeline in a form other
tools accept, and how an externally-authored design enters it.

  python tools/adapters/sbol.py read  --in design.nt [--format auto] --out dir/
  python tools/adapters/sbol.py write --spec design.json --out dir/ [--format sorted-ntriples]
  python tools/adapters/sbol.py check --in design.nt
  python tools/adapters/sbol.py --validate

`read`  -> dir/<stem>.json  every top-level object: identity, display id, types, roles,
                            sequences (with encoding), and sub-features with what they are
                            instances of. Plus the standard's own validation report.
`write` -> dir/<name>.<ext> an SBOL3 document built from a small JSON spec:
            {"namespace": "https://example.org/mydesign",
             "name": "my_device",
             "components": [
               {"id": "pTet", "type": "dna", "roles": ["promoter"],
                "sequence": "tccctatcagtgatagaga"},
               {"id": "gfp",  "type": "dna", "roles": ["cds"]}],
             "assemblies": [{"id": "device", "type": "dna", "parts": ["pTet", "gfp"]}]}
          Roles and types are given as short names (promoter, cds, rbs, terminator, dna,
          rna, protein) and expanded to the SO/SBO URIs the standard requires, so callers
          never hand-write an ontology term.
`check` -> runs SBOL3 validation on an existing file; exit 1 if it reports errors.

Formats: sorted-ntriples (default, diffable), ntriples, turtle, rdfxml, jsonld. `read`
infers from the extension unless told otherwise.

Install: this adapter needs the `standards` extra (pip install -e ".[standards]").
`--validate` round-trips a two-part device through a file and asserts identities, roles,
sequence and the subcomponent links all survive, with zero validation errors - a parser
that drops a role or a link fails it.
"""
import argparse, json, pathlib, sys

WRITE_FORMATS = {"sorted-ntriples": ("SORTED_NTRIPLES", "nt"), "ntriples": ("NTRIPLES", "nt"),
                 "turtle": ("TURTLE", "ttl"), "rdfxml": ("RDF_XML", "rdf"), "jsonld": ("JSONLD", "jsonld")}
# Short name -> ontology URI, so a caller never has to know an SO accession.
ROLES = {"promoter": "SO_PROMOTER", "cds": "SO_CDS", "rbs": "SO_RBS",
         "terminator": "SO_TERMINATOR", "gene": "SO_GENE", "operator": "SO_OPERATOR",
         "engineered_region": "SO_ENGINEERED_REGION"}
TYPES = {"dna": "SBO_DNA", "rna": "SBO_RNA", "protein": "SBO_PROTEIN",
         "simple_chemical": "SBO_SIMPLE_CHEMICAL", "functional_entity": "SBO_FUNCTIONAL_ENTITY"}
ENCODINGS = {"dna": "IUPAC_DNA_ENCODING", "rna": "IUPAC_RNA_ENCODING",
             "protein": "IUPAC_PROTEIN_ENCODING"}


def _sbol3():
    try:
        import sbol3
        return sbol3
    except ImportError:
        sys.exit("pysbol3 is required for SBOL I/O: pip install -e \".[standards]\" "
                 "(or pip install sbol3)")


def _term(sbol3, table, key, what):
    name = table.get(str(key).lower())
    if name is None:
        # an explicit URI is always allowed: the short names are a convenience, not a limit
        if str(key).startswith("http"):
            return str(key)
        sys.exit(f"unknown {what} {key!r}; use one of {sorted(table)} or a full ontology URI")
    return getattr(sbol3, name)


def fmt_of(path, given="auto"):
    if given and given != "auto":
        return given
    return {"nt": "ntriples", "ttl": "turtle", "rdf": "rdfxml", "xml": "rdfxml",
            "jsonld": "jsonld", "json": "jsonld"}.get(pathlib.Path(path).suffix.lower().lstrip("."),
                                                      "ntriples")


def report_of(doc):
    r = doc.validate()
    return {"errors": [str(e) for e in r.errors], "warnings": [str(w) for w in r.warnings]}


def describe(doc):
    sbol3 = _sbol3()
    seqs = {o.identity: o for o in doc.objects if isinstance(o, sbol3.Sequence)}
    out = []
    for o in doc.objects:
        d = {"identity": o.identity, "display_id": o.display_id,
             "kind": type(o).__name__}
        if isinstance(o, sbol3.Component):
            d["types"] = [str(t) for t in o.types]
            d["roles"] = [str(r) for r in o.roles]
            d["sequences"] = [str(s) for s in o.sequences]
            d["sequence_elements"] = [seqs[str(s)].elements for s in o.sequences if str(s) in seqs]
            d["features"] = [{"display_id": f.display_id, "kind": type(f).__name__,
                              "instance_of": str(getattr(f, "instance_of", "") or "")}
                             for f in o.features]
        elif isinstance(o, sbol3.Sequence):
            d["encoding"] = str(o.encoding)
            d["length"] = len(o.elements or "")
            d["elements"] = o.elements
        out.append(d)
    return out


def cmd_read(a):
    sbol3 = _sbol3()
    doc = sbol3.Document()
    doc.read(a.infile, fmt_of(a.infile, a.format))
    objs = describe(doc)
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    p = out / f"{pathlib.Path(a.infile).stem}.json"
    rep = report_of(doc)
    p.write_text(json.dumps({"source": a.infile, "n_objects": len(objs),
                             "validation": rep, "objects": objs}, indent=2))
    print(json.dumps({"out": str(p), "n_objects": len(objs),
                      "n_errors": len(rep["errors"]), "n_warnings": len(rep["warnings"])}))


def build(spec):
    """JSON spec -> (document, name). Kept separate from cmd_write so --validate uses the
    exact same construction path the tool offers callers."""
    sbol3 = _sbol3()
    ns = spec.get("namespace") or "https://bioto.local/design"
    sbol3.set_namespace(ns)
    doc = sbol3.Document()
    made = {}
    for c in spec.get("components", []):
        kind = str(c.get("type", "dna")).lower()
        comp = sbol3.Component(c["id"], _term(sbol3, TYPES, kind, "component type"),
                               roles=[_term(sbol3, ROLES, r, "role") for r in c.get("roles", [])])
        if c.get("name"):
            comp.name = c["name"]
        if c.get("description"):
            comp.description = c["description"]
        if c.get("sequence"):
            enc = ENCODINGS.get(kind)
            if enc is None:
                sys.exit(f"component {c['id']!r} has a sequence but type {kind!r} has no encoding")
            s = sbol3.Sequence(f"{c['id']}_seq", elements=str(c["sequence"]).lower(),
                               encoding=getattr(sbol3, enc))
            doc.add(s)
            comp.sequences = [s.identity]
        doc.add(comp)
        made[c["id"]] = comp
    for asm in spec.get("assemblies", []):
        whole = sbol3.Component(asm["id"], _term(sbol3, TYPES, asm.get("type", "dna"), "component type"),
                                roles=[_term(sbol3, ROLES, r, "role") for r in asm.get("roles", [])])
        for part in asm.get("parts", []):
            if part not in made:
                sys.exit(f"assembly {asm['id']!r} references unknown part {part!r}")
            whole.features.append(sbol3.SubComponent(made[part]))
        doc.add(whole)
        made[asm["id"]] = whole
    return doc, spec.get("name") or "design"


def cmd_write(a):
    spec = json.loads(pathlib.Path(a.spec).read_text())
    doc, name = build(spec)
    rep = report_of(doc)
    if rep["errors"]:
        print(json.dumps({"written": False, "validation": rep}, indent=2))
        sys.exit(1)
    const, ext = WRITE_FORMATS[a.format]
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    p = out / f"{name}.{ext}"
    doc.write(str(p), getattr(_sbol3(), const))
    print(json.dumps({"out": str(p), "format": a.format, "n_objects": len(doc.objects),
                      "validation": rep}))


def cmd_check(a):
    sbol3 = _sbol3()
    doc = sbol3.Document()
    doc.read(a.infile, fmt_of(a.infile, a.format))
    rep = report_of(doc)
    print(json.dumps({"file": a.infile, "n_objects": len(doc.objects), **rep}, indent=2))
    sys.exit(1 if rep["errors"] else 0)


SPEC = {
    "namespace": "https://bioto.local/fixture",
    "name": "mkg_device",
    "components": [
        {"id": "pTest", "type": "dna", "roles": ["promoter"], "sequence": "ttgacaattaatcatcggctcg"},
        {"id": "mkg", "type": "dna", "roles": ["cds"], "sequence": "atgaaaggttaa"},
    ],
    "assemblies": [{"id": "device", "type": "dna", "roles": ["engineered_region"],
                    "parts": ["pTest", "mkg"]}],
}


def validate():
    """Round-trip the two-part device above through a real file. Checks the facts a broken
    reader or writer would lose: object count, roles, sequence elements, and the two
    SubComponent -> Component links, with zero errors from SBOL's own validator."""
    import tempfile
    sbol3 = _sbol3()
    doc, name = build(SPEC)
    rep = report_of(doc)
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "fixture.nt"
        doc.write(str(p), sbol3.SORTED_NTRIPLES)
        back = sbol3.Document()
        back.read(str(p), "ntriples")
        objs = {o["display_id"]: o for o in describe(back)}
        rep_back = report_of(back)
    comps = {k: v for k, v in objs.items() if v["kind"] == "Component"}
    dev = objs.get("device", {})
    checks = {
        "no_errors_on_build": not rep["errors"],
        "no_errors_after_read": not rep_back["errors"],
        "three_components": len(comps) == 3,
        "two_sequences": sum(1 for v in objs.values() if v["kind"] == "Sequence") == 2,
        "promoter_role_kept": any(r.endswith("SO:0000167") or "promoter" in r.lower()
                                  for r in comps.get("pTest", {}).get("roles", [])),
        "cds_sequence_kept": comps.get("mkg", {}).get("sequence_elements") == ["atgaaaggttaa"],
        "device_has_two_features": len(dev.get("features", [])) == 2,
        "subcomponent_links_resolve": all(
            f.get("instance_of") and f["instance_of"] in {c["identity"] for c in comps.values()}
            for f in dev.get("features", [])),
    }
    ok = all(checks.values())
    print(json.dumps({"checks": checks, "pass": ok, "validation": rep_back,
                      "expect": "3 components, 2 sequences, roles + sequences + 2 subcomponent "
                                "links survive an ntriples round-trip, 0 validation errors"}))
    sys.exit(0 if ok else 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--validate", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("read"); r.add_argument("--in", dest="infile", required=True)
    r.add_argument("--format", default="auto"); r.add_argument("--out", required=True)
    w = sub.add_parser("write"); w.add_argument("--spec", required=True)
    w.add_argument("--out", required=True)
    w.add_argument("--format", default="sorted-ntriples", choices=sorted(WRITE_FORMATS))
    c = sub.add_parser("check"); c.add_argument("--in", dest="infile", required=True)
    c.add_argument("--format", default="auto")
    a = ap.parse_args()
    if a.validate:
        validate(); return
    if not a.cmd:
        ap.error("one of --validate, read, write, check is required")
    {"read": cmd_read, "write": cmd_write, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
