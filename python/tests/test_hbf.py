import math

import numpy as np
import pytest
from scipy.signal import upfirdn

from python import config as C
from python.filters.design_hbf import DEFAULT_TARGETS_DB, check_designs, design_all, render_pkg
from python.filters.hbf_model import HbfFixed, HbfFloat, hbf_coeff_sets


def test_design_self_checks():
    designs = design_all()
    assert [d.ntaps for d in designs] == list(C.HBF_NTAPS) and [d.k for d in designs] == [5, 3, 2]
    for d, tgt in zip(designs, DEFAULT_TARGETS_DB):
        assert d.even_residual < 1e-3
        assert d.stopband_db >= tgt, (d.stage, d.stopband_db)
        assert d.ripple_db <= 0.1
        assert d.h_q[2 * d.k - 1] == 1 << 15                       # centre exactly 1.0
        assert all(d.h_q[2 * d.k - 1 + off] == 0 for off in range(-(2 * d.k - 2), 2 * d.k - 1, 2) if off)
        assert np.array_equal(d.h_q, d.h_q[::-1])
        assert max(abs(v) for v in d.unique_q) < 0.7 * 32768
        assert abs(d.f_p - 0.61 / 2 ** (d.stage + 1)) < 1e-12
    assert check_designs(designs) == []


def test_pkg_matches_design():
    designs = design_all()
    with open(C.HBF_COEFFS_PKG_SV) as fh:
        txt = fh.read()
    for d in designs:
        packed = 0
        for j, v in enumerate(d.unique_q):
            packed |= (int(v) & 0xFFFF) << (j * 16)
        assert f"HBF{d.stage}_COEFFS = {d.k * 16}'h{packed:0{(d.k * 16 + 3) // 4}x}" in txt
        assert f"HBF{d.stage}_K = {d.k};" in txt


@pytest.mark.parametrize("stage", [0, 1, 2])
@pytest.mark.parametrize("w_in,w_out", [(16, 16), (16, 12), (12, 16), (10, 14)])
def test_hbf_fixed_vs_upfirdn(stage, w_in, w_out):
    hq = hbf_coeff_sets()[stage]
    rng = np.random.default_rng(stage + w_in)
    n = 600
    xf = 0.7 * (rng.standard_normal(n) * 0.3).clip(-1, 1)
    x = np.rint(xf * (1 << (w_in - 1))).astype(np.int64)
    f = HbfFixed(w_in, w_out, hq)
    y = f.run(x)
    ref = upfirdn(hq / 32768.0, x / float(1 << (w_in - 1)), up=2)[: 2 * n] * (1 << (w_out - 1))
    rmse = math.sqrt(np.mean((y - ref) ** 2))
    assert rmse < 2.0, rmse
    assert len(y) == 2 * n and f.n_sat == 0
    # odd phase is the delayed (resized) input
    K = f.K
    assert np.array_equal(y[1::2][K - 1:], np.asarray([int(f.q.resize_q(v, w_in, w_out)) for v in x[: n - K + 1]]))


def test_hbf_scalar_equals_vectorized():
    for stage in range(3):
        hq = hbf_coeff_sets()[stage]
        rng = np.random.default_rng(7 + stage)
        x = rng.integers(-32768, 32767, 300, dtype=np.int64)
        for (wi, wo) in ((16, 16), (16, 11)):
            f = HbfFixed(wi, wo, hq)
            xs = x if wi == 16 else np.right_shift(x, 16 - wi)
            y = f.run(xs)
            f.reset()
            ys = np.array([v for s in xs for v in f.step(int(s))], dtype=np.int64)
            assert np.array_equal(y, ys)


def test_hbf_saturation_counted():
    hq = hbf_coeff_sets()[0]
    f = HbfFixed(16, 8, hq)
    x = np.full(50, 32767, dtype=np.int64)    # DC at +1.0 overshoots after narrowing with rounding
    f.run(x)
    assert f.n_sat > 0


def test_hbf_float_delay():
    hq = hbf_coeff_sets()[2]
    h = hq / 32768.0
    x = np.zeros(40)
    x[10] = 1.0
    y = HbfFloat(h).run(x)
    assert np.argmax(np.abs(y)) == 2 * 10 + (len(h) - 1) // 2   # centre tap delay (N-1)/2 at the output rate
