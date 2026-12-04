#!/usr/bin/env python3
"""quartus/extract_reports.py -- turn Quartus reports into the FPGA columns of the result tables
(design 8 scaffolding, plan D3, FEAT-005 item 33).

    .venv/bin/python quartus/extract_reports.py [--dry-run] [--reports-dir results/reports/quartus]
                                                [--tables-dir results/tables] [--quiet]

Inputs (all optional; a missing input yields TBM, never a guess):
  results/reports/quartus/<revision>/<revision>.fit.summary   ALMs, registers, DSP blocks, memory bits/blocks
  results/reports/quartus/<revision>/<revision>.sta.rpt        Fmax and worst setup slack, slow 1100 mV 85 C model
  results/reports/quartus/<revision>/<revision>.pow.rpt        static / dynamic / total thermal power, VCD coverage
  results/tables/final_comparison.csv                          Experiment F ladder written by experiment_final.py
                                                               (EVM / ACLR / nominal latency from the Python model)
  results/tables/wrappers.csv, hybrid_grid.csv, precision_sweep.csv   the wrapper inventory and the Python-side
                                                               error / quality numbers of Experiments C and D
  results/reports/run_all_summary.md                           iverilog-measured latencies (first in_valid ->
                                                               first out_valid / iq_valid) per wrapper and case

Outputs (results/tables/):
  fpga_<revision>.csv        one row per revision that has a report directory (plus the five Experiment F
                             revisions always, so the format is visible): alms, registers, dsp_blocks,
                             m10k_bits, m10k_blocks, fmax_mhz, setup_slack_ns, static_mw, dynamic_mw,
                             total_mw, power_coverage_pct, source
  fpga_resources.csv         the same columns for EVERY revision of quartus/de1_soc.qpf (TBM where no report)
  final_comparison.csv       the ladder rows of experiment_final.py with the FPGA cells filled from the
                             reports, the measured-latency column filled from run_all_summary.md, plus the
                             reference row and the "runtime-selectable chain" delta row (rung 0 - reference)
  hybrid_grid_fpga.csv       Experiment C wrappers joined with hybrid_grid.csv (angle / magnitude error, EVM,
                             ACLR, cost proxy) and the FPGA columns
  precision_fpga.csv         Experiment D wrappers joined with precision_sweep.csv (worst EVM / ACLR over
                             SWEEP_SET, accepted flag) and the FPGA columns
  latency_measured.csv       every (wrapper, case) latency pair of run_all_summary.md (iverilog, cycles)

Rules: a numeric FPGA value is written ONLY when it was parsed from a report file; everything else is
the literal string TBM. `--dry-run` is the same code path with the report directory treated as empty,
so it is what the repository ships with (Quartus is not installed on the development machine).
Exit 0 on success, 1 if a report exists but could not be parsed at all, 2 on usage errors.
"""
from __future__ import annotations

import argparse
import csv
import glob
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

TBM = "TBM"
FPGA_KEYS = ["alms", "registers", "dsp_blocks", "m10k_bits", "m10k_blocks", "fmax_mhz", "setup_slack_ns",
             "static_mw", "dynamic_mw", "total_mw", "power_coverage_pct"]
# mapping of the fpga_<rev>.csv keys onto the columns experiment_final.py put into final_comparison.csv
FINAL_MAP = {"alm": "alms", "registers": "registers", "dsp_blocks": "dsp_blocks", "m10k_blocks": "m10k_blocks",
             "fmax_mhz": "fmax_mhz", "dyn_power_mw": "dynamic_mw"}
LADDER = ["dsp_top_baseline", "dsp_top_baseline_rt", "dsp_top_exp_hybrid_6_8_rt", "dsp_top_exp_opt_hybrid_rt",
          "dsp_top_proposed"]
