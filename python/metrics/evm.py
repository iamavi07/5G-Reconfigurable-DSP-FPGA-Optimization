"""EVM estimator (design 9.2) with an exact rational chain group delay.

D_chain = (SPAN/2) SPS_in L + sum_{k active} (N_k-1)/2 * L/2^k + [3(R-1)/2 if L >= 16]
D_int = floor(D_chain), D_frac in {0, 1/2}. The receive matched filter is the RRC
prototype sampled on a grid shifted by D_frac (delay N_c + D_frac), so the total
delay D_int + N_c + 2 D_frac is an integer; symbol instants m_k = that + delta + k SPS_out
with delta in -2..2 chosen by the NORMALIZED correlation (= minimum LS residual; see
the note in evm()). LS complex gain, first/last 64 symbols excluded.
Matched filtering uses scipy.signal.fftconvolve.
"""
from __future__ import annotations

import math
import os
import sys
import warnings

import numpy as np
from scipy.signal import fftconvolve

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.signal_generator import rrc_taps  # noqa: E402

DELTA_RANGE = 2


def chain_delay(bw_sel: int, L: int, with_chain: bool = True) -> tuple[float, int, float]:
    """(D_chain, D_int, D_frac) in output samples. with_chain=False: TX only at the input rate (L must be 1)."""
    sps_in = C.BW_CLASSES[bw_sel]["sps"]
    if not with_chain:
        d = (C.RRC_SPAN / 2) * sps_in
        return float(d), int(math.floor(d)), float(d - math.floor(d))
    L = int(L)
    if L not in C.L_TO_INTERP_SEL:
        raise ValueError(f"L={L} not in {sorted(C.L_TO_INTERP_SEL)}")
    d_tx = (C.RRC_SPAN / 2) * sps_in * L
    active = (1, 2) if L == 4 else (1, 2, 3)
    d_hbf = sum((C.HBF_NTAPS[k - 1] - 1) / 2 * L / (2 ** k) for k in active)
    d_cic = 3 * (C.CIC_R_OF_L[L] - 1) / 2 if L >= 16 else 0.0
    d = d_tx + d_hbf + d_cic
    d_int = int(math.floor(d))
    d_frac = d - d_int
    if d_frac not in (0.0, 0.5):
        raise ValueError(f"d_frac={d_frac} not in {{0, 1/2}} (HBF taps must be 4K-1, CIC order 3)")
    return float(d), d_int, float(d_frac)


def evm(x_hat: np.ndarray, symbols: np.ndarray, bw_sel: int, L: int, with_chain: bool = True,
        ignore_frac_delay: bool = False, delta_range: int = DELTA_RANGE,
        edge_exclude: int = C.EDGE_EXCLUDE_SYM) -> dict:
    """EVM (%) of the complex output x_hat (rate f_out) against the known symbols.

    Result keys: evm_pct, d_chain, d_int, d_frac, n_c, delta, sps_out, gain, n_sym_used, s_hat (sampled symbols).
    """
    x_hat = np.asarray(x_hat, dtype=np.complex128)
    symbols = np.asarray(symbols, dtype=np.complex128)
    if x_hat.ndim != 1 or symbols.ndim != 1:
        raise ValueError("x_hat and symbols must be 1-D")
    sps_in = C.BW_CLASSES[bw_sel]["sps"]
    L_eff = int(L) if with_chain else 1
    sps_out = sps_in * L_eff
    d_chain, d_int, d_frac = chain_delay(bw_sel, L_eff, with_chain)
    d_frac_used = 0.0 if ignore_frac_delay else d_frac
    h_rx = rrc_taps(C.RRC_SPAN, sps_out, C.RRC_ALPHA, frac_shift=d_frac_used)
    n_c = (len(h_rx) - 1) // 2
    y = fftconvolve(x_hat, h_rx, mode="full")
    n_sym = len(symbols)
    k = np.arange(edge_exclude, n_sym - edge_exclude)
    if len(k) == 0:
        raise ValueError(f"n_sym={n_sym} leaves no symbols after excluding {edge_exclude} at each end")
    base = d_int + n_c + int(round(2 * d_frac_used)) + k * sps_out
    s = symbols[k]
    best = None
    for delta in range(-delta_range, delta_range + 1):
        idx = base + delta
        if idx[-1] >= len(y) or idx[0] < 0:
            continue
        s_hat = y[idx]
        # normalized correlation |sum s_hat* s|^2 / sum |s_hat|^2  == minimum LS residual (EVM). The raw
        # |sum s_hat* s| of the design text is too flat at high oversampling (a 1-sample shift at
        # SPS_out = 320 changes it by 1e-6 relative) and was measured to pick delta = +1 on a float chain.
        corr = abs(np.vdot(s_hat, s)) ** 2 / float(np.vdot(s_hat, s_hat).real)
        if best is None or corr > best[0]:
            best = (corr, delta, s_hat)
    if best is None:
        raise ValueError("output too short for the symbol instants")
    _, delta, s_hat = best
    g = np.vdot(s_hat, s) / np.vdot(s_hat, s_hat)
    err = g * s_hat - s
    evm_pct = 100.0 * math.sqrt(float(np.sum(np.abs(err) ** 2) / np.sum(np.abs(s) ** 2)))
    if delta != 0:
        warnings.warn(f"evm: delta search chose {delta} (bw_sel={bw_sel}, L={L_eff})", stacklevel=2)
    return {"evm_pct": evm_pct, "d_chain": d_chain, "d_int": d_int, "d_frac": d_frac, "d_frac_used": d_frac_used,
            "n_c": n_c, "delta": int(delta), "sps_out": sps_out, "gain": complex(g), "n_sym_used": len(k),
            "s_hat": g * s_hat, "s_ref": s}
