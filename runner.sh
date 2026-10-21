#!/usr/bin/env bash
# Zero-token job runner. Agents cannot execute GPU work; they write queue/<job>.json and this daemon runs it.
# The queue is UNTRUSTED input (written by a model): every request is validated before launch (see queue/README.md).
#   nohup ./runner.sh > logs/runner_run.log 2>&1 &     stop: touch state/RUNNER_STOP
set -uo pipefail
cd "$(dirname "$0")"
source scripts/_env.sh
require_bash4 "$@"              # mapfile + associative arrays below
ROOT="$(pwd -P)"; PYBIN="$BIOTO_PY"; export ROOT PYBIN
POLL="${RUNNER_POLL:-15}"
mkdir -p queue/rejected queue/running queue/done logs state
log(){ echo "[$(iso_now)] runner: $*" | tee -a state/runner.log; }

# single instance
if [[ -f state/runner.pid ]]; then
  OLD=$(cat state/runner.pid 2>/dev/null)
  if [[ -n "$OLD" ]] && kill -0 "$OLD" 2>/dev/null && proc_matches "$OLD" "runner.sh"; then
    echo "runner already running (pid $OLD)"; exit 0
  fi
fi
echo $$ > state/runner.pid
trap 'rm -f state/runner.pid' EXIT

