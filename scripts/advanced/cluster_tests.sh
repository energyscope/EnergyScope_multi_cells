#!/bin/bash
# Numerical tests of the solve of ESMC on a plain Linux server (no job scheduler).
# The cases are built from the Data folder with the current data and model (scripts/advanced/run_test_cases.py),
# solved, and one line per case is appended to case_studies/<regions>/test_results.csv.
#
# Usage (from the root of the repository, with the python environment of ESMC activated):
#   bash scripts/advanced/cluster_tests.sh 0 1 2        # runs tests 0, 1 and 2 one after the other
#   THREADS=8 bash scripts/advanced/cluster_tests.sh 1   # choose the number of threads (default 16)
#   REGIONS="BE DE ES FR NL PT IT CH" bash scripts/advanced/cluster_tests.sh 0   # other set of regions
# To follow the memory use, wrap it in memwatch.sh:
#   bash scripts/advanced/memwatch.sh mem_tests.txt bash scripts/advanced/cluster_tests.sh 0 1
#
# Tests (each one solves the fre and suf scenarios):
#   0: CPLEX, current options of ESMC (preset esmc)
#   1: CPLEX, current options + aggregator off (aggregate=0)
#   2: CPLEX, current options + aggregator off + looser barrier tolerance (comptol=1e-4)
#   3: Gurobi (preset default: barrier without crossover, convtol=1e-5)
#   4: CPLEX, preset esmc, on the 3 regions FR BE DE

N=${THREADS:-16}
PY=${PYTHON:-python3}
REG=${REGIONS:-"BE DE ES FR NL PT"}
RUN="$PY scripts/advanced/run_test_cases.py --scenarios fre suf --threads $N"

[ $# -eq 0 ] && { echo "give the test numbers (0-4), e.g.: bash $0 0 1"; exit 1; }

for T in "$@"; do
  echo "=== $(date) start test $T (threads $N)"
  case $T in
    0) $RUN --regions $REG --solver cplex  --preset esmc    --tag c_esmc ;;
    1) $RUN --regions $REG --solver cplex  --preset esmc    --tag c_agg0 --extra "aggregate=0" ;;
    2) $RUN --regions $REG --solver cplex  --preset esmc    --tag c_agg0_comp1e-4 --extra "aggregate=0 comptol=1e-4" ;;
    3) $RUN --regions $REG --solver gurobi --preset default --tag g_default ;;
    4) $RUN --regions FR BE DE --solver cplex --preset esmc --tag c_esmc ;;
    *) echo "unknown test $T"; continue ;;
  esac
  echo "=== $(date) end test $T"
done
