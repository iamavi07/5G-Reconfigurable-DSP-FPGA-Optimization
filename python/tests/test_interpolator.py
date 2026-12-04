import numpy as np
import pytest

from python import config as C
from python.filters.interpolation_model import InterpolatorFixed, InterpolatorFloat
from python.signal_generator import generate, to_iq_int

BASE = {"hbf1": 16, "hbf2": 16, "hbf3": 16, "cic_in": 16, "cordic": 16}


@pytest.fixture(scope="module")
def stim():
    g = generate(2, 2, 512)
    i, q = to_iq_int(g["baseband"])
    return g, i, q


@pytest.mark.parametrize("L", [4, 8, 16, 32])
def test_zero_saturations_and_lengths(stim, L):
    g, i, q = stim
    r = InterpolatorFixed(dict(BASE, L=L)).run(i, q)
    assert all(v == 0 for v in r["sat"].values()), r["sat"]
    io, qo = r["stages"]["interp"]
    assert len(io) == L * len(i) and len(qo) == L * len(q)
    assert (r["stages"]["hbf3"] is None) == (L == 4)
    assert (r["stages"]["cic"] is None) == (L < 16)
    assert (r["stages"]["cic_in"] is None) == (L < 16)
    # against the float chain: well under 1 LSB rms at 16 bits
    y = InterpolatorFloat(L).run(g["baseband"]) * 32768
    err = (io + 1j * qo) - y
    assert np.sqrt(np.mean(np.abs(err) ** 2)) < 1.0


@pytest.mark.parametrize("L", [4, 8, 16, 32])
def test_scalar_equals_vectorized(stim, L):
    _, i, q = stim
    cfg = dict(BASE, L=L, hbf1=14, hbf2=13, hbf3=12, cic_in=11, cordic=14)
    m = InterpolatorFixed(cfg)
    r = m.run(i[:64], q[:64])
    step = m.make_stepper()
    ys = np.array([v for s in i[:64] for v in step(int(s))], dtype=np.int64)
    assert np.array_equal(r["stages"]["interp"][0], ys)


def test_width_wiring_and_mux_resize(stim):
    _, i, q = stim
    cfg = dict(BASE, L=4, hbf2=16, cordic=12)
    r = InterpolatorFixed(cfg).run(i, q)
    # L=4 output is resize_q(hbf2, 16 -> 12)
    from python.fixed_point.quantizer import resize_q
    assert np.array_equal(r["stages"]["interp"][0], resize_q(r["stages"]["hbf2"][0], 16, 12))
    assert r["widths"] == {"hbf1": 16, "hbf2": 16, "hbf3": 16, "cic_in": 16, "cic": 12, "interp": 12}
    cfg = dict(BASE, L=16, hbf3=16, cic_in=10, cordic=16)
    r = InterpolatorFixed(cfg).run(i, q)
    assert np.array_equal(r["stages"]["cic_in"][0], resize_q(r["stages"]["hbf3"][0], 16, 10))
    assert r["out_w"] == 16


def test_rejects_bad_L_and_width():
    with pytest.raises(ValueError):
        InterpolatorFixed(dict(BASE, L=12))
    with pytest.raises(ValueError):
        InterpolatorFixed(dict(BASE, L=16, hbf1=7))
