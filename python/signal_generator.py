"""Test-signal generator (design 2.1): gray-coded M-QAM, RRC pulse shaping
(span 64 symbols, alpha 0.22), peak normalized to 0.8, Q1.15 hex writer.

`rrc_taps(span, sps, alpha)` is the single RRC prototype shared with the EVM
estimator (python/metrics/evm.py) so the matched filter is exactly matched.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from scipy.signal import fftconvolve

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.fixed_point.quantizer import to_q  # noqa: E402


def rrc_taps(span: int, sps, alpha: float = C.RRC_ALPHA, frac_shift: float = 0.0) -> np.ndarray:
    """Root-raised-cosine prototype of `span` symbols at `sps` samples/symbol, unit energy.

    Length is span*sps + 1 (symmetric, centre index span*sps/2). `frac_shift`
    (in samples) shifts the sampling grid: tap n is rrc((n - N_c - frac_shift)/sps),
    which the EVM estimator uses for the half-sample CIC delay (design 9.2).
    sps may be a float (it is an integer for every case in this project).
    """
    span = int(span)
    n_taps = int(round(span * sps)) + 1
    n_c = (n_taps - 1) / 2.0
    n = np.arange(n_taps, dtype=np.float64)
    t = (n - n_c - frac_shift) / float(sps)   # in symbol periods
    h = np.empty(n_taps, dtype=np.float64)
    eps = 1e-10
    at_zero = np.abs(t) < eps
    sing = np.abs(np.abs(t) - 1.0 / (4.0 * alpha)) < eps if alpha > 0 else np.zeros_like(at_zero)
    reg = ~(at_zero | sing)
    tr = t[reg]
    num = np.sin(np.pi * tr * (1 - alpha)) + 4 * alpha * tr * np.cos(np.pi * tr * (1 + alpha))
    den = np.pi * tr * (1 - (4 * alpha * tr) ** 2)
    h[reg] = num / den
    h[at_zero] = 1.0 - alpha + 4 * alpha / np.pi
    if alpha > 0:
        h[sing] = (alpha / np.sqrt(2.0)) * ((1 + 2 / np.pi) * np.sin(np.pi / (4 * alpha))
                                            + (1 - 2 / np.pi) * np.cos(np.pi / (4 * alpha)))
    return h / np.sqrt(np.sum(h * h))


def _gray_levels(m_axis: int) -> np.ndarray:
    """Gray-coded PAM levels: index i (the data bits of one axis) -> amplitude level."""
    n = np.arange(m_axis)
    gray = n ^ (n >> 1)              # binary -> gray code
    # position of each gray code word on the axis; invert so that adjacent levels differ in one bit
    pos = np.empty(m_axis, dtype=np.int64)
    pos[gray] = n
    return (2 * pos - (m_axis - 1)).astype(np.float64)


def qam_constellation(mod_sel: int) -> np.ndarray:
    """Unit-average-power gray-coded M-QAM points indexed by the symbol integer 0..M-1."""
    if mod_sel not in C.MOD_ORDER:
        raise ValueError(f"mod_sel {mod_sel} out of range 0..3")
    M = C.MOD_ORDER[mod_sel]
    m_axis = int(round(np.sqrt(M)))
    bits_axis = int(np.log2(m_axis))
    levels = _gray_levels(m_axis)
    idx = np.arange(M)
    i_idx = idx >> bits_axis
    q_idx = idx & (m_axis - 1)
    pts = levels[i_idx] + 1j * levels[q_idx]
    return pts / np.sqrt(np.mean(np.abs(pts) ** 2))


def generate(mod_sel: int, bw_sel: int, n_sym: int = C.N_SYM, seed: int = C.SEED) -> dict:
    """Return {"baseband", "symbols", "sym_idx", "taps", "sps", "peak_scale", "n_sym", "seed"}.

    baseband has exactly n_sym * SPS_in complex samples, starts with the RRC
    filter transient (TX delay SPAN/2 symbols) and has peak magnitude PEAK_NORM.
    """
    if mod_sel not in C.MOD_ORDER:
        raise ValueError(f"mod_sel {mod_sel} out of range 0..3")
    if bw_sel not in C.BW_CLASSES:
        raise ValueError(f"bw_sel {bw_sel} out of range 0..3")
    n_sym = int(n_sym)
    if n_sym < C.N_SYM_MIN:
        raise ValueError(f"n_sym={n_sym} < {C.N_SYM_MIN}: the {C.EDGE_EXCLUDE_SYM}-symbol edge exclusion "
                         "at both ends would leave no symbols")
    sps = C.BW_CLASSES[bw_sel]["sps"]
    rng = np.random.default_rng(seed)
    M = C.MOD_ORDER[mod_sel]
    sym_idx = rng.integers(0, M, size=n_sym)
    const = qam_constellation(mod_sel)
    symbols = const[sym_idx]
    taps = rrc_taps(C.RRC_SPAN, sps, C.RRC_ALPHA)
    up = np.zeros(n_sym * sps, dtype=np.complex128)
    up[::sps] = symbols
    full = fftconvolve(up, taps, mode="full")
    bb = full[: n_sym * sps]
    peak = float(np.max(np.abs(bb)))
    scale = C.PEAK_NORM / peak
    bb = bb * scale
    return {"baseband": bb, "symbols": symbols, "sym_idx": sym_idx, "taps": taps, "sps": sps,
            "peak_scale": scale, "n_sym": n_sym, "seed": int(seed), "mod_sel": mod_sel, "bw_sel": bw_sel}


def to_iq_int(baseband: np.ndarray, W: int = 16) -> tuple[np.ndarray, np.ndarray]:
    """Complex float baseband -> (I, Q) Q1.(W-1) int64 arrays."""
    bb = np.asarray(baseband)
    if bb.ndim != 1 or not np.iscomplexobj(bb):
        raise ValueError("baseband must be a complex 1-D array")
    if np.max(np.abs(bb)) > 1.0:
        raise ValueError("baseband peak exceeds 1.0")
    return to_q(bb.real, W), to_q(bb.imag, W)


def write_iq_hex(path: str, i_q: np.ndarray, q_q: np.ndarray, W: int = 16) -> int:
    """Write {I[W-1:0], Q[W-1:0]} words, one per line, unpadded hex. Returns the line count."""
    mask = (1 << W) - 1
    words = ((np.asarray(i_q, dtype=np.int64) & mask) << W) | (np.asarray(q_q, dtype=np.int64) & mask)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as fh:
        fh.write("\n".join(f"{int(w):x}" for w in words))
        fh.write("\n")
    return len(words)


def read_iq_hex(path: str, W: int = 16) -> tuple[np.ndarray, np.ndarray]:
    mask = (1 << W) - 1
    half = 1 << (W - 1)
    i_l, q_l = [], []
    with open(path) as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s or s.startswith("//"):
                continue
            try:
                w = int(s, 16)
            except ValueError as exc:
                raise ValueError(f"{path}:{ln}: malformed hex '{s}'") from exc
            i = (w >> W) & mask
            q = w & mask
            i_l.append(i - (1 << W) if i & half else i)
            q_l.append(q - (1 << W) if q & half else q)
    return np.array(i_l, dtype=np.int64), np.array(q_l, dtype=np.int64)


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="QAM/RRC stimulus generator")
    ap.add_argument("--mod-sel", type=int, default=2)
    ap.add_argument("--bw-sel", type=int, default=2)
    ap.add_argument("--n-sym", type=int, default=C.N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--out", default=None, help="hex output path")
    a = ap.parse_args(argv)
    g = generate(a.mod_sel, a.bw_sel, a.n_sym, a.seed)
    i_q, q_q = to_iq_int(g["baseband"])
    print(f"mod_sel={a.mod_sel} bw_sel={a.bw_sel} sps={g['sps']} samples={len(i_q)} "
          f"peak={np.max(np.abs(g['baseband'])):.4f}")
    if a.out:
        n = write_iq_hex(a.out, i_q, q_q)
        print(f"wrote {a.out} ({n} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
