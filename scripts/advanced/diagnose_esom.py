"""
Re-solve an existing case study (its .mod and .dat files) with diagnostic options.

The case-study folder written by Esmc (ESMC_model_AMPL.mod, ESMC_obj_TotalCost.mod, indep.dat, reg_*.dat)
is loaded as is: no preprocessing is redone, so the exact same problem as the original run is solved.

Examples
--------
# Gurobi barrier (PyPSA-Eur-like options), log with coefficient statistics
python scripts/advanced/diagnose_esom.py case_studies/BE_DE_ES_FR_NL_PT/fre_update_dhn --solver gurobi

# Same, and compute an IIS if the problem is infeasible, with constraint names in the outputs
python scripts/advanced/diagnose_esom.py <case_dir> --solver gurobi --iis --names

# CPLEX with the default options of Esmc.set_esom (to reproduce a run), more careful numerics
python scripts/advanced/diagnose_esom.py <case_dir> --solver cplex --preset numeric

Outputs (in <case_dir>/diagnostics/<tag>/):
    ampl_log.txt     AMPL log (model generation, presolve, solver output, solution check)
    solver_log.txt   native solver log (Gurobi only; contains the coefficient statistics)
    summary.txt      status, objective, timings
    iis.txt          constraints and variable bounds in the IIS (if --iis and infeasible)
"""
import argparse
import time
from pathlib import Path

from amplpy import AMPL

# constraints dropped by Esmc.set_esom with gwp_limit_overall=None, re_share_primary=None, f_perc=False
DEFAULT_DROP = ['Minimum_GWP_reduction_global', 'Minimum_RE_share', 'f_max_perc', 'f_min_perc']

# solution check of the AMPL MP drivers: warn only if both the absolute and relative violation are exceeded
SOL_CHECK = ['sol:chk:feastol=1e-2', 'sol:chk:feastolrel=1e-4']

PRESETS = {
    'gurobi': {
        # close to PyPSA-Eur 'gurobi-default'
        'default': ['alg:method=2', 'bar:crossover=0', 'bar:convtol=1e-5', 'tech:seed=123',
                    'pre:aggfill=0', 'pre:dual=0', "tech:optionnative='GURO_PAR_BARDENSETHRESH 200'"],
        # close to PyPSA-Eur 'gurobi-fallback' / 'gurobi-numeric-focus': homogeneous barrier is better at
        # proving infeasibility, numericfocus makes computations more careful (slower)
        'numeric': ['alg:method=2', 'bar:crossover=0', 'bar:convtol=1e-5', 'tech:seed=123',
                    'bar:homog=1', 'alg:numericfocus=2'],
        # options equivalent to the current CPLEX settings of Esmc.set_esom
        'esmc': ['alg:method=2', 'bar:crossover=0', 'bar:convtol=1e-5', 'pre:dual=0'],
    },
    'cplex': {
        # current default options of Esmc.set_esom
        'esmc': ['baropt', 'predual=-1', 'barstart=4', 'comptol=1e-5', 'crossover=0', 'bardisplay=1', 'display=2'],
        'default': ['baropt', 'predual=-1', 'barstart=4', 'comptol=1e-5', 'crossover=0', 'bardisplay=1', 'display=2'],
        # more careful numerics, more diagnostic output
        'numeric': ['baropt', 'predual=-1', 'barstart=4', 'comptol=1e-5', 'crossover=0', 'bardisplay=2',
                    'display=2', 'alg:numericalemphasis=1'],
    },
}


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('case_dir', type=Path, help='case-study folder containing the .mod and .dat files')
    p.add_argument('--solver', choices=['gurobi', 'cplex'], default='gurobi')
    p.add_argument('--preset', default='default', help='option preset: default, numeric or esmc')
    p.add_argument('--extra', default='', help='extra solver options, e.g. "bar:homog=1 tech:seed=1"')
    p.add_argument('--threads', type=int, default=0, help='0 = solver default (all cores, max 32 for Gurobi)')
    p.add_argument('--timelimit', type=float, default=172800)
    p.add_argument('--iis', action='store_true', help='compute an IIS if the problem is infeasible')
    p.add_argument('--names', action='store_true',
                   help='pass constraint/variable names to the solver (option auxfiles rc): names then appear '
                        'in the solution check, the IIS and exported models. Costs time and disk on big cases')
    p.add_argument('--writemodel', default='',
                   help='export the model in the solver format before solving, e.g. model.mps (small cases only)')
    p.add_argument('--drop', nargs='*', default=DEFAULT_DROP, help='constraints to drop (as in Esmc.set_esom)')
    p.add_argument('--tag', default='', help='name of the output sub-folder (default: <solver>_<preset>)')
    return p.parse_args()


