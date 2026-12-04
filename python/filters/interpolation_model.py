"""Interpolation chain models (design 4.1, 4.5; D8). InterpolatorFixed mirrors rtl/filters/interpolator.sv.

Pinned width wiring (exactly one datapath):
    i_in/q_in (16) -> HBF1(W_IN 16, W_OUT HBF1_W) -> HBF2(HBF1_W -> HBF2_W) -> HBF3(HBF2_W -> HBF3_W)
    -> ONE standalone resize_q(HBF3_W -> CIC_IN_W) -> CIC(W_IN CIC_IN_W, W_OUT OUT_W = CORDIC_W)
Output mux: L=4 resize_q(HBF2 tap, HBF2_W -> OUT_W); L=8 resize_q(HBF3 tap, HBF3_W -> OUT_W);
L=16/32 CIC output unchanged. Bypassed stages are idle (no output).
Saturation counts: hbf1, hbf2, hbf3, cic (= CIC + pre-CIC resize (L >= 16 only, D8) + mux resize).
"""
from __future__ import annotations

import os
import sys

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.filters.cic_model import CicFixed, CicFloat  # noqa: E402
from python.filters.hbf_model import HbfFixed, HbfFloat, hbf_coeff_sets  # noqa: E402
from python.fixed_point.quantizer import RTL_Q, Quantizer  # noqa: E402

STAGE_ORDER = ("hbf1", "hbf2", "hbf3", "cic_in", "cic", "interp")


def _check_L(L: int) -> int:
    L = int(L)
    if L not in C.L_TO_INTERP_SEL:
        raise ValueError(f"L={L} not in {sorted(C.L_TO_INTERP_SEL)}")
    return L


class InterpolatorFloat:
    """Float chain: HBF1 -> HBF2 [-> HBF3 [-> CIC(R)]] using the quantized taps as floats."""

    def __init__(self, L: int, coeff_sets: list[np.ndarray] | None = None):
        self.L = _check_L(L)
        hq = coeff_sets if coeff_sets is not None else hbf_coeff_sets()
        scale = float(1 << (C.COEF_W - 1))
        self.hbf = [HbfFloat(np.asarray(h, dtype=np.float64) / scale) for h in hq]
        self.R = C.CIC_R_OF_L.get(self.L)
        self.cic = CicFloat(self.R) if self.R else None

    def run_stages(self, x: np.ndarray) -> dict:
        """Per-stage float outputs {hbf1, hbf2, hbf3|None, cic|None, interp}."""
        st: dict = {}
        y = self.hbf[0].run(np.asarray(x))
        st["hbf1"] = y
        y = self.hbf[1].run(y)
        st["hbf2"] = y
        st["hbf3"] = st["cic"] = None
        if self.L >= 8:
            y = self.hbf[2].run(y)
            st["hbf3"] = y
        if self.L >= 16:
            y = self.cic.run(y)
            st["cic"] = y
        st["interp"] = y
        return st

    def run(self, x: np.ndarray) -> np.ndarray:
        """x: complex (or real) baseband at f_in; returns L*len(x) samples."""
        return self.run_stages(x)["interp"]


