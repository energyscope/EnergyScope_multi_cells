"""Write variants of the ESMC model with sparser generation. Usage: python make_sparse_variants.py <model.mod> <out_dir>"""
import re, sys
from pathlib import Path

src = Path(sys.argv[1]).read_text(encoding='utf-8')
out = Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)


def rep(s, old, new, count=1):
    assert s.count(old) == count, (old, s.count(old))
    return s.replace(old, new)


def v_lio(s):
    s = rep(s, "sum {i in RESOURCES} (layers_in_out[i, l] * (R_t_local",
            "sum {i in RESOURCES: layers_in_out[i, l] <> 0} (layers_in_out[i, l] * (R_t_local")
    s = rep(s, "+ sum {k in TECHNOLOGIES diff STORAGE_TECH} (layers_in_out[k, l] * F_t [c, k, h, td])",
            "+ sum {k in TECHNOLOGIES diff STORAGE_TECH: layers_in_out[k, l] <> 0} (layers_in_out[k, l] * F_t [c, k, h, td])")
    return s


def v_res(s):
    # only reference the resource flows that can be non-zero
    head, body = s.split('subject to', 1)
    body = re.sub(r'R_t_local\s*\[\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\]',
                  r'(if avail_local[\1,\2] > 0 then R_t_local[\1,\2,\3,\4])', body)
    body = re.sub(r'R_t_exterior\s*\[\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\]',
                  r'(if avail_exterior[\1,\2] > 0 or \2 in RES_IMPORT_CONSTANT then R_t_exterior[\1,\2,\3,\4])', body)
    for v in ['R_t_import', 'R_t_export']:
        body = re.sub(v + r'\s*\[\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*,\s*(\w+)\s*\]',
                      r'(if \2 in EXCHANGE_R then ' + v + r'[\1,\2,\3,\4])', body)
    # resources_no_exchanges(2) become 0 = 0 and are dropped by AMPL
    return head + 'subject to' + body


def v_exch(s):
    s = rep(s, "subject to reciprocity_of_Exchanges {c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_R, h in HOURS, td in TYPICAL_DAYS} :",
            "subject to reciprocity_of_Exchanges {c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_R, h in HOURS, td in TYPICAL_DAYS: dist[c1, c2] > 0} :")
    s = rep(s, "= sum{c2 in REGIONS} Exch_imp[c1,c2,i,h,td];", "= sum{c2 in REGIONS: dist[c1, c2] > 0} Exch_imp[c1,c2,i,h,td];")
    s = rep(s, "= sum{c2 in REGIONS} Exch_exp[c1,c2,i,h,td];", "= sum{c2 in REGIONS: dist[c1, c2] > 0} Exch_exp[c1,c2,i,h,td];")
    for c in ['exchanges_only_between_neighbours', 'exchanges_only_between_neighbours2']:
        s = rep(s, f"subject to {c} {{c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_R, h in HOURS, td in TYPICAL_DAYS : dist[c1, c2] == 0}} :",
                f"subject to {c} {{c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_R, h in HOURS, td in TYPICAL_DAYS : dist[c1, c2] == 0 and 0}} :")
    for c in ['capacity_limit_imp', 'capacity_limit_exp']:
        s = rep(s, f"subject to {c} {{c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_NETWORK_R, h in HOURS, td in TYPICAL_DAYS}} :",
                f"subject to {c} {{c1 in REGIONS, c2 in REGIONS, i in EXCHANGE_NETWORK_R, h in HOURS, td in TYPICAL_DAYS: dist[c1, c2] > 0}} :")
    s = rep(s, "subject to freight_of_exchanges_border{c1 in REGIONS, c2 in REGIONS} :",
            "subject to freight_of_exchanges_border{c1 in REGIONS, c2 in REGIONS: dist[c1, c2] > 0} :")
    s = rep(s, "Exch_freight[c1] = sum{c2 in REGIONS} Exch_freight_border[c1,c2]/2;",
            "Exch_freight[c1] = sum{c2 in REGIONS: dist[c1, c2] > 0} Exch_freight_border[c1,c2]/2;")
    return s


variants = {'v0_base': lambda s: s, 'v1_lio': v_lio, 'v2_res': v_res, 'v3_exch': v_exch,
            'v4_all': lambda s: v_exch(v_res(v_lio(s)))}
for name, f in variants.items():
    (out / f'{name}.mod').write_text(f(src), encoding='utf-8')
    print('written', out / f'{name}.mod')
