"""Experiment F orchestration -- the mandated order of design 6.4 / plan D1, D15:

    gen_all -> C (experiment_lut --hybrid --apply) -> gen_all -> D (experiment_precision --apply) -> gen_all
    -> cap assert (OPT_ANG_W >= I0 + OPT_ITER_H + 1, exit 1 with both numbers)
    -> E (experiment_interpolation --emit) -> E' (--derive-profiles, re-emit; exit 1 if degenerate)
    -> gen_wrappers (wrapper families + .qsf revisions for the OPT point just applied)
    -> results/tables/final_comparison.csv / .md skeleton (Experiment F ladder rows; FPGA cells TBM).

Every step runs as a subprocess from the project root and the run aborts on the first
non-zero exit. The ladder's EVM/ACLR cells come from the Python model (qam64_bw100_L16,
mode 3, --final-n-sym symbols); the latency cells are the nominal design 3.3 values
(measured ones are TBM until the RTL regression writes latency.txt); all FPGA cells are TBM.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

FINAL_CSV = os.path.join(C.TABLES_DIR, "final_comparison.csv")
FINAL_MD = os.path.join(C.TABLES_DIR, "final_comparison.md")
FPGA_COLS = ["alm", "registers", "dsp_blocks", "m10k_blocks", "fmax_mhz", "dyn_power_mw", "latency_measured_clk"]
COLS = ["rung", "wrapper", "use_hybrid_cordic", "interp_sel_source", "widths", "hybrid_point", "stimulus", "L",
        "evm_pct", "aclr_db", "latency_out_valid_nominal_clk", "latency_iq_valid_nominal_clk"] + FPGA_COLS + ["note"]


def run_step(name: str, args: list[str], log: list[dict]) -> None:
    t0 = time.time()
    cmd = [sys.executable, "-m"] + args
    print(f"[F] ==== {name}: {' '.join(args)}", flush=True)
    r = subprocess.run(cmd, cwd=_ROOT, text=True)
    wall = time.time() - t0
    log.append({"step": name, "args": args, "exit": r.returncode, "wall_s": wall})
    print(f"[F] ==== {name}: exit {r.returncode} in {wall:.1f}s", flush=True)
    if r.returncode != 0:
        raise SystemExit(r.returncode)


def cap_assert(log: list[dict]) -> dict:
    from python.cordic.hybrid_cordic import hybrid_point
    opt = C.current_opt()
    i0, kinv = hybrid_point(opt["lut_addr_w"], opt["iter_h"])
    need = i0 + opt["iter_h"] + 1
    ok = opt["ang"] >= need
    print(f"[F] cap assert: OPT_ANG_W={opt['ang']} {'>=' if ok else '<'} I0+OPT_ITER_H+1={i0}+{opt['iter_h']}+1={need} "
          f"(hybrid point {opt['lut_addr_w']}/{opt['iter_h']}) -> {'ok' if ok else 'FAIL'}")
    log.append({"step": "cap assert", "exit": 0 if ok else 1, "wall_s": 0.0, "opt_ang_w": opt["ang"], "i0": i0, "iter_h": opt["iter_h"]})
    if not ok:
        raise SystemExit(1)
    return {"opt": opt, "i0": i0, "kinv_h": kinv}


def ladder_rows(final_n_sym: int, verbose: bool = True) -> list[dict]:
    from python.adaptive.interpolation_selector import InterpolationSelector
    from python.cordic.acos_reference import acos_constants
    from python.fixed_point.fixed_point_model import run_chain
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate
    prof = C.read_profiles()
    base, opt = prof["BASE"], prof["OPT"]
    aw, ih = opt["lut_addr_w"], opt["iter_h"]
    nst = len(acos_constants()["sched"])
    L = 16
    g = generate(2, 2, final_n_sym, C.SEED)

    def measure(profile: str, cordic: str) -> tuple[float, float]:
        cfg = C.profile_cfg(profile, cordic, L=L, mode=3)
        r = run_chain(cfg, g["baseband"], with_float_ref=False)
        m = evaluate(r["x_hat"], g["symbols"], 2, L)
        return m["evm_pct"], m["aclr_db"]

    def widths_str(p: dict) -> str:
        return "/".join(f"{k}={p[k]}" for k in C.PROFILE_KEYS)

    lat_base_out = base["iter"] + 3 + 1 + (nst + 2) + 1 + 18          # cordic 18 + lvl 1 + acos 17 + combine 1 + interp 18 = 55
    lat_hyb_out = ih + 7 + 1 + (nst + 2) + 1 + 18                      # ITER_H + 44
    lat_iq = 18
    e_b, a_b = measure("base", "cordic")
    e_h, a_h = measure_hybrid_base(g, L, aw, ih)
    e_o, a_o = measure("opt", "hybrid")
    tbm = {k: "TBM" for k in FPGA_COLS}
    stim = f"qam64_bw100_L{L}_m3_n{final_n_sym}"
    rows = [
        {"rung": "reference", "wrapper": "dsp_top_baseline", "use_hybrid_cordic": 0, "interp_sel_source": 0, "widths": widths_str(base),
         "hybrid_point": "-", "stimulus": stim, "L": L, "evm_pct": e_b, "aclr_db": a_b, "latency_out_valid_nominal_clk": lat_base_out,
         "latency_iq_valid_nominal_clk": lat_iq, **tbm, "note": "paper-inspired fixed-L (FIXED_INTERP_SEL=2) reference; plain CORDIC ITER 15"},
        {"rung": "0", "wrapper": "dsp_top_baseline_rt", "use_hybrid_cordic": 0, "interp_sel_source": 1, "widths": widths_str(base),
         "hybrid_point": "-", "stimulus": stim, "L": L, "evm_pct": e_b, "aclr_db": a_b, "latency_out_valid_nominal_clk": lat_base_out,
         "latency_iq_valid_nominal_clk": lat_iq, **tbm, "note": "ladder start: runtime-selectable chain, no contribution; delta to the reference = cost of the port-driven interp_sel"},
        {"rung": "1", "wrapper": f"dsp_top_exp_hybrid_{aw}_{ih}_rt", "use_hybrid_cordic": 1, "interp_sel_source": 1, "widths": widths_str(base),
         "hybrid_point": f"lut_addr_w={aw}/iter_h={ih}", "stimulus": stim, "L": L, "evm_pct": e_h, "aclr_db": a_h,
         "latency_out_valid_nominal_clk": lat_hyb_out, "latency_iq_valid_nominal_clk": lat_iq, **tbm,
         "note": "contribution 1 only: hybrid LUT-CORDIC at the Experiment C point, BASE widths"},
        {"rung": "2", "wrapper": "dsp_top_exp_opt_hybrid_rt", "use_hybrid_cordic": 1, "interp_sel_source": 1, "widths": widths_str(opt),
         "hybrid_point": f"lut_addr_w={aw}/iter_h={ih}", "stimulus": stim, "L": L, "evm_pct": e_o, "aclr_db": a_o,
         "latency_out_valid_nominal_clk": lat_hyb_out, "latency_iq_valid_nominal_clk": lat_iq, **tbm,
         "note": "contributions 1+2: hybrid + Experiment D precision profile"},
    ]
    try:
        sel = InterpolationSelector.load()
        dec = "; ".join(f"qp{q}->L{C.INTERP_MAP[sel.select(2, 2, q)[0]]}" + ("(fb)" if sel.select(2, 2, q)[1] else "") for q in range(4))
        note3 = f"contributions 1+2+3: selector in the loop (profile_source={sel.profile_source}); decisions at (qam64,bw100): {dec}; EVM/ACLR shown at L=16 for like-for-like"
    except Exception as exc:  # table missing or stale: say so, never invent
        note3 = f"selector table unavailable ({exc})"
    rows.append({"rung": "3", "wrapper": "dsp_top_proposed", "use_hybrid_cordic": 1, "interp_sel_source": 2, "widths": widths_str(opt),
                 "hybrid_point": f"lut_addr_w={aw}/iter_h={ih}", "stimulus": stim, "L": L, "evm_pct": e_o, "aclr_db": a_o,
                 "latency_out_valid_nominal_clk": lat_hyb_out, "latency_iq_valid_nominal_clk": lat_iq, **tbm, "note": note3})
    if verbose:
        for r in rows:
            print(f"[F] {r['wrapper']:32s} EVM {r['evm_pct']:.4f} % ACLR {r['aclr_db']:.2f} dB latency(out_valid) {r['latency_out_valid_nominal_clk']} clk (nominal); FPGA TBM")
    return rows


def measure_hybrid_base(g, L: int, aw: int, ih: int) -> tuple[float, float]:
    """Rung 1: BASE widths with the hybrid CORDIC at the OPT point (not a profile of the package)."""
    from python.fixed_point.fixed_point_model import run_chain
    from python.metrics.metrics import evaluate
    cfg = dict(C.BASE_PROFILE, hybrid=True, lut_addr_w=aw, iter_h=ih, L=L, mode=3, n_levels=C.N_LEVELS)
    r = run_chain(cfg, g["baseband"], with_float_ref=False)
    m = evaluate(r["x_hat"], g["symbols"], 2, L)
    return m["evm_pct"], m["aclr_db"]


def write_final(rows: list[dict], final_n_sym: int) -> None:
    os.makedirs(os.path.dirname(FINAL_CSV), exist_ok=True)
    with open(FINAL_CSV, "w") as fh:
        fh.write("# Experiment F ladder (design 8, 11): one variable per rung; FPGA report fields are populated by extract_reports.py where reports are available; unavailable values remain TBM\n")
        fh.write(f"# cfg_hash={C.cfg_hash()} final_n_sym={final_n_sym} evm_aclr_source=python_model latency_nominal_source=design_3.3_nominal\n")
        fh.write(",".join(COLS) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6f}" if isinstance(r[c], float) else str(r[c]).replace(",", ";") for c in COLS) + "\n")
    with open(FINAL_MD, "w") as fh:
        fh.write("# Experiment F: baseline vs proposed ladder (skeleton)\n\n")
        fh.write(f"cfg_hash `{C.cfg_hash()}`. EVM/ACLR from the Python fixed-point model on qam64_bw100_L16 mode 3 "
                 f"({final_n_sym} symbols); nominal latencies are design 3.3 values; this is a pre-extraction skeleton, and FPGA fields are populated later from available Quartus reports.\n\n")
        show = ["rung", "wrapper", "widths", "hybrid_point", "evm_pct", "aclr_db", "latency_out_valid_nominal_clk"] + FPGA_COLS
        fh.write("| " + " | ".join(show) + " |\n|" + "---|" * len(show) + "\n")
        for r in rows:
            fh.write("| " + " | ".join(f"{r[c]:.4f}" if isinstance(r[c], float) else str(r[c]) for c in show) + " |\n")
        fh.write("\nNotes:\n")
        for r in rows:
            fh.write(f"- {r['wrapper']}: {r['note']}\n")
    print(f"[F] wrote {FINAL_CSV}, {FINAL_MD}")


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Experiment F orchestration (C -> D -> cap -> E -> derive -> wrappers -> ladder)")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM, help="symbols for every sweep (D14: 512)")
    ap.add_argument("--final-n-sym", type=int, default=C.N_SYM, help="symbols for the ladder EVM/ACLR cells (2048)")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    t_all = time.time()
    log: list[dict] = []
    np_ = ["--no-plots"] if a.no_plots else []
    ns = ["--n-sym", str(a.n_sym)]
    try:
        run_step("gen_all (bootstrap)", ["python.gen_all", "--n-sym", str(a.n_sym)], log)
        run_step("C hybrid grid --apply", ["python.experiments.experiment_lut", "--hybrid", "--apply"] + ns + np_, log)
        run_step("gen_all (after C)", ["python.gen_all", "--n-sym", str(a.n_sym)], log)
        run_step("D precision sweep --apply", ["python.experiments.experiment_precision", "--apply"] + ns + np_, log)
        run_step("gen_all (after D)", ["python.gen_all", "--n-sym", str(a.n_sym)], log)
        cap_assert(log)
        run_step("E interpolation --emit", ["python.experiments.experiment_interpolation", "--emit"] + ns + np_, log)
        run_step("E' derive-profiles (re-emit)", ["python.experiments.experiment_interpolation", "--reuse", "--derive-profiles"] + ns + np_, log)
        run_step("gen_wrappers", ["python.experiments.gen_wrappers"], log)
        t0 = time.time()
        rows = ladder_rows(a.final_n_sym)
        write_final(rows, a.final_n_sym)
        log.append({"step": "ladder (final_comparison)", "exit": 0, "wall_s": time.time() - t0})
    except SystemExit as exc:
        code = int(exc.code or 0)
        if code:
            print(f"[F] ABORTED at step '{log[-1]['step'] if log else '?'}' with exit {code} after {time.time() - t_all:.1f}s")
            return code
    opt = C.current_opt()
    print(f"[F] done in {time.time() - t_all:.1f}s; OPT = {opt}; cfg_hash {C.cfg_hash()}")
    print("[F] step wall times: " + "; ".join(f"{s['step']} {s['wall_s']:.1f}s" for s in log))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
