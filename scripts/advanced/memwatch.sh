#!/bin/bash
# Run a command and log the memory (RSS) of its whole process tree (python + ampl + solver) every 30 s.
#
# Usage:
#   bash scripts/advanced/memwatch.sh mem_log.txt python3 scripts/advanced/diagnose_esom.py <case> --solver cplex
#   bash scripts/advanced/memwatch.sh mem_log.txt bash scripts/advanced/cluster_tests.sh 1 2
# The last line of the log gives the peak. Overhead: one `ps` call every 30 s (negligible).

LOG=$1; shift
INTERVAL=${MEMWATCH_INTERVAL:-30}

tree_rss() {  # total RSS (kB) of process $1 and all its descendants
  ps -eo pid=,ppid=,rss= | awk -v root="$1" '
    {par[$1]=$2; rss[$1]=$3}
    END {for (p in par) {q=p; while (q!=root && q>1) q=par[q]; if (q==root) s+=rss[p]}; print s+0}'
}

"$@" &
PID=$!
PEAK=0
while kill -0 $PID 2>/dev/null; do
  RSS=$(tree_rss $PID)
  [ "$RSS" -gt "$PEAK" ] && PEAK=$RSS
  echo "$(date '+%F %T') $((RSS/1024)) MB (peak $((PEAK/1024)) MB, free $(free -m | awk '/Mem:/{print $7}') MB)" >> "$LOG"
  sleep $INTERVAL
done
wait $PID; RC=$?
echo "peak memory: $((PEAK/1024)) MB, exit code $RC" | tee -a "$LOG"
exit $RC
