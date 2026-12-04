"""Scalar step() == vectorized run() on 1000 random samples for every *Fixed class (design 6.2),
plus the np.sign lint (design 2.4 / 14)."""
import glob
import os
import re

import numpy as np
import pytest

from python import config as C
from python.cordic.acos_reference import AcosDoubleIterFixed
from python.cordic.cordic_reference import CordicVectoringFixed
from python.cordic.hybrid_cordic import HybridCordicFixed
from python.filters.cic_model import CicFixed
from python.filters.hbf_model import HbfFixed, hbf_coeff_sets
from python.filters.interpolation_model import InterpolatorFixed
from python.scs.scs_model import SCS_FIELDS, ScsFixed

N = 1000
RNG = np.random.default_rng(0xBEEF)


def _rand(w, n=N):
    return RNG.integers(-(1 << (w - 1)), (1 << (w - 1)), n, dtype=np.int64)


def test_hbf_fixed():
    for stage, (wi, wo) in enumerate(((16, 16), (16, 12), (12, 10))):
        f = HbfFixed(wi, wo, hbf_coeff_sets()[stage])
        x = _rand(wi)
        y = f.run(x)
        f.reset()
        ys = np.array([v for s in x for v in f.step(int(s))])
        assert np.array_equal(y, ys)


def test_cic_fixed():
    for (wi, wo, R) in ((16, 16, 2), (10, 16, 4), (16, 12, 2)):
        c = CicFixed(wi, wo, R)
        x = _rand(wi)
        y = c.run(x)
        c.reset()
        ys = np.array([v for s in x for v in c.step(int(s))])
        assert np.array_equal(y, ys)


def test_interpolator_fixed():
    cfg = {"hbf1": 15, "hbf2": 14, "hbf3": 13, "cic_in": 12, "cordic": 16, "L": 16}
    m = InterpolatorFixed(cfg)
    x = _rand(16, 250)
    r = m.run(x, x)
    step = m.make_stepper()
    ys = np.array([v for s in x for v in step(int(s))])
    assert np.array_equal(r["stages"]["interp"][0], ys)


def test_cordic_fixed():
    for (W, AW, IT) in ((16, 16, 15), (12, 10, 9)):
        c = CordicVectoringFixed(W, AW, IT)
        x, y = _rand(W), _rand(W)
        mag, ph = c.run(x, y)
        assert all(c.step(int(x[i]), int(y[i])) == (int(mag[i]), int(ph[i])) for i in range(N))


def test_hybrid_fixed():
    for (W, AW, aw, ih) in ((16, 16, 8, 8), (12, 12, 7, 5)):
        h = HybridCordicFixed(W, AW, aw, ih)
        x, y = _rand(W), _rand(W)
        mag, ph = h.run(x, y)
        assert all(h.step(int(x[i]), int(y[i])) == (int(mag[i]), int(ph[i])) for i in range(N))


def test_acos_fixed():
    for (W, AW) in ((16, 16), (12, 11)):
        a = AcosDoubleIterFixed(W, AW)
        t = RNG.integers(0, (1 << (W - 1)) + 1, N, dtype=np.int64)
        th = a.run(t)
        assert all(a.step(int(t[i])) == int(th[i]) for i in range(N))


def test_scs_fixed():
    for hybrid in (False, True):
        for mode in (1, 2, 3):
            s = ScsFixed({"cordic": 16, "ang": 16, "iter": 15, "hybrid": hybrid, "lut_addr_w": 8, "iter_h": 8,
                          "mode": mode, "n_levels": 4})
            x, y = _rand(16), _rand(16)
            r = s.run(x, y)
            for i in range(0, N, 3):
                fs = s.step(int(x[i]), int(y[i]))
                assert all(fs[k] == int(r["fields"][k][i]) for k in SCS_FIELDS), (hybrid, mode, i)


def test_no_np_sign_in_fixed_models():
    files = []
    for sub in ("filters", "cordic", "scs", "fixed_point"):
        files += glob.glob(os.path.join(C.PROJECT_ROOT, "python", sub, "*.py"))
    assert files
    offenders = [f for f in files if re.search(r"np\.sign\s*\(|numpy\.sign\s*\(", open(f).read())]
    assert offenders == [], offenders
