#!/usr/bin/env bash
# Sourced by every entry point (driver, supervise, runner, doctor, gpu_launch, serve).
# Resolves ONE interpreter and a few portable shell helpers, so nothing downstream has to
# know whether this machine uses micromamba, conda, a venv, or the system python.
#
# Exports:
#   BIOTO_ROOT   absolute project root
#   BIOTO_PY     absolute path to the interpreter that holds the pipeline's dependencies
#
# Resolution order (first that imports the core deps wins):
#   1. $BIOTO_PYTHON            explicit override, always respected
#   2. $BIOTO_ROOT/.venv        what install.sh creates by default
#   3. micromamba/conda env named $BIOTO_ENV (default "bioto", then legacy "pipeline")
#   4. whatever `python3` / `python` is active
# A machine with none of these gets a single actionable error, not a stack trace from
# the middle of a step.
#
# Helpers (portable across macOS/BSD and Linux): proc_args, epoch_of, host_ip, run_detached.

# shellcheck shell=bash

# Root is found by marker file, not by $0 or BASH_SOURCE: those are empty when this file is
# sourced from a non-bash shell, and `dirname ""` silently yields the PARENT of the project.
_bioto_find_root() {
  local d="${1:-$PWD}"
  d="$(cd "$d" 2>/dev/null && pwd -P)" || return 1
  while [[ -n "$d" && "$d" != "/" ]]; do
    [[ -f "$d/scripts/_env.sh" && -d "$d/prompts" && -d "$d/schemas" ]] && { echo "$d"; return 0; }
    d="$(dirname "$d")"
  done
  return 1
}

if [[ -z "${BIOTO_ROOT:-}" ]]; then
  # prefer the directory this file lives in, when the shell tells us; else walk up from cwd
  _bioto_self_dir=""
  [[ -n "${BASH_SOURCE[0]:-}" ]] && _bioto_self_dir="$(dirname "${BASH_SOURCE[0]}")/.."
  BIOTO_ROOT="$(_bioto_find_root "$_bioto_self_dir" 2>/dev/null || _bioto_find_root "$PWD")" || {
    echo "bioto: cannot locate the project root from $PWD (no scripts/_env.sh + prompts/ + schemas/ above it)" >&2
    return 1 2>/dev/null || exit 1
  }
  unset _bioto_self_dir
fi
export BIOTO_ROOT

# Core deps every step needs. Deliberately NOT torch: a literature-only or Kaggle-only
# machine is a supported configuration (see config/compute.json).
_BIOTO_CORE_IMPORTS='import jsonschema, requests, dotenv'

_bioto_usable() {            # $1 = candidate interpreter
  [[ -n "${1:-}" && -x "$1" ]] && "$1" -c "$_BIOTO_CORE_IMPORTS" >/dev/null 2>&1
}

_bioto_env_python() {        # $1 = env name; prints the interpreter if that env exists
  local name="$1" base
  for base in "${MAMBA_ROOT_PREFIX:-$HOME/micromamba}" "${CONDA_PREFIX%/envs/*}" \
              "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge"; do
    [[ -n "$base" && -x "$base/envs/$name/bin/python" ]] && { echo "$base/envs/$name/bin/python"; return 0; }
  done
  return 1
}

_bioto_resolve_py() {
  local cand
  # 1. explicit override
  if [[ -n "${BIOTO_PYTHON:-}" ]]; then
    _bioto_usable "$BIOTO_PYTHON" && { echo "$BIOTO_PYTHON"; return 0; }
    echo "bioto: BIOTO_PYTHON=$BIOTO_PYTHON cannot import the core dependencies" >&2
    return 1
  fi
  # 2. project venv
  for cand in "$BIOTO_ROOT/.venv/bin/python" "$BIOTO_ROOT/venv/bin/python"; do
    _bioto_usable "$cand" && { echo "$cand"; return 0; }
  done
  # 3. named micromamba/conda env
  local name
  for name in "${BIOTO_ENV:-bioto}" pipeline; do
    cand="$(_bioto_env_python "$name" 2>/dev/null)" || continue
    _bioto_usable "$cand" && { echo "$cand"; return 0; }
  done
  # 4. active interpreter
  for cand in python3 python; do
    cand="$(command -v "$cand" 2>/dev/null)" || continue
    _bioto_usable "$cand" && { echo "$cand"; return 0; }
  done
  return 1
}

if [[ -z "${BIOTO_PY:-}" ]]; then
  if ! BIOTO_PY="$(_bioto_resolve_py)"; then
    cat >&2 <<'EOF'
