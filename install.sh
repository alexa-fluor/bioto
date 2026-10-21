#!/usr/bin/env bash
# One-command setup. Creates an environment, installs dependencies, and tells you exactly
# what is still missing. Safe to re-run; it never deletes a workspace or overwrites .env.
#
#   ./install.sh                 core + whatever this machine can use (recommended)
#   ./install.sh --minimal       core only: orchestration, literature, claim verification
#   ./install.sh --all           everything, including torch and docling (~3 GB)
#   ./install.sh --micromamba    use micromamba instead of venv (needed for mmseqs2)
#
# What it does NOT do: install a CUDA driver, create API keys, or download the 6.5 GB
# structure-index vault. Those are printed as next steps.
set -uo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd -P)"

MODE=auto; USE_MAMBA=0
for arg in "$@"; do
  case "$arg" in
    --minimal) MODE=minimal ;;
    --all)     MODE=all ;;
    --micromamba) USE_MAMBA=1 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $arg (try --help)" >&2; exit 2 ;;
  esac
done

say(){ printf '\n\033[1m==> %s\033[0m\n' "$*"; }
warn(){ printf '    ! %s\n' "$*"; }
ok(){ printf '    ok %s\n' "$*"; }

# ---------------------------------------------------------------- 1. interpreter
say "Finding a Python interpreter (>= 3.10)"
PYBOOT=""
for c in python3.13 python3.12 python3.11 python3.10 python3 python; do
  p="$(command -v "$c" 2>/dev/null)" || continue
  "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null || continue
  PYBOOT="$p"; break
done
if [[ -z "$PYBOOT" && $USE_MAMBA == 0 ]]; then
  echo "No Python >= 3.10 found. Install one, or re-run with --micromamba to have this script" >&2
  echo "create an isolated environment for you (no root required)." >&2
  exit 1
fi
[[ -n "$PYBOOT" ]] && ok "$PYBOOT ($("$PYBOOT" -c 'import platform;print(platform.python_version())'))"

# ---------------------------------------------------------------- 2. environment
if [[ $USE_MAMBA == 1 ]]; then
  say "Creating micromamba env 'bioto' (includes mmseqs2 for homology-aware splits)"
  MAMBA="$(command -v micromamba || echo "$HOME/bin/micromamba")"
  if [[ ! -x "$MAMBA" ]]; then
    warn "micromamba not found; installing it to ~/bin (no root)"
    mkdir -p "$HOME/bin"
    case "$(uname -s)-$(uname -m)" in
      Darwin-arm64) URL=https://micro.mamba.pm/api/micromamba/osx-arm64/latest ;;
      Darwin-x86_64) URL=https://micro.mamba.pm/api/micromamba/osx-64/latest ;;
      Linux-aarch64) URL=https://micro.mamba.pm/api/micromamba/linux-aarch64/latest ;;
      *) URL=https://micro.mamba.pm/api/micromamba/linux-64/latest ;;
    esac
    curl -fsSL "$URL" | tar -xvj -C "$HOME" bin/micromamba >/dev/null || {
      echo "micromamba download failed; install Python 3.10+ yourself and re-run without --micromamba" >&2
      exit 1; }
    MAMBA="$HOME/bin/micromamba"
  fi
  export MAMBA_ROOT_PREFIX="${MAMBA_ROOT_PREFIX:-$HOME/micromamba}"
  "$MAMBA" create -y -n bioto -c conda-forge -c bioconda "python=3.12" "mmseqs2" >/dev/null
  PY="$MAMBA_ROOT_PREFIX/envs/bioto/bin/python"
  ok "env 'bioto' created; scripts/_env.sh will find it automatically"
else
  say "Creating .venv"
  if [[ -x "$ROOT/.venv/bin/python" ]]; then
    ok ".venv already exists, reusing it"
  else
    "$PYBOOT" -m venv .venv || { echo "venv creation failed (is python3-venv installed?)" >&2; exit 1; }
    ok ".venv created"
  fi
  PY="$ROOT/.venv/bin/python"
fi
"$PY" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || warn "could not upgrade pip, continuing"

# ---------------------------------------------------------------- 3. dependencies
case "$MODE" in
  minimal) EXTRAS="" ;;
  all)     EXTRAS="[ml,extract,kaggle,browser,standards,vault]" ;;
  auto)
    # torch only where there is a plausible accelerator; everyone gets extraction + Kaggle
    EXTRAS="[extract,kaggle,standards]"
    if command -v nvidia-smi >/dev/null 2>&1 || [[ "$(uname -s)" == Darwin ]]; then
      EXTRAS="[ml,extract,kaggle,standards]"
    fi ;;
esac
say "Installing dependencies: core${EXTRAS:-} (this is the slow part)"
if ! "$PY" -m pip install --quiet -e ".${EXTRAS}"; then
  warn "the grouped install failed; retrying core only so the orchestrator still works"
  "$PY" -m pip install --quiet -e "." || { echo "core install failed" >&2; exit 1; }
  warn "re-run './install.sh --all' after fixing the error above for the optional extras"
fi
ok "dependencies installed"

# ---------------------------------------------------------------- 4. config files
say "Configuration"
if [[ -f .env ]]; then
  ok ".env exists (left untouched)"
elif [[ -f keys.env ]]; then
  ok "keys.env exists and is still read (left untouched)"
else
  cp .env.example .env
  ok ".env created from .env.example - fill in your keys"
fi
if [[ -f config/problem.json ]]; then
  ok "config/problem.json exists"
else
  warn "config/problem.json is missing: copy config/problem.example.json and describe your"
  warn "research problem (benchmark, metrics, published numbers, split rule) before Stage 0"
fi
"$PY" scripts/state.py init --if-missing >/dev/null 2>&1 && ok "workspace state initialised"

# ---------------------------------------------------------------- 5. report
say "Checking what this machine can do"
"$PY" scripts/compute.py resolve | sed 's/^/    /'
echo
"$PY" scripts/selftest.py --quiet || warn "self-test reported problems (above)"

say "Next steps"
cat <<EOF
    1. Install the two assistant programs (each needs a one-time sign-in):
         Claude Code   https://claude.com/claude-code     (orchestrator - required)
         Codex CLI     npm i -g @openai/codex             (implementation - required)
    2. Run the guided setup. It opens in your browser and asks plain questions;
       there are NO files to edit by hand:

         ./bioto setup

    Then everything runs through one command:

      ./bioto check          is this machine ready?
      ./bioto serve          dashboard on http://localhost:8000/dashboard.html
      ./bioto run --steps 5  first run, watch the dashboard
      ./bioto status         where the run is, in English
      ./bioto help           everything else

    Full setup notes and troubleshooting: SETUP.md
EOF
