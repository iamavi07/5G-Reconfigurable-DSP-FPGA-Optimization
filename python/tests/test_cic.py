import math

import numpy as np
import pytest

from python.filters.cic_model import CicFixed, CicFloat, cic_shift
from python.fixed_point import quantizer as Q


def direct_cic(x, w_in, w_out, R, N=3):
    """Reference: the per-sample difference equations with Python ints and per-step wrap."""
    cic_w = w_in + 6
    s = cic_shift(R, w_in, w_out, N)
    comb_prev = [0] * N
    integ = [0] * N
    out = []
    for v in x:
        v = int(v)
        for i in range(N):
            d = v - comb_prev[i]
            comb_prev[i] = v
            v = ((d + (1 << (cic_w - 1))) % (1 << cic_w)) - (1 << (cic_w - 1))
        for slot in range(R):
            u = v if slot == 0 else 0
            for i in range(N):
                integ[i] = ((integ[i] + u + (1 << (cic_w - 1))) % (1 << cic_w)) - (1 << (cic_w - 1))
                u = integ[i]
            if s >= 0:
                y = (u + (1 << (s - 1))) >> s if s > 0 else u
            else:
                y = u << (-s)
            out.append(max(-(1 << (w_out - 1)), min((1 << (w_out - 1)) - 1, y)))
    return np.array(out, dtype=np.int64)


@pytest.mark.parametrize("w_in,w_out,R,s_exp", [(16, 16, 2, 2), (16, 16, 4, 4), (10, 16, 2, -4), (8, 16, 4, -4), (16, 12, 4, 8)])
def test_cic_fixed_exact_vs_direct(w_in, w_out, R, s_exp):
    rng = np.random.default_rng(w_in * 10 + R)
    x = rng.integers(-(1 << (w_in - 1)), (1 << (w_in - 1)), 400, dtype=np.int64)
    c = CicFixed(w_in, w_out, R)
    assert c.s == s_exp
    y = c.run(x)
    assert np.array_equal(y, direct_cic(x, w_in, w_out, R))
    c.reset()
    ys = np.array([v for s in x for v in c.step(int(s))], dtype=np.int64)
    assert np.array_equal(y, ys)


def test_cic_gain_and_delay():
    c = CicFixed(16, 16, 2)
    x = np.zeros(20, dtype=np.int64)
    x[5] = 8192
    y = c.run(x)
    assert np.sum(y) == 8192 * 2 * 1   # DC gain R^(N-1) / normalizer 2^s = 4/4 = 1 per input sample -> R outputs sum
    f = CicFloat(2).run(x.astype(float))
    assert abs(np.sum(f) - 8192 * 2) < 1e-9
    # group delay 3(R-1)/2 output samples: impulse at 5 -> centroid at 2*5 + 1.5
    centroid = np.sum(np.arange(len(f)) * f) / np.sum(f)
    assert abs(centroid - (10 + 1.5)) < 1e-9


def test_rnd_shr_negative_raises():
    with pytest.raises(ValueError):
        Q.rnd_shr(np.array([1, 2]), -1)
    with pytest.raises(ValueError):
        CicFixed(16, 16, 3)