bioto: no Python environment with the pipeline's dependencies was found.

  Install one:   ./install.sh              (creates .venv and installs everything)
  Or point at one you already have:
                 export BIOTO_PYTHON=/path/to/python
  Or name a conda/micromamba env:
                 export BIOTO_ENV=myenv

A usable interpreter must satisfy: python -c "import jsonschema, requests, dotenv"
EOF
    return 1 2>/dev/null || exit 1
  fi
fi
export BIOTO_PY

# The orchestrator's instructions say `python scripts/...`. A fresh Mac has no `python`, and a venv
# is not on the headless session's PATH, so give every child process wrappers that always run the
# interpreter resolved above. A wrapper, not a symlink: a symlinked venv python loses its venv.
_bioto_bin="$BIOTO_ROOT/state/.bin"
if mkdir -p "$_bioto_bin" 2>/dev/null; then
  for _n in python python3; do
    printf '#!/bin/sh\nexec "%s" "$@"\n' "$BIOTO_PY" > "$_bioto_bin/$_n" && chmod +x "$_bioto_bin/$_n"
  done
  export PATH="$_bioto_bin:$PATH"
fi
unset _bioto_bin _n

# HF_HOME inside the project so model weights are cached with the workspace, never in $HOME
export HF_HOME="${HF_HOME:-$BIOTO_ROOT/cache/hf}"

# ---------------------------------------------------------------- portable helpers

iso_now() {                  # ISO-8601 with colon offset. `date -Is` is GNU-only; BSD/macOS date errors on it.
  date +%Y-%m-%dT%H:%M:%S%z | sed -E 's/([+-][0-9]{2})([0-9]{2})$/\1:\2/'
}

# GNU coreutils `timeout` is absent on a stock macOS. Prefer the real thing, fall back to a
# watchdog subshell. Used wherever a model call or probe must not hang a whole run.
_BIOTO_TIMEOUT="$(command -v timeout || command -v gtimeout || true)"

run_timeout() {              # run_timeout <seconds> <cmd...>; 124 on timeout, like coreutils
  local secs="${1:?seconds}"; shift
  if [[ -n "$_BIOTO_TIMEOUT" ]]; then
    "$_BIOTO_TIMEOUT" "$secs" "$@"
    return $?
  fi
  "$@" &
  local cmd_pid=$!
  ( sleep "$secs"; kill -TERM "$cmd_pid" 2>/dev/null; sleep 5
    kill -KILL "$cmd_pid" 2>/dev/null ) >/dev/null 2>&1 &
  local dog_pid=$!
  local rc=0
  wait "$cmd_pid" 2>/dev/null || rc=$?
  # the watchdog firing shows up as SIGTERM/SIGKILL; report it the way coreutils does
  if (( rc == 143 || rc == 137 )); then rc=124; fi
  kill "$dog_pid" 2>/dev/null
  wait "$dog_pid" 2>/dev/null || true
  return $rc
}

proc_args() {                # full command line of a pid, or empty. macOS has no /proc.
  ps -p "${1:?pid}" -o args= 2>/dev/null
}

proc_matches() {             # proc_matches <pid> <substring>
  local args; args="$(proc_args "$1")" || return 1
  [[ -n "$args" && "$args" == *"$2"* ]]
}

epoch_of() {                 # ISO-8601 -> unix seconds. GNU date -d and BSD date disagree;
  "$BIOTO_PY" - "$1" <<'PY' 2>/dev/null
import datetime, sys
s = sys.argv[1].strip()
try:
    print(int(datetime.datetime.fromisoformat(s).timestamp()))
except ValueError:
    sys.exit(1)
PY
}

host_ip() {                  # best-effort LAN address for the dashboard banner
  local ip
  ip="$(hostname -I 2>/dev/null | awk 'NF{print $1; exit}')"
  [[ -n "$ip" ]] && { echo "$ip"; return 0; }
  for nic in en0 en1 eth0; do
    ip="$(ipconfig getifaddr "$nic" 2>/dev/null)" && [[ -n "$ip" ]] && { echo "$ip"; return 0; }
  done
  echo localhost
}

# Some entry points need bash >= 4 (associative arrays, mapfile). macOS ships 3.2, so the
# check names the fix instead of failing with a syntax error 80 lines later.
require_bash4() {
  if (( ${BASH_VERSINFO[0]:-0} < 4 )); then
    echo "bioto: $(basename "${0:-this script}") needs bash >= 4 (this is ${BASH_VERSION:-unknown})." >&2
    echo "  macOS ships bash 3.2. Install a newer one:  brew install bash" >&2
    echo "  then re-run with it:                        \$(brew --prefix)/bin/bash $0 $*" >&2
    echo "  Everything else (driver, supervise, dashboard, Kaggle compute) runs on bash 3.2." >&2
    exit 1
  fi
}