# Prints one line of JSON {argv,cwd,env,max_hours,log} on success, or "REJECT: reason" (exit 1).
validate(){ "$BIOTO_PY" -I - "$1" <<'PY'
import json, os, re, sys
ROOT, PYBIN = os.environ["ROOT"], os.environ["PYBIN"]
def rej(m): print("REJECT: " + m); sys.exit(1)
f = sys.argv[1]
try: r = json.load(open(f))
except Exception as e: rej(f"invalid JSON ({e})")
if not isinstance(r, dict): rej("request is not an object")
job = r.get("job")
if not isinstance(job, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", job) or job.startswith("."): rej("bad job name")
if job != os.path.basename(f)[:-5]: rej("job name != filename")
cmd = r.get("cmd")
if not isinstance(cmd, list) or len(cmd) < 2 or not all(isinstance(a, str) and a for a in cmd): rej("cmd must be a non-empty argv array of strings (>=2)")
BAD = re.compile(r"""[;&|<>$`(){}\[\]*?!\\"'~#\s\x00-\x1f]""")
for a in cmd:
    if BAD.search(a): rej(f"shell metacharacter/whitespace in arg {a!r}")
    if ".." in a.split("/") : rej("'..' in arg")
cwd = r.get("cwd", ".")
if not isinstance(cwd, str) or os.path.isabs(cwd) or BAD.search(cwd) or ".." in cwd.split("/"): rej("bad cwd")
cwdp = os.path.realpath(os.path.join(ROOT, cwd))
if not (cwdp == ROOT or cwdp.startswith(ROOT + os.sep)) or not os.path.isdir(cwdp): rej("cwd outside project or missing")
py = os.path.realpath(PYBIN)
if cmd[0] != "python" and os.path.realpath(cmd[0]) != py or (cmd[0] != "python" and not os.path.isabs(cmd[0])): rej("cmd[0] must be 'python' or the pipeline python (absolute)")
s = cmd[1]
if s.startswith("-") or not s.endswith(".py"): rej("cmd[1] must be a .py script path")
sp = os.path.realpath(os.path.join(cwdp, s))
if not os.path.isfile(sp): rej("cmd[1] script not found")
if not any(sp.startswith(os.path.join(ROOT, d) + os.sep) for d in ("runs", "scripts", "tools")): rej("cmd[1] not inside runs/, scripts/ or tools/")
env = r.get("env", {})
if not isinstance(env, dict): rej("env must be an object")
for k, v in env.items():
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", k) or k in ("PATH", "HOME", "SHELL", "IFS") or k.startswith(("LD_", "PYTHON", "BASH")): rej(f"env key not allowed: {k}")
    if not isinstance(v, (str, int, float)) or BAD.search(str(v)): rej(f"bad env value for {k}")
try: mh = float(r.get("max_hours", 6)); assert 0 < mh <= 72
except Exception: rej("max_hours must be a number in (0,72]")
lg = r.get("log", f"logs/{job}.log")
if not isinstance(lg, str) or os.path.isabs(lg) or BAD.search(lg) or ".." in lg.split("/"): rej("bad log path")
lp = os.path.realpath(os.path.join(ROOT, lg))
if not any(lp.startswith(os.path.join(ROOT, d) + os.sep) for d in ("logs", "runs")): rej("log must be under logs/ or runs/")
argv = [py if cmd[0] == "python" else cmd[0]] + cmd[1:]
print(json.dumps({"job": job, "argv": argv, "cwd": cwdp, "env": {k: str(v) for k, v in env.items()}, "max_hours": mh, "log": lp}))
PY
}

declare -A PID DEADLINE START
reject(){ # file reason
  local b; b=$(basename "$1" .json)
  mv -f "$1" "queue/rejected/$b.json"; echo "$2" > "queue/rejected/$b.reason"
  log "REJECTED $b: $2"
}
finish(){ # job rc status
  local j=$1 rc=$2 st=$3
  echo "$rc" > "queue/done/$j.exit"
  mv -f "queue/running/$j.json" "queue/done/$j.json" 2>/dev/null
  "$BIOTO_PY" scripts/state.py job "$j" "$st" >/dev/null 2>&1
  log "job $j $st (exit $rc)"
  unset "PID[$j]" "DEADLINE[$j]"
}
log "started (pid $$, python $PYBIN)"
while [[ ! -f state/RUNNER_STOP ]]; do
  # launch new requests
  for f in queue/*.json; do
    [[ -e "$f" ]] || continue
    J=$(basename "$f" .json)
    if [[ -e "queue/running/$J.json" || -e "queue/done/$J.json" && -z "${PID[$J]:-}" && 0 -eq 1 ]]; then reject "$f" "duplicate of a running job"; continue; fi
    OUT=$(validate "$f" 2>&1) || { reject "$f" "${OUT#REJECT: }"; continue; }
    mapfile -t ARGV < <(jq -r '.argv[]' <<<"$OUT")
    mapfile -t ENVV < <(jq -r '.env | to_entries[] | "\(.key)=\(.value)"' <<<"$OUT")
    CWD=$(jq -r .cwd <<<"$OUT"); LOG=$(jq -r .log <<<"$OUT"); MH=$(jq -r .max_hours <<<"$OUT")
    mkdir -p "$(dirname "$LOG")"
    # setsid gives the job its own process group so a timeout can kill the whole tree
    # (`kill -- -$P`). macOS has no setsid; the group kill then fails and the single-pid
    # fallback below it applies.
    if command -v setsid >/dev/null 2>&1; then
      ( cd "$CWD" && exec setsid env "${ENVV[@]}" "${ARGV[@]}" ) >> "$LOG" 2>&1 < /dev/null &
    else
      ( cd "$CWD" && exec env "${ENVV[@]}" "${ARGV[@]}" ) >> "$LOG" 2>&1 < /dev/null &
    fi
    P=$!
    mv -f "$f" "queue/running/$J.json"
    "$BIOTO_PY" scripts/state.py job "$J" running --pid "$P" --kind local >/dev/null 2>&1
    PID[$J]=$P; DEADLINE[$J]=$(( $(date +%s) + $(awk -v h="$MH" 'BEGIN{printf "%d", h*3600}') ))
    log "launched $J pid $P log $LOG max_hours $MH"
  done
  # reap / time out
  for J in "${!PID[@]}"; do
    P=${PID[$J]}; S=$(ps -o stat= -p "$P" 2>/dev/null | tr -d ' ')
    if [[ -z "$S" || "$S" == Z* ]]; then
      wait "$P" 2>/dev/null; RC=$?
      if (( RC == 0 )); then finish "$J" 0 done; else finish "$J" "$RC" failed; fi
    elif (( $(date +%s) > DEADLINE[$J] )); then
      log "job $J exceeded max_hours; killing"
      kill -TERM -- "-$P" 2>/dev/null || kill -TERM "$P" 2>/dev/null; sleep 10
      kill -KILL -- "-$P" 2>/dev/null || kill -KILL "$P" 2>/dev/null
      wait "$P" 2>/dev/null; finish "$J" 124 failed
    fi
  done
  sleep "$POLL"
done
log "RUNNER_STOP seen; exiting"
