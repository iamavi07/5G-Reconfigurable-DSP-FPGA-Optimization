"""Hash scheme of plan D1: precision_config.sv and interp_table_pkg.sv carry the full cfg_hash;
hbf_coeffs_pkg.sv, cordic_tables_pkg.sv and hybrid_points_pkg.sv carry their own gen_hash."""
import re

from python import config as C
from python.cordic.acos_reference import acos_constants
from python.cordic.cordic_reference import cordic_tables_gen_hash
from python.cordic.lut_generator import analyze_all, hybrid_points_gen_hash
from python.filters.design_hbf import DEFAULT_TARGETS_DB, hbf_gen_hash


def _read(path):
    with open(path) as fh:
        return fh.read()


def test_precision_config_carries_cfg_hash():
    txt = _read(C.PRECISION_CONFIG_SV)
    h = C.cfg_hash()
    assert f'localparam string CFG_HASH = "{h}";' in txt
    assert C.read_profiles()["CFG_HASH"] == h
    assert "// BEGIN GENERATED (precision_sweep.py)" in txt and "// END GENERATED" in txt


def test_interp_table_pkg_carries_cfg_hash():
    txt = _read(C.INTERP_TABLE_PKG_SV)
    h = C.cfg_hash()
    assert f"// cfg_hash = {h}" in txt and f'CFG_HASH = "{h}"' in txt
    rows_hdr = [l for l in _read(C.INTERP_TABLE_CSV).splitlines() if l.startswith("# cfg_hash=")]
    assert rows_hdr == [f"# cfg_hash={h}"]


def test_hbf_pkg_gen_hash():
    txt = _read(C.HBF_COEFFS_PKG_SV)
    gh = hbf_gen_hash(C.HBF_DESIGN_BW_OVER_FIN, C.HBF_NTAPS, DEFAULT_TARGETS_DB)
    assert f"// gen_hash = {gh}" in txt
    assert "cfg_hash" not in txt
    csv_hdr = _read(C.TABLES_DIR + "/hbf_coeffs.csv").splitlines()[:2]
    assert csv_hdr == ["# bw_over_fin=0.61", f"# gen_hash={gh}"]


def test_cordic_tables_pkg_gen_hash():
    txt = _read(C.CORDIC_TABLES_PKG_SV)
    gh = cordic_tables_gen_hash(acos_constants())
    assert f"// gen_hash = {gh}" in txt and "cfg_hash" not in txt


def test_hybrid_points_pkg_gen_hash():
    txt = _read(C.HYBRID_POINTS_PKG_SV)
    gh = hybrid_points_gen_hash(analyze_all())
    assert f"// gen_hash = {gh}" in txt and "cfg_hash" not in txt


def test_cfg_hash_inputs():
    """cfg_hash covers exactly OPT widths, hybrid point, ACOS_SCHED, HBF taps, sweep n_sym, seed."""
    opt = C.current_opt()
    h0 = C.cfg_hash(opt)
    for k in C.OPT_KEYS:
        o = dict(opt)
        o[k] = o[k] - 1
        assert C.cfg_hash(o) != h0, k
    assert re.fullmatch(r"[0-9a-f]{40}", h0)
