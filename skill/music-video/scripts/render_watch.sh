#!/usr/bin/env bash
# render_watch.sh <run_dir> [poll_seconds] [timeout_seconds]
#
# Waits for an mv.py render to finish so the agent never polls in-turn (verbose,
# burns context). Run it as a background terminal process with notify=true; it
# exits (and notifies) on FINAL, ERROR, a ~16-min worker-death alarm, a ~60-min
# no-progress alarm, or the overall timeout.
#
# Exit 0: FINAL or ERROR seen (full status printed). Exit 1: worker-death alarm,
# no-progress alarm, or timeout (status printed).
#
# Anchors: mv.py status prints FINAL:/ERROR at line start; grep is anchored so
# log-tail lines (timestamped) cannot false-match. A FINAL line is honored only
# once final.mp4's mtime has advanced past the value captured at startup, so a
# redo that leaves a stale `final` key in state.json cannot false-exit the
# watcher while the worker is still rendering. The stall guard greps for
# 'worker: running'; if mv.py rewords that line the guard false-alarms
# (WORKER_NOT_RUNNING_16MIN_NO_FINAL) - verify against real status output before
# concluding the worker died.
#
# Timeout default 8 h: a full-length 1024x576 song (~29 x 8 s shots on the B50)
# renders in ~4.2 h, so shorter caps expire mid-render. The no-progress guard is
# the real hang detector: a new clip lands every ~8-10 min (~18 min with one
# black-clip retry), so 60 min without one means a hung GPU job even though the
# worker process is alive. The clip count is parsed from mv.py status itself,
# so the guard survives a clips-dir layout change.
set -u
RUN="${1:?usage: render_watch.sh <run_dir> [poll_seconds] [timeout_seconds]}"
MV="$(cd "$(dirname "$0")" && pwd)/mv.py"
POLL="${2:-120}"
END=$((SECONDS + ${3:-28800}))
FIN="$RUN/final.mp4"
BASE_MTIME=$(stat -c %Y "$FIN" 2>/dev/null || echo 0)
STALL=0
NOPROG_SEC=0
LAST_CLIPS=0
while [ "$SECONDS" -lt "$END" ]; do
  OUT="$(python3 "$MV" status "$RUN" 2>&1)"
  if printf '%s\n' "$OUT" | grep -qE '^ERROR'; then
    printf '%s\n' "$OUT"; exit 0
  fi
  if printf '%s\n' "$OUT" | grep -qE '^FINAL:'; then
    NOW_MTIME=$(stat -c %Y "$FIN" 2>/dev/null || echo 0)
    if [ "$NOW_MTIME" -gt "$BASE_MTIME" ]; then
      printf '%s\n' "$OUT"; exit 0
    fi
  fi
  if printf '%s\n' "$OUT" | grep -q 'worker: running'; then
    STALL=0
  else
    STALL=$((STALL + 1))
  fi
  if [ "$STALL" -ge 8 ]; then
    echo "WORKER_NOT_RUNNING_16MIN_NO_FINAL"
    printf '%s\n' "$OUT"; exit 1
  fi
  CLIPS=$(printf '%s\n' "$OUT" | grep -oE 'clips: [0-9]+' | head -1 | grep -oE '[0-9]+$')
  if [ -n "$CLIPS" ]; then
    if [ "$CLIPS" -gt "$LAST_CLIPS" ]; then
      NOPROG_SEC=0
      LAST_CLIPS="$CLIPS"
    else
      NOPROG_SEC=$((NOPROG_SEC + POLL))
    fi
  fi
  if [ "$NOPROG_SEC" -ge 3600 ]; then
    echo "NO_PROGRESS_60MIN (worker alive, clips stuck at $LAST_CLIPS)"
    printf '%s\n' "$OUT"; exit 1
  fi
  sleep "$POLL"
done
echo "WATCHER_TIMEOUT"
python3 "$MV" status "$RUN" 2>&1
exit 1