# wrapper -> (case) whose run_all latency is the headline measured latency of that ladder rung (design 10.2 groups)
LATENCY_CASE = {"dsp_top_baseline": "qam64_bw100_L16_base_cordic",
                "dsp_top_exp_opt_hybrid_rt": "qam64_bw100_L16_opt_hybrid",
                "dsp_top_proposed": "qam64_bw100_Q1_opt_hybrid"}


# ------------------------------------------------------------------------------------------ parsing
def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_fit_summary(text: str) -> dict:
    """<rev>.fit.summary: 'Logic utilization (in ALMs) : 1,234 / 32,070 ( 4 % )' and friends."""
    out = {}
    pats = {
        "alms": r"Logic utilization \(in ALMs\)\s*:\s*([\d,]+)",
        "registers": r"Total registers\s*:\s*([\d,]+)",
        "dsp_blocks": r"Total DSP Blocks\s*:\s*([\d,]+)",
        "m10k_bits": r"Total block memory bits\s*:\s*([\d,]+)",
        "m10k_blocks": r"Total RAM Blocks\s*:\s*([\d,]+)",
    }
    for k, p in pats.items():
        m = re.search(p, text)
        if m:
            out[k] = int(_num(m.group(1)))
    return out


def parse_sta(text: str) -> dict:
    """<rev>.sta.rpt: Fmax of `clk` and the worst setup slack in the 'Slow 1100mV 85C Model' sections."""
    out = {}
    m = re.search(r"^[ \t]*;[ \t]*Slow 1100mV 85C Model Fmax Summary[ \t]*;[ \t]*\r?\n(.*?)\r?\n\r?\n", text, re.M | re.S)
    if m:
        for line in m.group(1).splitlines():
            cells = [c.strip() for c in line.strip().strip(";").split(";")]
            # '; 123.45 MHz ; 120.0 MHz ; clk ; ...'
            if len(cells) >= 3 and cells[0].endswith("MHz") and cells[2].lower().startswith("clk"):
                out["fmax_mhz"] = _num(cells[0].replace("MHz", ""))
                break
    m = re.search(r"^[ \t]*;[ \t]*Slow 1100mV 85C Model Setup Summary[ \t]*;[ \t]*\r?\n(.*?)\r?\n\r?\n", text, re.M | re.S)
    if m:
        for line in m.group(1).splitlines():
            cells = [c.strip() for c in line.strip().strip(";").split(";")]
            # '; clk ; -1.234 ; -56.78 ;'
            if len(cells) >= 2 and cells[0].lower().startswith("clk"):
                try:
                    out["setup_slack_ns"] = float(cells[1])
                    break
                except ValueError:
                    pass
    return out


def parse_pow(text: str) -> dict:
    """<rev>.pow.rpt: thermal power lines and the VCD coverage of the confidence section."""
    out = {}
    pats = {
        "total_mw": r"Total Thermal Power Dissipation\s*;\s*([\d.,]+)\s*mW",
        "dynamic_mw": r"Core Dynamic Thermal Power Dissipation\s*;\s*([\d.,]+)\s*mW",
        "static_mw": r"Core Static Thermal Power Dissipation\s*;\s*([\d.,]+)\s*mW",
    }
    for k, p in pats.items():
        m = re.search(p, text)
        if m:
            out[k] = _num(m.group(1))
    # 'Simulation (from file)' row of the 'Confidence Metric Details' table: the first percentage is the
    # share of (all) nodes whose toggle rate came from the VCD
    m = re.search(r"Number of signals with Toggle Rate from Simulation\s*;\s*[\d,]+\s*\(([\d.]*)\s*%", text)
    if m:
        out["power_coverage_pct"] = float(m.group(1))
    return out


def read_report(path: str) -> str | None:
    if not os.path.exists(path):
        return None
    with open(path, errors="replace") as fh:
        return fh.read()


