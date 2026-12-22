#!/bin/bash
# Overnight tests of formulation, solver options and data conditioning on a small multi-region case
# (default: BE DE FR, 2050, fre). The tests run one after the other, each solve is limited to TL seconds.
# Results: one line per test in case_studies/<regions>/solve_tests.csv
# (solve result, objective, times, peak memory, presolved size). Nothing else is saved (no outputs).
#
# Usage (from the root of the repository, Git Bash on Windows or bash on Linux):
#   bash scripts/advanced/night_tests.sh                    # all tests, in the order below
#   bash scripts/advanced/night_tests.sh base exch agg0     # only some tests
#   THREADS=8 TL=3600 REGIONS="BE NL" bash scripts/advanced/night_tests.sh
#
# Tests (in order of priority):
#   gen   : generation only (AMPL time, memory, presolved size) of the model and of its sparse variants
#   base  : CPLEX, options of ESMC (reference)
#   exch  : CPLEX, exchanges only between neighbours (v3_exch, same objective as base expected)
#   ext   : CPLEX, AMPL closed during the solve (external solve: memory of each phase)
#   agg0  : CPLEX, aggregator off (aggregate=0)
#   dense : CPLEX, dense column threshold 500 (bar:dense=500)
#   scale : CPLEX, aggressive scaling (scale=1)
#   cnum  : CPLEX, numerical emphasis (preset numeric)
#   cp3   : data conditioning: case rebuilt with capacity factors < 1e-3 set to 0 (instead of 1e-4)
#   gnum  : Gurobi, homogeneous barrier and numericfocus=2 (preset numeric)
#   gdef  : Gurobi, barrier without crossover (preset default); its log gives the coefficient ranges

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT" || exit 1
if [ -x .venv/Scripts/python.exe ]; then              # Windows, virtual environment of the repository
  PY=${PYTHON:-.venv/Scripts/python.exe}
  export PATH="$ROOT/.venv/Lib/site-packages/ampl_module_base/bin:$PATH"   # AMPL licence
else
  PY=${PYTHON:-python3}
fi
N=${THREADS:-4}
TL=${TL:-3600}
REG=${REGIONS:-"BE DE FR"}
DIR=case_studies/$(echo $REG | tr ' ' '\n' | sort | paste -sd_)
CASE=$DIR/fre_night
ST="$PY scripts/advanced/solve_test.py $CASE --threads $N --timelimit $TL"
TESTS=${*:-gen base exch ext agg0 dense scale cnum cp3 gnum gdef}

build() {  # build <tag> <min_cp>: writes the case from the Data folder (current data and model), no solve
  echo "=== $(date) build $DIR/fre_$1 (min_cp $2)"
  $PY scripts/advanced/run_test_cases.py --regions $REG --scenarios fre --solver cplex --preset esmc \
      --threads $N --timelimit 1 --no-outputs --min-cp $2 --tag $1 > $DIR/build_$1.txt 2>&1
  [ -f $DIR/fre_$1/reg_technologies.dat ] || { echo "build of fre_$1 failed, see $DIR/build_$1.txt"; exit 1; }
}

mkdir -p $DIR
[ -f $CASE/reg_technologies.dat ] || build night 1e-4
[ -f $CASE/variants/v3_exch.mod ] || $PY scripts/advanced/make_sparse_variants.py $CASE/ESMC_model_AMPL.mod $CASE/variants || exit 1

for T in $TESTS; do
  echo "=== $(date) start $T"
  case $T in
    gen)   for v in v0_base v1_lio v2_res v3_exch v4_all; do
             $ST --mode generate --mod $CASE/variants/$v.mod --tag gen_$v | tail -1
           done ;;
    base)  $ST --tag c_base | tail -1 ;;
    exch)  $ST --mod $CASE/variants/v3_exch.mod --tag c_exch | tail -1 ;;
    ext)   $ST --mode external --tag c_external | tail -1 ;;
    agg0)  $ST --extra "aggregate=0" --tag c_agg0 | tail -1 ;;
    dense) $ST --extra "bar:dense=500" --tag c_dense500 | tail -1 ;;
    scale) $ST --extra "scale=1" --tag c_scale1 | tail -1 ;;
    cnum)  $ST --preset numeric --tag c_numeric | tail -1 ;;
    cp3)   [ -f $DIR/fre_night_cp3/reg_technologies.dat ] || build night_cp3 1e-3
           $PY scripts/advanced/solve_test.py $DIR/fre_night_cp3 --threads $N --timelimit $TL --tag c_base_cp3 | tail -1 ;;
    gnum)  $ST --solver gurobi --preset numeric --tag g_numeric | tail -1 ;;
    gdef)  $ST --solver gurobi --preset default --tag g_default | tail -1 ;;
    *)     echo "unknown test $T" ;;
  esac
  echo "=== $(date) end $T"
done
echo "results in $DIR/solve_tests.csv"
