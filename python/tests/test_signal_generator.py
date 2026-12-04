import os
import tempfile

import numpy as np
import pytest

from python import config as C
from python.signal_generator import generate, qam_constellation, read_iq_hex, rrc_taps, to_iq_int, write_iq_hex


@pytest.mark.parametrize("mod_sel", [0, 1, 2, 3])
def test_constellation_gray_unit_power(mod_sel):
    pts = qam_constellation(mod_sel)
    M = C.MOD_ORDER[mod_sel]
    assert len(pts) == M and len(set(np.round(pts, 9))) == M
    assert abs(np.mean(np.abs(pts) ** 2) - 1.0) < 1e-12
    # gray property: neighbours along one axis differ in exactly one bit
    m_axis = int(round(np.sqrt(M)))
    bits = int(np.log2(m_axis))
    levels = sorted(set(np.round(pts.real, 9)))
    for lv_a, lv_b in zip(levels[:-1], levels[1:]):
        ia = [i for i in range(M) if abs(pts[i].real - lv_a) < 1e-9 and abs(pts[i].imag - levels[0]) < 1e-9][0]
        ib = [i for i in range(M) if abs(pts[i].real - lv_b) < 1e-9 and abs(pts[i].imag - levels[0]) < 1e-9][0]
        assert bin((ia >> bits) ^ (ib >> bits)).count("1") == 1


def test_rrc_taps():
    h = rrc_taps(64, 2, 0.22)
    assert len(h) == 129 and abs(np.sum(h * h) - 1.0) < 1e-12
    assert np.allclose(h, h[::-1])
    hs = rrc_taps(64, 32, 0.22, frac_shift=0.5)
    assert len(hs) == 64 * 32 + 1 and np.isfinite(hs).all()
    # shifted taps interpolate the unshifted ones half a sample later
    h0 = rrc_taps(64, 32, 0.22)
    i = len(h0) // 2
    assert abs(hs[i] - (h0[i] + h0[i + 1]) / 2) < 2e-3 * abs(h0[i])


@pytest.mark.parametrize("bw_sel", [0, 1, 2])
def test_generate_shapes_and_peak(bw_sel):
    g = generate(2, bw_sel, 512, C.SEED)
    sps = C.BW_CLASSES[bw_sel]["sps"]
    assert len(g["baseband"]) == 512 * sps and len(g["symbols"]) == 512
    assert abs(np.max(np.abs(g["baseband"])) - C.PEAK_NORM) < 1e-12
    g2 = generate(2, bw_sel, 512, C.SEED)
    assert np.array_equal(g2["baseband"], g["baseband"])
    assert not np.array_equal(generate(2, bw_sel, 512, 1)["symbols"], g["symbols"])


def test_generate_rejects():
    with pytest.raises(ValueError):
        generate(2, 2, 255)
    with pytest.raises(ValueError):
        generate(4, 2, 512)
    with pytest.raises(ValueError):
        generate(2, 5, 512)


def test_hex_roundtrip_exact():
    g = generate(2, 2, 256)
    i_q, q_q = to_iq_int(g["baseband"])
    assert np.max(np.abs(i_q)) <= 32767 and np.max(np.abs(q_q)) <= 32767
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "x_iq.hex")
        n = write_iq_hex(p, i_q, q_q)
        assert n == len(i_q)
        ri, rq = read_iq_hex(p)
    assert np.array_equal(ri, i_q) and np.array_equal(rq, q_q)
    with pytest.raises(ValueError):
        to_iq_int(g["baseband"] * 2)
