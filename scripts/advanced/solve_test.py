# -*- coding: utf-8 -*-
"""
Solve an existing case (folder with the .mod and .dat files written by ESMC) and measure time and peak memory.

Three modes:
* generate : only generate and presolve the problem in AMPL (size of the problem, AMPL time and memory).
* ampl     : solve from AMPL (as Esmc.solve_esom does): AMPL stays in memory while the solver runs.
* external : AMPL writes the problem (.nl file) and is closed, the solver runs alone on the .nl file,
             then AMPL generates the model again and reads the solution (.sol file).
             The memory peak is max(AMPL, solver) instead of AMPL + solver, at the cost of a second generation.

A line per run is appended to <case_dir>/../solve_tests.csv.

Usage (from the root of the repository):
    python scripts/advanced/solve_test.py case_studies/BE/fre_v5 --mode external --threads 4
    python scripts/advanced/solve_test.py <case_dir> --mod <variant.mod> --extra "aggregate=0" --tag agg0

@author: Paolo Thiran
"""
import argparse
import csv
import os
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil
from amplpy import AMPL

from diagnose_esom import DEFAULT_DROP, PRESETS, SOL_CHECK


class PeakMemory:
    """Follow the peak resident memory of the current process and all its children (AMPL, solver)."""

    def __init__(self, dt=0.5):
        self.dt, self.peak, self._stop = dt, 0, False
        self._th = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        me = psutil.Process()
        while not self._stop:
            rss = 0
            try:
                procs = [me] + me.children(recursive=True)
            except Exception:
                procs = [me]
            for p in procs:  # each process separately: one that ends or cannot be read does not cancel the sample
                try:
                    rss += p.memory_info().rss
                except Exception:
                    pass
            self.peak = max(self.peak, rss)
            time.sleep(self.dt)

    def __enter__(self):
        self._th.start()
        return self

    def __exit__(self, *exc):
        self._stop = True
        self._th.join()


def solver_binary(solver):
    """Path of the solver driver installed with amplpy (ampl_module_<solver>), or the one in the PATH."""
    try:
        mod = __import__(f'ampl_module_{solver}')
        for name in (solver, solver + '.exe'):
            p = Path(mod.bin_dir) / name
            if p.exists():
                return str(p)
    except ImportError:
        pass
    return solver


