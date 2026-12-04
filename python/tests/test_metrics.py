"""Metrics tests (design 9.4 rows: no-chain floor, float-chain floor + half-sample guard, ACLR vs freqz, d_chain)."""
import math
import os
import warnings

import numpy as np
import pytest
from scipy.signal import fftconvolve

from python import config as C
from python.metrics import metrics as M
from python.metrics.aclr import aclr, aclr_freqz, nperseg_rule
from python.metrics.evm import chain_delay, evm
from python.signal_generator import generate, rrc_taps


@pytest.fixture(scope="module")
def floor_rows():
    with warnings.catch_warnings():
        warnings.simplefilter("error")        # a delta != 0 on the float chain must fail loudly
        return M.floor_rows(C.N_SYM, C.SEED, verbose=False)


def test_d_chain_formula():
    assert chain_delay(2, 4)[0] == 279.0
    assert chain_delay(2, 8)[0] == 561.0
    assert chain_delay(2, 16)[0] == 1123.5
    assert chain_delay(2, 32)[0] == 2248.5
    for bw in (0, 1, 2):
        for L in (4, 8, 16, 32):
            d, di, df = chain_delay(bw, L)
            assert df == (0.5 if L >= 16 else 0.0)
            assert di == math.floor(d) and d == di + df
    assert chain_delay(2, 1, with_chain=False)[0] == 64.0


def test_no_chain_floor(floor_rows):
    for r in floor_rows:
        if r["L"] == 0:
            assert r["floor_nochain_pct"] < 0.05, r
            assert r["delta"] == 0


@pytest.mark.parametrize("bw", [0, 1, 2])
@pytest.mark.parametrize("L", [4, 8, 16, 32])
def test_float_chain_floor_and_half_sample_guard(floor_rows, bw, L):
    r = [x for x in floor_rows if x["bw_sel"] == bw and x["L"] == L][0]
    assert r["floor_floatchain_pct"] < 0.25, r
    assert r["delta"] == 0, r
    assert r["d_frac"] == (0.5 if L >= 16 else 0.0)
    if L >= 16:
        assert r["floor_fracignored_pct"] >= 2.0 * r["floor_floatchain_pct"], r


def test_floor_csv_matches(floor_rows):
    assert os.path.exists(C.EVM_FLOOR_CSV), "run python -m python.metrics.metrics --floor"
    C.reset_evm_floor_cache()
    for r in floor_rows:
        row = C.evm_floor_row(r["bw_sel"], r["L"])
        assert abs(row["floor_floatchain_pct"] - r["floor_floatchain_pct"]) < 1e-5
    assert C.evm_floor(2, 0) == C.evm_floor_row(2, 0)["floor_nochain_pct"]
    assert C.evm_floor(3, 16) == C.evm_floor(2, 16)


def _ideal_rrc(bw: int, L: int, n_sym: int, seed: int = C.SEED):
    g = generate(2, bw, n_sym, seed)
    fs = C.BW_CLASSES[bw]["sps"] * L
    up = np.zeros(n_sym * fs, dtype=np.complex128)
    up[::fs] = g["symbols"]
    return fftconvolve(up, rrc_taps(C.RRC_SPAN, fs))[: n_sym * fs], fs


@pytest.mark.parametrize("bw", [0, 1, 2])
def test_aclr_welch_vs_freqz(bw):
    """Welch band-power ratio vs the analytic RRC response on the same band definition.

    The ideal RRC is generated at fs = SPS_in * 4 (at SPS_in = 2 the +-1.5 B band would exceed Nyquist).
    At the converged resolution (1/1024 symbol rate, n_sym 8192) the two agree within 1 dB; at the
    shipped resolution (1/256, n_sym 2048) the Welch estimate is within 2 dB of freqz, which is the
    estimator's documented resolution floor (design 9.4 amended, see python/metrics/aclr.py)."""
    x, fs = _ideal_rrc(bw, 4, 8192)
    ref = aclr_freqz(rrc_taps(C.RRC_SPAN, fs), fs)
    conv = aclr(x, bw, 4, m_max=1024)["aclr_db"]
    assert conv < -60 and abs(conv - ref) <= 1.0, (bw, conv, ref)
    x, fs = _ideal_rrc(bw, 4, C.N_SYM)
    ship = aclr(x, bw, 4)["aclr_db"]
    assert ship < -60 and abs(ship - ref) <= 2.0, (bw, ship, ref)


def test_aclr_resolution_is_oversampling_independent():
    """The same ideal signal must read the same ACLR at every output rate (the amended segment rule)."""
    vals = []
    for bw, L in ((0, 32), (2, 4), (1, 8)):
        x, fs = _ideal_rrc(bw, L, 2048)
        r = aclr(x, bw, L)
        assert r["bins_per_symrate"] == 256
        vals.append(r["aclr_db"])
    assert max(vals) - min(vals) < 1.0, vals


def test_nperseg_rule_and_guard():
    assert nperseg_rule(2048 * 16, 16) == 4096          # bw100 / L8 / 2048 symbols == design value
    assert nperseg_rule(512 * 320, 320) == 64 * 320
    with pytest.raises(ValueError):
        aclr(np.zeros(4096, dtype=complex), 2, 1, with_chain=False)   # 1.5 B > Nyquist at SPS 2


def test_reconstruct_identity():
    rng = np.random.default_rng(1)
    k = rng.integers(0, 5, 100)
    p1 = rng.integers(0, 128, 100)
    p2 = rng.integers(0, 128, 100)
    x = M.reconstruct({"level": k, "phase1_7": p1, "phase2_7": p2, "n_levels": 4}, 3)
    exp = k / 8 * (np.exp(1j * 2 * np.pi * p1 / 128) + np.exp(1j * 2 * np.pi * p2 / 128))
    assert np.allclose(x, exp)
    x1 = M.reconstruct({"amp7": np.array([127]), "phase7": np.array([32])}, 1)
    assert np.allclose(x1, [127 / 128 * 1j])
    x0 = M.reconstruct({"i": np.array([16384]), "q": np.array([-16384]), "out_w": 16}, 0)
    assert np.allclose(x0, [0.5 - 0.5j])


def test_evm_rejects_short():
    g = generate(2, 2, 256)
    with pytest.raises(ValueError):
        evm(g["baseband"], g["symbols"], 2, 1, with_chain=False, edge_exclude=128)
