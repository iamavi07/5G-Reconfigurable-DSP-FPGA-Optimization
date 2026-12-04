import math
import os
import re

import numpy as np
import pytest

from python import config as C
from python.cordic.lut_generator import (analyze_all, best_split, build_lut, cell_centres, choose_i0, coverage,
                                         delta_max, hp_idx, load_lut_hex, split_rule)
from python.fixed_point import quantizer as Q


@pytest.fixture(scope="module")
def an():
    return analyze_all()


def test_split_rule_and_dmax(an):
    exp = {6: ((2, 4), 0.0950), 7: ((3, 4), 0.0730), 8: ((3, 5), 0.0490), 9: ((4, 5), 0.0371), 10: ((4, 6), 0.0249)}
    for aw, (split, dmax) in exp.items():
        s = an["sizes"][aw]
        assert split_rule(aw) == split and (s["b_x"], s["b_y"]) == split
        assert abs(s["dmax16"] - dmax) < 5e-4, (aw, s["dmax16"])
        assert s["dmax16"] <= s["best_dmax"] * 1.01
        for W in range(8, 17):
            assert s["dmax_by_w"][W] <= s["dmax16"] + 1e-12


def test_i0_kinv_margin(an):
    exp_i0 = {6: 4, 7: 4, 8: 5, 9: 5, 10: 6}
    for aw in range(6, 11):
        for ih in range(4, 16):
            p = an["points"][(aw, ih)]
            assert p["i0"] == exp_i0[aw], (aw, ih, p["i0"])
            assert p["margin"] >= 0.20
            assert p["kinv_h"] == Q.kinv_q15(p["i0"], ih)
    assert an["points"][(8, 8)]["kinv_h"] == 32747
    assert an["points"][(8, 8)]["i0"] + 8 <= 15
    with pytest.raises(RuntimeError):
        choose_i0(1.0, 4)     # needs i = 0


def test_hex_files_and_pkg(an):
    with open(C.HYBRID_POINTS_PKG_SV) as fh:
        txt = fh.read()
    for aw in range(6, 11):
        path = C.lut_hex_path(aw)
        assert os.path.exists(path)
        lut = load_lut_hex(path)
        assert lut.shape == (1 << aw, 3)
        assert np.array_equal(lut, build_lut(aw))
        assert np.all(lut[:, 0] < 1 << 14)               # phi_c < pi/2 (partially reachable cells may exceed pi/4)
        assert np.all(np.abs(lut[:, 1]) <= 32767) and np.all(np.abs(lut[:, 2]) <= 32767)
        ang = lut[:, 0] * 2 * math.pi / 65536
        assert np.max(np.abs(lut[:, 1] - np.rint(np.cos(ang) * 32768).clip(-32768, 32767))) == 0
        assert np.max(np.abs(lut[:, 2] - np.rint(np.sin(ang) * 32768))) == 0
    m = re.search(r"I0_TBL\s*=\s*300'h([0-9a-f]+);", txt)
    assert m
    i0p = int(m.group(1), 16)
    for (aw, ih), p in an["points"].items():
        assert (i0p >> (5 * hp_idx(aw, ih))) & 0x1F == p["i0"]
    m = re.search(r"KINV_H_TBL\s*=\s*960'h([0-9a-f]+);", txt)
    kp = int(m.group(1), 16)
    assert (kp >> (16 * hp_idx(8, 8))) & 0xFFFF == 32747
    assert hp_idx(6, 4) == 0 and hp_idx(10, 15) == 59


def test_lut_address_geometry():
    """The centre of each addressed cell maps back to that cell's address."""
    aw = 8
    bx, by = split_rule(aw)
    W = 16
    for ax in range(1 << bx):
        for ay in range(1 << by):
            xc = (1 << (W - 1)) + ax * (1 << (W - 1 - bx)) + (1 << (W - 2 - bx))
            yc = ay * (1 << (W - by)) + (1 << (W - 1 - by))
            a = (((xc >> (W - 1 - bx)) & ((1 << bx) - 1)) << by) | (yc >> (W - by))
            assert a == (ax << by) | ay