def revision_metrics(rev: str, reports_dir: str, dry_run: bool) -> tuple[dict, list[str], bool]:
    """(metrics dict with TBM defaults, list of report files used, parse_failure)."""
    vals = {k: TBM for k in FPGA_KEYS}
    used: list[str] = []
    failure = False
    if dry_run:
        return vals, used, failure
    d = os.path.join(reports_dir, rev)
    for name, parser in ((f"{rev}.fit.summary", parse_fit_summary), (f"{rev}.sta.rpt", parse_sta),
                         (f"{rev}.pow.rpt", parse_pow)):
        txt = read_report(os.path.join(d, name))
        if txt is None:
            continue
        got = parser(txt)
        if not got:
            failure = True
            print(f"extract_reports: {rev}/{name} exists but nothing could be parsed from it", file=sys.stderr)
        vals.update(got)
        used.append(os.path.relpath(os.path.join(d, name), ROOT))
    return vals, used, failure


# ------------------------------------------------------------------------------------------ inputs
def read_csv(path: str) -> tuple[list[str], list[dict], list[str]]:
    """(header '#' lines, rows, fieldnames) of a results/tables CSV."""
    hdr, body = [], []
    with open(path) as fh:
        for line in fh:
            (hdr if line.startswith("#") else body).append(line)
    rd = csv.DictReader(body)
    return [h.rstrip("\n") for h in hdr], list(rd), list(rd.fieldnames or [])


def write_csv(path: str, hdr: list[str], cols: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="") as fh:
        for h in hdr:
            fh.write(h + "\n")
        wr = csv.writer(fh)
        wr.writerow(cols)
        for r in rows:
            wr.writerow([r.get(c, "") for c in cols])


def qpf_revisions(qpf: str) -> list[str]:
    with open(qpf) as fh:
        return re.findall(r'PROJECT_REVISION\s*=\s*"([^"]+)"', fh.read())


def measured_latencies(summary_md: str) -> dict[tuple[str, str], dict]:
    """(wrapper, case) -> {'out': n, 'iq': n|None, 'group': g} from results/reports/run_all_summary.md."""
    out: dict[tuple[str, str], dict] = {}
    if not os.path.exists(summary_md):
        return out
    with open(summary_md) as fh:
        for line in fh:
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 7 or cells[0] in ("group", "---"):
                continue
            group, wrapper, case, lat = cells[0], cells[1].split()[0], cells[2], cells[6]
            m_out = re.search(r"out=(\d+)", lat)
            m_iq = re.search(r"iq=(\d+)", lat)
            if m_out:
                out[(wrapper, case)] = {"out": int(m_out.group(1)), "iq": int(m_iq.group(1)) if m_iq else None, "group": group}
            elif re.fullmatch(r"\d+", lat):
                out[(wrapper, case)] = {"out": int(lat), "iq": None, "group": group}
    return out


# ------------------------------------------------------------------------------------------ tables
def fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 1e6 else f"{v:.1f}"
    return str(v)


