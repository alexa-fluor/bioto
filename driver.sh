#!/usr/bin/env bash
# Supervisor, not a dispatcher. One orchestrator step = one FRESH Claude session.
#
#   MAX_STEPS=5 ./driver.sh        first run: watch the dashboard + state/usage.jsonl
#   MAX_USD=40 ./driver.sh         stop before a step once Claude spend reaches $40
#   ./driver.sh                    long run (stop any time: touch state/STOP)
#
# Why fresh sessions instead of --continue (measured 2026-10-10 on this machine):
#   the prompt cache is keyed on CONTENT, not session — a new session re-reads the stable
#   prefix (system prompt + CLAUDE.md) from cache. --continue instead re-reads the whole
#   growing history every turn and degrades accuracy as it fills. State lives on disk, so a
#   fresh session loses nothing; it gets a ~500-token brief + one stage contract.
# Other levers here: skills/MCP/dynamic sections stripped (stable, small prefix), effort
# chosen per step type (config/effort.json), zero-token waiting on long experiments.
set -uo pipefail
cd "$(dirname "$0")"
# One interpreter, resolved the same way by every entry point (venv, conda/micromamba env,
# or system python - see scripts/_env.sh). Exits with an actionable message if none works,
# instead of failing deep inside a step.
source scripts/_env.sh
# Model is chosen PER STEP by model_for() (config/models.json); PIPELINE_MODEL, if set, wins for all steps.
# Biology stays on claude-opus-5 (newer model's bio classifier can block this work).
[[ -n "${PIPELINE_CUTOFF:-}" ]] && export PIPELINE_CUTOFF   # literature cutoff read by discover/ingest/idea_index
MAX_STEPS="${MAX_STEPS:-200}"; STEP_TIMEOUT="${STEP_TIMEOUT:-3600}"; POLL="${POLL:-120}"
log() { echo "[$(iso_now)] $*" | tee -a state/driver.log; }

# Identical flags every step => identical cached prefix every step. --model is deliberately NOT
# in this array: it is appended per step at the call site (the cache is keyed per model anyway,
# and everything that shapes the prefix - settings, tools, system-prompt flags - stays identical).
CLAUDE=(claude -p --settings config/orchestrator.settings.json
        --no-session-persistence --disable-slash-commands --strict-mcp-config
        --exclude-dynamic-system-prompt-sections --tools "Bash,Read,Write,Edit,Glob,Grep"
        --output-format json)

effort_for() {   # next_action.type -> low|high
  local t="$1"
  jq -r --arg t "$t" 'if (.low|index($t)) then "low" else "high" end' config/effort.json
}

model_for() {    # next_action.type -> model id; unlisted types default to claude-opus-5
  local t="$1"
  if [[ -n "${PIPELINE_MODEL:-}" ]]; then echo "$PIPELINE_MODEL"; return; fi
  jq -r --arg t "$t" 'if ((.["claude-opus-5-5"] // [])|index($t)) and (((.["claude-opus-5"] // [])|index($t))|not)
                      then "claude-opus-5-5" else "claude-opus-5" end' config/models.json 2>/dev/null \
    || echo claude-opus-5
}

jobs_running() { # any registered experiment PID still alive?
  local alive=0
  for pid in $(jq -r '.jobs[]? | select(.status=="running" and .pid!=null) | .pid' state/STATE.json); do
    kill -0 "$pid" 2>/dev/null && alive=1
  done
  echo $alive
}

