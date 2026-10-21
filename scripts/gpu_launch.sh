#!/usr/bin/env bash
# gpu_launch.sh - the single sanctioned way a baseline_ba_ddg GPU run starts.
#   scripts/gpu_launch.sh <phase> [--output-dir DIR]
# Codex never launches GPU work; the orchestrator runs this wrapper. It activates the env,
# refuses a second live run of the same phase, refuses to overwrite finished measurements,
# then writes the PID file and appends to the log (never truncates it).
set -uo pipefail
cd "$(dirname "$0")/.."
source scripts/_env.sh

refuse(){ echo "gpu_launch: REFUSED: $*" >&2; exit 2; }

# The interpreter is whatever scripts/_env.sh resolved (venv, conda env, or system python);
# it is required to have torch, since this path only ever starts GPU work.
PY="$BIOTO_PY"
"$PY" -c "import torch" >/dev/null 2>&1 || refuse "$PY cannot import torch; see ./install.sh"

[[ $# -ge 1 ]] || refuse "usage: scripts/gpu_launch.sh <phase> [--output-dir DIR]"
PHASE="$1"; shift
# Which experiment this launches. Defaults to the SKEMPI baseline the pipeline was first
# exercised on; override for your own run dir, which must hold run_experiment.py.
RUN="${BIOTO_RUN_DIR:-runs/baseline_ba_ddg}"
# argparse choices at runs/baseline_ba_ddg/run_experiment.py:1167
case "$PHASE" in sanity|timing|grid|vram|vram_mb1|equiv) ;; *) refuse "unknown phase '$PHASE'";; esac

OUTDIR_ARG=""
if [[ $# -gt 0 ]]; then
  [[ "$1" == "--output-dir" && $# -eq 2 && -n "$2" ]] || refuse "only '--output-dir DIR' is accepted (got: $*)"
  OUTDIR_ARG="$2"
fi

RUN_ABS=$(realpath -m "$RUN")
if [[ -n "$OUTDIR_ARG" ]]; then OUTDIR=$(realpath -m "$OUTDIR_ARG"); else OUTDIR="$RUN_ABS/attempt_3"; fi

# live-PID guard: a stale PID file is replaced, a live run_experiment.py for this phase is not
PIDFILE="$RUN_ABS/attempt_4/${PHASE}_PID"
if [[ -f "$PIDFILE" ]]; then
  OLD=$(tr -dc '0-9' < "$PIDFILE")
  if [[ -n "$OLD" ]] && kill -0 "$OLD" 2>/dev/null \
     && proc_matches "$OLD" "run_experiment.py"; then
    refuse "$PHASE already running as pid $OLD"
  fi
fi

# overwrite guards: never overwrite finished measurements
[[ "$OUTDIR" == "$RUN_ABS" ]] && refuse "output dir is the run root $RUN_ABS (holds timing.json)"
case "$PHASE" in
  sanity|timing|vram|vram_mb1)
    for D in "$RUN_ABS/attempt_3" "$RUN_ABS/attempt_5"; do
      [[ "$OUTDIR" == "$D" || "$OUTDIR" == "$D"/* ]] && refuse "$PHASE writes into $OUTDIR (finished measurements live under $D)"
    done ;;
esac
case "$PHASE" in
  sanity)   T=released_ckpt_skempi_cv.json ;;
  timing)   T=timing_attempt3.json ;;
  vram)     T=vram_batch2.json ;;
  vram_mb1) T=vram_microbatch1.json ;;
  *)        T="" ;;
esac
if [[ -n "$T" && -e "$OUTDIR/$T" ]]; then refuse "$PHASE target $OUTDIR/$T already exists"; fi

LOG="$RUN_ABS/${PHASE}_run.log"
ARGS=("$PHASE")
[[ -n "$OUTDIR_ARG" ]] && ARGS+=(--output-dir "$OUTDIR")

echo "---- [$(iso_now)] gpu_launch $PHASE${OUTDIR_ARG:+ --output-dir $OUTDIR_ARG}" >> "$LOG"
mkdir -p "$(dirname "$PIDFILE")"
nohup "$PY" "$RUN_ABS/run_experiment.py" "${ARGS[@]}" >> "$LOG" 2>&1 < /dev/null &
PID=$!
echo "$PID" > "$PIDFILE"
sleep 3
if ! kill -0 "$PID" 2>/dev/null; then
  echo "gpu_launch: $PHASE pid $PID exited within 3s; last 20 log lines:" >&2
  tail -20 "$LOG" >&2
  exit 1
fi
echo "gpu_launch: $PHASE pid $PID log $LOG pidfile $PIDFILE"
