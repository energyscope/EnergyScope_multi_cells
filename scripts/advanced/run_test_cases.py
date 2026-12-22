"""
Build and solve small test cases (a subset of regions) with the same scenario settings as run_esmc.py,
to test feasibility and numerics before launching the full European model.

Scenarios (same data modifications as in run_esmc.py):
    fre : fully renewable (fossil-free, nuclear-free, no FT gasoline/diesel)
    suf : fre + low demands (Low_demands_2050.csv) and no short haul flights

Examples
--------
python scripts/advanced/run_test_cases.py --regions BE --scenarios fre suf
python scripts/advanced/run_test_cases.py --regions FR BE DE --scenarios fre --solver gurobi --preset default
# on the cluster, e.g. 12 regions
python scripts/advanced/run_test_cases.py --regions BE DE ES FR NL PT IT AT CH DK GB IE --scenarios fre suf

Each case is written in case_studies/<regions joined by _>/<scenario>_<tag>/ and a line is appended to
case_studies/<regions joined by _>/test_results.csv (scenario, solver, preset, status, objective, times).
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

project_dir = Path(__file__).parents[2]
sys.path.insert(0, str(project_dir))
sys.path.insert(0, str(Path(__file__).parent))
from esmc import Esmc
from esmc.common import CSV_SEPARATOR
from diagnose_esom import PRESETS, SOL_CHECK

NO_IMPORTS = ['GASOLINE', 'DIESEL', 'LFO', 'JET_FUEL', 'GAS', 'COAL', 'H2', 'AMMONIA', 'METHANOL']
FT_TO_DROP = ['BIOMASS_TO_GASOLINE', 'BIOMASS_TO_DIESEL', 'BIOWASTE_TO_GASOLINE', 'BIOWASTE_TO_DIESEL',
              'POWER_TO_GASOLINE', 'POWER_TO_DIESEL', 'H2_TO_GASOLINE', 'H2_TO_DIESEL']


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--regions', nargs='+', required=True)
    p.add_argument('--scenarios', nargs='+', default=['fre'], choices=['fre', 'suf'])
    p.add_argument('--solver', choices=['cplex', 'gurobi'], default='cplex')
    p.add_argument('--preset', default='esmc', help='solver option preset from diagnose_esom.PRESETS')
    p.add_argument('--extra', default='', help='extra solver options')
    p.add_argument('--threads', type=int, default=0)
    p.add_argument('--timelimit', type=float, default=172800)
    p.add_argument('--tds', type=int, default=16)
    p.add_argument('--year', type=int, default=2050)
    p.add_argument('--tag', default='', help='suffix of the case-study name (default: <solver>_<preset>)')
    p.add_argument('--min-cp', type=float, default=1e-4,
                   help='capacity factors of the TDs below this value are set to 0 (0 deactivates the filter)')
    p.add_argument('--no-outputs', action='store_true', help='do not post-process and print the results')
    return p.parse_args()


def apply_scenario(my_model, scenario):
    my_model.ref_region.data['Technologies'] = my_model.ref_region.data['Technologies'].drop(index=FT_TO_DROP)
    my_model.data_indep['Layers_in_out'] = my_model.data_indep['Layers_in_out'].drop(index=FT_TO_DROP)
    for r_code, region in my_model.regions.items():
        region.data['Resources'].loc[NO_IMPORTS, 'avail_exterior'] = 0
        region.data['Technologies'].loc['NUCLEAR', 'f_min'] = 0
        region.data['Technologies'].loc['NUCLEAR', 'f_max'] = 0
        region.data['Technologies'] = region.data['Technologies'].drop(index=FT_TO_DROP)
    if scenario == 'suf':
        ld_all = pd.read_csv(project_dir / 'Data' / 'exogenous_data' / 'regions' / 'Low_demands_2050.csv',
                             header=0, index_col=[0, 1], sep=CSV_SEPARATOR) * 1000
        for r_code, region in my_model.regions.items():
            region.data['Demands'].update(ld_all.loc[(r_code, slice(None)), :].droplevel(level=0, axis=0))
            region.data['Misc']['share_short_haul_flights_min'] = 0
            region.data['Misc']['share_short_haul_flights_max'] = 1e-4


def main():
    args = parse_args()
    tag = args.tag or f'{args.solver}_{args.preset}'
    opts = list(PRESETS[args.solver][args.preset]) + SOL_CHECK + [f'timelimit={args.timelimit:g}']
    if args.threads:
        opts.append(f'threads={args.threads}')
    if args.solver == 'gurobi':
        opts.append('outlev=1')
    opts += args.extra.split()

    for i, scenario in enumerate(args.scenarios):
        case = f'{scenario}_{tag}'
        config = {'case_study': case, 'comment': f'test case {scenario}, {args.solver} {args.preset}',
                  'regions_names': args.regions, 'gwp_limit_overall': None, 're_share_primary': None,
                  'f_perc': False, 'year': args.year}
        my_model = Esmc(config, nbr_td=args.tds)
        my_model.read_data_indep()
        my_model.init_regions()
        apply_scenario(my_model, scenario)

        # the typical days do not depend on the scenario: cluster once, then read
        td_file = my_model.dat_dir / f'TD_of_days_{args.tds}.out'
        algo = 'read' if (i > 0 or td_file.exists()) else 'kmedoid'
        my_model.init_ta(algo=algo)
        my_model.print_td_data(min_cp=args.min_cp)
        my_model.print_data(indep=True)

        ampl_options = {'show_stats': 3, 'log_file': str(my_model.cs_dir / 'log.txt'), 'presolve': 200,
                        'times': 1, 'gentimes': 0, f'{args.solver}_options': ' '.join(opts)}
        my_model.set_esom(ampl_options=ampl_options, solver=args.solver)
        my_model.solve_esom()
        t = my_model.esom.t  # [ampl_elapsed_time, solve_elapsed_time, solve_result_num]
        message = my_model.esom.ampl.get_value('solve_message').replace('\n', ' ')
        obj = my_model.esom.ampl.get_value('obj') if t[2] < 200 else float('nan')

        if not args.no_outputs and t[2] < 200:
            save_hourly = ['Resources', 'Exchanges', 'Assets', 'Storage', 'Curt']
            my_model.get_year_results(save_hourly=save_hourly)
            my_model.prints_esom(inputs=True, outputs=True, solve_info=True, save_hourly=save_hourly)

        res_file = my_model.cs_dir.parent / 'test_results.csv'
        new = not res_file.exists()
        with open(res_file, 'a', newline='') as f:
            w = csv.writer(f)
            if new:
                w.writerow(['datetime', 'case', 'regions', 'tds', 'solver', 'options', 'solve_result_num',
                            'solve_message', 'objective', 'solve_time_s'])
            w.writerow([datetime.now().isoformat(timespec='seconds'), case, ' '.join(args.regions), args.tds,
                        args.solver, ' '.join(opts), t[2], message, obj, round(t[1], 1)])
        print(f'{case}: solve_result_num={t[2]}, objective={obj}, solve time={t[1]:.0f}s, {message}')
        my_model.esom.ampl.close()


if __name__ == '__main__':
    main()
