#!/bin/bash
# Numerical tests of the solve of ESMC on a plain Linux server (no job scheduler).
#
# Usage (from the root of the repository, with the python environment of ESMC activated):
#   bash scripts/advanced/cluster_tests.sh 0 1 2        # runs tests 0, 1 and 2 one after the other
#   THREADS=8 bash scripts/advanced/cluster_tests.sh 6   # choose the number of threads (default 16)
# To keep it running after closing the terminal:
#   nohup bash scripts/advanced/cluster_tests.sh 0 1 2 > tests_a.txt 2>&1 &
#
# Results:
#   - each test writes <case>/diagnostics/<tag>/{summary.txt, ampl_log.txt, solver_log.txt}
#   - test 8 (3 cells) appends lines to case_studies/FR_BE_DE/test_results.csv
#   - one line per test is appended to case_studies/cluster_tests_summary.txt

N=${THREADS:-16}
PY=${PYTHON:-python3}
SIX=case_studies/BE_DE_ES_FR_NL_PT/fre_update_dhn            # 6-cell case, as run on the cluster
SIXF=case_studies/BE_DE_ES_FR_NL_PT/fre_update_dhn_cpfilter   # same with c_p_t < 1e-4 set to 0
DIAG="$PY scripts/advanced/diagnose_esom.py"
SUMMARY=case_studies/cluster_tests_summary.txt

[ $# -eq 0 ] && { echo "give the test numbers (0-8), e.g.: bash $0 0 1 2"; exit 1; }

# filtered copy of the 6-cell case (made once)
if [ ! -f $SIXF/reg_technologies.dat ]; then
    $PY scripts/advanced/filter_cpt_dat.py $SIX $SIXF || exit 1
fi

for T in "$@"; do
  echo "=== $(date) start test $T (threads $N)"
  case $T in
    0) C=$SIX;  TAG=c_base;     $DIAG $C --solver cplex  --preset esmc    --threads $N --tag $TAG ;;  # reproduces the original run
    1) C=$SIXF; TAG=c_base;     $DIAG $C --solver cplex  --preset esmc    --threads $N --tag $TAG ;;  # effect of the filter alone
    2) C=$SIXF; TAG=c_dualsimp; $DIAG $C --solver cplex  --preset esmc    --threads $N --tag $TAG --extra "dualopt" ;;  # reliable feasible/infeasible verdict
    3) C=$SIXF; TAG=c_dense500; $DIAG $C --solver cplex  --preset esmc    --threads $N --tag $TAG --extra "bar:dense=500" ;;
    4) C=$SIXF; TAG=c_baralg1;  $DIAG $C --solver cplex  --preset esmc    --threads $N --tag $TAG --extra "baralg=1" ;;
    5) C=$SIXF; TAG=c_numeric;  $DIAG $C --solver cplex  --preset numeric --threads $N --tag $TAG ;;
    6) C=$SIXF; TAG=g_numeric;  $DIAG $C --solver gurobi --preset numeric --threads $N --tag $TAG ;;  # homogeneous barrier: proves infeasibility if any
    7) C=$SIXF; TAG=g_default;  $DIAG $C --solver gurobi --preset default --threads $N --tag $TAG ;;
    8) # 3-cell case built from the Data folder (fre then suf), with the current CPLEX settings
       $PY scripts/advanced/run_test_cases.py --regions FR BE DE --scenarios fre suf --solver cplex --preset esmc --threads $N
       echo "test 8 (3 cells): see case_studies/FR_BE_DE/test_results.csv" >> $SUMMARY
       continue ;;
    *) echo "unknown test $T"; continue ;;
  esac
  echo "test $T $C $TAG: $(grep -E 'solve_result:|objective:|_solve_elapsed|violation of Share_heat' $C/diagnostics/$TAG/summary.txt | tr '\n' ' ')" >> $SUMMARY
  echo "=== $(date) end test $T"
done