def build_final(tables: str, metrics: dict[str, dict], lat: dict, dry_run: bool) -> tuple[int, int]:
    path = os.path.join(tables, "final_comparison.csv")
    if not os.path.exists(path):
        print("extract_reports: final_comparison.csv missing (run python -m python.experiments.experiment_final)", file=sys.stderr)
        return 0, 0
    hdr, rows, cols = read_csv(path)
    rows = [r for r in rows if r.get("rung") != "delta_rt_chain"]      # idempotent: rebuild the delta row
    n_tbm = n_num = 0
    for r in rows:
        w = r["wrapper"]
        m = metrics.get(w, {k: TBM for k in FPGA_KEYS})
        for fc, mk in FINAL_MAP.items():
            r[fc] = fmt(m[mk])
            if r[fc] == TBM:
                n_tbm += 1
            else:
                n_num += 1
        case = LATENCY_CASE.get(w)
        meas = lat.get((w, case)) if case else None
        r["latency_measured_clk"] = str(meas["out"]) if meas else TBM
    ref = next((r for r in rows if r["rung"] == "reference"), None)
    r0 = next((r for r in rows if r["rung"] == "0"), None)
    if ref and r0:
        delta = {c: "" for c in cols}
        delta.update({"rung": "delta_rt_chain", "wrapper": "dsp_top_baseline_rt - dsp_top_baseline", "use_hybrid_cordic": 0,
                      "interp_sel_source": "1-0", "widths": ref["widths"], "hybrid_point": "-", "stimulus": ref["stimulus"],
                      "L": ref["L"], "evm_pct": f"{float(r0['evm_pct']) - float(ref['evm_pct']):.6f}",
                      "aclr_db": f"{float(r0['aclr_db']) - float(ref['aclr_db']):.6f}",
                      "latency_out_valid_nominal_clk": str(int(r0["latency_out_valid_nominal_clk"]) - int(ref["latency_out_valid_nominal_clk"])),
                      "latency_iq_valid_nominal_clk": str(int(r0["latency_iq_valid_nominal_clk"]) - int(ref["latency_iq_valid_nominal_clk"])),
                      "note": "cost of the runtime-selectable chain (port-driven interp_sel) = rung 0 minus the fixed-L reference; "
                              "reported separately, never folded into a contribution (design 8)"})
        for fc in list(FINAL_MAP) + ["latency_measured_clk"]:
            a, b = r0.get(fc, TBM), ref.get(fc, TBM)
            try:
                delta[fc] = fmt(float(a) - float(b))
            except ValueError:
                delta[fc] = TBM
        rows.append(delta)
    hdr = [h for h in hdr if not h.startswith("# fpga_source=")]
    hdr.append(f"# fpga_source={'TBM (dry run: Quartus not run; no numeric FPGA value in this file came from a report)' if dry_run else 'archived Quartus fit/STA/power reports under results/reports/quartus/<revision>; report dates and availability vary by revision; unavailable values remain TBM'} "
               "latency_measured_source=results/reports/run_all_summary.md (iverilog tb_dsp_top, first in_valid -> first out_valid)")
    write_csv(path, hdr, cols, rows)
    return n_tbm, n_num


def build_hybrid_grid(tables: str, wrappers: list[dict], metrics: dict[str, dict]) -> None:
    grid_path = os.path.join(tables, "hybrid_grid.csv")
    grid: dict[tuple[int, int], dict] = {}
    if os.path.exists(grid_path):
        _, rows, _ = read_csv(grid_path)
        for r in rows:
            if r["kind"] == "hybrid":
                grid[(int(r["lut_addr_w"]), int(r["iter_h"]))] = r
    cols = ["wrapper", "interp_sel_source", "lut_addr_w", "lut_size", "iter_h", "i0", "kinv_h", "cost_proxy", "ang_max_lsb16",
            "mag_max_lsb", "evm_worst_pct", "aclr_worst_db", "meets_threshold", "chosen"] + FPGA_KEYS
    out = []
    for w in wrappers:
        if w["family"] != "hybrid_grid":
            continue
        aw, ih = int(w["lut_addr_w"]), int(w["iter_h"])
        g = grid.get((aw, ih), {})
        m = metrics.get(w["wrapper"], {k: TBM for k in FPGA_KEYS})
        out.append({"wrapper": w["wrapper"], "interp_sel_source": w["interp_sel_source"], "lut_addr_w": aw, "lut_size": 1 << aw,
                    "iter_h": ih, "i0": w["i0"], "kinv_h": w["kinv_h"], "cost_proxy": g.get("cost_proxy", ""),
                    "ang_max_lsb16": g.get("ang_max_lsb16", ""), "mag_max_lsb": g.get("mag_max_lsb", ""),
                    "evm_worst_pct": g.get("evm_worst_pct", ""), "aclr_worst_db": g.get("aclr_worst_db", ""),
                    "meets_threshold": g.get("meets_threshold", ""), "chosen": g.get("chosen", ""),
                    **{k: fmt(m[k]) for k in FPGA_KEYS}})
    hdr = ["# Experiment C resource grid: one row per generated hybrid-point wrapper (gen_wrappers.py); error / EVM / ACLR columns",
           "# copied from hybrid_grid.csv (Python model, W = ANG_W = 16, 20 000 vectors, SWEEP_SET at n_sym 512); FPGA columns from",
           "# results/reports/quartus/<wrapper>/ via quartus/extract_reports.py -- TBM until Quartus has run (never estimated)"]
    write_csv(os.path.join(tables, "hybrid_grid_fpga.csv"), hdr, cols, out)


