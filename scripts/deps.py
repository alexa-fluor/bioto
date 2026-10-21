#!/usr/bin/env python
"""
Install the things `bioto check` reports as missing, instead of naming them and walking away.

  python scripts/deps.py list              what is installed, what is missing, and the fix
  python scripts/deps.py install <name>    install one (asks first, unless --yes)
  python scripts/deps.py install missing   everything missing that can be installed safely
  python scripts/deps.py install <name> --print   just show the command, run nothing

Rules this follows, because an installer that surprises you is worse than none:
  * The exact command is printed before it runs, every time.
  * Nothing is run with sudo. A dependency that needs root prints its command for YOU to run;
    `install` then reports it as skipped rather than pretending to have done it.
  * Recipes are tried in order of what this machine actually has (brew, apt, conda, pip, npm),
    and a dependency with no usable recipe here says so plus where to get it by hand.
  * Anything that needs a browser or a human (Claude Code's installer, Colab's sign-in) is
    never attempted — it prints the step and stops.
"""
import argparse, json, os, platform, shutil, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT  # noqa: E402

PY = sys.executable
MAC = platform.system() == "Darwin"


def have(exe):
    return bool(shutil.which(exe))


def pymod(mod):
    import importlib.util
    try:
        return importlib.util.find_spec(mod) is not None
    except (ImportError, ValueError):
        return False


def brew(*pkgs):
    """`brew install`, prefixed with `arch -arm64` when this process is running translated.

    On an Apple Silicon Mac a shell can be running under Rosetta 2 while Homebrew is the native
    ARM build in /opt/homebrew. Brew then refuses outright - "Cannot install under Rosetta 2 in
    ARM default prefix" - and names this exact fix. Easy to hit without realising the shell is
    translated, so it is handled rather than surfaced.
    """
    argv = ["brew", "install", *pkgs]
    if not MAC:
        return argv
    try:
        translated = subprocess.run(["sysctl", "-n", "sysctl.proc_translated"],
                                    capture_output=True, text=True).stdout.strip() == "1"
    except OSError:
        translated = False
    prefix_is_arm = Path("/opt/homebrew/bin/brew").exists()
    return ["arch", "-arm64", *argv] if translated and prefix_is_arm else argv


# Each entry: how to detect it, why it matters, and recipes in preference order.
# A recipe is (requires_this_tool, argv, needs_root). needs_root -> printed, never executed.
def recipes():
    pipx = [PY, "-m", "pip", "install", "--quiet"]
    return {
        "codex": {
            "why": "writes all code, reads papers, and judges every claim. The pipeline has no "
                   "fallback for it by design.",
            "check": lambda: have("codex"),
            "recipes": [("npm", ["npm", "install", "-g", "@openai/codex"], False)],
            "after": "codex login     (one-time, opens a browser)",
            "manual": "https://github.com/openai/codex — needs Node.js; install that first "
                      "(brew install node / apt install nodejs npm)",
        },
        "claude": {
            "why": "the orchestrator and every irreversible judgement.",
            "check": lambda: have("claude"),
            "recipes": [],                      # installer is interactive; never automated
            "manual": "https://claude.com/claude-code — follow the installer there, then "
                      "`claude` should be on your PATH",
        },
        "jq": {
            "why": "driver.sh reads state with it.",
            "check": lambda: have("jq"),
            "recipes": [("brew", brew("jq"), False),
                        ("apt-get", ["apt-get", "install", "-y", "jq"], True),
                        ("dnf", ["dnf", "install", "-y", "jq"], True),
                        ("micromamba", ["micromamba", "install", "-y", "-c", "conda-forge", "jq"], False),
                        ("conda", ["conda", "install", "-y", "-c", "conda-forge", "jq"], False)],
        },
        "mmseqs2": {
            "why": "homology-aware splits and leakage checks — the main guard against a "
                   "beautiful number that means nothing.",
            "check": lambda: have("mmseqs"),
            "recipes": [("brew", brew("mmseqs2"), False),
                        ("micromamba", ["micromamba", "install", "-y", "-c", "bioconda",
                                        "-c", "conda-forge", "mmseqs2"], False),
                        ("mamba", ["mamba", "install", "-y", "-c", "bioconda",
                                   "-c", "conda-forge", "mmseqs2"], False),
                        ("conda", ["conda", "install", "-y", "-c", "bioconda",
                                   "-c", "conda-forge", "mmseqs2"], False)],
            "manual": "https://github.com/soedinglab/MMseqs2/releases — static binaries, no root "
                      "needed; put `mmseqs` on your PATH",
        },
        "colab": {
            "why": "runs experiments on a Colab GPU when there is no local CUDA card.",
            "check": lambda: have("colab") or (Path(PY).parent / "colab").exists(),
            "recipes": [("uv", ["uv", "tool", "install", "google-colab-cli"], False),
                        (PY, pipx + ["google-colab-cli"], False)],
            "after": "python scripts/colab_run.py auth     (one-time browser sign-in)",
        },
        "kaggle": {
            "why": "runs experiments on Kaggle's free 16 GB GPU.",
            "check": lambda: pymod("kaggle"),
            "recipes": [(PY, pipx + ["kaggle"], False)],
            "after": "put KAGGLE_USERNAME and KAGGLE_KEY in .env "
                     "(https://www.kaggle.com/settings/api)",
        },
        "ml": {
            "why": "torch and transformers: the local NLI judge, the structure index, local training.",
            "check": lambda: pymod("torch") and pymod("transformers"),
            "recipes": [(PY, pipx + ["-e", f"{ROOT}[ml]"], False)],
        },
        "extract": {
            "why": "docling and friends: full text and tables out of PDFs.",
            "check": lambda: pymod("docling") and pymod("pymupdf"),
            "recipes": [(PY, pipx + ["-e", f"{ROOT}[extract]"], False)],
        },
        "standards": {
            "why": "pysbol3, for the sbol3_io registered tool.",
            "check": lambda: pymod("sbol3"),
            "recipes": [(PY, pipx + ["-e", f"{ROOT}[standards]"], False)],
        },
    }


