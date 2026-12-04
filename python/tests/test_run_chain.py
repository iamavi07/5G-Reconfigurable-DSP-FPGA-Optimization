import time

import numpy as np
import pytest

from python import config as C
from python.fixed_point.fixed_point_model import DEFAULT_CFG, normalize_cfg, run_chain
from python.metrics.metrics import evaluate
from python.signal_generator import generate


@pytest.fixture(scope="module")
def g():
    return generate(2, 2, 512)


def test_run_chain_timing_and_shapes(g):
    t0 = time.time()
    r = run_chain(dict(DEFAULT_CFG), g["baseband"])
    wall = time.time() - t0
    assert wall < 2.0, wall
    assert r["n_in"] == 1024 and r["n_out"] == 16 * 1024
    assert all(v == 0 for v in r["sat"].values()), r["sat"]
    for name in ("hbf1", "hbf2", "hbf3", "cic_in", "cic", "interp"):
        assert r["stages"][name] is not None
    assert len(r["scs_word"]) == r["n_out"] and len(r["x_hat"]) == r["n_out"]
    assert len(r["cordic"][0]) == r["n_out"] and len(r["acos"][0]) == r["n_out"]
    assert np.array_equal(r["top_iq"][0], r["stages"]["interp"][0])    # OUT_W = 16 -> no shift
    m = evaluate(r["x_hat"], g["symbols"], 2, 16)
    assert m["delta"] == 0 and m["evm_pct"] < 1.0 and m["aclr_db"] < -40
    assert set(r["rmse_fxp"]) >= {"hbf1", "hbf2", "hbf3", "cic_in", "cic", "interp", "cordic_mag", "cordic_phase", "acos_theta", "top"}
    assert r["rmse_fxp"]["interp"] < 1.0 and r["rmse_fxp"]["top"] < 0.02


@pytest.mark.parametrize("L", [4, 8, 32])
@pytest.mark.parametrize("hybrid", [False, True])
def test_run_chain_all_L(g, L, hybrid):
    r = run_chain(dict(DEFAULT_CFG, L=L, hybrid=hybrid), g["baseband"], with_float_ref=False)
    assert r["n_out"] == L * 1024 and r["interp_sel"] == C.L_TO_INTERP_SEL[L]
    assert r["cordic_kind"] == ("hybrid" if hybrid else "baseline")
    m = evaluate(r["x_hat"], g["symbols"], 2, L)
    assert m["delta"] == 0 and m["evm_pct"] < 1.0


def test_run_chain_modes_and_narrow_widths(g):
    for mode in (0, 1, 2):
        r = run_chain(dict(DEFAULT_CFG, mode=mode), g["baseband"], with_float_ref=False)
        if mode == 0:
            assert np.all(r["scs_word"] == 0) and r["acos"] is None
    cfg = dict(DEFAULT_CFG, hbf1=12, hbf2=12, hbf3=11, cic_in=10, cordic=12, ang=12, L=16)
    r = run_chain(cfg, g["baseband"])
    assert r["out_w"] == 12 and r["widths"]["cic_in"] == 10
    assert np.array_equal(r["top_iq"][0], np.left_shift(r["stages"]["interp"][0], 4))
    m = evaluate(r["x_hat"], g["symbols"], 2, 16)
    assert m["evm_pct"] < 2.0


def test_run_chain_int_input_and_validation(g):
    from python.signal_generator import to_iq_int
    i, q = to_iq_int(g["baseband"])
    r1 = run_chain(dict(DEFAULT_CFG), (i, q), with_float_ref=False)
    r2 = run_chain(dict(DEFAULT_CFG), g["baseband"], with_float_ref=False)
    assert np.array_equal(r1["scs_word"], r2["scs_word"])
    with pytest.raises(ValueError):
        normalize_cfg(dict(DEFAULT_CFG, L=12))
    with pytest.raises(ValueError):
        normalize_cfg(dict(DEFAULT_CFG, hbf1=17))
    with pytest.raises(ValueError):
        normalize_cfg(dict(DEFAULT_CFG, rounding="floor"))
