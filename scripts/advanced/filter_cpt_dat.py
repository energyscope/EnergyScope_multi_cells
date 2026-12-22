"""
Copy a case-study folder and set the hourly capacity factors (param c_p_t in reg_*TD.dat) below a threshold to 0.

Quick way to test the effect of filtering very small capacity factors on an existing case, without regenerating
the time series (generate_ts.py now applies the same filter at the source, with the same default threshold).

Example
-------
python scripts/advanced/filter_cpt_dat.py case_studies/eu34/fre_update_dhn case_studies/eu34/fre_update_dhn_cpfilter
python scripts/advanced/diagnose_esom.py case_studies/eu34/fre_update_dhn_cpfilter --solver cplex --preset esmc
"""
import argparse
import re
import shutil
from pathlib import Path


def filter_cpt(td_dat: Path, min_cp: float) -> int:
    lines = td_dat.read_text().splitlines(keepends=True)
    inside, n = False, 0
    for k, line in enumerate(lines):
        if 'param' in line[:12]:
            inside = 'c_p_t' in line
        # data rows of c_p_t start with the hour number; header rows ([...] : 1 2 ... :=) are left untouched
        if inside and re.match(r'\s*\d+\s', line):
            parts = line.rstrip('\n').split('\t')
            for i in range(1, len(parts)):
                try:
                    v = float(parts[i])
                except ValueError:
                    continue
                if 0 < v < min_cp:
                    parts[i] = '0'
                    n += 1
            lines[k] = '\t'.join(parts) + '\n'
    td_dat.write_text(''.join(lines))
    return n


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('src', type=Path, help='case-study folder with .mod and .dat files')
    p.add_argument('dst', type=Path, help='new case-study folder (must not exist)')
    p.add_argument('--min-cp', type=float, default=1e-4)
    args = p.parse_args()

    args.dst.mkdir(parents=True, exist_ok=False)
    for f in list(args.src.glob('*.mod')) + list(args.src.glob('*.dat')):
        shutil.copy2(f, args.dst / f.name)
    td_dat = next(args.dst.glob('reg_*TD.dat'))
    n = filter_cpt(td_dat, args.min_cp)
    print(f'{n} values of c_p_t < {args.min_cp:g} set to 0 in {td_dat}')


if __name__ == '__main__':
    main()