def build_precision(tables: str, wrappers: list[dict], metrics: dict[str, dict]) -> None:
    sweep_path = os.path.join(tables, "precision_sweep.csv")
    worst: dict[tuple[str, int], dict] = {}
    if os.path.exists(sweep_path):
        _, rows, _ = read_csv(sweep_path)
        for r in rows:
            k = (r["key"], int(r["width"]))
            e, a = float(r["evm_pct"]), float(r["aclr_db"])
            d = worst.setdefault(k, {"evm": e, "aclr": a, "accepted": r["accepted"], "cfg": r["cfg"]})
            d["evm"] = max(d["evm"], e)
            d["aclr"] = max(d["aclr"], a)
            d["accepted"] = str(int(d["accepted"] == "1" and r["accepted"] == "1"))
    cols = ["wrapper", "override_key", "override_w", "widths", "lut_addr_w", "iter_h", "evm_worst_pct", "aclr_worst_db",
            "accepted"] + FPGA_KEYS
    out = []
    for w in wrappers:
        if w["family"] != "precision":
            continue
        key, wd = w["override_key"], w["override_w"]
        if key == "" and "joint" in w["wrapper"]:
            key, wd = "joint", -1
        s = worst.get((key, int(wd)) if wd != "" else ("", 0), {})
        m = metrics.get(w["wrapper"], {k: TBM for k in FPGA_KEYS})
        out.append({"wrapper": w["wrapper"], "override_key": key, "override_w": wd, "widths": s.get("cfg", ""),
                    "lut_addr_w": w["lut_addr_w"], "iter_h": w["iter_h"],
                    "evm_worst_pct": f"{s['evm']:.6f}" if s else "", "aclr_worst_db": f"{s['aclr']:.6f}" if s else "",
                    "accepted": s.get("accepted", ""), **{k: fmt(m[k]) for k in FPGA_KEYS}})
    hdr = ["# Experiment D resource sweep: one row per generated precision wrapper (one key at <width>, others at BASE, OPT hybrid",
           "# point; `joint` = the applied OPT profile); worst EVM / ACLR over SWEEP_SET copied from precision_sweep.csv (n_sym 512);",
           "# FPGA columns from results/reports/quartus/<wrapper>/ via quartus/extract_reports.py -- TBM until Quartus has run"]
    write_csv(os.path.join(tables, "precision_fpga.csv"), hdr, cols, out)


def build_latency(tables: str, lat: dict) -> int:
    cols = ["group", "wrapper", "case", "latency_out_valid_clk", "latency_iq_valid_clk"]
    rows = [{"group": v["group"], "wrapper": w, "case": c, "latency_out_valid_clk": v["out"],
             "latency_iq_valid_clk": v["iq"] if v["iq"] is not None else ""} for (w, c), v in sorted(lat.items(), key=lambda kv: (kv[1]["group"], kv[0]))]
    hdr = ["# Measured pipeline latencies (cycles, first in_valid -> first out_valid / first iq_valid) copied from",
           "# results/reports/run_all_summary.md (iverilog, tb_dsp_top and the unit testbenches, latency.txt of each run)."]
    write_csv(os.path.join(tables, "latency_measured.csv"), hdr, cols, rows)
    return len(rows)


