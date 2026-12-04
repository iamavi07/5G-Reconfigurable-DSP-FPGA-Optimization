"""acos gate (design 5.2 / 9.4 as amended by plan D4)."""
import math
import re

import numpy as np
import pytest

from python import config as C
from python.cordic.acos_reference import (AcosDoubleIterFixed, acos_constants, gate_fixed, gate_float, gate_map,
                                          gate_ok_bit, sched_gain, sched_int_bits)


@pytest.fixture(scope="module")
def acos():
    return acos_constants()


def test_schedule_constants(acos):
    assert acos["sched"] == [0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    assert len(acos["sched"]) == 15
    assert abs(sched_gain(acos["sched"]) - 7.2033) < 1e-3
    assert acos["int_bits"] == 3
    gf = gate_float(acos["sched"])
    assert gf["ok"] and gf["max_err_rad"] < 1.0e-3


@pytest.mark.parametrize("W,AW", [(16, 16), (12, 12), (16, 11)])
def test_default_passes(acos, W, AW):
    assert gate_ok_bit(acos["gate_ok"], W, AW)
    r = gate_fixed(W, AW, acos["sched"])
    assert r["ok"] and r["max_err_rad"] <= C.ACOS_GATE_RAD


def test_default_16_16_values(acos):
    r = gate_fixed(16, 16, acos["sched"])
    assert r["max_err_rad"] < 1.5e-3 and r["min_z"] >= -(1 << 14)
    # theta(1) rounds to 0 at 7 bits; theta(0) rounds to 32 (= pi/2)
    m = AcosDoubleIterFixed(16, 16)
    th = m.run(np.array([32768, 0]))
    from python.scs.scs_model import bam7
    assert list(bam7(th, 16)) == [0, 32]


def test_plain_schedule_fails_at_16_16():
    r = gate_fixed(16, 16, C.ACOS_PLAIN_SCHED)
    assert not r["ok"]
    assert gate_float(C.ACOS_PLAIN_SCHED)["max_err_rad"] > 0.4


def test_gate_map_matches_package(acos):
    bits, rows = gate_map(acos["sched"])
    assert bits == acos["gate_ok"]
    with open(C.CORDIC_TABLES_PKG_SV) as fh:
        txt = fh.read()
    m = re.search(r"ACOS_GATE_OK = 81'h([0-9a-f]+);", txt)
    assert m and int(m.group(1), 16) == bits
    sp = 0
    for s, i in enumerate(acos["sched"]):
        sp |= i << (5 * s)
    assert f"ACOS_SCHED = 75'h{sp:019x}" in txt
    assert "ACOS_INT_BITS = 3;" in txt
    # D4: fails for W in {8, 9, 11} at every ANG_W and for ANG_W <= 10 at every W
    for W in range(8, 17):
        for AW in range(8, 17):
            exp = (W not in (8, 9, 11)) and AW >= 11
            assert gate_ok_bit(bits, W, AW) == exp, (W, AW)
    assert bin(bits).count("1") == 36


def test_scalar_equals_vectorized():
    for W, AW in ((16, 16), (12, 14), (10, 11)):
        m = AcosDoubleIterFixed(W, AW)
        t = np.arange(0, (1 << (W - 1)) + 1, 97, dtype=np.int64)
        th = m.run(t)
        for i, tv in enumerate(t):
            assert m.step(int(tv)) == int(th[i])
