"""Half-band interpolate-by-2 models (design 4.3). HbfFixed mirrors rtl/filters/hbf.sv.

For input x[n] (rate f) the output y[m] (rate 2f) is
    y[2n]   = sum_{j=0}^{2K-1} h[2j] x[n-j]        (even phase, K unique multipliers)
    y[2n+1] = x[n-(K-1)]                            (odd phase, pure delay, centre tap 1.0)
HbfFixed: even phase = np.convolve on int64 with ONE rnd_shr + sat_s to W_OUT
(shift = (COEF_W-1) + (W_IN-1) - (W_OUT-1)); odd phase = resize_q(W_IN -> W_OUT)
of the delayed input; outputs interleaved (even, odd) per input sample.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from scipy.signal import upfirdn

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.fixed_point.quantizer import RTL_Q, Quantizer  # noqa: E402


def hbf_coeff_sets() -> list[np.ndarray]:
    """Full quantized tap vectors (Q1.15 ints, centre 32768) for HBF1..3 from design_hbf.design_all()."""
    from python.filters.design_hbf import design_all
    return [d.h_q for d in design_all()]


class HbfFloat:
    """Floating-point half-band interpolator (scipy upfirdn). Delay (N-1)/2 output samples."""

    def __init__(self, h: np.ndarray):
        self.h = np.asarray(h, dtype=np.float64)
        if len(self.h) % 4 != 3:
            raise ValueError("half-band length must be 4K-1")

    def run(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x)
        y = upfirdn(self.h, x, up=2)
        return y[: 2 * len(x)]


class HbfFixed:
    """Integer-exact half-band interpolator, vectorized over samples.

    h_q: the FULL quantized tap vector (length 4K-1, Q1.(COEF_W-1) ints, centre 2^(COEF_W-1)).
    """

    def __init__(self, w_in: int, w_out: int, h_q: np.ndarray, coef_w: int = C.COEF_W,
                 q: Quantizer = RTL_Q):
        self.w_in, self.w_out, self.coef_w = int(w_in), int(w_out), int(coef_w)
        if not (2 <= self.w_in <= 32 and 2 <= self.w_out <= 32):
            raise ValueError("HbfFixed widths must be in 2..32")
        h_q = np.asarray(h_q, dtype=np.int64)
        if len(h_q) % 4 != 3:
            raise ValueError("half-band length must be 4K-1")
        self.ntaps = len(h_q)
        self.K = (self.ntaps + 1) // 4
        self.h_even = h_q[0::2].copy()        # 2K taps h[0], h[2], ..., h[4K-2]
        self.q = q
        self.shift = (self.coef_w - 1) + (self.w_in - 1) - (self.w_out - 1)
        if self.shift < 0:
            raise ValueError("HbfFixed: W_OUT > W_IN + COEF_W - 1 is not supported")
        self.n_sat = 0
        self.reset()

    # -- vectorized -------------------------------------------------------
    def run(self, x: np.ndarray) -> np.ndarray:
        """x: int64 Q1.(W_IN-1) samples (zero initial state). Returns 2*len(x) int64 Q1.(W_OUT-1) samples."""
        x = np.asarray(x, dtype=np.int64)
        n = len(x)
        acc = np.convolve(x, self.h_even)[:n]
        even, n_sat = self.q.narrow(acc, self.shift, self.w_out)
        delayed = np.concatenate((np.zeros(self.K - 1, dtype=np.int64), x))[:n]
        odd, n_sat_odd = self.q.resize_q_count(delayed, self.w_in, self.w_out)
        self.n_sat += n_sat + n_sat_odd
        y = np.empty(2 * n, dtype=np.int64)
        y[0::2] = even
        y[1::2] = odd
        return y

    # -- scalar oracle ----------------------------------------------------
    def reset(self) -> None:
        self.line = [0] * (2 * self.K)

    def step(self, x: int) -> tuple[int, int]:
        """One input sample -> (even, odd) output pair with Python ints (RTL delay line semantics)."""
        self.line = [int(x)] + self.line[:-1]
        acc = 0
        for j in range(2 * self.K):
            acc += int(self.h_even[j]) * self.line[j]
        even = int(self.q.sat_s(self.q.rnd_shr(acc, self.shift), self.w_out))
        odd = int(self.q.resize_q(self.line[self.K - 1], self.w_in, self.w_out))
        return even, odd
