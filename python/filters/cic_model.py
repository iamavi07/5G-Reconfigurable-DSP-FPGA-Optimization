"""3rd-order interpolating CIC models (design 2.3, 4.4). CicFixed mirrors rtl/filters/cic.sv.

Structure: N combs at the low rate -> zero-stuff by R -> N integrators at the
high rate (CIC_W = W_IN + N*log2(R_MAX) = W_IN + 6 bits, modular wrap) ->
normalizer: one two-direction constant shift s(R) = (N-1)*log2(R) - (W_OUT - W_IN)
    s >= 0 : sat_s(rnd_shr(acc, s), W_OUT)     (one rounding)
    s <  0 : sat_s(acc << -s, W_OUT)           (exact)
DC gain R^(N-1) (4 for R=2, 16 for R=4); group delay 3(R-1)/2 output samples.
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.fixed_point.quantizer import RTL_Q, Quantizer, count_sat_s, wrap_s  # noqa: E402


def cic_shift(R: int, w_in: int, w_out: int, N: int = C.CIC_N) -> int:
    return (N - 1) * int(round(math.log2(R))) - (w_out - w_in)


class CicFloat:
    """Floating-point CIC interpolator in its equivalent FIR form (zero-stuff, boxcar^N / R^(N-1))."""

    def __init__(self, R: int, N: int = C.CIC_N):
        if R not in (2, 4):
            raise ValueError("R must be 2 or 4")
        self.R, self.N = int(R), int(N)
        g = np.ones(self.R)
        for _ in range(self.N - 1):
            g = np.convolve(g, np.ones(self.R))
        self.kernel = g / float(self.R ** (self.N - 1))

    def run(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x)
        z = np.zeros(self.R * len(x), dtype=x.dtype)
        z[:: self.R] = x
        return np.convolve(z, self.kernel)[: len(z)]


class CicFixed:
    """Integer-exact CIC, vectorized (combs by shifted subtraction, integrators by cumsum + modular
    sign-restore after each pass), with a scalar step() oracle running the per-sample recurrences."""

    def __init__(self, w_in: int, w_out: int, R: int, N: int = C.CIC_N, r_max: int = C.CIC_R_MAX,
                 q: Quantizer = RTL_Q):
        if R not in (2, 4):
            raise ValueError("R must be 2 or 4")
        self.w_in, self.w_out, self.R, self.N = int(w_in), int(w_out), int(R), int(N)
        self.cic_w = self.w_in + self.N * int(round(math.log2(r_max)))
        self.s = cic_shift(self.R, self.w_in, self.w_out, self.N)
        self.q = q
        self.n_sat = 0
        self.reset()

    def _normalize(self, acc: np.ndarray) -> tuple[np.ndarray, int]:
        if self.s >= 0:
            return self.q.narrow(acc, self.s, self.w_out)
        v = np.left_shift(acc, -self.s)
        return self.q.sat_s(v, self.w_out), count_sat_s(v, self.w_out)

    def run(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.int64)
        c = x
        for _ in range(self.N):
            c = wrap_s(c - np.concatenate((np.zeros(1, dtype=np.int64), c[:-1])), self.cic_w)
        z = np.zeros(self.R * len(x), dtype=np.int64)
        z[:: self.R] = c
        acc = z
        for _ in range(self.N):
            acc = wrap_s(np.cumsum(acc), self.cic_w)
        out, n_sat = self._normalize(acc)
        self.n_sat += n_sat
        return out

    # -- scalar oracle ----------------------------------------------------
    def reset(self) -> None:
        self.comb_prev = [0] * self.N
        self.integ = [0] * self.N

    def step(self, x: int) -> list[int]:
        """One input sample -> R output samples (Python ints)."""
        v = int(x)
        for i in range(self.N):
            d = v - self.comb_prev[i]
            self.comb_prev[i] = v
            v = int(wrap_s(d, self.cic_w))
        outs = []
        for slot in range(self.R):
            u = v if slot == 0 else 0
            for i in range(self.N):
                self.integ[i] = int(wrap_s(self.integ[i] + u, self.cic_w))
                u = self.integ[i]
            if self.s >= 0:
                y = int(self.q.sat_s(self.q.rnd_shr(u, self.s), self.w_out))
            else:
                y = int(self.q.sat_s(u << (-self.s), self.w_out))
            outs.append(y)
        return outs
