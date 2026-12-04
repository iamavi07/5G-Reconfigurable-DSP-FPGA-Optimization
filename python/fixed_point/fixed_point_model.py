"""Full-chain integer-exact model (design 6.2) and golden-vector exporter (design 10.1, 10.3; D2, D10).

run_chain(cfg, iq) composes InterpolatorFixed -> ScsFixed and returns per-stage
integer arrays, saturation counts, the reconstructed complex output and the
float-reference RMSE per stage (the Tier 2 basis).

cfg keys (design 6.2): hbf1, hbf2, hbf3, cic_in, cordic, ang, iter, hybrid,
lut_addr_w, iter_h, L | quality_profile (+ mod_sel, bw_sel), mode, n_levels,
rounding, overflow.

Exporter CLI (run from the project root):
    --case <name> [--case ...]   one golden set per case (grammar of design 10.1)
    --all-cases                  the 45-case regression list of design 10.2
    --n-sym N (2048) --seed S    stimulus length / seed
    --cic-directed               data/python_output/cic_directed/w10_w16_r2/ (W_IN 10, W_OUT 16, R 2)
    --hybrid-grid                data/python_output/hybrid_grid/h<aw>_<ih>/ for every legal grid point
Per case: data/input/<case>_iq.hex, data/python_output/<case>/{hbf1,hbf2,hbf3,cic_in,cic,interp,
cordic|hybrid,acos,scs,top,top_iq}.hex, top_sel.txt, meta.json, meta.plusargs, bounds.json.
Exit 1 if a shipped case shows an HBF/CIC saturation.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.filters.interpolation_model import InterpolatorFixed, InterpolatorFloat  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402
from python.metrics.metrics import reconstruct, reconstruct_float  # noqa: E402
from python.scs.scs_model import ScsFixed, ScsFloat  # noqa: E402
from python.signal_generator import to_iq_int  # noqa: E402
from python.verify import hexio  # noqa: E402

DEFAULT_CFG = {"hbf1": 16, "hbf2": 16, "hbf3": 16, "cic_in": 16, "cordic": 16, "ang": 16, "iter": 15,
               "hybrid": False, "lut_addr_w": 8, "iter_h": 8, "L": 16, "mode": 3, "n_levels": C.N_LEVELS,
               "rounding": C.RTL_ROUNDING, "overflow": C.RTL_OVERFLOW}

TIER2_RMSE_MARGIN = 1.05     # RMSE(RTL vs float) <= 1.05 * RMSE_fxp      (design 10.3)
TIER2_EVM_MARGIN_PCT = 0.05  # EVM_RTL <= EVM_fxp + 0.05 %
TIER2_ACLR_MARGIN_DB = 0.2   # ACLR_RTL <= ACLR_fxp + 0.2 dB
MAG_MIN_PHASE = 0.25         # |v| >= 0.25: domain of the 5.1 phase bound (cordic_phase_m25)


def normalize_cfg(cfg: dict) -> dict:
    """Fill defaults, validate, and resolve quality_profile -> L through the selector."""
    c = dict(DEFAULT_CFG)
    c.update(cfg)
    for k in C.PROFILE_KEYS:
        if not (C.W_MIN <= int(c[k]) <= C.W_MAX):
            raise ValueError(f"cfg[{k}]={c[k]} outside {C.W_MIN}..{C.W_MAX}")
    if c["rounding"] not in C.ROUNDING_MODES or c["overflow"] not in C.OVERFLOW_MODES:
        raise ValueError("invalid rounding/overflow mode")
    if c["mode"] not in (0, 1, 2, 3):
        raise ValueError(f"mode {c['mode']} out of range")
    if "quality_profile" in cfg and "L" not in cfg:
        from python.adaptive.interpolation_selector import InterpolationSelector
        sel = InterpolationSelector.load()
        isel, fb = sel.select(int(c["mod_sel"]), int(c["bw_sel"]), int(c["quality_profile"]))
        c["L"] = C.INTERP_MAP[isel]
        c["expected_interp_sel"], c["expected_sel_fallback"] = int(isel), int(fb)
    if int(c["L"]) not in C.L_TO_INTERP_SEL:
        raise ValueError(f"L={c['L']} not in {sorted(C.L_TO_INTERP_SEL)}")
    return c


def _rmse(a: np.ndarray, b: np.ndarray) -> float:
    d = np.asarray(a, dtype=np.complex128) - np.asarray(b, dtype=np.complex128)
    return float(math.sqrt(np.mean(np.abs(d) ** 2)))


# --------------------------------------------------------------------------
# Float reference and the Tier 2 RMSE recipe (shared with compare_rtl.py)
# --------------------------------------------------------------------------
def float_reference(c: dict, bb: np.ndarray) -> dict:
    """Float golden model for a normalized cfg: per-stage interpolator outputs, SCS float output."""
    fl = InterpolatorFloat(c["L"]).run_stages(bb)
    y_f = fl["interp"]
    if c["mode"] == 0:
        x_float = y_f
    else:
        fF = ScsFloat(c["mode"], c["n_levels"], quantize7=False).run(y_f)
        fF["n_levels"] = c["n_levels"]
        x_float = reconstruct_float(fF, c["mode"])
    return {"stages": fl, "interp": y_f, "x_float": x_float}


def rmse_vs_float(c: dict, widths: dict, stages: dict, cordic, acos, x_hat, ref: dict) -> dict:
    """RMSE of integer stage arrays against the float reference, in LSB of each stage's width.

    stages: {hbf1,hbf2,hbf3,cic_in,cic,interp: (I, Q) | None}; cordic: (mag, phase) | None;
    acos: (t, theta) | None; x_hat: reconstructed complex output | None. Keys absent on the
    integer side are skipped, so the same function serves the model and the RTL arrays.
    """
    fl = ref["stages"]
    rmse: dict[str, float] = {}
    for name in ("hbf1", "hbf2", "hbf3", "cic", "interp"):
        if stages.get(name) is None or fl.get(name) is None:
            continue
        w = widths[name]
        fi, fq = stages[name]
        rmse[name] = _rmse(fi + 1j * fq, fl[name] * (1 << (w - 1)))
    if stages.get("cic_in") is not None and fl.get("hbf3") is not None:
        w = widths["cic_in"]
        fi, fq = stages["cic_in"]
        rmse["cic_in"] = _rmse(fi + 1j * fq, fl["hbf3"] * (1 << (w - 1)))
    y_f = ref["interp"]
    mag_f, ph_f = np.abs(y_f), np.mod(np.angle(y_f), 2 * math.pi)
    W, AW = int(c["cordic"]), int(c["ang"])
    if cordic is not None:
        mag, ph = cordic
        rmse["cordic_mag"] = _rmse(mag, mag_f * (1 << (W - 1)))
        dph = Q.bam_diff(ph, Q.to_bam(ph_f, AW), AW).astype(np.float64)
        rmse["cordic_phase"] = float(math.sqrt(np.mean(dph ** 2)))        # BAM LSB at ANG_W, all samples
        big = mag_f >= MAG_MIN_PHASE
        if np.any(big):
            rmse["cordic_phase_m25"] = float(math.sqrt(np.mean(dph[big] ** 2)))
    if acos is not None:
        t, th = acos
        th_f = np.arccos(np.clip(t.astype(np.float64) / (1 << (W - 1)), -1, 1))
        rmse["acos_theta"] = _rmse(th, th_f * (1 << AW) / (2 * math.pi))
    if x_hat is not None:
        rmse["top"] = _rmse(x_hat, ref["x_float"])                          # full-scale units
    return rmse


def run_chain(cfg: dict, iq, with_float_ref: bool = True) -> dict:
    """iq: complex baseband (peak <= 1) or an (I, Q) tuple of Q1.15 int arrays."""
    t0 = time.time()
    c = normalize_cfg(cfg)
    if isinstance(iq, tuple):
        i_in, q_in = (np.asarray(iq[0], dtype=np.int64), np.asarray(iq[1], dtype=np.int64))
        bb = (i_in + 1j * q_in) / float(1 << 15)
    else:
        bb = np.asarray(iq, dtype=np.complex128)
        i_in, q_in = to_iq_int(bb, 16)
    q = Q.Quantizer(c["rounding"], c["overflow"])
    interp = InterpolatorFixed(c, q=q)
    ir = interp.run(i_in, q_in)
    i_out, q_out = ir["stages"]["interp"]
    scs = ScsFixed(c)
    sr = scs.run(i_out, q_out)
    out_w = ir["out_w"]
    fields = dict(sr["fields"])
    fields.update({"i": i_out, "q": q_out, "out_w": out_w, "n_levels": c["n_levels"]})
    x_hat = reconstruct(fields, c["mode"])
    res = {
        "cfg": c, "L": c["L"], "interp_sel": ir["interp_sel"], "mode": c["mode"],
        "in": (i_in, q_in), "n_in": len(i_in), "n_out": len(i_out),
        "stages": ir["stages"], "widths": ir["widths"], "out_w": out_w,
        "cordic": sr["cordic"], "acos": sr["acos"], "scs_fields": sr["fields"], "scs_word": sr["word"],
        "top_iq": (np.left_shift(i_out, 16 - out_w), np.left_shift(q_out, 16 - out_w)),
        "sat": {**ir["sat"], "mag": sr["sat"]["mag"], "lvl": sr["sat"]["lvl"]},
        "x_hat": x_hat, "cordic_kind": scs.cordic_kind,
    }
    if with_float_ref:
        ref = float_reference(c, bb)
        res["float"] = {"interp": ref["interp"], "x_float": ref["x_float"]}
        res["rmse_fxp"] = rmse_vs_float(c, ir["widths"], ir["stages"], sr["cordic"], sr["acos"], x_hat, ref)
    res["wall_s"] = time.time() - t0
    return res


# --------------------------------------------------------------------------
# Golden export (design 10.1, 10.3; D2)
# --------------------------------------------------------------------------
def stage_packing(c: dict, widths: dict, has_acos: bool) -> tuple[list[str], dict]:
    """Ordered stage list and the packing table {stage: [field, ...]} for a normalized cfg."""
    W, AW = int(c["cordic"]), int(c["ang"])
    cordic_name = "hybrid" if c["hybrid"] else "cordic"
    stages = ["hbf1", "hbf2"]
    pk = {"hbf1": hexio.iq_packing(widths["hbf1"]), "hbf2": hexio.iq_packing(widths["hbf2"])}
    if c["L"] >= 8:
        stages.append("hbf3")
        pk["hbf3"] = hexio.iq_packing(widths["hbf3"])
    if c["L"] >= 16:
        stages += ["cic_in", "cic"]
        pk["cic_in"] = hexio.iq_packing(widths["cic_in"])
        pk["cic"] = hexio.iq_packing(widths["cic"])
    stages += ["interp", cordic_name]
    pk["interp"] = hexio.iq_packing(widths["interp"])
    pk[cordic_name] = hexio.polar_packing(W, AW)
    if has_acos:
        stages.append("acos")
        pk["acos"] = hexio.polar_packing(W, AW, "t", "theta")
    stages += ["scs", "top", "top_iq"]
    pk["scs"] = hexio.scs_packing()
    pk["top"] = hexio.scs_packing()
    pk["top_iq"] = hexio.iq_packing(16)
    return stages, pk


def case_cfg(pc: dict) -> dict:
    """run_chain cfg for a parsed case (config.parse_case output)."""
    cfg = C.profile_cfg(pc["profile"], pc["cordic"], L=pc["L"], qp=pc["qp"], mode=pc["mode"])
    cfg["mod_sel"], cfg["bw_sel"] = pc["mod_sel"], pc["bw_sel"]
    return cfg


def wrappers_for_case(name: str, pc: dict) -> dict:
    """Wrapper names of the regression list and the INTERP_SEL_SOURCE values a case is compatible with."""
    wrappers = sorted({e["wrapper"] for e in C.REGRESSION_CASES if e["case"] == name})
    if pc["selector_driven"]:
        sources = [2]
    else:
        sources = [1] + ([0] if pc["L"] == 16 else [])     # source 0 has FIXED_INTERP_SEL = 2 (L = 16)
    return {"regression_wrappers": wrappers, "interp_sel_sources": sorted(sources)}


def export_case(name: str, n_sym: int = C.N_SYM, seed: int = C.SEED, py_dir: str = C.DATA_PY_DIR,
                input_dir: str = C.DATA_INPUT_DIR, verbose: bool = True) -> dict:
    """Write the golden set of one case. Returns a summary dict (meta, sat, bounds, wall, bytes)."""
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate, write_iq_hex
    from python.cordic.acos_reference import acos_constants
    t0 = time.time()
    pc = C.parse_case(name)
    cfg = case_cfg(pc)
    g = generate(pc["mod_sel"], pc["bw_sel"], n_sym, seed)
    r = run_chain(cfg, g["baseband"], with_float_ref=True)
    c = r["cfg"]
    i_in, q_in = r["in"]
    out_dir = os.path.join(py_dir, name)
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(input_dir, exist_ok=True)
    write_iq_hex(os.path.join(input_dir, f"{name}_iq.hex"), i_in, q_in)
    stages, pk = stage_packing(c, r["widths"], r["acos"] is not None)
    cordic_name = "hybrid" if c["hybrid"] else "cordic"
    counts: dict[str, int] = {}
    arrays: dict[str, np.ndarray] = {}
    for st in stages:
        if st in ("hbf1", "hbf2", "hbf3", "cic_in", "cic", "interp"):
            i_s, q_s = r["stages"][st]
            arrays[st] = hexio.pack_fields(pk[st], {"i": i_s, "q": q_s})
        elif st == cordic_name:
            mag, ph = r["cordic"]
            arrays[st] = hexio.pack_fields(pk[st], {"mag": mag, "phase": ph})
        elif st == "acos":
            t, th = r["acos"]
            arrays[st] = hexio.pack_fields(pk[st], {"t": t, "theta": th})
        elif st in ("scs", "top"):
            arrays[st] = r["scs_word"]
        elif st == "top_iq":
            arrays[st] = hexio.pack_fields(pk[st], {"i": r["top_iq"][0], "q": r["top_iq"][1]})
        counts[st] = hexio.write_hex(os.path.join(out_dir, f"{st}.hex"), arrays[st], hexio.packing_width(pk[st]))
    # selector word {interp_sel_out[1:0], sel_fallback}
    exp_sel = int(c.get("expected_interp_sel", r["interp_sel"]))
    exp_fb = int(c.get("expected_sel_fallback", 0))
    with open(os.path.join(out_dir, "top_sel.txt"), "w") as fh:
        fh.write(f"{(exp_sel << 1) | exp_fb:x}\n")
    m = evaluate(r["x_hat"], g["symbols"], pc["bw_sel"], c["L"])
    acos = acos_constants()
    widths = dict(r["widths"])
    widths.update({"cordic": c["cordic"], "ang": c["ang"], "OUT_W": r["out_w"], "cic_out_w": r["out_w"]})
    meta = {
        "case": name, "cfg": {k: v for k, v in c.items()}, "N_SYM": int(n_sym), "seed": int(seed),
        "N_in": int(r["n_in"]), "N_out": int(r["n_out"]), "L": int(c["L"]), "interp_sel": int(r["interp_sel"]),
        "expected_interp_sel": exp_sel, "expected_sel_fallback": exp_fb,
        "mod_sel": pc["mod_sel"], "bw_sel": pc["bw_sel"], "qp": int(pc["qp"]) if pc["qp"] is not None else 0,
        "profile": pc["profile"], "cordic": pc["cordic"], "hybrid": bool(c["hybrid"]), "mode": int(c["mode"]),
        "rounding": c["rounding"], "overflow": c["overflow"], "stages": stages, "packing": pk,
        "word_w": {st: hexio.packing_width(pk[st]) for st in stages}, "counts": counts,
        "widths": widths, "iter": int(c["iter"]), "lut_addr_w": int(c["lut_addr_w"]), "iter_h": int(c["iter_h"]),
        "n_levels": int(c["n_levels"]), "ACOS_NSTAGES": len(acos["sched"]), "ACOS_SCHED": acos["sched"],
        "cfg_hash": C.cfg_hash(), "sps_in": int(g["sps"]), "sps_out": int(g["sps"]) * int(c["L"]),
        "sat": {k: int(v) for k, v in r["sat"].items()},
        "evm_fxp_pct": m["evm_pct"], "aclr_fxp_db": m["aclr_db"], "delta": m["delta"],
        "input_hex": os.path.relpath(os.path.join(input_dir, f"{name}_iq.hex"), C.PROJECT_ROOT),
    }
    meta.update(wrappers_for_case(name, pc))
    with open(os.path.join(out_dir, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1, default=str)
    with open(os.path.join(out_dir, "meta.plusargs"), "w") as fh:
        fh.write(hexio.plusargs_line(hexio.plusargs_from_meta(meta)) + "\n")
    bounds = {
        "tier1": {st: 0 for st in stages},
        "tier2": {
            "rmse_margin": TIER2_RMSE_MARGIN, "evm_margin_pct": TIER2_EVM_MARGIN_PCT, "aclr_margin_db": TIER2_ACLR_MARGIN_DB,
            "rmse_fxp": r["rmse_fxp"], "rmse_bound": {k: TIER2_RMSE_MARGIN * v for k, v in r["rmse_fxp"].items()},
            "evm_fxp_pct": m["evm_pct"], "evm_bound_pct": m["evm_pct"] + TIER2_EVM_MARGIN_PCT,
            "aclr_fxp_db": m["aclr_db"], "aclr_bound_db": m["aclr_db"] + TIER2_ACLR_MARGIN_DB,
        },
    }
    with open(os.path.join(out_dir, "bounds.json"), "w") as fh:
        json.dump(bounds, fh, indent=1)
    nbytes = sum(os.path.getsize(os.path.join(out_dir, f)) for f in os.listdir(out_dir))
    wall = time.time() - t0
    if verbose:
        print(f"[export] {name}: L={c['L']} mode={c['mode']} N_in={r['n_in']} N_out={r['n_out']} "
              f"sel={exp_sel}/{exp_fb} sat={r['sat']} EVM={m['evm_pct']:.3f}% ACLR={m['aclr_db']:.2f}dB "
              f"{nbytes / 1e6:.1f} MB {wall:.2f}s")
    return {"meta": meta, "bounds": bounds, "sat": r["sat"], "wall_s": wall, "bytes": nbytes}


def filter_saturations(sat: dict) -> dict:
    return {k: int(sat[k]) for k in ("hbf1", "hbf2", "hbf3", "cic")}


def export_cic_directed(n_sym: int = C.N_SYM, seed: int = C.SEED, py_dir: str = C.DATA_PY_DIR,
                        w_in: int = 10, w_out: int = 16, L: int = 16, verbose: bool = True) -> dict:
    """Directed negative-shift CIC set (design 10.2): BASE widths with cic_in = w_in on qam64_bw100_L16."""
    from python.signal_generator import generate
    t0 = time.time()
    R = C.CIC_R_OF_L[L]
    sub = f"w{w_in}_w{w_out}_r{R}"
    cfg = dict(DEFAULT_CFG, cic_in=w_in, cordic=w_out, L=L)
    g = generate(2, 2, n_sym, seed)
    r = run_chain(cfg, g["baseband"], with_float_ref=False)
    out_dir = os.path.join(py_dir, "cic_directed", sub)
    os.makedirs(out_dir, exist_ok=True)
    pk = {"cic_in": hexio.iq_packing(w_in), "cic": hexio.iq_packing(w_out)}
    counts = {}
    for st in ("cic_in", "cic"):
        i_s, q_s = r["stages"][st]
        counts[st] = hexio.write_hex(os.path.join(out_dir, f"{st}.hex"), hexio.pack_fields(pk[st], {"i": i_s, "q": q_s}),
                                     hexio.packing_width(pk[st]))
    from python.filters.cic_model import cic_shift
    case = f"cic_directed/{sub}"
    meta = {"case": case, "kind": "directed", "N_SYM": n_sym, "seed": seed, "stimulus": "qam64_bw100_L16 (BASE widths, cic_in resized to W_IN)",
            "W_IN": w_in, "W_OUT": w_out, "R": R, "N": C.CIC_N, "shift_s": cic_shift(R, w_in, w_out),
            "N_in": counts["cic_in"], "N_out": counts["cic"], "L": L, "interp_sel": C.L_TO_INTERP_SEL[L],
            "expected_interp_sel": C.L_TO_INTERP_SEL[L], "expected_sel_fallback": 0, "mod_sel": 2, "bw_sel": 2, "qp": 0,
            "mode": 3, "rounding": C.RTL_ROUNDING, "stages": ["cic"], "input_stage": "cic_in", "packing": pk,
            "word_w": {k: hexio.packing_width(v) for k, v in pk.items()}, "counts": counts, "compare": "exact",
            "sat": {k: int(v) for k, v in r["sat"].items()}, "cfg_hash": C.cfg_hash()}
    with open(os.path.join(out_dir, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=1)
    with open(os.path.join(out_dir, "meta.plusargs"), "w") as fh:
        fh.write(hexio.plusargs_line(hexio.plusargs_from_meta(meta)) + "\n")
    if verbose:
        print(f"[export] {case}: s={meta['shift_s']} N_in={counts['cic_in']} N_out={counts['cic']} sat={r['sat']} "
              f"{time.time() - t0:.2f}s")
    return meta


def legal_hybrid_points(ang_w: int = C.ANG_W_MAX) -> tuple[list[tuple[int, int, int, int]], list[tuple[int, int, int, str]]]:
    """(legal [(aw, ih, i0, kinv_h)], skipped [(aw, ih, i0, reason)]) under I0 + ITER_H <= ANG_W - 1."""
    from python.cordic.hybrid_cordic import hybrid_point
    legal, skipped = [], []
    for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1):
        for ih in range(C.HP_IH_MIN, C.HP_IH_MAX + 1):
            i0, kinv = hybrid_point(aw, ih)
            if i0 + ih <= ang_w - 1:
                legal.append((aw, ih, i0, kinv))
            else:
                skipped.append((aw, ih, i0, f"cap I0+ITER_H={i0 + ih} > ANG_W-1={ang_w - 1}"))
    return legal, skipped


def export_hybrid_grid(n_sym: int = C.N_SYM, seed: int = C.SEED, py_dir: str = C.DATA_PY_DIR,
                       source_case: str = "qam64_bw100_L16_base_cordic", verbose: bool = True) -> dict:
    """hybrid.hex golden per legal (LUT_ADDR_W, ITER_H) on the interp stream of the source case (design 8)."""
    from python.cordic.hybrid_cordic import HybridCordicFixed
    from python.signal_generator import generate
    t0 = time.time()
    pc = C.parse_case(source_case)
    cfg = case_cfg(pc)
    g = generate(pc["mod_sel"], pc["bw_sel"], n_sym, seed)
    r = run_chain(cfg, g["baseband"], with_float_ref=False)
    i_s, q_s = r["stages"]["interp"]
    W, AW = int(r["cfg"]["cordic"]), int(r["cfg"]["ang"])
    legal, skipped = legal_hybrid_points(AW)
    pk = {"hybrid": hexio.polar_packing(W, AW)}
    written = []
    for aw, ih, i0, kinv in legal:
        h = HybridCordicFixed(W, AW, aw, ih)
        mag, ph = h.run(i_s, q_s)
        sub = f"h{aw}_{ih}"
        out_dir = os.path.join(py_dir, "hybrid_grid", sub)
        n = hexio.write_hex(os.path.join(out_dir, "hybrid.hex"), hexio.pack_fields(pk["hybrid"], {"mag": mag, "phase": ph}), W + AW)
        case = f"hybrid_grid/{sub}"
        meta = {"case": case, "kind": "directed", "source_case": source_case, "input_stage": "interp",
                "input_hex": f"data/python_output/{source_case}/interp.hex", "N_SYM": n_sym, "seed": seed,
                "W": W, "ANG_W": AW, "LUT_ADDR_W": aw, "ITER_H": ih, "I0": i0, "KINV_H": kinv,
                "LUT_FILE": os.path.relpath(C.lut_hex_path(aw), C.PROJECT_ROOT),
                "N_in": n, "N_out": n, "L": r["L"], "interp_sel": r["interp_sel"], "expected_interp_sel": r["interp_sel"],
                "expected_sel_fallback": 0, "mod_sel": pc["mod_sel"], "bw_sel": pc["bw_sel"], "qp": 0, "mode": 3,
                "rounding": C.RTL_ROUNDING, "stages": ["hybrid"], "packing": pk, "word_w": {"hybrid": W + AW},
                "counts": {"hybrid": n}, "compare": "exact", "n_sat_mag": int(h.n_sat), "cfg_hash": C.cfg_hash()}
        with open(os.path.join(out_dir, "meta.json"), "w") as fh:
            json.dump(meta, fh, indent=1)
        with open(os.path.join(out_dir, "meta.plusargs"), "w") as fh:
            fh.write(hexio.plusargs_line(hexio.plusargs_from_meta(meta)) + "\n")
        written.append((aw, ih, i0, n))
    if verbose:
        for aw, ih, i0, reason in skipped:
            print(f"[export] hybrid_grid: skipped h{aw}_{ih} ({reason})")
        print(f"[export] hybrid_grid: {len(written)} legal points written ({len(skipped)} skipped), "
              f"{written[0][3] if written else 0} words each, {time.time() - t0:.1f}s")
    return {"written": written, "skipped": skipped}


def _main(argv: list[str]) -> int:
    import argparse
    from python.signal_generator import generate
    ap = argparse.ArgumentParser(description="full-chain fixed-point model and golden-vector exporter")
    ap.add_argument("--case", action="append", default=[], help="export one golden set (repeatable)")
    ap.add_argument("--all-cases", action="store_true", help="export the 45-case regression list")
    ap.add_argument("--cic-directed", action="store_true", help="export data/python_output/cic_directed/w10_w16_r2")
    ap.add_argument("--hybrid-grid", action="store_true", help="export data/python_output/hybrid_grid/h<aw>_<ih>")
    ap.add_argument("--n-sym", type=int, default=None, help="symbols (default 2048 for export, 512 for the demo)")
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--py-dir", default=C.DATA_PY_DIR)
    ap.add_argument("--input-dir", default=C.DATA_INPUT_DIR)
    # timing/demo entry point (Phase A)
    ap.add_argument("--mod-sel", type=int, default=2)
    ap.add_argument("--bw-sel", type=int, default=2)
    ap.add_argument("--L", type=int, default=16)
    ap.add_argument("--mode", type=int, default=3)
    ap.add_argument("--hybrid", action="store_true")
    a = ap.parse_args(argv)
    exporting = a.case or a.all_cases or a.cic_directed or a.hybrid_grid
    if not exporting:
        n_sym = a.n_sym or C.SWEEP_N_SYM
        g = generate(a.mod_sel, a.bw_sel, n_sym)
        cfg = dict(DEFAULT_CFG, L=a.L, mode=a.mode, hybrid=a.hybrid)
        t0 = time.time()
        r = run_chain(cfg, g["baseband"])
        wall = time.time() - t0
        from python.metrics.metrics import evaluate
        m = evaluate(r["x_hat"], g["symbols"], a.bw_sel, a.L)
        print(f"run_chain L={a.L} mode={a.mode} hybrid={a.hybrid} n_sym={n_sym}: n_in={r['n_in']} n_out={r['n_out']} "
              f"wall={wall:.3f}s sat={r['sat']} EVM={m['evm_pct']:.3f}% ACLR={m['aclr_db']:.2f} dB delta={m['delta']}")
        print("rmse_fxp:", {k: round(v, 4) for k, v in r["rmse_fxp"].items()})
        return 0
    n_sym = a.n_sym or C.N_SYM
    t_all = time.time()
    names = list(a.case)
    if a.all_cases:
        names += [e["case"] for e in C.REGRESSION_CASES]
    seen = set()
    names = [n for n in names if not (n in seen or seen.add(n))]
    for n in names:
        C.parse_case_or_exit(n)
    total_bytes = 0
    failures = []
    for n in names:
        s = export_case(n, n_sym, a.seed, a.py_dir, a.input_dir)
        total_bytes += s["bytes"]
        bad = {k: v for k, v in filter_saturations(s["sat"]).items() if v}
        if bad:
            failures.append((n, bad))
    if a.cic_directed:
        export_cic_directed(n_sym, a.seed, a.py_dir)
    if a.hybrid_grid:
        export_hybrid_grid(n_sym, a.seed, a.py_dir)
    print(f"[export] {len(names)} case(s), {total_bytes / 1e6:.1f} MB, {time.time() - t_all:.1f}s")
    if failures:
        for n, bad in failures:
            print(f"FAIL: shipped case {n} has HBF/CIC saturations {bad}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
