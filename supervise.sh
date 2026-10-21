#!/usr/bin/env bash
# Zero-token supervisor. Keeps driver.sh alive, and hands each human gate to a FRESH thin
# claude session (AUTONOMY.md) instead of a long-lived babysitting context - which is the whole
# point of the fresh-session design and is ~50x cheaper.
#   nohup ./supervise.sh > logs/supervise_run.log 2>&1 &     stop: touch state/SUPERVISOR_STOP
set -uo pipefail
cd "$(dirname "$0")"
source scripts/_env.sh
log(){ echo "[$(iso_now)] supervise: $*" | tee -a state/supervise.log; }
# `ps -eo ... --no-headers` is GNU-only; `ps -ax -o pid=,args=` works on BSD/macOS too.
# Our own pid and any `-c` wrapper are excluded so the supervisor never sees itself.
driver_alive(){ ps -ax -o pid=,args= 2>/dev/null \
  | awk -v self="$$" '$1!=self && /driver\.sh/ && !/awk/ && !/-c /{f=1} END{exit !f}'; }
# A usage/session limit is NOT a pipeline failure: never spend a gate session on it, just wait.
# Recency is required: an old limit line re-armed the 15-min wait twice on 2026-10-14. Match lines
# carry no timestamp, so each takes the nearest [ISO] line at or before it; restarts append fresh
# BLOCKED lines after the old match, so the newest timestamp in the tail is not a valid signal.
rate_limited(){
  local LOG="${DRIVER_LOG:-state/driver.log}" t
  t=$(tail -60 "$LOG" 2>/dev/null | awk '
    { L[NR]=$0 }
    END { s=NR-5; if (s<1) s=1; ts=""
          for (i=1; i<=NR; i++) {
            if (match(L[i], /^\[[0-9T:+-]+\]/)) ts=substr(L[i], 2, RLENGTH-2)
            if (i>=s && tolower(L[i]) ~ /session limit|usage limit|rate limit|resets [0-9]/) print ts } }' | tail -1)
  [[ -n "${t:-}" ]] || return 1
  local now ep; now=$(date +%s); ep=$(epoch_of "$t") || return 1
  [[ -n "$ep" ]] || return 1
  (( now - ep <= 7200 ))
}
AUTOCLEAR=0
log "started (pid $$)"
while [[ ! -f state/SUPERVISOR_STOP ]]; do
  ST=$(jq -r .run_status state/STATE.json)
  case "$ST" in
    done) log "PIPELINE COMPLETE"; exit 0 ;;
    human)
      F=$(jq -r '.pending_human.file // empty' state/STATE.json)
      [[ -z "$F" ]] && { log "status=human but no pending file; stopping"; exit 1; }
      if [[ "$F" == "driver_failure" ]] && rate_limited; then
        if (( AUTOCLEAR >= 6 )); then
          log "rate-limited $AUTOCLEAR times; stopping for the researcher"; exit 3; fi
        AUTOCLEAR=$((AUTOCLEAR+1))
        log "driver_failure caused by a usage limit (not a pipeline fault) - waiting 15m, no gate session (auto-clear $AUTOCLEAR/6)"
        { echo "# Verdict — driver_failure (auto-cleared by supervise.sh)";
          echo; echo "Two steps failed because the Claude usage/session limit was reached, which is";
          echo "a capacity fact, not a pipeline or method fault. No research judgement was made and";
          echo "no protocol number was touched. The supervisor waited for capacity and retried the";
          echo "same next_action. Auto-clear $AUTOCLEAR of 6; after that it stops for the researcher.";
          echo; echo "Evidence: tail of state/driver.log at $(iso_now):"; tail -4 state/driver.log;
        } > "state/verdicts/$F.md"
        sleep 900
      elif [[ ! -f "state/verdicts/$F.md" ]]; then
        log "gate $F -> fresh adjudication session"
        PROMPT="$("$BIOTO_PY" scripts/state.py brief)
--- STANDING POLICY (AUTONOMY.md) ---
$(cat AUTONOMY.md)
--- THE GATE: $F ---
$(cat "state/needs_human/$F.md")
--- YOUR TASK ---
Judge this one gate under the policy above. Write state/verdicts/$F.md, log the decision, stop."
        # gate adjudication may involve biological judgement: stays on claude-opus-5 (not model_for)
        run_timeout 1800 claude -p --model "${PIPELINE_MODEL:-claude-opus-5}" \
          --settings config/orchestrator.settings.json --no-session-persistence \
          --disable-slash-commands --strict-mcp-config --exclude-dynamic-system-prompt-sections \
          --tools "Bash,Read,Write" --effort high --output-format json "$PROMPT" \
          >> state/gate_sessions.jsonl 2>>state/supervise.log || log "gate session rc=$?"
      fi
      if [[ -f "state/verdicts/$F.md" ]]; then
        "$BIOTO_PY" scripts/state.py resume >/dev/null && log "gate $F judged -> resumed"
      else
        log "gate $F NOT judged (refused, or needs the researcher) - stopping"; exit 2
      fi ;;
    running)
      if ! driver_alive; then
        log "driver down -> starting"; rm -f state/STOP
        nohup env MAX_STEPS=500 STEP_TIMEOUT=14400 ./driver.sh >> logs/driver_run.log 2>&1 &
        sleep 20
      fi ;;
  esac
  sleep 60
done
log "SUPERVISOR_STOP seen; exiting"
