#!/usr/bin/env python
"""
Test-set lock (PIPELINE.md 7b). YOU run this, by hand, once - never the orchestrator.

  python scripts/holdout.py lock <test files...> [--id-col id]
      1. hashes each file, writes data/test_manifest.json (IDs + hashes, NO labels)
      2. tars + encrypts them to ~/holdout/holdout.tar.enc (passphrase prompted)
      3. after verifying the archive decrypts, deletes the plaintext originals

  python scripts/holdout.py verify
      archive hash unchanged since lock?

  python scripts/holdout.py score -- <scoring command using $HOLDOUT_DIR>
      the single final evaluation: decrypts to a private temp dir, verifies every file
      hash against the manifest, runs your command with HOLDOUT_DIR set, wipes the dir,
      records the output in reports/final_test.json. Hash mismatch -> result void.

Why encrypted rather than just moved: Codex runs as your user, so any directory you
can read, it can read. A passphrase it never sees is the only structural barrier.
"""
import argparse, csv, getpass, hashlib, json, os, pathlib, shutil, subprocess, sys, tarfile, tempfile
from common import ROOT, now

HOLD = pathlib.Path.home() / "holdout"
ARCHIVE = HOLD / "holdout.tar.enc"
MANIFEST = ROOT / "data" / "test_manifest.json"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def ids_of(p, col):
    p = pathlib.Path(p)
    if p.suffix in (".fa", ".fasta", ".faa", ".fna"):
        return [l[1:].split()[0] for l in open(p) if l.startswith(">")]
    if p.suffix in (".csv", ".tsv"):
        with open(p) as f:
            rows = csv.DictReader(f, delimiter="\t" if p.suffix == ".tsv" else ",")
            return [r[col] for r in rows] if col in (rows.fieldnames or []) else None
    return None


def openssl(args, pw, **kw):
    return subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "600000",
                           "-pass", "stdin"] + args, input=(pw + "\n").encode(), check=True, **kw)


def lock(files, col):
    if ARCHIVE.exists():
        sys.exit(f"{ARCHIVE} exists - the test set is locked once. Delete it yourself to re-lock.")
    files = [pathlib.Path(f).resolve() for f in files]
    manifest = {"locked_at": now(), "files": []}
    for f in files:
        manifest["files"].append({"name": f.name, "sha256": sha(f), "ids": ids_of(f, col)})
    pw = getpass.getpass("Holdout passphrase (Codex never sees this): ")
    if pw != getpass.getpass("Again: ") or len(pw) < 8:
        sys.exit("passphrases differ or < 8 chars")
    HOLD.mkdir(mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tar = pathlib.Path(tmp) / "h.tar"
        with tarfile.open(tar, "w") as t:
            for f in files:
                t.add(f, arcname=f.name)
        openssl(["-salt", "-in", str(tar), "-out", str(ARCHIVE)], pw)
        openssl(["-d", "-in", str(ARCHIVE), "-out", str(tar) + ".chk"], pw)
        if sha(tar) != sha(str(tar) + ".chk"):
            ARCHIVE.unlink(); sys.exit("round-trip failed; originals untouched")
    manifest["archive_sha256"] = sha(ARCHIVE)
    MANIFEST.parent.mkdir(exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    (HOLD / "SHA256SUMS").write_text(f"{manifest['archive_sha256']}  holdout.tar.enc\n")
    print(f"Encrypted {len(files)} files -> {ARCHIVE}\nManifest (no labels) -> {MANIFEST}")
    if input("Delete the plaintext originals now? [type DELETE] ") == "DELETE":
        for f in files:
            f.unlink()
        print("Originals deleted. Remember the passphrase - there is no recovery.")


def verify():
    m = json.loads(MANIFEST.read_text())
    ok = sha(ARCHIVE) == m["archive_sha256"]
    print(json.dumps({"archive_unchanged": ok}))
    return ok


def score(cmd):
    if not verify():
        sys.exit("ARCHIVE HASH CHANGED - result is void. No discussion.")
    m = json.loads(MANIFEST.read_text())
    pw = getpass.getpass("Holdout passphrase: ")
    d = tempfile.mkdtemp(prefix="holdout_")
    os.chmod(d, 0o700)
    try:
        tar = pathlib.Path(d) / "h.tar"
        openssl(["-d", "-in", str(ARCHIVE), "-out", str(tar)], pw)
        with tarfile.open(tar) as t:
            t.extractall(d, filter="data")
        tar.unlink()
        for f in m["files"]:
            if sha(pathlib.Path(d) / f["name"]) != f["sha256"]:
                sys.exit(f"{f['name']} hash mismatch - result void")
        r = subprocess.run(cmd, env=dict(os.environ, HOLDOUT_DIR=d), capture_output=True, text=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    rec = {"scored_at": now(), "command": cmd, "returncode": r.returncode,
           "stdout": r.stdout[-5000:], "stderr": r.stderr[-2000:], "archive_verified": True}
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "final_test.json").write_text(json.dumps(rec, indent=2))
    print(r.stdout)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("lock"); l.add_argument("files", nargs="+"); l.add_argument("--id-col", default="id")
    sub.add_parser("verify")
    s = sub.add_parser("score"); s.add_argument("command", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    if a.cmd == "lock":
        lock(a.files, a.id_col)
    elif a.cmd == "verify":
        sys.exit(0 if verify() else 1)
    else:
        score([c for c in a.command if c != "--"])


if __name__ == "__main__":
    main()
