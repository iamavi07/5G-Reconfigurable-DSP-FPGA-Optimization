"""ACLR estimator (design 9.3, segment rule amended -- see below): Welch PSD (Hann,
50 % overlap, two-sided), channel [-B/2, B/2], adjacent channels +-[B/2, 3B/2]; the
worse (larger) adjacent power is reported. Frequencies are in symbol-rate units
(fs = SPS_out, B = 1 + alpha); a guard requires 1.5 B <= fs/2.

Segment rule (amends design 9.3's `min(4096, 2^floor(log2(N/8)))`, which was
measured to make the estimate depend on the oversampling ratio: the SAME ideal
RRC signal reads -65 dB at bw100/L4 but -26 dB at bw20/L32 because the bin width
in symbol-rate units differs 40x). Here the frequency grid is fixed in
symbol-rate units:
    M = min(M_MAX = 256, 2^floor(log2(n_sym / 8)))   bins per symbol rate
    nperseg = M * SPS_out                            -> bin width 1/M, >= 8 segments
This equals the design's 4096 for the bw100 / L = 8 / 2048-symbol case. The
estimator's own resolution floor (ideal span-64 RRC, true ACLR -64.8 dB) is
about -64 to -66 dB at M = 256 and about -60 dB at M = 64 (n_sym 512); it is
constant across (bw_sel, L), so relative comparisons are fair.
`aclr_freqz` gives the analytic ACLR of a tap vector on the same band definition.
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
from scipy.signal import freqz, welch

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

B_SYM = 1.0 + C.RRC_ALPHA        # channel bandwidth in symbol-rate units
M_MAX = 256                      # finest grid: 1/256 symbol rate per bin
MIN_SEGMENTS = 8


def nperseg_rule(n: int, sps_out: int, m_max: int = M_MAX) -> int:
    """nperseg = M * sps_out with M = min(m_max, 2^floor(log2(n_sym/8))), n_sym = n / sps_out."""
    n_sym = n / float(sps_out)
    if n_sym < 2 * MIN_SEGMENTS:
        raise ValueError("too few symbols for a Welch estimate")
    m = min(int(m_max), 2 ** int(math.floor(math.log2(n_sym / MIN_SEGMENTS))))
    return int(m * sps_out)


def band_powers(f: np.ndarray, p: np.ndarray, B: float) -> tuple[float, float, float]:
    df = float(abs(f[1] - f[0]))
    ch = np.abs(f) <= B / 2
    up = (f > B / 2) & (f <= 1.5 * B)
    lo = (f < -B / 2) & (f >= -1.5 * B)
    return float(np.sum(p[ch]) * df), float(np.sum(p[up]) * df), float(np.sum(p[lo]) * df)


def aclr(x_hat: np.ndarray, bw_sel: int, L: int, with_chain: bool = True, m_max: int = M_MAX) -> dict:
    """Returns {aclr_db, aclr_up_db, aclr_lo_db, nperseg, bins_per_symrate, fs, B, p_ch, p_adj}."""
    x_hat = np.asarray(x_hat, dtype=np.complex128)
    sps_in = C.BW_CLASSES[bw_sel]["sps"]
    sps_out = int(sps_in * (int(L) if with_chain else 1))
    fs = float(sps_out)
    if 1.5 * B_SYM > fs / 2:
        raise ValueError(f"ACLR guard: 1.5 B = {1.5 * B_SYM:.3f} exceeds Nyquist {fs / 2:.3f} (fs={fs})")
    nps = nperseg_rule(len(x_hat), sps_out, m_max)
    f, p = welch(x_hat, fs=fs, window="hann", nperseg=nps, noverlap=nps // 2, return_onesided=False,
                 detrend=False, scaling="density")
    order = np.argsort(f)
    f, p = f[order], p[order]
    p_ch, p_up, p_lo = band_powers(f, p, B_SYM)
    adj = max(p_up, p_lo)
    return {"aclr_db": 10 * math.log10(adj / p_ch), "aclr_up_db": 10 * math.log10(p_up / p_ch),
            "aclr_lo_db": 10 * math.log10(p_lo / p_ch), "nperseg": nps, "bins_per_symrate": nps // sps_out,
            "fs": fs, "B": B_SYM, "p_ch": p_ch, "p_adj": adj}


def aclr_freqz(taps: np.ndarray, fs: float, worN: int = 1 << 16) -> float:
    """Analytic ACLR (dB) of a real tap vector: 10 log10(int_{B/2}^{3B/2} |H|^2 / int_{-B/2}^{B/2} |H|^2)."""
    if 1.5 * B_SYM > fs / 2:
        raise ValueError("ACLR guard: 1.5 B exceeds Nyquist")
    w, h = freqz(np.asarray(taps, dtype=np.float64), worN=worN, fs=fs)
    mag2 = np.abs(h) ** 2
    ch = w <= B_SYM / 2
    adj = (w >= B_SYM / 2) & (w <= 1.5 * B_SYM)
    p_ch = 2.0 * np.trapezoid(mag2[ch], w[ch])          # both halves of the symmetric channel
    p_adj = np.trapezoid(mag2[adj], w[adj])
    return 10 * math.log10(p_adj / p_ch)