for ((i=1; i<=MAX_STEPS; i++)); do
  [[ -f state/STOP ]] && { log "STOP requested"; exit 0; }
  STATUS=$(jq -r '.run_status' state/STATE.json)
  case "$STATUS" in
    done)  log "PIPELINE COMPLETE"; exit 0 ;;
    human) log "BLOCKED on you: $(jq -r '.pending_human.file // "?"' state/STATE.json) (dashboard / state/needs_human/)"; exit 0 ;;
  esac

  # evaluation harness (scripts/retro.py): halt cleanly before running a step of a later stage
  if [[ -n "${STOP_AT_STAGE:-}" && "$(jq -r .current_stage state/STATE.json)" == "$STOP_AT_STAGE"* ]]; then
    log "STOP_AT_STAGE=$STOP_AT_STAGE reached"; exit 0
  fi

  # optional spend cap: MAX_USD=40 ./driver.sh  (counts Claude cost in state/usage.jsonl; Codex is billed
  # to its own plan and is not in this number)
  if [[ -n "${MAX_USD:-}" && -s state/usage.jsonl ]]; then
    SPENT=$(jq -s '[.[].cost_usd // 0] | add // 0' state/usage.jsonl 2>/dev/null || echo 0)
    if awk -v s="$SPENT" -v m="$MAX_USD" 'BEGIN{exit !(s+0>=m+0)}'; then
      log "MAX_USD ($MAX_USD) reached: \$$SPENT spent. Stopping; raise MAX_USD to continue."; exit 0
    fi
  fi

  TYPE=$(jq -r '.next_action.type // "start"' state/STATE.json)
  if [[ "$TYPE" == "wait" ]]; then          # zero tokens while experiments run
    "$BIOTO_PY" scripts/state.py activity script "Waiting for experiments to finish (no model running)" >/dev/null
    while [[ $(jobs_running) == 1 && ! -f state/STOP ]]; do sleep "$POLL"; done
    for name in $(jq -r '.jobs[]? | select(.status=="running" and .pid!=null) | .name' state/STATE.json); do
      "$BIOTO_PY" scripts/state.py job "$name" finished >/dev/null
    done
    "$BIOTO_PY" scripts/state.py stage "$(jq -r .current_stage state/STATE.json)" --next collect \
      --spec "experiments finished; collect results and continue" >/dev/null
    TYPE=collect
  fi

  # Compute preflight in the driver's own shell: an unusable backend fails the step here, with
  # the failing check named, instead of becoming a question for Codex. Which checks run depends
  # on the backend config/compute.json resolves to (local GPU, Kaggle, or neither).
  if [[ "$TYPE" == "launch" ]]; then
    if ! DOC=$(scripts/doctor.sh 2>&1); then
      log "launch step blocked by doctor: $(echo "$DOC" | grep FAIL | tr '\n' ' ')"
      "$BIOTO_PY" scripts/state.py human compute_doctor_failed "Compute preflight (scripts/doctor.sh) failed in the driver's shell before a launch step; no model was called. Resolve the named check, or change 'backend' in config/compute.json. Output:
$DOC" >/dev/null
      continue
    fi
  fi

  EFFORT=$(effort_for "$TYPE")
  MODEL=$(model_for "$TYPE"); [[ -n "$MODEL" ]] || MODEL=claude-opus-5
  "$BIOTO_PY" scripts/state.py activity opus "Thinking: $TYPE (effort $EFFORT)" >/dev/null
  log "step $i  type=$TYPE  effort=$EFFORT  model=$MODEL"
  PROMPT="$("$BIOTO_PY" scripts/state.py brief)"$'\n\n'"$(cat prompts/step.md)"
  OUT=$(run_timeout "$STEP_TIMEOUT" "${CLAUDE[@]}" --model "$MODEL" --effort "$EFFORT" "$PROMPT" 2>>state/driver.log)
  RC=$?
  echo "$OUT" | jq -c --arg t "$TYPE" --arg e "$EFFORT" --arg m "$MODEL" --arg ts "$(iso_now)" \
    --arg stage "$(jq -r .current_stage state/STATE.json)" \
    '{ts:$ts, stage:$stage, type:$t, effort:$e, model:$m, cost_usd:.total_cost_usd, turns:.num_turns,
      in:.usage.input_tokens, cache_read:.usage.cache_read_input_tokens,
      cache_write:.usage.cache_creation_input_tokens, out:.usage.output_tokens, error:.is_error}' \
    >> state/usage.jsonl 2>/dev/null || log "step $i produced no JSON (rc=$RC)"
  echo "$OUT" | jq -r '.result // empty' 2>/dev/null | tail -c 800 >> state/driver.log

  # same next_action twice with an error => stop rather than burn allowance in a loop
  if [[ $RC != 0 ]]; then
    FAILS=$((${FAILS:-0}+1)); log "step failed rc=$RC ($FAILS consecutive)"
    (( FAILS >= 2 )) && { "$BIOTO_PY" scripts/state.py human driver_failure "Two consecutive orchestrator steps failed at type=$TYPE. See state/driver.log." >/dev/null; exit 1; }
  else
    FAILS=0
  fi
done
log "MAX_STEPS ($MAX_STEPS) reached"
