#!/usr/bin/env python
"""
Biological database fetchers (iBioGenie-style: discovered via the registry, never
preloaded). Plain REST, no keys.

  python tools/adapters/biodb.py uniprot   P69905 --out dir/     -> dir/P69905.fasta + .json (features)
  python tools/adapters/biodb.py alphafold P69905 --out dir/     -> dir/AF-P69905.pdb (+ mean pLDDT)
  python tools/adapters/biodb.py --validate
"""
import argparse, json, pathlib, sys
import requests

H = {"User-Agent": "research-pipeline/0.1"}


def uniprot(acc, out):
    out.mkdir(parents=True, exist_ok=True)
    fa = requests.get(f"https://rest.uniprot.org/uniprotkb/{acc}.fasta", headers=H, timeout=30)
    fa.raise_for_status()
    (out / f"{acc}.fasta").write_text(fa.text)
    js = requests.get(f"https://rest.uniprot.org/uniprotkb/{acc}.json", headers=H, timeout=30).json()
    keep = {"accession": acc, "name": js.get("uniProtkbId"),
            "organism": (js.get("organism") or {}).get("scientificName"),
            "length": (js.get("sequence") or {}).get("length"),
            "features": [{"type": f["type"], "start": f["location"]["start"]["value"],
                          "end": f["location"]["end"]["value"], "desc": f.get("description")}
                         for f in js.get("features", []) if "location" in f][:500]}
    (out / f"{acc}.json").write_text(json.dumps(keep, indent=2))
    seq = "".join(fa.text.splitlines()[1:])
    return {"accession": acc, "length": len(seq), "seq_prefix": seq[:20]}


def alphafold(acc, out):
    out.mkdir(parents=True, exist_ok=True)
    meta = requests.get(f"https://alphafold.ebi.ac.uk/api/prediction/{acc}", headers=H, timeout=30)
    meta.raise_for_status()
    e = meta.json()[0]
    pdb = requests.get(e["pdbUrl"], headers=H, timeout=60).text
    p = out / f"AF-{acc}.pdb"; p.write_text(pdb)
    ca = [l for l in pdb.splitlines() if l.startswith("ATOM") and l[12:16].strip() == "CA"]
    plddt = sum(float(l[60:66]) for l in ca) / max(len(ca), 1)    # B-factor column = pLDDT
    return {"accession": acc, "n_residues": len(ca), "mean_plddt": round(plddt, 1), "path": str(p)}


def validate():
    import tempfile
    d = pathlib.Path(tempfile.mkdtemp())
    u = uniprot("P69905", d)
    a = alphafold("P69905", d)
    ok = (u["length"] == 142 and u["seq_prefix"] == "MVLSPADKTNVKAAWGKVGA"
          and a["n_residues"] == 142 and a["mean_plddt"] > 80)
    print(json.dumps({"uniprot": u, "alphafold": {k: v for k, v in a.items() if k != "path"},
                      "pass": ok, "expect": "HBA_HUMAN: 142 aa, MVLSPADK..., confident model"}))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("db", nargs="?", choices=["uniprot", "alphafold"])
    ap.add_argument("acc", nargs="?"); ap.add_argument("--out", default=".")
    ap.add_argument("--validate", action="store_true")
    a = ap.parse_args()
    if a.validate:
        validate()
    else:
        print(json.dumps({"uniprot": uniprot, "alphafold": alphafold}[a.db](a.acc, pathlib.Path(a.out))))
