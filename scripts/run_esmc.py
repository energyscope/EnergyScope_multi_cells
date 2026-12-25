"""
Runs EnergyScope multi-cells on EU34 in 2050 for the scenarios of the paper and their near-optimal explorations.

Usage (from the repository root):
    python3 scripts/run_esmc.py                    # the cases listed below, one after the other
    python3 scripts/run_esmc.py fre suf            # only these cases
    python3 scripts/run_esmc.py fre_epsilon_elec_grid --ta read --threads 16

A near-optimal case (<scenario>_epsilon_<direction>) needs the optimal cost of its scenario: it is written in
case_studies/<regions>/costs_opt.json at the end of the optimum run of the scenario.
To run many cases one after the other in separate processes, with retries, see scripts/run_campaign.py.
"""
import argparse
import json
import sys
import traceback
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from esmc import Esmc
from esmc.common import eu34_country_code_iso3166_alpha2, CSV_SEPARATOR

# ---------------------------------------------------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------------------------------------------------
# cases run by default: scenario or scenario_epsilon_direction
cases = ['fre', 'suf', 'nua']

# full names of the scenarios and of the near-optimal directions
scenario_names = {'fre': 'Fully renewable', 'suf': 'Sufficiency', 'nua': 'Nuclear Ambitious'}
epsilon_names = {'epsilon_onshore_re': 'Onshore renewables', 'epsilon_local_biomass': 'Biomass use',
                 'epsilon_elec_grid': 'Electricity grid'}

# allowed deviation from the optimal cost in the near-optimal explorations
epsilon = 0.05

no_imports = ['GASOLINE', 'DIESEL', 'LFO', 'JET_FUEL', 'GAS', 'COAL', 'H2', 'AMMONIA', 'METHANOL']

# number of typical days (check that tse<0.22)
tds = 16

# specify ampl_path (set None if ampl is in Path environment variable or the path to ampl if not)
ampl_path = None

# info to switch off unused constraints
gwp_limit_overall = None
re_share_primary = None
f_perc = False

save_hourly = ['Resources', 'Exchanges', 'Assets', 'Storage', 'Curt']

ft_to_drop = ['BIOMASS_TO_GASOLINE', 'BIOMASS_TO_DIESEL', 'BIOWASTE_TO_GASOLINE', 'BIOWASTE_TO_DIESEL',
              'POWER_TO_GASOLINE', 'POWER_TO_DIESEL', 'H2_TO_GASOLINE', 'H2_TO_DIESEL']

# ---------------------------------------------------------------------------------------------------------------------
# Command line options (all optional)
# ---------------------------------------------------------------------------------------------------------------------
p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('cases', nargs='*', default=cases)
p.add_argument('--threads', type=int, default=32, help='solver threads (the cluster has 36 cores, shared)')
p.add_argument('--ta', choices=['kmedoid', 'read'], default=None,
               help='typical days: select them (kmedoid) or read them (default: kmedoid for the first case, then read)')
p.add_argument('--extra-options', default='', help='extra solver options, e.g. "baralg=1"')
p.add_argument('--external', action='store_true', help='close AMPL during the solve to free its memory')
p.add_argument('--regions', nargs='*', default=None, help='regions (default: EU34), for tests')
p.add_argument('--tag', default='', help='suffix of the case study directories, for tests')
args = p.parse_args()

regions = list(args.regions) if args.regions else list(eu34_country_code_iso3166_alpha2)

# exit codes, used by run_campaign.py
NOT_SOLVED, TIME_LIMIT, OUTPUTS_FAILED = 2, 3, 4