def pick(entry):
    """First recipe whose tool exists here -> (argv, needs_root, tool). Else (None, None, None)."""
    for tool, argv, root in entry["recipes"]:
        exe = tool if os.path.sep not in str(tool) else tool
        if Path(str(tool)).exists() or have(str(tool)):
            return argv, root, exe
    return None, None, None


def status():
    out = []
    for name, e in recipes().items():
        installed = bool(e["check"]())
        argv, root, tool = (None, None, None) if installed else pick(e)
        out.append({"name": name, "installed": installed, "why": e["why"],
                    "command": " ".join(argv) if argv else None,
                    "needs_root": bool(root), "via": tool,
                    "after": e.get("after"), "manual": e.get("manual")})
    return out


def cmd_list(a):
    rows = status()
    if a.json:
        print(json.dumps(rows, indent=2)); return
    for r in rows:
        mark = "ok  " if r["installed"] else "MISS"
        print(f"{mark} {r['name']:<12} {r['why']}")
        if not r["installed"]:
            if r["command"] and not r["needs_root"]:
                print(f"     fix:    python scripts/deps.py install {r['name']}")
                print(f"     runs:   {r['command']}")
            elif r["command"]:
                print(f"     run yourself (needs root):  sudo {r['command']}")
            else:
                print(f"     by hand: {r['manual']}")
        if r["after"] and not r["installed"]:
            print(f"     then:   {r['after']}")
    miss = [r["name"] for r in rows if not r["installed"]]
    print(f"\n{len(rows) - len(miss)} of {len(rows)} present."
          + (f" Missing: {', '.join(miss)}" if miss else " Nothing to do."))


def install_one(name, e, yes, printonly):
    if e["check"]():
        print(f"  {name}: already installed"); return True
    argv, root, tool = pick(e)
    if not argv:
        print(f"  {name}: no automatic recipe on this machine.\n     {e.get('manual', '')}")
        return False
    line = " ".join(str(x) for x in argv)
    if root:
        print(f"  {name}: needs root, so it is NOT run for you. Run:\n     sudo {line}")
        return False
    print(f"  {name}: {line}")
    if printonly:
        return False
    if not yes:
        try:
            if input("     run this? [y/N] ").strip().lower() not in ("y", "yes"):
                print("     skipped"); return False
        except EOFError:
            print("     skipped (no terminal; pass --yes to run unattended)"); return False
    r = subprocess.run([str(x) for x in argv], cwd=ROOT)
    ok = r.returncode == 0 and e["check"]()
    print(f"     {'installed' if ok else 'FAILED (exit %d)' % r.returncode}")
    if ok and e.get("after"):
        print(f"     next: {e['after']}")
    return ok


def cmd_install(a):
    R = recipes()
    if a.name == "missing":
        targets = [n for n, e in R.items() if not e["check"]()]
        if not targets:
            print("Nothing missing."); return
        print(f"Missing: {', '.join(targets)}\n")
    elif a.name in R:
        targets = [a.name]
    else:
        sys.exit(f"unknown dependency {a.name!r}; one of: {', '.join(R)}, or 'missing'")
    done = sum(install_one(n, R[n], a.yes, a.print_only) for n in targets)
    print(f"\n{done} of {len(targets)} handled. Re-check with: ./bioto check")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    sub = ap.add_subparsers(dest="cmd", required=True)
    l = sub.add_parser("list"); l.add_argument("--json", action="store_true")
    i = sub.add_parser("install"); i.add_argument("name")
    i.add_argument("--yes", "-y", action="store_true", help="do not ask before each command")
    i.add_argument("--print", dest="print_only", action="store_true", help="show, run nothing")
    a = ap.parse_args()
    (cmd_list if a.cmd == "list" else cmd_install)(a)


if __name__ == "__main__":
    main()
