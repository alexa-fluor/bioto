#!/usr/bin/env bash
# doctor.sh - preflight for launch steps, run by driver.sh in its own shell before a `launch`
# step. Read-only; starts nothing. Prints "doctor: PASS <check>" or "doctor: FAIL <check>: <detail>"
# per check. Exit 0 if the resolved compute backend can run a job, else 1.
#
#   scripts/doctor.sh            check the backend config/compute.json resolves to
#   scripts/doctor.sh --full     also check the orchestration tooling (claude, codex, jq)
#
# Which checks run depends on the backend (scripts/compute.py), NOT on this machine having a
# GPU: a Kaggle-only machine must pass here, or the driver gates a launch it could have done.
set -uo pipefail
cd "$(dirname "$0")/.."
source scripts/_env.sh

FAIL=0
pass(){ echo "doctor: PASS $1"; }
bad(){ echo "doctor: FAIL $1: $2"; FAIL=1; }
note(){ echo "doctor: NOTE $1"; }

RES=$("$BIOTO_PY" scripts/compute.py resolve 2>&1) || true
BACKEND=$(echo "$RES" | jq -r '.backend // "unknown"' 2>/dev/null) || BACKEND=unknown
USABLE=$(echo "$RES" | jq -r '.usable // false' 2>/dev/null) || USABLE=false
echo "$RES" | jq -r '.reasons[]? | "doctor: NOTE backend " + .' 2>/dev/null

case "$BACKEND" in
  local_gpu)
    OUT=$(run_timeout 20 nvidia-smi -L 2>&1); RC=$?
    if [[ $RC == 0 ]]; then pass nvidia-smi; else bad nvidia-smi "exit $RC: $(echo "$OUT" | tr '\n' ' ')"; fi

    OUT=$(run_timeout 60 "$BIOTO_PY" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>&1); RC=$?
    if [[ $RC == 0 ]]; then pass torch.cuda; else bad torch.cuda "exit $RC: $(echo "$OUT" | tail -1)"; fi

    if [[ -x scripts/gpu_launch.sh ]]; then pass gpu_launch; else bad gpu_launch "scripts/gpu_launch.sh missing or not executable"; fi
    ;;
  kaggle)
    # No GPU needed locally: the kernel has one. What must hold is credentials, the client,
    # and quota headroom - the three things that actually stop a Kaggle submit.
    # find_spec, not `import kaggle`: the client authenticates as a side effect of import and
    # prints setup advice, so a plain import conflates "not installed" with "not configured".
    OUT=$(run_timeout 60 "$BIOTO_PY" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('kaggle') else 1)" 2>&1); RC=$?
    if [[ $RC == 0 ]]; then pass kaggle_client; else bad kaggle_client "the 'kaggle' package is not installed: ./install.sh, or pip install kaggle"; fi

    if [[ "$USABLE" == true ]]; then pass kaggle_credentials
    else bad kaggle_credentials "$(echo "$RES" | jq -r '.blockers[]?' 2>/dev/null | tr '\n' ' ')"; fi

    OUT=$(run_timeout 120 "$BIOTO_PY" scripts/kaggle_run.py quota 2>&1); RC=$?
    if [[ $RC == 0 ]]; then
      # `quota` prints a JSON object and then a plain-text "POSSIBLY STILL RUNNING" section,
      # so only the leading object is handed to jq.
      REM=$(echo "$OUT" | sed -n '/^{/,/^}/p' | jq -r '.remaining_of_30h // empty' 2>/dev/null)
      if [[ -n "$REM" ]] && awk "BEGIN{exit !($REM > 0.5)}"; then pass "kaggle_quota (${REM} h left)"
      else bad kaggle_quota "only ${REM:-unknown} h of the weekly budget left"; fi
      if echo "$OUT" | grep -q "running .* h since"; then
        note "a Kaggle kernel may still be running - the API cannot cancel one, check the browser"
      fi
    else
      bad kaggle_quota "kaggle_run.py quota failed: $(echo "$OUT" | tail -1)"
    fi
    ;;
  colab)
    # No GPU needed locally. What must hold is the CLI, a sign-in, and compute units; the
    # accelerator itself is tier-gated and can still be refused at allocation time, which the
    # launcher reports as an entitlement problem rather than a generic failure.
    OUT=$(run_timeout 60 "$BIOTO_PY" -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('colab_cli') or __import__('shutil').which('colab') else 1)" 2>&1); RC=$?
    if [[ $RC == 0 ]]; then pass colab_cli; else bad colab_cli "not installed: pip install google-colab-cli"; fi

    if [[ "$USABLE" == true ]]; then pass colab_signed_in
    else bad colab_signed_in "$(echo "$RES" | jq -r '.blockers[]?' 2>/dev/null | tr '\n' ' ')"; fi

    OUT=$(run_timeout 120 "$BIOTO_PY" scripts/colab_run.py quota 2>&1); RC=$?
    if [[ $RC == 0 ]]; then
      pass colab_reachable
      if echo "$OUT" | grep -q "colab stop -s"; then
        note "a Colab session may still hold a VM - it burns compute units until stopped; see colab_run.py quota"
      fi
    else
      bad colab_reachable "$(echo "$OUT" | tail -1)"
    fi
    ;;
  cpu)
    bad compute_backend "$(echo "$RES" | jq -r '.blockers[]?' 2>/dev/null | tr '\n' ' ')"
    note "non-experimental stages (ingest, discover, verify, ideation, report, review) still run"
    ;;
  *)
    bad compute_backend "could not resolve a backend: $(echo "$RES" | tail -3 | tr '\n' ' ')"
    ;;
esac

if [[ "${1:-}" == "--full" ]]; then
  for t in jq claude codex; do
    if command -v "$t" >/dev/null 2>&1; then pass "$t"; else bad "$t" "not on PATH"; fi
  done
fi

exit $FAIL