# ---------------------------------------------------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------------------------------------------------
for i, c in enumerate(args.cases):

    # scenario and near-optimal direction, e.g. 'fre_epsilon_elec_grid' -> 'fre', 'epsilon_elec_grid'
    scenario, _, direction = c.partition('_')
    name = scenario_names.get(scenario, scenario)
    if direction:
        name += ' - near-optimal: ' + epsilon_names.get(direction, direction)
    print(c, ':', name, flush=True)

    # define configuration
    config = {'case_study': c + args.tag,
              'comment': name,
              'regions_names': list(regions),
              'gwp_limit_overall': gwp_limit_overall,
              're_share_primary': re_share_primary,
              'f_perc': f_perc,
              'year': 2050}

    # initialize EnergyScope Multi-cells framework
    my_model = Esmc(config, nbr_td=tds)

    # read the indep data
    my_model.read_data_indep()

    # initialize the different regions and reads their data
    my_model.init_regions()

    # update some data
    my_model.ref_region.data['Technologies'] = my_model.ref_region.data['Technologies'].drop(index=ft_to_drop)
    my_model.data_indep['Layers_in_out'] = my_model.data_indep['Layers_in_out'].drop(index=ft_to_drop)
    # force to be 100% renewable
    for r_code, region in my_model.regions.items():
        # fossil-free
        region.data['Resources'].loc[no_imports, 'avail_exterior'] = 0
        # nuclear free
        region.data['Technologies'].loc['NUCLEAR', 'f_min'] = 0
        region.data['Technologies'].loc['NUCLEAR', 'f_max'] = 0

        # drop FT GASOLINE and FT DIESEL for clarity
        region.data['Technologies'] = region.data['Technologies'].drop(index=ft_to_drop)

    # according to scenario change some inputs
    if scenario == 'suf':
        # read low demand
        ld_all = pd.read_csv(my_model.project_dir / 'Data' / 'exogenous_data' / 'regions' / 'Low_demands_2050.csv',
                             header=0, index_col=[0, 1], sep=CSV_SEPARATOR) * 1000
        for r_code, region in my_model.regions.items():
            # update demand in each region
            region.data['Demands'].update(ld_all.loc[(r_code, slice(None)), :].droplevel(level=0, axis=0))
            # no short haul flights
            region.data['Misc']['share_short_haul_flights_min'] = 0
            region.data['Misc']['share_short_haul_flights_max'] = 1e-4
    elif scenario == 'nua':
        # read nuclear projections
        nuc_all = pd.read_csv(my_model.project_dir / 'Data' / 'exogenous_data' / 'regions' / 'nuclear_2050.csv',
                              header=0, index_col=0, sep=CSV_SEPARATOR)
        for r_code, region in my_model.regions.items():
            # force to install nuclear
            region.data['Technologies'].loc['NUCLEAR_SMR', 'f_min'] = nuc_all.loc[r_code, 'Nuclear']
            region.data['Technologies'].loc['NUCLEAR_SMR', 'f_max'] = nuc_all.loc[r_code, 'Nuclear'] + 1e-4

    # optimal costs of the scenarios, written at the end of their optimum run (see below)
    costs_file = my_model.cs_dir.parent / ('costs_opt' + args.tag + '.json')

    # for near-optimal space exploration with epsilon optimality
    mod_path = list()
    if direction:
        with open(costs_file) as f:
            obj = json.load(f)[scenario]
        print('total_cost_optimum of', scenario, obj, flush=True)
        my_model.data_indep['Misc_indep']['total_cost_optimum'] = obj
        my_model.data_indep['Misc_indep']['epsilon'] = epsilon
        # the epsilon model replaces the objective of the total cost
        mod_path = [my_model.cs_dir / 'ESMC_model_AMPL.mod',
                    my_model.cs_dir / 'epsilon_models' / (direction + '.mod')]
        mod_path[1].parent.mkdir(parents=True, exist_ok=True)

    if direction == 'epsilon_onshore_re':
        my_model.data_indep['Misc_indep']['power_density_won'] = 0.0088
        my_model.sets['ONSHORE_RE'] = ['PV_UTILITY', 'PT_POWER_BLOCK', 'ST_POWER_BLOCK', 'WIND_ONSHORE']
    elif direction == 'epsilon_local_biomass':
        my_model.sets['BIOMASS'] = ['WOOD', 'WET_BIOMASS', 'ENERGY_CROPS_2', 'BIOMASS_RESIDUES', 'BIOWASTE']

    # Initialize and solve the temporal aggregation algorithm:
    # if already run, set algo='read' to read the solution of the clustering
    # else, set algo='kmedoid' to run kmedoid clustering algorithm to choose typical days (TDs)
    ta = args.ta or ('kmedoid' if i == 0 else 'read')
    my_model.init_ta(algo=ta, ampl_path=ampl_path)

    # Print the time related data of the energy system optimization model using the TDs to represent it
    my_model.print_td_data()

    # Print data
    my_model.print_data(indep=True)

    # Set the Energy System Optimization Model (ESOM) as an ampl formulated problem
    my_model.set_esom(ampl_path=ampl_path, mod_path=mod_path, threads=args.threads,
                      extra_options=args.extra_options.split())

    # Solving the ESOM
    my_model.solve_esom(external=args.external)

    # stop if not solved: solve_result_num 0-99 solved, 100-199 solved?, 200-399 infeasible or unbounded,
    # 400-499 limit, 500+ failure, -1 unknown (e.g. barrier stopped by the time limit without crossover)
    result = my_model.esom.ampl.getData('solve_result_num;').toList()[0]
    if not 0 <= result < 200:
        (my_model.cs_dir / 'outputs').mkdir(parents=True, exist_ok=True)
        my_model.prints_esom(inputs=False, outputs=False, solve_info=True)
        my_model.esom.ampl.close()
        # time limit of the solver (the last timelimit in its options) reached?
        solver_options = my_model.esom.options.get('cplex_options', '').split()
        timelimits = [float(o.split('=')[1]) for o in solver_options if o.startswith('timelimit=')]
        time_limit = (400 <= result < 500) or (timelimits and my_model.esom.t[1] >= 0.99 * timelimits[-1])
        print(c, 'NOT SOLVED, solve_result_num =', result, '(time limit)' if time_limit else '', flush=True)
        sys.exit(TIME_LIMIT if time_limit else NOT_SOLVED)

    # write the optimal cost of the scenario, for its near-optimal runs
    if not direction:
        try:
            with open(costs_file) as f:
                costs = json.load(f)
        except FileNotFoundError:
            costs = dict()
        costs[scenario] = my_model.esom.ampl.getValue('sum{c in REGIONS} TotalCost[c]')
        with open(costs_file, 'w') as f:
            json.dump(costs, f, indent=2)
        print('Optimal cost of', scenario, costs[scenario], 'written in', costs_file, flush=True)

    # Getting and printing year results
    # (an error here does not mean that the case is not solved: exit code OUTPUTS_FAILED, not solved again)
    try:
        my_model.get_year_results(save_hourly=save_hourly)
        my_model.prints_esom(inputs=True, outputs=True, solve_info=True, save_hourly=save_hourly)
    except Exception:
        traceback.print_exc()
        my_model.esom.ampl.close()
        print(c, 'SOLVED, but the outputs failed', flush=True)
        sys.exit(OUTPUTS_FAILED)

    # delete ampl object to free resources
    my_model.esom.ampl.close()
