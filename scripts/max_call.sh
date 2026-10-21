#!/usr/bin/env bash
# One high-stakes judgment in its own fresh session at max effort (WORKFLOW.md 5d-bis).
#
#   scripts/max_call.sh <call_name> <prompt_file> <dossier_file> <schema_file>
#
# Writes state/verdicts/<call_name>.json (structured) and .raw.json (full envelope).
# MODEL PINNED TO claude-opus-5 ON PURPOSE: ablation_critic, selector and meta_review are
# biological research judgements. Do NOT route them to claude-opus-5-5 (its bio classifier may
# refuse life-science content); only the PIPELINE_MODEL override (retro tests) may change it.
# Refuses prompts still marked DRAFT: those encode evidence standards that have not
# been agreed with the researcher yet, and a critic running on a placeholder
# standard makes irreversible decisions on it.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_env.sh      # portable python on PATH + iso_now
CALL="$1"; PROMPT="$2"; DOSSIER="$3"; SCHEMA="$4"
MODEL="${PIPELINE_MODEL:-claude-opus-5}"
if grep -q '^status: DRAFT' "$PROMPT"; then
  echo "REFUSED: $PROMPT is still DRAFT - finish it with the researcher first" >&2; exit 4
fi
mkdir -p state/verdicts
python scripts/state.py activity opus "Deciding: $CALL (fresh session, effort ${CALL_EFFORT:-max})" >/dev/null 2>&1 || true
claude -p --settings config/orchestrator.settings.json --model "$MODEL" --effort "${CALL_EFFORT:-max}" \
  --no-session-persistence --disable-slash-commands --strict-mcp-config \
  --exclude-dynamic-system-prompt-sections --tools "Read" --allowed-tools "Read" --output-format json --json-schema "$(cat "$SCHEMA")" \
  "$(cat "$PROMPT")"$'\n\n---\n\n'"$(cat "$DOSSIER")" > "state/verdicts/${CALL}.raw.json"
jq 'if .structured_output then .structured_output else (.result | fromjson? // {"unparsed": .}) end' \
  "state/verdicts/${CALL}.raw.json" > "state/verdicts/${CALL}.json"
jq -c . "state/verdicts/${CALL}.json"
jq -c --arg c "$CALL" --arg ts "$(iso_now)" '{ts:$ts, stage:"max_call", type:$c, effort:"max",
  cost_usd:.total_cost_usd, turns:.num_turns, in:.usage.input_tokens,
  cache_read:.usage.cache_read_input_tokens, cache_write:.usage.cache_creation_input_tokens,
  out:.usage.output_tokens, error:.is_error}' "state/verdicts/${CALL}.raw.json" >> state/usage.jsonl 2>/dev/null || true
