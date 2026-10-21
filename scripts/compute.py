#!/usr/bin/env python
"""
Where do experiments run on THIS machine? One place that answers it, so no other script
has to guess (PIPELINE.md 3 "Compute"; config/compute.json holds the policy).

  python scripts/compute.py detect        what the hardware is, as JSON
  python scripts/compute.py resolve       the backend that will be used + why
  python scripts/compute.py check         exit 0 if that backend can actually run a job,
                                          else 1 with the reason (what doctor.sh calls)
  python scripts/compute.py fits <gb>     exit 0 if a job needing <gb> VRAM has somewhere to run

Backends
  local_gpu  torch sees CUDA. Experiments launch via scripts/gpu_launch.sh.
  kaggle     no local CUDA but Kaggle credentials exist. Experiments launch via
             scripts/kaggle_run.py submit (16 GB, ~30 GPU-h/week, 12 h session cap).
  colab      Google's own CLI is installed and signed in. Experiments launch via
             scripts/colab_run.py submit. Accelerators are tier-gated, so a GPU needs
             Colab Pro or Pro+ with compute units remaining.
  cpu        none of the above. Everything that does not train still works: ingestion,
             discovery, structure index, claim verification, ideation, report, review.
             Launch steps refuse with a reason rather than starting work that cannot finish.

More than one may be configured. `auto` picks a single preferred backend for unattended
steps, and `resolve --all` lists every usable one, since Kaggle and Colab run concurrently
with each other and with a local card.

Nothing here downloads, trains, or spends quota. `detect` imports torch if it is installed
and never fails when it is not.
"""
import argparse, json, os, pathlib, shutil, subprocess, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from common import ROOT  # noqa: E402

CONFIG = pathlib.Path(os.getenv("PIPELINE_COMPUTE", ROOT / "config" / "compute.json"))
BACKENDS = ("auto", "local_gpu", "kaggle", "colab", "cpu")


def config():
    if not CONFIG.exists():
        return {"backend": "auto", "local": {}, "kaggle": {}}
    return json.loads(CONFIG.read_text())


def _torch_info():
    """CUDA / MPS facts from torch, or why we could not ask."""
    try:
        import torch
    except Exception as e:                       # not installed, or a broken build
        return {"torch": False, "torch_error": str(e)[:200], "cuda": False, "mps": False}
    info = {"torch": True, "torch_version": torch.__version__, "mps": False}
    try:
        info["cuda"] = bool(torch.cuda.is_available())
    except Exception as e:                       # driver mismatch surfaces here, not later
        info["cuda"] = False
        info["cuda_error"] = str(e)[:200]
    if info["cuda"]:
        try:
            p = torch.cuda.get_device_properties(0)
            info["gpu_name"] = p.name
            info["gpu_gb"] = round(p.total_memory / 1024 ** 3, 2)
        except Exception as e:
            info["cuda_error"] = str(e)[:200]
    else:
        try:                                     # Apple Silicon; usable for small work only
            info["mps"] = bool(torch.backends.mps.is_available())
        except Exception:
            pass
    return info


def _kaggle_creds():
    """Credentials present? No network call, no value ever printed.

    The kaggle client >= 2.x authenticates with KAGGLE_API_TOKEN and ignores the legacy
    KAGGLE_USERNAME/KAGGLE_KEY pair, so either shape counts as configured here and
    kaggle_run.py mirrors one onto the other.
    """
    if os.getenv("KAGGLE_API_TOKEN") or os.getenv("KAGGLE_KEY"):
        return {"kaggle_credentials": True, "kaggle_source": "environment"}
    for name in (".env", "keys.env"):
        p = ROOT / name
        if p.exists():
            txt = p.read_text()
            for key in ("KAGGLE_API_TOKEN", "KAGGLE_KEY"):
                for line in txt.splitlines():
                    s = line.strip().lstrip("export ").strip()
                    if s.startswith(key + "=") and s.split("=", 1)[1].strip().strip("'\""):
                        return {"kaggle_credentials": True, "kaggle_source": name}
    if (pathlib.Path.home() / ".kaggle" / "kaggle.json").exists():
        return {"kaggle_credentials": True, "kaggle_source": "~/.kaggle/kaggle.json"}
    return {"kaggle_credentials": False, "kaggle_source": None}


def _colab_cli():
    """Is Google's Colab CLI installed, and has it been signed in? Signing in writes a token
    cache; checking for that file avoids a network call (and avoids triggering the interactive
    browser flow, which would hang an unattended step)."""
    exe = (pathlib.Path(sys.executable).parent / "colab")
    path = str(exe) if exe.exists() else shutil.which("colab")
    if not path:
        return {"colab_cli": False, "colab_authed": False}
    tokens = [pathlib.Path.home() / ".config" / "colab-cli" / "token.json",
              pathlib.Path.home() / ".config" / "gcloud" / "application_default_credentials.json"]
    return {"colab_cli": True, "colab_path": path,
            "colab_authed": any(t.exists() for t in tokens)}


def detect():
    d = {"nvidia_smi": bool(shutil.which("nvidia-smi"))}
    d.update(_torch_info())
    d.update(_kaggle_creds())
    d.update(_colab_cli())
    d["claude_cli"] = bool(shutil.which("claude"))
    d["codex_cli"] = bool(shutil.which("codex"))
    d["mmseqs"] = bool(shutil.which("mmseqs"))
    return d


