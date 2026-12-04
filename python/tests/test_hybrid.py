"""Hybrid LUT-CORDIC vs the plain CORDIC with the same final iteration index (design 9.4)."""
import numpy as np
import pytest

from python.cordic.cordic_error import evaluate, random_vectors
from python.cordic.cordic_reference import CordicVectoringFixed
from python.cordic.hybrid_cordic import HybridCordicFixed, hybrid_point


@pytest.mark.parametrize("aw,ih", [(8, 8), (6, 4), (10, 9)])
def test_hybrid_vs_plain_bounds(aw, ih):
    W, AW = 16, 16
    i0, kinv = hybrid_point(aw, ih)
    assert i0 + ih <= AW - 1
    x, y = random_vectors(W)
    h = HybridCordicFixed(W, AW, aw, ih)
    assert (h.I0, h.KINV_H) == (i0, kinv) and h.cap_ok
    mag_h, ph_h = h.run(x, y)
    p = CordicVectoringFixed(W, AW, i0 + ih)
    mag_p, ph_p = p.run(x, y)
    eh = evaluate(mag_h, ph_h, x, y, W, AW)
    ep = evaluate(mag_p, ph_p, x, y, W, AW)
    assert eh["ang_max_lsb16"] <= ep["ang_max_lsb16"] + 2.0, (eh["ang_max_lsb16"], ep["ang_max_lsb16"])
    assert eh["ang_rms_lsb16"] <= 1.1 * ep["ang_rms_lsb16"], (eh["ang_rms_lsb16"], ep["ang_rms_lsb16"])
    assert eh["mag_max_lsb"] <= ep["mag_max_lsb"] + 2.0, (eh["mag_max_lsb"], ep["mag_max_lsb"])
    assert h.n_sat <= 10            # |v| up to 1 - 2^-15: a few clamps at the ceiling are legitimate


def test_zero_and_octants():
    h = HybridCordicFixed(16, 16, 8, 8)
    x = np.array([0, 32767, -32768, 0, 0, 20000, -20000, 20000, -20000, 1, -1, 300])
    y = np.array([0, 0, 0, 32767, -32768, 20000, 20000, -20000, -20000, 0, 0, -1])
    mag, ph = h.run(x, y)
    from python.fixed_point.quantizer import bam_diff
    exp_ph = np.array([0, 0, 32768, 16384, 49152, 8192, 24576, 57344, 40960, 0, 32768, 0])
    d = np.abs(bam_diff(ph, exp_ph, 16))
    assert int(mag[0]) == 0 and int(ph[0]) == 0
    assert int(mag[1]) in (32766, 32767)
    assert np.all(d[1:9] <= 6), d
    assert int(mag[9]) in (0, 1, 2) and int(mag[10]) in (0, 1, 2)
    assert abs(int(mag[5]) - round(20000 * np.sqrt(2))) <= 8
    for i in range(len(x)):
        assert h.step(int(x[i]), int(y[i])) == (int(mag[i]), int(ph[i]))


@pytest.mark.parametrize("W,AW,aw,ih", [(16, 16, 8, 8), (12, 12, 6, 4), (16, 11, 8, 4), (10, 16, 10, 9)])
def test_scalar_equals_vectorized(W, AW, aw, ih):
    rng = np.random.default_rng(aw * 100 + ih + W)
    x = rng.integers(-(1 << (W - 1)), (1 << (W - 1)), 300, dtype=np.int64)
    y = rng.integers(-(1 << (W - 1)), (1 << (W - 1)), 300, dtype=np.int64)
    x[:3] = [0, -(1 << (W - 1)), 0]
    y[:3] = [0, -(1 << (W - 1)), 5]
    h = HybridCordicFixed(W, AW, aw, ih)
    mag, ph = h.run(x, y)
    for i in range(len(x)):
        assert h.step(int(x[i]), int(y[i])) == (int(mag[i]), int(ph[i])), i


def test_hybrid_rejects():
    with pytest.raises(ValueError):
        HybridCordicFixed(16, 16, 5, 8)
    with pytest.raises(ValueError):
        HybridCordicFixed(16, 16, 8, 8, I0=0, KINV_H=1)
