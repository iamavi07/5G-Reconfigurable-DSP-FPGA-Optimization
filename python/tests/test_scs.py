import math

import numpy as np
import pytest

from python import config as C
from python.metrics.metrics import reconstruct, reconstruct_float
from python.scs.scs_model import SCS_FIELDS, ScsFixed, ScsFloat, bam7, amp7, level_select, pack_scs_word

CFG = {"cordic": 16, "ang": 16, "iter": 15, "hybrid": False, "lut_addr_w": 8, "iter_h": 8, "n_levels": 4}


def _vec(n=400, seed=3):
    rng = np.random.default_rng(seed)
    a = rng.uniform(0.0, 0.999, n)
    p = rng.uniform(0, 2 * math.pi, n)
    i = np.rint(a * np.cos(p) * 32768).astype(np.int64)
    q = np.rint(a * np.sin(p) * 32768).astype(np.int64)
    i[0] = q[0] = 0
    return i, q


def test_quantizers():
    assert list(amp7(np.array([0, 32639, 32640, 32767]), 16)) == [0, 127, 127, 127]
    assert int(amp7(np.array([16384]), 16)[0]) == 64
    assert list(bam7(np.array([0, 255, 256, 65535, 65280 - 1, 65280]), 16)) == [0, 0, 1, 0, 127, 0]
    assert int(amp7(np.array([127]), 8)[0]) == 127 and int(bam7(np.array([255]), 8)[0]) == 0


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
def test_mode_gating(mode):
    i, q = _vec()
    s = ScsFixed(dict(CFG, mode=mode))
    r = s.run(i, q)
    f = r["fields"]
    if mode == 0:
        assert all(np.all(f[k] == 0) for k in SCS_FIELDS)
        assert np.all(r["word"] == 0)
        assert r["acos"] is None
    if mode == 1:
        assert np.any(f["amp7"] != 0) and np.any(f["phase7"] != 0)
        assert all(np.all(f[k] == 0) for k in ("theta7", "phase1_7", "phase2_7", "level"))
    if mode == 2:
        assert np.all(f["level"] == 4)                 # force_top: N_LEVELS unconditionally
        assert int(f["theta7"][0]) == 32                 # A = 0 -> t = 0 -> theta = pi/2
    if mode == 3:
        assert int(f["level"][0]) == 0 and int(f["theta7"][0]) == 0
        assert np.all((f["level"] >= 0) & (f["level"] <= 4))
        assert np.all(f["theta7"] <= 32)
    # scalar oracle equals vectorized
    for k in range(0, len(i), 37):
        fs = s.step(int(i[k]), int(q[k]))
        for key in SCS_FIELDS:
            assert fs[key] == int(f[key][k]), (mode, k, key)
    # word packing
    w = pack_scs_word(f)
    assert np.all((w & 63) == 0) and np.all(w < (1 << 44))


@pytest.mark.parametrize("mode", [1, 2, 3])
@pytest.mark.parametrize("hybrid", [False, True])
def test_reconstruction_accuracy(mode, hybrid):
    i, q = _vec(2000, 5)
    s = ScsFixed(dict(CFG, mode=mode, hybrid=hybrid))
    r = s.run(i, q)
    fields = dict(r["fields"], n_levels=4)
    x_hat = reconstruct(fields, mode)
    x = (i + 1j * q) / 32768
    err = np.sqrt(np.mean(np.abs(x_hat - x) ** 2))
    assert err < 0.02, err        # 7-bit amplitude / phase quantization level
    # float SCS identity is exact
    ff = ScsFloat(mode, 4, quantize7=False).run(x)
    ff["n_levels"] = 4
    assert np.max(np.abs(reconstruct_float(ff, mode) - x)) < 1e-12
    fq = ScsFloat(mode, 4, quantize7=True).run(x)
    fq["n_levels"] = 4
    assert np.sqrt(np.mean(np.abs(reconstruct(fq, mode) - x) ** 2)) < 0.02


def test_level_select_edge_cases():
    k, t, n = level_select(np.array([0, 1, 8192, 8193, 16384, 32767]), 16, 4, False)
    assert list(k) == [0, 1, 1, 2, 2, 4]
    assert int(t[0]) == 32768 and int(t[2]) == 32768 and int(t[5]) == 32767
    assert n == 0