def resolve(d=None):
    """-> {backend, source, reasons[], usable, gpu_gb}"""
    d = d or detect()
    cfg = config()
    want = cfg.get("backend", "auto")
    if want not in BACKENDS:
        return {"backend": "cpu", "source": "config", "usable": False,
                "reasons": [f"config/compute.json backend={want!r} is not one of {list(BACKENDS)}"]}
    reasons = []
    if want == "auto":
        if d.get("cuda"):
            backend = "local_gpu"
            reasons.append(f"torch sees CUDA ({d.get('gpu_name', 'unknown GPU')}, "
                           f"{d.get('gpu_gb', '?')} GB)")
        elif d.get("kaggle_credentials") or (d.get("colab_cli") and d.get("colab_authed")):
            # Both may be configured. Kaggle wins an unattended pick because its free budget is
            # explicit and its quota is queryable, while Colab's accelerators are tier-gated and
            # can refuse at allocation time. They run concurrently, so the other is still usable.
            backend = "kaggle" if d.get("kaggle_credentials") else "colab"
            if d.get("kaggle_credentials"):
                reasons.append("no local CUDA; Kaggle credentials found in "
                               f"{d['kaggle_source']} -> experiments run on Kaggle "
                               "(16 GB, ~30 GPU-h/week)")
            if d.get("colab_cli") and d.get("colab_authed"):
                reasons.append("Colab CLI installed and signed in" + (
                    " (also usable, concurrently: scripts/colab_run.py submit)"
                    if backend == "kaggle" else
                    " -> experiments run on Colab; a GPU runtime needs Pro or Pro+ with "
                    "compute units remaining"))
            if d.get("mps"):
                reasons.append("this machine has Apple MPS, which is not used as a training "
                               "backend: the protein models here need CUDA kernels, and a silent "
                               "MPS run would not be comparable to a published CUDA baseline")
            if not d["torch"]:
                reasons.append("torch is not installed locally, which is fine for a remote "
                               "backend: the VM installs its own")
        else:
            backend = "cpu"
            reasons.append("no local CUDA, no Kaggle credentials, no signed-in Colab CLI")
            if d.get("colab_cli") and not d.get("colab_authed"):
                reasons.append("the Colab CLI is installed but not signed in — one-time step: "
                               "python scripts/colab_run.py auth")
    else:
        backend = want
        reasons.append("pinned by config/compute.json")

    usable, blockers = True, []
    if backend == "local_gpu":
        if not d["torch"]:
            usable = False
            blockers.append("torch is not installed (./install.sh, or the ml extra)")
        elif not d.get("cuda"):
            usable = False
            blockers.append("torch is installed but reports no CUDA device" +
                            (f": {d['cuda_error']}" if d.get("cuda_error") else ""))
    elif backend == "colab":
        if not d.get("colab_cli"):
            usable = False
            blockers.append("Google's Colab CLI is not installed: pip install google-colab-cli")
        elif not d.get("colab_authed"):
            usable = False
            blockers.append("the Colab CLI is installed but not signed in (interactive, one "
                            "time): python scripts/colab_run.py auth")
    elif backend == "kaggle":
        if not d.get("kaggle_credentials"):
            usable = False
            blockers.append("no Kaggle credentials: put KAGGLE_USERNAME and KAGGLE_KEY in .env "
                            "(token from https://www.kaggle.com/settings/api)")
    elif backend == "cpu":
        usable = False
        blockers.append("backend is cpu: ideation, literature and review stages run, but no "
                        "experiment can be launched. Add a CUDA GPU or Kaggle credentials.")

    gpu_gb = None
    if backend == "local_gpu":
        gpu_gb = (config().get("local", {}).get("gpu_gb")
                  or (round(d["gpu_gb"] * 0.9, 1) if d.get("gpu_gb") else None))
    elif backend == "kaggle":
        gpu_gb = config().get("kaggle", {}).get("gpu_gb", 16)
    elif backend == "colab":
        # depends on which accelerator the account can actually allocate; T4 is the floor
        gpu_gb = config().get("colab", {}).get("gpu_gb", 16)
    return {"backend": backend, "source": "auto" if want == "auto" else "config",
            "usable": usable, "reasons": reasons, "blockers": blockers, "gpu_gb": gpu_gb}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("detect"); sub.add_parser("resolve"); sub.add_parser("check")
    f = sub.add_parser("fits"); f.add_argument("gb", type=float)
    a = ap.parse_args()

    if a.cmd == "detect":
        print(json.dumps(detect(), indent=2)); return
    r = resolve()
    if a.cmd == "resolve":
        print(json.dumps(r, indent=2)); return
    if a.cmd == "fits":
        ok = bool(r["usable"]) and (r["gpu_gb"] or 0) >= a.gb
        print(json.dumps({**r, "needs_gb": a.gb, "fits": ok}, indent=2))
        sys.exit(0 if ok else 1)
    print(json.dumps(r, indent=2))
    sys.exit(0 if r["usable"] else 1)


if __name__ == "__main__":
    main()