def load(case_dir, mod, drop, solver, opts):
    td_dat = sorted(case_dir.glob('reg_*TD.dat'))
    if len(td_dat) != 1:
        raise FileNotFoundError(f'Expected exactly one reg_*TD.dat in {case_dir}, found {td_dat}')
    ampl = AMPL()
    ampl.setOption('solver', solver)
    ampl.read(str(mod))
    ampl.read(str(case_dir / 'ESMC_obj_TotalCost.mod'))
    for f in ['indep.dat', td_dat[0].name, 'reg_demands.dat', 'reg_exch.dat', 'reg_misc.dat', 'reg_resources.dat',
              'reg_storage_power_to_energy.dat', 'reg_technologies.dat']:
        ampl.readData(str(case_dir / f))
    for c in drop:
        ampl.eval(f'drop {c};')
    ampl.setOption('presolve', 200)
    ampl.setOption(f'{solver}_options', ' '.join(opts))
    return ampl


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('case_dir', type=Path)
    p.add_argument('--mode', choices=['generate', 'ampl', 'external'], default='ampl')
    p.add_argument('--mod', type=Path, default=None, help='model file (default: the one of the case)')
    p.add_argument('--solver', choices=['cplex', 'gurobi'], default='cplex')
    p.add_argument('--preset', default='esmc')
    p.add_argument('--extra', default='', help='extra solver options')
    p.add_argument('--threads', type=int, default=0)
    p.add_argument('--timelimit', type=float, default=172800)
    p.add_argument('--drop', nargs='*', default=DEFAULT_DROP)
    p.add_argument('--tag', default='')
    args = p.parse_args()

    case_dir = args.case_dir.resolve()
    mod = (args.mod or case_dir / 'ESMC_model_AMPL.mod').resolve()
    tag = args.tag or f'{args.solver}_{args.preset}_{args.mode}'
    opts = list(PRESETS[args.solver][args.preset]) + SOL_CHECK + [f'timelimit={args.timelimit:g}']
    if args.threads:
        opts.append(f'threads={args.threads}')
    if args.solver == 'gurobi':
        opts.append('outlev=1')  # log of the solver (coefficient ranges, barrier iterations)
    opts += args.extra.split()
    work = case_dir / 'solve_tests' / tag
    work.mkdir(parents=True, exist_ok=True)
    times, peaks = {}, {}
    size = ''

    if args.mode == 'generate':
        with PeakMemory() as pm:
            t0 = time.time()
            ampl = load(case_dir, mod, args.drop, args.solver, opts)
            ampl.setOption('show_stats', 1)
            out = ampl.get_output(f'write ("b" & "{(work / "esmc").as_posix()}");')
            times['generate'] = time.time() - t0
        peaks['generate'] = pm.peak
        m = re.search(r'Adjusted problem:\s*(\d+) variables.*?(\d+) constraints.*?(\d+) nonzeros', out, re.S)
        size = 'vars={} cons={} nnz={}'.format(*m.groups()) if m else '?'
        print(out)
    elif args.mode == 'ampl':
        with PeakMemory() as pm:
            t0 = time.time()
            ampl = load(case_dir, mod, args.drop, args.solver, opts)
            ampl.setOption('log_file', str(work / 'log.txt'))
            ampl.solve()
            times['total'] = time.time() - t0
        peaks['total'] = pm.peak
    else:
        stub = work / 'esmc'
        # 1. generate and write the problem, then close AMPL
        with PeakMemory() as pm:
            t0 = time.time()
            ampl = load(case_dir, mod, args.drop, args.solver, opts)
            ampl.eval(f'write ("b" & "{stub.as_posix()}");')
            ampl.close()
            times['write'] = time.time() - t0
        peaks['write'] = pm.peak
        # 2. solver alone on the .nl file (the options are given by the environment variable <solver>_options)
        env = dict(os.environ, **{f'{args.solver}_options': ' '.join(opts)})
        with PeakMemory() as pm, open(work / 'solver_log.txt', 'w') as log:
            t0 = time.time()
            subprocess.run([solver_binary(args.solver), str(stub), '-AMPL'], env=env, stdout=log,
                           stderr=subprocess.STDOUT, check=False)
            times['solve'] = time.time() - t0
        peaks['solve'] = pm.peak
        # 3. generate again and read the solution
        with PeakMemory() as pm:
            t0 = time.time()
            ampl = load(case_dir, mod, args.drop, args.solver, opts)
            ampl.eval(f'solution "{stub.as_posix()}.sol";')
            times['read'] = time.time() - t0
        peaks['read'] = pm.peak

    if args.mode == 'generate':
        result, obj, message = 'generated', float('nan'), ''
    else:
        result = ampl.get_value('solve_result')
        obj = ampl.get_value('obj')
        message = ampl.get_value('solve_message').replace('\n', ' ')
    ampl.close()
    for f in list(work.glob('esmc.nl')) + list(work.glob('esmc.sol')):  # problem and solution files can be big
        f.unlink()

    line = {'datetime': datetime.now().isoformat(timespec='seconds'), 'case': case_dir.name, 'tag': tag,
            'mode': args.mode, 'mod': mod.name, 'solver': args.solver, 'options': ' '.join(opts),
            'solve_result': result, 'objective': obj, 'message': message,
            'presolved_size': size, 'times_s': ' '.join(f'{k}={v:.0f}' for k, v in times.items()),
            'peak_mem_GB': ' '.join(f'{k}={v / 1e9:.2f}' for k, v in peaks.items())}
    res_file = case_dir.parent / 'solve_tests.csv'
    new = not res_file.exists()
    with open(res_file, 'a', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(line))
        if new:
            w.writeheader()
        w.writerow(line)
    print(' | '.join(f'{k}: {v}' for k, v in line.items() if k not in ('options', 'message')))


if __name__ == '__main__':
    main()
