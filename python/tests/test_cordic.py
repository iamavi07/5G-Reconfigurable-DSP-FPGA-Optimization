import math

import numpy as np
import pytest

from python import config as C
from python.cordic.cordic_error import angle_bound_rad, evaluate, random_vectors
from python.cordic.cordic_reference import CordicVectoringFixed, cordic_gain
from python.fixed_point import quantizer as Q


def test_constants():
    assert abs(cordic_gain(15) - 1.646760) < 1e-6
    assert round(0.607253 * 32768) == 19898 == C.KINV_Q1_15
    c = CordicVectoringFixed(16, 16, 15)
    assert c.zero_phase == 18182
    mag, ph = c.run(np.array([0]), np.array([0]))
    assert int(mag[0]) == 0 and int(ph[0]) == 18182
    assert c.step(0, 0) == (0, 18182)


def test_angle_and_magnitude_bounds():
    W, AW, IT = 16, 16, 15
    x, y = random_vectors(W)
    c = CordicVectoringFixed(W, AW, IT)
    mag, ph = c.run(x, y)
    e = evaluate(mag, ph, x, y, W, AW)
    bound = angle_bound_rad(IT, W, e["mag_ref"])
    assert np.all(np.abs(e["err_rad"]) <= bound), np.max(np.abs(e["err_rad"]) - bound)
    assert e["mag_max_lsb"] <= 8.0, e["mag_max_lsb"]
    assert e["ang_max_rad"] <= 2.1e-3
    assert c.n_sat == 0


def test_quadrants_and_magnitude_clamp():
    c = CordicVectoringFixed(16, 16, 15)
    x = np.array([32767, -32768, 0, 0, 20000, -20000, 32767, -32768])
    y = np.array([0, 0, 32767, -32768, 20000, -20000, 32767, -32768])
    mag, ph = c.run(x, y)
    ref = np.mod(np.arctan2(y, x), 2 * math.pi) * 65536 / (2 * math.pi)
    d = Q.bam_diff(ph, np.rint(ref).astype(np.int64), 16)
    assert np.all(np.abs(d) <= 8)
    assert int(mag[6]) == 32767 and int(mag[7]) == 32767 and c.n_sat >= 2   # |v| >= 1.0 clamps to 2^(W-1)-1
    assert np.all(mag <= 32767)
    assert abs(int(mag[4]) - round(20000 * math.sqrt(2))) <= 8


@pytest.mark.parametrize("W,AW,IT", [(16, 16, 15), (12, 12, 10), (8, 16, 6), (16, 11, 12)])
def test_scalar_equals_vectorized(W, AW, IT):
    rng = np.random.default_rng(W + AW)
    x = rng.integers(-(1 << (W - 1)), (1 << (W - 1)), 200, dtype=np.int64)
    y = rng.integers(-(1 << (W - 1)), (1 << (W - 1)), 200, dtype=np.int64)
    x[0] = y[0] = 0
    x[1] = -(1 << (W - 1))
    y[1] = -(1 << (W - 1))
    c = CordicVectoringFixed(W, AW, IT)
    mag, ph = c.run(x, y)
    for i in range(len(x)):
        assert c.step(int(x[i]), int(y[i])) == (int(mag[i]), int(ph[i]))


def test_pkg_alpha_table():
    with open(C.CORDIC_TABLES_PKG_SV) as fh:
        txt = fh.read()
    packed = 0
    for i, a in enumerate(Q.ALPHA16):
        packed |= int(a) << (16 * i)
    assert f"ALPHA16_TBL = 512'h{packed:0128x}" in txt
    assert "KINV_Q1_15 = 16'd19898" in txt