def main():
    args = parse_args()
    case_dir = args.case_dir.resolve()
    tag = args.tag or f'{args.solver}_{args.preset}'
    out_dir = case_dir / 'diagnostics' / tag
    out_dir.mkdir(parents=True, exist_ok=True)

    # model and data files, in the same order as Esmc.set_esom
    td_dat = sorted(case_dir.glob('reg_*TD.dat'))
    if len(td_dat) != 1:
        raise FileNotFoundError(f'Expected exactly one reg_*TD.dat in {case_dir}, found {td_dat}')
    mod_files = [case_dir / 'ESMC_model_AMPL.mod', case_dir / 'ESMC_obj_TotalCost.mod']
    dat_files = [case_dir / 'indep.dat', td_dat[0]] + [case_dir / f for f in
                                                       ['reg_demands.dat', 'reg_exch.dat', 'reg_misc.dat',
                                                        'reg_resources.dat', 'reg_storage_power_to_energy.dat',
                                                        'reg_technologies.dat']]

    # solver options
    opts = list(PRESETS[args.solver][args.preset]) + SOL_CHECK
    opts.append(f'timelimit={args.timelimit:g}')
    if args.threads:
        opts.append(f'threads={args.threads}')
    if args.solver == 'gurobi':
        # outlev=1 prints the Gurobi log (incl. "Coefficient statistics") in the AMPL log, logfile keeps a copy
        opts += ['outlev=1', f'logfile="{(out_dir / "solver_log.txt").as_posix()}"']
    if args.iis:
        opts.append('iisfind=1')
    if args.writemodel:
        opts.append(f'writemodel="{(out_dir / args.writemodel).as_posix()}"')
    opts += args.extra.split()

    ampl = AMPL()
    ampl.setOption('solver', args.solver)
    for f in mod_files:
        ampl.read(str(f))
    for f in dat_files:
        ampl.readData(str(f))
    for c in args.drop:
        ampl.eval(f'drop {c};')

    ampl.setOption('log_file', str(out_dir / 'ampl_log.txt'))
    ampl.setOption('presolve', 200)
    ampl.setOption('show_stats', 1)
    ampl.setOption('times', 1)
    ampl.setOption('gentimes', 0)
    if args.names:
        ampl.setOption('auxfiles', 'rc')
    ampl.setOption(f'{args.solver}_options', ' '.join(opts))
    print(f'{args.solver}_options:', ' '.join(opts))

    t0 = time.time()
    ampl.solve()
    wall = time.time() - t0

    ampl.setOption('times', 0)
    ampl.setOption('show_stats', 0)
    result = ampl.getValue('solve_result')
    result_num = ampl.getValue('solve_result_num')
    message = ampl.getValue('solve_message')
    lines = [f'case: {case_dir}',
             f'solver: {args.solver}, preset: {args.preset}',
             f'options: {" ".join(opts)}',
             f'dropped constraints: {args.drop}',
             f'solve_result: {result} ({result_num})',
             f'solve_message: {message}',
             f'wall time (AMPL+solver) [s]: {wall:.1f}',
             f'_solve_elapsed_time [s]: {ampl.getValue("_solve_elapsed_time"):.1f}']
    if result_num < 200:
        lines.append(f'objective: {ampl.getValue("obj"):.6g}')
        # sanity check of the solution on a few bounded share variables
        for var in ['Share_heat_dhn', 'Share_mobility_public', 'Share_freight_train']:
            df = ampl.getData(f'{{c in REGIONS}} ({var}[c] - {var}[c].ub, {var}[c].lb - {var}[c])').toPandas()
            worst = df.max().max()
            lines.append(f'max bound violation of {var}: {worst:.3g}')

    if args.iis and 200 <= result_num < 300:
        iis_cons = ampl.getData('{i in 1.._ncons: _con[i].iis <> "non"} (_conname[i], _con[i].iis)').toPandas()
        iis_vars = ampl.getData('{j in 1.._nvars: _var[j].iis <> "non"} (_varname[j], _var[j].iis)').toPandas()
        with open(out_dir / 'iis.txt', 'w') as f:
            f.write(f'# {len(iis_cons)} constraints and {len(iis_vars)} variable bounds in the IIS\n')
            f.write('## constraints\n')
            f.write(iis_cons.to_string(index=False, header=False) + '\n')
            f.write('## variables (bound in the IIS: low, upp or fix)\n')
            f.write(iis_vars.to_string(index=False, header=False) + '\n')
        lines.append(f'IIS: {len(iis_cons)} constraints, {len(iis_vars)} variable bounds -> {out_dir / "iis.txt"}')

    summary = '\n'.join(lines)
    print(summary)
    (out_dir / 'summary.txt').write_text(summary + '\n')
    ampl.close()


if __name__ == '__main__':
    main()
