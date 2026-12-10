#!/usr/bin/env bash
# Run the skill's test modules in parallel, one process per module.
#
# Usage: run-parallel.sh [N]
#   N  how many modules run at the same time (default: the CPU count, at most 8).
#
# Each module runs as `python3 -m unittest discover -s tests -p <module>` from the scripts
# directory, so a module that imports another test module still resolves. One result line per
# module is printed as it finishes, then the failing modules' whole output, the test total and the
# wall time. Exit 0 when every module passed, 1 when one failed, 2 on bad input, 130 when SIGTERM,
# SIGINT or SIGHUP stopped it, which also stops every module it started.
#
# The modules share no temporary path: each one builds its own with tempfile.mkdtemp and points
# CLAUDE_CONFIG_DIR, ORCH_LAUNCH_FILE and ORCH_LOCK_DIR inside it. Add a new module the same way,
# or it will fail here while it passes alone.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS="$(cd "$HERE/.." && pwd)"

now() { python3 -c 'import time; print("%.3f" % time.time())'; }

# worker: run one module, write "<rc> <seconds>" and its output into the result directory
if [ "${1:-}" = "--one" ]; then
  MOD="${2:-}"; OUT="${3:-}"
  START="$(now)"
  ( cd "$SCRIPTS" && python3 -m unittest discover -s tests -p "$MOD" ) > "$OUT/$MOD.log" 2>&1
  RC=$?
  printf '%s %s\n' "$RC" "$(python3 -c 'import sys,time; print("%.1f" % (time.time()-float(sys.argv[1])))' "$START")" > "$OUT/$MOD.rc"
  exit 0
fi

N="${1:-}"
if [ -z "$N" ]; then
  N="$(getconf _NPROCESSORS_ONLN 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)"
  [ "$N" -gt 8 ] 2>/dev/null && N=8
fi
case "$N" in ''|*[!0-9]*|0) echo "run-parallel.sh: N must be a positive number" >&2; exit 2 ;; esac

MODS="$(cd "$HERE" && ls test_*.py 2>/dev/null)"
[ -n "$MODS" ] || { echo "run-parallel.sh: no test_*.py in $HERE" >&2; exit 2; }

OUT="$(mktemp -d "${TMPDIR:-/tmp}/orca-tests.XXXXXX")" || exit 2
trap 'rm -rf "$OUT"' EXIT
WALL_START="$(now)"

# An interrupted run must leave no test process behind. The modules run in a process group of their
# own (set -m), so one signal to that group reaches every module and everything each one started.
GROUP=""
stop_group() {
  [ -n "$GROUP" ] || return 0
  kill -TERM "-$GROUP" 2>/dev/null
  sleep 1
  kill -KILL "-$GROUP" 2>/dev/null
  GROUP=""
}
for SIG in TERM INT HUP; do
  trap 'stop_group; rm -rf "$OUT"; echo "run-parallel.sh: interrupted; the modules were stopped" >&2; exit 130' "$SIG"
done

echo "run-parallel: $(printf '%s\n' "$MODS" | wc -l | tr -d ' ') modules, $N at a time"
printf '%s\n' "$MODS" > "$OUT/.modules"
set -m
xargs -P "$N" -I{} bash "$0" --one {} "$OUT" < "$OUT/.modules" &
GROUP=$!
set +m
wait "$GROUP"
GROUP=""

FAILED=""; TOTAL=0
for MOD in $MODS; do
  read -r RC SECS < "$OUT/$MOD.rc" 2>/dev/null || { RC=1; SECS="?"; }
  RAN="$(grep -Eo '^Ran [0-9]+ test' "$OUT/$MOD.log" 2>/dev/null | head -1 | tr -cd '0-9')"
  [ -n "$RAN" ] || RAN=0
  TOTAL=$((TOTAL + RAN))
  if [ "$RC" = 0 ]; then
    printf 'ok    %-40s %4s tests %7ss\n' "$MOD" "$RAN" "$SECS"
  else
    printf 'FAIL  %-40s %4s tests %7ss\n' "$MOD" "$RAN" "$SECS"
    FAILED="$FAILED $MOD"
  fi
done

for MOD in $FAILED; do
  echo
  echo "=== $MOD ==="
  cat "$OUT/$MOD.log"
done

WALL="$(python3 -c 'import sys,time; print("%.1f" % (time.time()-float(sys.argv[1])))' "$WALL_START")"
echo
if [ -n "$FAILED" ]; then
  echo "FAILED: $TOTAL tests in ${WALL}s wall;$FAILED"
  exit 1
fi
echo "OK: $TOTAL tests in ${WALL}s wall"
exit 0
