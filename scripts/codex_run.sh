#!/usr/bin/env bash
# The one way Claude calls Codex. Keeps the transcript OUT of Claude's context.
#
#   scripts/codex_run.sh <name> <prompt_file> [--schema schemas/x.json] [--resume] [--ephemeral]
#                        [--effort low|medium|high] [--what "dashboard text"]
#                        [--image f.png]... [-- extra text appended to the prompt]
#
#   final message -> runs/_codex/<name>.out      (the ONLY thing Claude reads)
#   transcript    -> logs/codex_<name>.log
# Fresh session per idea; --resume only inside one idea's engineering loop (WORKFLOW.md 2).
# Effort: low for cards/summaries/reader digests, high for implementation and audits.
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_env.sh      # portable python on PATH
NAME="$1"; PROMPT_FILE="$2"; shift 2
SCHEMA=(); MODE=(exec); EPH=(); IMGS=(); EXTRA=""; EFFORT="medium"; WHAT="Codex: $NAME"
while (($#)); do
  case "$1" in
    --schema)    SCHEMA=(--output-schema "$2"); shift 2 ;;
    --resume)    MODE=(exec resume --last); shift ;;
    --ephemeral) EPH=(--ephemeral); shift ;;
    --effort)    EFFORT="$2"; shift 2 ;;
    --what)      WHAT="$2"; shift 2 ;;
    --image)     IMGS+=(-i "$2"); shift 2 ;;
    --)          shift; EXTRA="$*"; break ;;
    *) echo "unknown arg $1" >&2; exit 2 ;;
  esac
done
mkdir -p runs/_codex logs
OUT="runs/_codex/${NAME}.out"
PROMPT="$(cat "$PROMPT_FILE")"; [[ -n "$EXTRA" ]] && PROMPT+=$'\n\n'"$EXTRA"
python scripts/state.py job "$NAME" running --kind codex >/dev/null 2>&1 || true
python scripts/state.py activity codex "$WHAT" --target "$NAME" >/dev/null 2>&1 || true
RC=0
# Desktop is not a git repo -> --skip-git-repo-check is required, or exec refuses.
# --approve-for-me implies the workspace-write sandbox; codex 0.161 rejects it combined with -s.
# stdin from /dev/null: codex exec otherwise blocks on an open stdin in a background shell.
HF_HOME="$PWD/cache/hf" codex "${MODE[@]}" --skip-git-repo-check \
  --approve-for-me -c model_reasoning_effort="\"$EFFORT\"" \
  "${EPH[@]}" "${SCHEMA[@]}" "${IMGS[@]}" \
  -o "$OUT" "$PROMPT" < /dev/null > "logs/codex_${NAME}.log" 2>&1 || RC=$?
python scripts/state.py job "$NAME" "$([[ $RC == 0 ]] && echo done || echo failed)" >/dev/null 2>&1 || true
echo "{\"name\": \"$NAME\", \"rc\": $RC, \"output\": \"$OUT\", \"log\": \"logs/codex_${NAME}.log\"}"