# ------------------------------------------------------------------------------------------ main
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="parse Quartus reports into the FPGA columns of results/tables (TBM where absent)")
    ap.add_argument("--dry-run", action="store_true", help="ignore any report and write every FPGA cell as TBM")
    ap.add_argument("--reports-dir", default=os.path.join(ROOT, "results", "reports", "quartus"))
    ap.add_argument("--tables-dir", default=os.path.join(ROOT, "results", "tables"))
    ap.add_argument("--qpf", default=os.path.join(ROOT, "quartus", "de1_soc.qpf"))
    ap.add_argument("--run-all-summary", default=os.path.join(ROOT, "results", "reports", "run_all_summary.md"))
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if not os.path.exists(a.qpf):
        print(f"extract_reports: {a.qpf} missing (run python -m python.experiments.gen_wrappers)", file=sys.stderr)
        return 2
    os.makedirs(a.tables_dir, exist_ok=True)
    revs = qpf_revisions(a.qpf)
    wrappers_csv = os.path.join(a.tables_dir, "wrappers.csv")
    wrappers = read_csv(wrappers_csv)[1] if os.path.exists(wrappers_csv) else []

    metrics: dict[str, dict] = {}
    sources: dict[str, list[str]] = {}
    failure = False
    for rev in revs:
        vals, used, bad = revision_metrics(rev, a.reports_dir, a.dry_run)
        metrics[rev], sources[rev] = vals, used
        failure |= bad
    # the alias revisions measure the same top: let a report of either name serve both
    for alias, top in (("baseline", "dsp_top_baseline"), ("proposed", "dsp_top_proposed")):
        if alias in metrics and top in metrics:
            for k in FPGA_KEYS:
                if metrics[top][k] == TBM and metrics[alias][k] != TBM:
                    metrics[top][k] = metrics[alias][k]
                if metrics[alias][k] == TBM and metrics[top][k] != TBM:
                    metrics[alias][k] = metrics[top][k]

    cols = ["revision"] + FPGA_KEYS + ["source"]
    all_rows = []
    n_files = 0
    for rev in revs:
        row = {"revision": rev, **{k: fmt(metrics[rev][k]) for k in FPGA_KEYS},
               "source": "; ".join(sources[rev]) if sources[rev] else "TBM (no Quartus report; run quartus/run_synthesis.tcl)"}
        all_rows.append(row)
        if sources[rev] or rev in LADDER:
            write_csv(os.path.join(a.tables_dir, f"fpga_{rev}.csv"),
                      [f"# FPGA metrics of Quartus revision {rev} (Cyclone V 5CSEMA5F31C6, de1_soc.sdc 100 MHz target, slow 1100 mV 85 C",
                       "# model); every value comes from a report file named in `source` or is the literal TBM (quartus/extract_reports.py)"],
                      cols, [row])
            n_files += 1
    write_csv(os.path.join(a.tables_dir, "fpga_resources.csv"),
              ["# FPGA metrics of every revision in quartus/de1_soc.qpf (quartus/extract_reports.py); TBM = no report yet, never estimated"],
              cols, all_rows)

    lat = measured_latencies(a.run_all_summary)
    n_tbm, n_num = build_final(a.tables_dir, metrics, lat, a.dry_run)
    build_hybrid_grid(a.tables_dir, wrappers, metrics)
    build_precision(a.tables_dir, wrappers, metrics)
    n_lat = build_latency(a.tables_dir, lat)
    if not a.quiet:
        print(f"extract_reports: {'DRY RUN -- ' if a.dry_run else ''}{len(revs)} revisions, {n_files} fpga_<revision>.csv files, "
              f"final_comparison.csv FPGA cells: {n_num} numeric / {n_tbm} TBM, {n_lat} measured latency rows -> {os.path.relpath(a.tables_dir, ROOT)}/")
    return 1 if failure else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