class InterpolatorFixed:
    """Integer-exact interpolation chain for one (cfg, L); run(i, q) returns per-stage int arrays."""

    def __init__(self, cfg: dict, coeff_sets: list[np.ndarray] | None = None, q: Quantizer = RTL_Q):
        self.L = _check_L(cfg["L"])
        self.interp_sel = C.L_TO_INTERP_SEL[self.L]
        self.w = {k: int(cfg[k]) for k in ("hbf1", "hbf2", "hbf3", "cic_in", "cordic")}
        for k, v in self.w.items():
            if not (C.W_MIN <= v <= C.W_MAX):
                raise ValueError(f"width {k}={v} outside {C.W_MIN}..{C.W_MAX}")
        self.out_w = self.w["cordic"]
        self.q = q
        hq = coeff_sets if coeff_sets is not None else hbf_coeff_sets()
        self.hq = hq
        self.R = C.CIC_R_OF_L.get(self.L)
        self.widths = {"hbf1": self.w["hbf1"], "hbf2": self.w["hbf2"], "hbf3": self.w["hbf3"],
                       "cic_in": self.w["cic_in"], "cic": self.out_w, "interp": self.out_w}

    def _make_chain(self):
        hbf1 = HbfFixed(16, self.w["hbf1"], self.hq[0], q=self.q)
        hbf2 = HbfFixed(self.w["hbf1"], self.w["hbf2"], self.hq[1], q=self.q)
        hbf3 = HbfFixed(self.w["hbf2"], self.w["hbf3"], self.hq[2], q=self.q) if self.L >= 8 else None
        cic = CicFixed(self.w["cic_in"], self.out_w, self.R, q=self.q) if self.L >= 16 else None
        return hbf1, hbf2, hbf3, cic

    def _run_one(self, x: np.ndarray) -> tuple[dict, dict]:
        hbf1, hbf2, hbf3, cic = self._make_chain()
        st: dict = {}
        sat = {"hbf1": 0, "hbf2": 0, "hbf3": 0, "cic": 0}
        st["hbf1"] = hbf1.run(x)
        sat["hbf1"] = hbf1.n_sat
        st["hbf2"] = hbf2.run(st["hbf1"])
        sat["hbf2"] = hbf2.n_sat
        if self.L == 4:
            st["hbf3"] = st["cic_in"] = st["cic"] = None
            out, n = self.q.resize_q_count(st["hbf2"], self.w["hbf2"], self.out_w)
            sat["cic"] += n
        else:
            st["hbf3"] = hbf3.run(st["hbf2"])
            sat["hbf3"] = hbf3.n_sat
            if self.L == 8:
                st["cic_in"] = st["cic"] = None
                out, n = self.q.resize_q_count(st["hbf3"], self.w["hbf3"], self.out_w)
                sat["cic"] += n
            else:
                st["cic_in"], n = self.q.resize_q_count(st["hbf3"], self.w["hbf3"], self.w["cic_in"])
                sat["cic"] += n                       # D8: counted only on L >= 16
                st["cic"] = cic.run(st["cic_in"])
                sat["cic"] += cic.n_sat
                out = st["cic"]
        st["interp"] = out
        return st, sat

    def run(self, i_in: np.ndarray, q_in: np.ndarray) -> dict:
        """Returns {"stages": {name: (I, Q) or None}, "sat": {...}, "widths": {...}, "L", "interp_sel"}."""
        i_in = np.asarray(i_in, dtype=np.int64)
        q_in = np.asarray(q_in, dtype=np.int64)
        if i_in.shape != q_in.shape or i_in.ndim != 1:
            raise ValueError("i_in and q_in must be 1-D arrays of equal length")
        si, sat_i = self._run_one(i_in)
        sq, sat_q = self._run_one(q_in)
        stages = {k: (None if si[k] is None else (si[k], sq[k])) for k in STAGE_ORDER}
        sat = {k: sat_i[k] + sat_q[k] for k in sat_i}
        return {"stages": stages, "sat": sat, "widths": dict(self.widths), "L": self.L,
                "interp_sel": self.interp_sel, "out_w": self.out_w}

    # -- scalar oracle ----------------------------------------------------
    def make_stepper(self):
        """Return a closure step(x) -> list of L interp outputs for one real channel (Python ints)."""
        hbf1, hbf2, hbf3, cic = self._make_chain()
        q = self.q

        def step(x: int) -> list[int]:
            outs = []
            for a in hbf1.step(int(x)):
                for b in hbf2.step(a):
                    if self.L == 4:
                        outs.append(int(q.resize_q(b, self.w["hbf2"], self.out_w)))
                        continue
                    for c in hbf3.step(b):
                        if self.L == 8:
                            outs.append(int(q.resize_q(c, self.w["hbf3"], self.out_w)))
                            continue
                        d = int(q.resize_q(c, self.w["hbf3"], self.w["cic_in"]))
                        outs.extend(cic.step(d))
            return outs
        return step
