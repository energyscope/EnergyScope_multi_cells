"""
Update 'share_heat_dhn_max' in Data/<year>/<country>/Misc.json from
Data/exogenous_data/regions/shares_dhn.xlsx
(source: https://www.nature.com/articles/s44359-025-00076-8, Fig3).

share_heat_dhn_max = DH_TWh / Total_Demand_TWh
The reference region (02_REF_REGION) gets the share of the total over all countries in the file.
"""
import json
from pathlib import Path

import pandas as pd

years = [2035, 2050]
n_digits = 2

# mapping of EU+ countries if no data in data sources (same as in generate_ts.py)
mapping_eu_plus = {'AL': 'GR',
                   'BA': 'HR',
                   'ME': 'HR',
                   'MK': 'BG',
                   'RS': 'RO',
                   'XK': 'BG'}
# countries outside the data source and outside mapping_eu_plus
# (same proxies as in generate_ts.py and compute_low_demand.py)
mapping_other = {'CH': 'AT',
                 'NO': 'SE'}

# path
project_dir = Path(__file__).parents[2]
data_dir = project_dir / 'Data'
ex_data_dir = data_dir / 'exogenous_data'

# read data
dhn = pd.read_excel(ex_data_dir / 'regions' / 'shares_dhn.xlsx', usecols='A:D')
dhn = dhn.dropna(subset=['Code']).set_index('Code')
dhn = dhn.loc[dhn.index.str.len() == 2, :]  # drop source lines
dhn = dhn.rename(index={'CR': 'HR', 'EL': 'GR', 'UK': 'GB'})
dhn = dhn[['Total_Demand_TWh', 'DH_TWh']].astype(float)

shares = (dhn['DH_TWh'] / dhn['Total_Demand_TWh'])
for r, r_proxy in {**mapping_eu_plus, **mapping_other}.items():
    shares[r] = shares[r_proxy]
shares['02_REF_REGION'] = dhn['DH_TWh'].sum() / dhn['Total_Demand_TWh'].sum()
shares = shares.round(n_digits)


def update_misc(misc_file: Path, value: float):
    text = misc_file.read_text()
    misc = json.loads(text)
    # keep the indentation and key order of the existing file
    indent = len(text.splitlines()[1]) - len(text.splitlines()[1].lstrip())
    was_sorted = list(misc.keys()) == sorted(misc.keys())
    old = misc.get('share_heat_dhn_max')
    misc['share_heat_dhn_max'] = value
    if was_sorted:
        misc = dict(sorted(misc.items()))
    misc_file.write_text(json.dumps(misc, indent=indent))
    return old


for y in years:
    print(f'--- {y} ---')
    for r_dir in sorted((data_dir / str(y)).iterdir()):
        misc_file = r_dir / 'Misc.json'
        if not misc_file.is_file() or r_dir.name in ['00_INDEP', '01_EXCH']:
            continue
        if r_dir.name not in shares.index:
            print(f'{r_dir.name}: no data, skipped')
            continue
        old = update_misc(misc_file, float(shares[r_dir.name]))
        print(f'{r_dir.name}: {old} -> {shares[r_dir.name]}')
