"""Python <-> RTL comparison (design 10.3; plan D2).

    python -m python.verify.compare_rtl --case <case> [--stages s1,s2] [--rtl-dir data/rtl_output]
                                        [--py-dir data/python_output] [--reports-dir results/reports]

Per stage: load golden (data/python_output/<case>/<stage>.hex) and RTL
(data/rtl_output/<case>/<stage>.hex); a length mismatch is a hard failure (both
lengths printed); unpack the fields with the packing table of meta.json;
e[n] = RTL - FXP per field (angle fields modulo 2^width, shortest arc); report
e_max and RMSE per field.
  Tier 1: e_max <= 0 on every field of every stage (bit-exactness).
  Tier 2: the RTL arrays are measured against the FLOAT golden model with the
          same recipe as the fixed-point model (rmse_vs_float) and must satisfy
          RMSE <= 1.05 * RMSE_fxp per stage key; the reconstructed RTL `top`
          output must satisfy EVM <= EVM_fxp + 0.05 % and ACLR <= ACLR_fxp + 0.2 dB.
Also: top_sel.txt vs expected ("selector chose L = x, model expected L = y"),
meta.plusargs vs meta.json consistency, refusals (rounding rule != round_half_up,
cfg_hash != current -> exit 1 with both hashes and "re-run experiment_final.py").
Directed sets `common`, `selector`, `cic_directed/<sub>`, `hybrid_grid/h<aw>_<ih>`
are compared word-exact.
Writes results/reports/compare_<case>.json and .md.
Exit 0: all tiers pass. Exit 1: refusal or any comparison failure (hard or tier).
Exit 2: usage error (unknown case, missing golden/RTL directory).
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
from python.fixed_point import quantizer as Q  # noqa: E402
from python.verify import hexio  # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_USAGE = 0, 1, 2

# Directed sets without a stage packing table of their own: (file, word width)
DIRECTED_FILES = {
    "common": [("dsp_common_vectors.hex", 136)],
    "selector": [("decisions.hex", 3)],
}


class CompareError(Exception):
    """A refusal or hard failure; carries the exit code."""

    def __init__(self, msg: str, code: int = EXIT_FAIL):
        super().__init__(msg)
        self.code = code


def _report_name(case: str) -> str:
    return case.replace("/", "_")


def load_meta(py_dir: str, case: str) -> dict | None:
    p = os.path.join(py_dir, case, "meta.json")
    if not os.path.exists(p):
        return None
    with open(p) as fh:
        return json.load(fh)


def check_plusargs(py_dir: str, case: str, meta: dict) -> dict:
    p = os.path.join(py_dir, case, "meta.plusargs")
    if not os.path.exists(p):
        raise CompareError(f"{p} missing")
    with open(p) as fh:
        got = hexio.parse_plusargs(fh.readline())
    exp = {k: str(v) for k, v in hexio.plusargs_from_meta(meta).items()}
    diff = {k: (got.get(k), exp[k]) for k in exp if got.get(k) != exp[k]}
    if diff:
        raise CompareError(f"meta.plusargs disagrees with meta.json: {diff}")
    return got


def refusals(meta: dict, check_hash: bool = True) -> None:
    if meta.get("rounding", C.RTL_ROUNDING) != "round_half_up":
        raise CompareError(f"refused: golden set rounding rule '{meta.get('rounding')}' != round_half_up")
    if check_hash:
        cur = C.cfg_hash()
        if meta.get("cfg_hash") != cur:
            raise CompareError(f"refused: golden cfg_hash {meta.get('cfg_hash')} != current {cur}; "
                               "re-run experiment_final.py (then regenerate the golden set)")


def field_errors(packing: list[dict], gold: np.ndarray, rtl: np.ndarray) -> dict:
    g = hexio.unpack_fields(packing, gold)
    r = hexio.unpack_fields(packing, rtl)
    out = {}
    for f in packing:
        n = f["name"]
        if f["type"] == hexio.ANGLE:
            e = Q.bam_diff(r[n], g[n], int(f["width"])).astype(np.float64)
        else:
            e = (r[n] - g[n]).astype(np.float64)
        out[n] = {"e_max": float(np.max(np.abs(e))) if len(e) else 0.0,
                  "rmse": float(math.sqrt(np.mean(e ** 2))) if len(e) else 0.0,
                  "n_mismatch": int(np.count_nonzero(e)),
                  "first_mismatch": int(np.argmax(e != 0)) if np.any(e != 0) else -1}
    return out


def compare_stage(stage: str, packing: list[dict], gold_path: str, rtl_path: str, tier1_bound: int = 0) -> dict:
    width = hexio.packing_width(packing)
    if not os.path.exists(rtl_path):
        raise CompareError(f"{stage}: RTL file missing: {rtl_path}")
    gold = hexio.read_hex(gold_path, width)
    rtl = hexio.read_hex(rtl_path, width)
    if len(gold) != len(rtl):
        raise CompareError(f"{stage}: length mismatch: golden {len(gold)} words ({gold_path}) vs RTL {len(rtl)} words ({rtl_path})")
    if width > 63:   # directed wide words: exact match on Python ints
        mism = [i for i, (a, b) in enumerate(zip(gold, rtl)) if a != b]
        e_max = 1.0 if mism else 0.0
        res = {"stage": stage, "n": len(gold), "width": width, "fields": {"word": {"e_max": e_max, "rmse": e_max,
               "n_mismatch": len(mism), "first_mismatch": mism[0] if mism else -1}}}
    else:
        res = {"stage": stage, "n": int(len(gold)), "width": width, "fields": field_errors(packing, gold, rtl)}
        res["rtl_words"] = rtl
    res["e_max"] = max(f["e_max"] for f in res["fields"].values())
    res["tier1_pass"] = res["e_max"] <= tier1_bound
    return res


def _rtl_arrays(meta: dict, results: dict) -> tuple[dict, tuple | None, tuple | None, np.ndarray | None]:
    """Rebuild integer stage arrays from the RTL words for the Tier 2 recipe."""
    pk = meta["packing"]
    stages: dict = {}
    for st in ("hbf1", "hbf2", "hbf3", "cic_in", "cic", "interp"):
        if st in results and "rtl_words" in results[st]:
            f = hexio.unpack_fields(pk[st], results[st]["rtl_words"])
            stages[st] = (f["i"], f["q"])
    cordic_name = "hybrid" if meta.get("hybrid") else "cordic"
    cordic = acos = None
    if cordic_name in results and "rtl_words" in results[cordic_name]:
        f = hexio.unpack_fields(pk[cordic_name], results[cordic_name]["rtl_words"])
        cordic = (f["mag"], f["phase"])
    if "acos" in results and "rtl_words" in results["acos"]:
        f = hexio.unpack_fields(pk["acos"], results["acos"]["rtl_words"])
        acos = (f["t"], f["theta"])
    x_hat = None
    top_name = "top" if "top" in results else ("scs" if "scs" in results else None)
    if top_name is not None and "rtl_words" in results[top_name]:
        from python.metrics.metrics import reconstruct
        f = hexio.unpack_fields(pk[top_name], results[top_name]["rtl_words"])
        fields = {"amp7": f["amp7"], "phase7": f["phase7"], "theta7": f["theta7"], "phase1_7": f["phase1_7"],
                  "phase2_7": f["phase2_7"], "level": f["level3"], "n_levels": meta["n_levels"]}
        if meta["mode"] == 0:
            if "top_iq" in results and "rtl_words" in results["top_iq"]:
                g = hexio.unpack_fields(pk["top_iq"], results["top_iq"]["rtl_words"])
                fields.update({"i": np.right_shift(g["i"], 16 - meta["widths"]["OUT_W"]),
                               "q": np.right_shift(g["q"], 16 - meta["widths"]["OUT_W"]), "out_w": meta["widths"]["OUT_W"]})
                x_hat = reconstruct(fields, 0)
            elif "interp" in stages:
                fields.update({"i": stages["interp"][0], "q": stages["interp"][1], "out_w": meta["widths"]["OUT_W"]})
                x_hat = reconstruct(fields, 0)
        else:
            x_hat = reconstruct(fields, meta["mode"])
    return stages, cordic, acos, x_hat


def tier2(meta: dict, bounds: dict, results: dict) -> dict:
    """Tier 2: RTL arrays vs the float golden model; EVM/ACLR of the reconstructed RTL output."""
    from python.fixed_point.fixed_point_model import float_reference, normalize_cfg, rmse_vs_float
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate
    cfg = dict(meta["cfg"])
    cfg.pop("expected_interp_sel", None)
    cfg.pop("expected_sel_fallback", None)
    c = normalize_cfg(cfg)
    g = generate(meta["mod_sel"], meta["bw_sel"], meta["N_SYM"], meta["seed"])
    ref = float_reference(c, g["baseband"])
    widths = {k: int(v) for k, v in meta["widths"].items()}
    stages, cordic, acos, x_hat = _rtl_arrays(meta, results)
    rmse = rmse_vs_float(c, widths, stages, cordic, acos, x_hat, ref)
    t2 = bounds["tier2"]
    rows = {}
    ok = True
    for k, v in rmse.items():
        b = t2["rmse_bound"].get(k)
        p = (b is None) or (v <= b)
        rows[k] = {"rmse_rtl": v, "rmse_fxp": t2["rmse_fxp"].get(k), "bound": b, "pass": bool(p)}
        ok &= bool(p)
    out = {"rmse": rows}
    if x_hat is not None:
        m = evaluate(x_hat, g["symbols"], meta["bw_sel"], meta["L"])
        out["evm_rtl_pct"], out["aclr_rtl_db"] = m["evm_pct"], m["aclr_db"]
        out["evm_bound_pct"], out["aclr_bound_db"] = t2["evm_bound_pct"], t2["aclr_bound_db"]
        out["evm_pass"] = bool(m["evm_pct"] <= t2["evm_bound_pct"])
        out["aclr_pass"] = bool(m["aclr_db"] <= t2["aclr_bound_db"])
        ok &= out["evm_pass"] and out["aclr_pass"]
    out["pass"] = bool(ok)
    return out


def check_top_sel(meta: dict, rtl_dir: str, case: str) -> dict:
    p = os.path.join(rtl_dir, case, "top_sel.txt")
    if not os.path.exists(p):
        return {"present": False, "pass": True}
    with open(p) as fh:
        word = int(fh.readline().strip(), 16) & 7
    got_sel, got_fb = word >> 1, word & 1
    exp_sel, exp_fb = int(meta["expected_interp_sel"]), int(meta["expected_sel_fallback"])
    ok = (got_sel, got_fb) == (exp_sel, exp_fb)
    msg = "" if ok else (f"selector chose L = {C.INTERP_MAP[got_sel]} (interp_sel {got_sel}, fallback {got_fb}), "
                         f"model expected L = {C.INTERP_MAP[exp_sel]} (interp_sel {exp_sel}, fallback {exp_fb})")
    return {"present": True, "got": [got_sel, got_fb], "expected": [exp_sel, exp_fb], "pass": bool(ok), "message": msg}


def read_latency(rtl_dir: str, case: str) -> dict:
    p = os.path.join(rtl_dir, case, "latency.txt")
    out = {}
    if os.path.exists(p):
        with open(p) as fh:
            for line in fh:
                if "=" in line:
                    k, v = line.strip().split("=", 1)
                    try:
                        out[k] = int(v)
                    except ValueError:
                        out[k] = v
    return out


def compare_case(case: str, py_dir: str = C.DATA_PY_DIR, rtl_dir: str = C.DATA_RTL_DIR, stages: list[str] | None = None,
                 reports_dir: str = C.REPORTS_DIR, check_hash: bool = True, verbose: bool = True) -> tuple[int, dict]:
    t0 = time.time()
    report: dict = {"case": case, "stages": {}, "hard_failures": [], "exit": EXIT_FAIL}
    gold_dir = os.path.join(py_dir, case)
    try:
        if not os.path.isdir(gold_dir):
            raise CompareError(f"golden directory missing: {gold_dir} (run fixed_point_model.py --case {case})", EXIT_USAGE)
        if not os.path.isdir(os.path.join(rtl_dir, case)):
            raise CompareError(f"RTL output directory missing: {os.path.join(rtl_dir, case)}", EXIT_USAGE)
        meta = load_meta(py_dir, case)
        directed = case in DIRECTED_FILES or (meta is not None and meta.get("kind") == "directed")
        if meta is None and case not in DIRECTED_FILES:
            raise CompareError(f"{gold_dir}/meta.json missing", EXIT_USAGE)
        if meta is not None:
            report["plusargs"] = check_plusargs(py_dir, case, meta)
            refusals(meta, check_hash=check_hash and not directed)
            report["cfg_hash"] = meta.get("cfg_hash")
        if directed:
            if case in DIRECTED_FILES:
                files = [(f, w, [hexio.field("word", w, hexio.UNSIGNED)]) for f, w in DIRECTED_FILES[case]]
            else:
                files = [(f"{st}.hex", meta["word_w"][st], meta["packing"][st]) for st in meta["stages"]]
            for fname, w, pk in files:
                st = fname[:-4]
                r = compare_stage(st, pk, os.path.join(gold_dir, fname), os.path.join(rtl_dir, case, fname))
                r.pop("rtl_words", None)
                report["stages"][st] = r
            report["tier1_pass"] = all(r["tier1_pass"] for r in report["stages"].values())
            report["tier2"] = {"pass": True, "note": "directed set: exact match only"}
            report["top_sel"] = {"present": False, "pass": True}
        else:
            with open(os.path.join(gold_dir, "bounds.json")) as fh:
                bounds = json.load(fh)
            wanted = stages or meta["stages"]
            unknown = [s for s in wanted if s not in meta["stages"]]
            if unknown:
                raise CompareError(f"unknown stage(s) {unknown}; golden set has {meta['stages']}", EXIT_USAGE)
            results = {}
            for st in wanted:
                rtl_path = os.path.join(rtl_dir, case, f"{st}.hex")
                if stages is None and not os.path.exists(rtl_path):
                    report["stages"][st] = {"stage": st, "skipped": "RTL file absent", "tier1_pass": None}
                    continue
                r = compare_stage(st, meta["packing"][st], os.path.join(gold_dir, f"{st}.hex"), rtl_path,
                                  bounds["tier1"].get(st, 0))
                results[st] = r
                report["stages"][st] = {k: v for k, v in r.items() if k != "rtl_words"}
            compared = [r for r in results.values()]
            if not compared:
                raise CompareError("no RTL stage file found to compare", EXIT_USAGE)
            report["tier1_pass"] = all(r["tier1_pass"] for r in compared)
            report["tier2"] = tier2(meta, bounds, results)
            report["top_sel"] = check_top_sel(meta, rtl_dir, case)
            report["latency"] = read_latency(rtl_dir, case)
            if not report["top_sel"]["pass"]:
                report["hard_failures"].append(report["top_sel"]["message"])
        ok = report["tier1_pass"] and report["tier2"]["pass"] and report["top_sel"]["pass"]
        report["exit"] = EXIT_PASS if ok else EXIT_FAIL
    except CompareError as exc:
        report["hard_failures"].append(str(exc))
        report["exit"] = exc.code
    report["wall_s"] = time.time() - t0
    write_reports(report, reports_dir)
    if verbose:
        print(render_md(report))
    return report["exit"], report


def render_md(rep: dict) -> str:
    lines = [f"# compare_rtl: {rep['case']}", ""]
    verdict = {EXIT_PASS: "PASS", EXIT_FAIL: "FAIL", EXIT_USAGE: "USAGE ERROR"}[rep["exit"]]
    lines.append(f"Verdict: **{verdict}** (exit {rep['exit']}); cfg_hash {rep.get('cfg_hash', '-')}; {rep.get('wall_s', 0):.2f} s")
    for h in rep["hard_failures"]:
        lines.append(f"- HARD FAILURE: {h}")
    if rep["stages"]:
        lines += ["", "| stage | words | field | e_max | RMSE | mismatches | Tier 1 |", "|---|---|---|---|---|---|---|"]
        for st, r in rep["stages"].items():
            if r.get("skipped"):
                lines.append(f"| {st} | - | - | - | - | - | skipped ({r['skipped']}) |")
                continue
            for fn, f in r["fields"].items():
                lines.append(f"| {st} | {r['n']} | {fn} | {f['e_max']:.0f} | {f['rmse']:.4g} | {f['n_mismatch']} | "
                             f"{'pass' if r['tier1_pass'] else 'FAIL'} |")
    t2 = rep.get("tier2")
    if t2 and "rmse" in t2:
        lines += ["", "Tier 2 (RTL vs float golden model):", "",
                  "| key | RMSE_rtl | RMSE_fxp | bound (1.05x) | verdict |", "|---|---|---|---|---|"]
        for k, v in t2["rmse"].items():
            b = "-" if v["bound"] is None else f"{v['bound']:.4g}"
            fx = "-" if v["rmse_fxp"] is None else f"{v['rmse_fxp']:.4g}"
            lines.append(f"| {k} | {v['rmse_rtl']:.4g} | {fx} | {b} | {'pass' if v['pass'] else 'FAIL'} |")
        if "evm_rtl_pct" in t2:
            lines.append(f"\nEVM_rtl {t2['evm_rtl_pct']:.4f} % (bound {t2['evm_bound_pct']:.4f} %): "
                         f"{'pass' if t2['evm_pass'] else 'FAIL'}; ACLR_rtl {t2['aclr_rtl_db']:.3f} dB "
                         f"(bound {t2['aclr_bound_db']:.3f} dB): {'pass' if t2['aclr_pass'] else 'FAIL'}")
    elif t2:
        lines.append(f"\nTier 2: {t2.get('note', 'pass' if t2['pass'] else 'FAIL')}")
    ts = rep.get("top_sel")
    if ts and ts.get("present"):
        lines.append(f"\ntop_sel: got {ts['got']} expected {ts['expected']}: {'pass' if ts['pass'] else 'FAIL'}")
    if rep.get("latency"):
        lines.append(f"\nlatency: {rep['latency']}")
    return "\n".join(lines) + "\n"


def write_reports(rep: dict, reports_dir: str) -> None:
    os.makedirs(reports_dir, exist_ok=True)
    base = os.path.join(reports_dir, f"compare_{_report_name(rep['case'])}")
    with open(base + ".json", "w") as fh:
        json.dump(rep, fh, indent=1, default=lambda o: o.tolist() if isinstance(o, np.ndarray) else str(o))
    with open(base + ".md", "w") as fh:
        fh.write(render_md(rep))


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="compare RTL outputs against the Python golden set")
    ap.add_argument("--case", required=True)
    ap.add_argument("--stages", default=None, help="comma-separated subset of stages")
    ap.add_argument("--rtl-dir", default=C.DATA_RTL_DIR)
    ap.add_argument("--py-dir", default=C.DATA_PY_DIR)
    ap.add_argument("--reports-dir", default=C.REPORTS_DIR)
    ap.add_argument("--no-hash-check", action="store_true", help="skip the cfg_hash refusal (debug only)")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if a.case not in DIRECTED_FILES and not a.case.startswith(("cic_directed/", "hybrid_grid/")):
        C.parse_case_or_exit(a.case)
    stages = a.stages.split(",") if a.stages else None
    code, _ = compare_case(a.case, a.py_dir, a.rtl_dir, stages, a.reports_dir, not a.no_hash_check, not a.quiet)
    return code


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
