"""One-command RTL regression (design 10.2, plan D1/D2/D14/D16; FEAT-003 unit group, FEAT-004 full set).

    python -m python.verify.run_all [--groups a,b,c,d1,d2,d3,unit] [-j N] [--list]
                                    [--vcd] [--hybrid-grid] [--elab-wrappers]
                                    [--rtl-dir data/rtl_output] [--py-dir data/python_output]

Each run = `tb/run_iverilog.sh <tb> <wrapper|-> <case> [-P ...] [+VCD=...]` followed by
compare_rtl.compare_case(case, stages=...).

  groups a, b, c, d1, d2, d3  the 45 top-level runs of config.REGRESSION_CASES on tb_dsp_top
                              (-DTOP_WRAPPER=<wrapper>; every stage file the testbench writes
                              is compared, plus top_sel and both latencies)
  group unit (FEAT-003)       tb_dsp_common (common), tb_hbf STAGE 1/2/3, tb_cic (R=2, R=4,
                              directed w10_w16_r2), tb_interpolator L 4/8/16/32, tb_cordic,
                              tb_acos, tb_hybrid_cordic USE_OPT=1, and (FEAT-004) tb_scs
                              baseline / optimized and tb_interpolation_selector (selector)
  --vcd                       adds +VCD=data/rtl_output/<case>/<wrapper>.vcd to the 12 Power
                              Analyzer traces of design 10.2 (bw100 L4/8/16/32 on the baseline
                              wrappers and dsp_top_exp_opt_hybrid_rt, bw100 Q0..3 on dsp_top_proposed)
  --hybrid-grid               adds one tb_hybrid_cordic run per legal grid point (I0 + ITER_H <= 15)
                              against data/python_output/hybrid_grid/h<aw>_<ih>/ (group `grid`)
  --elab-wrappers             instead of simulating: `iverilog -g2012 -Wall -f rtl/filelist.f -s <w>`
                              for every hand-written and generated wrapper plus de1_soc_demo_top;
                              any warning / sorry / error line fails the wrapper

Before compiling anything the script refuses (exit 2, "run python -m python.gen_all") when a
generated package is missing and (exit 1) when the cfg_hash embedded in precision_config.sv /
interp_table_pkg.sv differs from config.cfg_hash() (stale table after a width change, design 16).
Runs in parallel with -j (default os.cpu_count()). Writes results/reports/run_all_summary.md
(per-group pass counts + one row per run: wrapper, case, stages, Tier 1 e_max, Tier 2 verdict,
latencies, wall time) and exits non-zero on any failure or skip.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.verify import compare_rtl  # noqa: E402

RUN_SH = os.path.join(_ROOT, "tb", "run_iverilog.sh")
_WSL_ROOT = "/mnt/" + _ROOT[0].lower() + _ROOT[2:].replace("\\", "/")
_WSL_RUN_SH = f"{_WSL_ROOT}/tb/run_iverilog.sh"
SUMMARY_MD = os.path.join(C.REPORTS_DIR, "run_all_summary.md")
FILELIST_F = os.path.join(_ROOT, "rtl", "filelist.f")
GENERATED_F = os.path.join(_ROOT, "rtl", "top", "generated_wrappers.f")
UNIT_CASE = "qam64_bw100_L16_base_cordic"
UNIT_CASE_L32 = "qam64_bw100_L32_base_cordic"
UNIT_CASE_OPT = "qam64_bw100_L16_opt_hybrid"
TOP_GROUPS = ("a", "b", "c", "d1", "d2", "d3")
ALL_GROUPS = TOP_GROUPS + ("unit",)
HAND_WRITTEN_WRAPPERS = ("dsp_top_baseline", "dsp_top_baseline_rt", "dsp_top_exp_opt_hybrid_rt", "dsp_top_proposed")
DEMO_TOP = "de1_soc_demo_top"

GENERATED_PACKAGES = (C.PRECISION_CONFIG_SV, C.HBF_COEFFS_PKG_SV, C.CORDIC_TABLES_PKG_SV,
                      C.HYBRID_POINTS_PKG_SV, C.INTERP_TABLE_PKG_SV)

# the 12 Power Analyzer traces (design 10.2): (group, wrapper, case)
VCD_CASES = (
    [("a", "dsp_top_baseline" if L == 16 else "dsp_top_baseline_rt",
      C.canonical_case(2, 2, L=L, profile="base", cordic="cordic")) for L in (4, 8, 16, 32)]
    + [("b", "dsp_top_exp_opt_hybrid_rt", C.canonical_case(2, 2, L=L, profile="opt", cordic="hybrid")) for L in (4, 8, 16, 32)]
    + [("c", "dsp_top_proposed", C.canonical_case(2, 2, qp=q, profile="opt", cordic="hybrid")) for q in (0, 1, 2, 3)]
)


@dataclass
class Run:
    group: str
    tb: str
    wrapper: str            # "-" for unit testbenches
    case: str
    stages: list[str] | None
    extra: list[str] = field(default_factory=list)
    tag: str = ""

    @property
    def name(self) -> str:
        return self.tag or f"{self.tb}:{self.case}"


def unit_runs() -> list[Run]:
    r: list[Run] = []
    r.append(Run("unit", "tb_dsp_common", "-", "common", None, tag="tb_dsp_common:common"))
    for k in (1, 2, 3):
        r.append(Run("unit", "tb_hbf", "-", UNIT_CASE, [f"hbf{k}"], [f"-P tb_hbf.STAGE={k}"], f"tb_hbf[STAGE={k}]:{UNIT_CASE}"))
    r.append(Run("unit", "tb_cic", "-", UNIT_CASE, ["cic"], tag=f"tb_cic[R=2]:{UNIT_CASE}"))
    r.append(Run("unit", "tb_cic", "-", UNIT_CASE_L32, ["cic"], tag=f"tb_cic[R=4]:{UNIT_CASE_L32}"))
    r.append(Run("unit", "tb_cic", "-", "cic_directed/w10_w16_r2", None, ["-P tb_cic.W_IN=10", "-P tb_cic.W_OUT=16"],
                 "tb_cic[W_IN=10,W_OUT=16]:cic_directed/w10_w16_r2"))
    for L in (4, 8, 16, 32):
        case = C.canonical_case(2, 2, L=L, profile="base", cordic="cordic")
        r.append(Run("unit", "tb_interpolator", "-", case, ["interp"], tag=f"tb_interpolator[L={L}]:{case}"))
    r.append(Run("unit", "tb_cordic", "-", UNIT_CASE, ["cordic"], tag=f"tb_cordic:{UNIT_CASE}"))
    r.append(Run("unit", "tb_acos", "-", UNIT_CASE, ["acos"], tag=f"tb_acos:{UNIT_CASE}"))
    r.append(Run("unit", "tb_hybrid_cordic", "-", UNIT_CASE_OPT, ["hybrid"], ["-P tb_hybrid_cordic.USE_OPT=1"],
                 f"tb_hybrid_cordic[USE_OPT=1]:{UNIT_CASE_OPT}"))
    # FEAT-004 unit-level additions: both SCS variants and the selector directed set
    r.append(Run("unit", "tb_scs", "-", UNIT_CASE, ["scs"], ["-DSCS_VARIANT=scs_baseline"], f"tb_scs[scs_baseline]:{UNIT_CASE}"))
    r.append(Run("unit", "tb_scs", "-", UNIT_CASE_OPT, ["scs"], ["-DSCS_VARIANT=scs_optimized"], f"tb_scs[scs_optimized]:{UNIT_CASE_OPT}"))
    r.append(Run("unit", "tb_interpolation_selector", "-", "selector", None, tag="tb_interpolation_selector:selector"))
    return r


def top_runs(groups: list[str], vcd: bool) -> list[Run]:
    vcd_set = {(w, c) for _, w, c in VCD_CASES}
    runs = []
    for c in C.REGRESSION_CASES:
        if c["group"] not in groups:
            continue
        extra = []
        if vcd and (c["wrapper"], c["case"]) in vcd_set:
            extra.append(f"+VCD=data/rtl_output/{c['case']}/{c['wrapper']}.vcd")
        runs.append(Run(c["group"], "tb_dsp_top", c["wrapper"], c["case"], None, extra, f"{c['wrapper']}:{c['case']}"))
    return runs


def grid_runs() -> list[Run]:
    from python.fixed_point.fixed_point_model import legal_hybrid_points
    legal, _skipped = legal_hybrid_points(C.ANG_W_MAX)
    runs = []
    for aw, ih, _i0, _k in legal:
        case = f"hybrid_grid/h{aw}_{ih}"
        runs.append(Run("grid", "tb_hybrid_cordic", "-", case, None,
                        [f"-P tb_hybrid_cordic.LUT_ADDR_W={aw}", f"-P tb_hybrid_cordic.ITER_H={ih}"],
                        f"tb_hybrid_cordic[LUT_ADDR_W={aw},ITER_H={ih}]:{case}"))
    return runs


def build_runs(groups: list[str], vcd: bool, hybrid_grid: bool) -> list[Run]:
    runs: list[Run] = []
    if any(g in TOP_GROUPS for g in groups):
        runs += top_runs([g for g in groups if g in TOP_GROUPS], vcd)
    if "unit" in groups:
        runs += unit_runs()
    if hybrid_grid:
        runs += grid_runs()
    return runs


def check_generated_packages() -> list[str]:
    return [p for p in GENERATED_PACKAGES if not os.path.exists(p)]


def check_cfg_hash() -> list[str]:
    """Return mismatch messages (empty = consistent) for the two cfg_hash-bearing packages (design 6.4, 16)."""
    cur = C.cfg_hash()
    msgs = []
    pkg_hash = C.read_profiles().get("CFG_HASH")
    if pkg_hash != cur:
        msgs.append(f"precision_config.sv CFG_HASH {pkg_hash} != config.cfg_hash() {cur}")
    with open(C.INTERP_TABLE_PKG_SV) as fh:
        head = fh.read(2048)
    m = re.search(r"cfg_hash = ([0-9a-f]{40})", head)
    tbl_hash = m.group(1) if m else None
    if tbl_hash != cur:
        msgs.append(f"interp_table_pkg.sv cfg_hash {tbl_hash} != config.cfg_hash() {cur}")
    return msgs


def all_wrappers() -> list[str]:
    """Hand-written wrappers, generated wrappers (rtl/top/generated_wrappers.f) and the demo top."""
    names = list(HAND_WRITTEN_WRAPPERS)
    if os.path.exists(GENERATED_F):
        with open(GENERATED_F) as fh:
            for line in fh:
                s = line.strip()
                if s and not s.startswith("#"):
                    names.append(os.path.splitext(os.path.basename(s))[0])
    names.append(DEMO_TOP)
    return names


def elaborate(wrapper: str) -> dict:
    t0 = time.time()
    out = os.path.join(_ROOT, "build", f"elab_{wrapper}.vvp")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    cmd = ["iverilog", "-g2012", "-Wall", "-f", "rtl/filelist.f", "-s", wrapper, "-o", out]
    proc = subprocess.run(cmd, cwd=_ROOT, capture_output=True, text=True)
    text = (proc.stdout + proc.stderr).strip()
    bad = [ln for ln in text.splitlines() if "warning" in ln.lower() or ln.startswith("sorry") or "error" in ln.lower()]
    return {"wrapper": wrapper, "exit": proc.returncode, "lines": len(text.splitlines()), "bad": bad,
            "wall_s": time.time() - t0, "ok": proc.returncode == 0 and not bad and not text}


def execute(run: Run, py_dir: str, rtl_dir: str, reports_root: str, verbose: bool) -> dict:
    t0 = time.time()
    res = {"run": run, "status": "FAIL", "e_max": None, "tier2": "-", "latency": "-", "wall_s": 0.0,
           "detail": "", "sim_exit": None, "cmp_exit": None, "warnings": 0, "stage": "-", "top_sel": "-"}
    tb_path = os.path.join(_ROOT, "tb", f"{run.tb}.sv")
    if not os.path.exists(tb_path):
        res.update(status="SKIP", detail=f"{run.tb}.sv not present")
        res["wall_s"] = time.time() - t0
        return res
    if not os.path.isfile(os.path.join(py_dir, run.case, "meta.plusargs")):
        res.update(detail=f"golden set missing: {os.path.join(py_dir, run.case)}")
        res["wall_s"] = time.time() - t0
        return res
    cmd = ["wsl.exe", "-d", "Ubuntu", "--", "bash", _WSL_RUN_SH,
       run.tb, run.wrapper, run.case]
    for e in run.extra:
        cmd += e.split()
    proc = subprocess.run(cmd, cwd=_ROOT, capture_output=True, text=True)
    res["sim_exit"] = proc.returncode
    log_dir = os.path.join(reports_root, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_name = run.name.replace("/", "_").replace(":", "__").replace("[", "_").replace("]", "").replace(",", "_").replace("=", "")
    with open(os.path.join(log_dir, f"{log_name}.log"), "w") as fh:
        fh.write(" ".join(cmd) + "\n\n" + proc.stdout + "\n" + proc.stderr)
    warnings = [ln for ln in (proc.stderr + proc.stdout).splitlines() if "warning" in ln.lower() or ln.startswith("sorry")]
    res["warnings"] = len(warnings)
    if proc.returncode != 0:
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
        res.update(detail="simulation failed: " + " | ".join(tail))
        res["wall_s"] = time.time() - t0
        return res
    reports_dir = os.path.join(reports_root, log_name)
    code, rep = compare_rtl.compare_case(run.case, py_dir=py_dir, rtl_dir=rtl_dir, stages=run.stages,
                                         reports_dir=reports_dir, verbose=False)
    res["cmp_exit"] = code
    stages = [s for s, r in rep.get("stages", {}).items() if not r.get("skipped")]
    e_max = max((r.get("e_max", 0.0) for s, r in rep.get("stages", {}).items() if not r.get("skipped")), default=None)
    res["e_max"] = e_max
    res["stage"] = ",".join(stages) if stages else "-"
    t2 = rep.get("tier2") or {}
    if "rmse" in t2:
        res["tier2"] = "pass" if t2.get("pass") else "FAIL"
    else:
        res["tier2"] = t2.get("note", "-") if t2 else "-"
    lat = rep.get("latency") or {}
    if "iq_valid" in lat:
        res["latency"] = f"out={lat.get('out_valid', '-')} iq={lat.get('iq_valid', '-')}"
    else:
        res["latency"] = str(lat.get("out_valid", "-"))
    ts = rep.get("top_sel") or {}
    if ts.get("present"):
        res["top_sel"] = f"{ts['got'][0]}/{ts['got'][1]}" + ("" if ts["pass"] else f" (exp {ts['expected'][0]}/{ts['expected'][1]})")
    if code == 0:
        res["status"] = "PASS"
    else:
        res["detail"] = "; ".join(rep.get("hard_failures", [])) or f"compare exit {code}"
    if res["warnings"]:
        res["detail"] = (res["detail"] + "; " if res["detail"] else "") + f"{res['warnings']} iverilog warning line(s)"
        if res["status"] == "PASS":
            res["status"] = "FAIL"
    res["wall_s"] = time.time() - t0
    if verbose:
        print(f"[{res['status']}] {run.name}  e_max={res['e_max']}  tier2={res['tier2']}  latency={res['latency']}  "
              f"{res['wall_s']:.1f} s" + (f"  -- {res['detail']}" if res["detail"] else ""), flush=True)
    return res


def group_counts(results: list[dict]) -> list[tuple[str, int, int, int]]:
    order = list(TOP_GROUPS) + ["unit", "grid"]
    rows = []
    for g in order:
        rs = [r for r in results if r["run"].group == g]
        if rs:
            rows.append((g, sum(r["status"] == "PASS" for r in rs), len(rs),
                         sum(r["status"] != "PASS" for r in rs)))
    return rows


def render_summary(results: list[dict], groups: list[str], wall: float, jobs: int, flags: str) -> str:
    n_pass = sum(r["status"] == "PASS" for r in results)
    n_fail = sum(r["status"] == "FAIL" for r in results)
    n_skip = sum(r["status"] == "SKIP" for r in results)
    n_top = sum(r["run"].group in TOP_GROUPS for r in results)
    n_top_pass = sum(r["run"].group in TOP_GROUPS and r["status"] == "PASS" for r in results)
    lines = ["# run_all summary", "",
             f"Generated {time.strftime('%Y-%m-%d %H:%M:%S')} by `python -m python.verify.run_all --groups {','.join(groups)} -j {jobs}{flags}`; "
             f"cfg_hash `{C.cfg_hash()}`; iverilog `{iverilog_version()}`; wall {wall:.1f} s.", "",
             f"**{n_pass} pass, {n_fail} fail, {n_skip} skipped** of {len(results)} runs "
             f"({n_top_pass}/{n_top} top-level runs). "
             "Tier 1 = bit-exact (e_max 0 LSB on every field of every compared stage); Tier 2 = RTL vs float golden model within "
             "the derived bounds (directed sets: exact match only). Latency = first in_valid -> first out_valid "
             "(and -> first iq_valid for tb_dsp_top) in cycles from latency.txt; top_sel = {interp_sel_out}/{sel_fallback} "
             "sampled at the first out_valid (Q* cases carry the model's expectation).", "",
             "| group | pass | total | not passing |", "|---|---|---|---|"]
    for g, p, n, f in group_counts(results):
        lines.append(f"| {g} | {p} | {n} | {f} |")
    lines += ["",
              "| group | testbench / wrapper | case | stage(s) | Tier 1 e_max | Tier 2 | latency | top_sel | wall (s) | status | note |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        run: Run = r["run"]
        tbw = run.tb if run.wrapper == "-" else run.wrapper
        if run.extra:
            tbw += " " + " ".join(run.extra)
        e = "-" if r["e_max"] is None else f"{r['e_max']:.0f}"
        lines.append(f"| {run.group} | {tbw} | {run.case} | {r.get('stage', '-')} | {e} | {r['tier2']} | {r['latency']} | "
                     f"{r.get('top_sel', '-')} | {r['wall_s']:.1f} | {r['status']} | {r['detail']} |")
    return "\n".join(lines) + "\n"


def iverilog_version() -> str:
    try:
        proc = subprocess.run(
            ["wsl.exe", "-d", "Ubuntu", "--", "iverilog", "-V"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            return "unknown"
        out = proc.stdout.splitlines()
        return out[0].strip() if out else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "not found"


def render_elab_summary(results: list[dict], wall: float) -> str:
    n_ok = sum(r["ok"] for r in results)
    lines = ["# run_all --elab-wrappers summary", "",
             f"Generated {time.strftime('%Y-%m-%d %H:%M:%S')}; iverilog `{iverilog_version()}`; "
             f"`iverilog -g2012 -Wall -f rtl/filelist.f -s <wrapper>` for every wrapper; wall {wall:.1f} s.", "",
             f"**{n_ok}/{len(results)} wrappers elaborate with zero diagnostics.**", "",
             "| wrapper | exit | diagnostic lines | wall (s) | status |", "|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['wrapper']} | {r['exit']} | {r['lines']} | {r['wall_s']:.2f} | {'PASS' if r['ok'] else 'FAIL'} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="RTL regression: run_iverilog.sh + compare_rtl per case")
    ap.add_argument("--groups", default="a,b,c,d1,d2,d3,unit", help="comma list of a,b,c,d1,d2,d3,unit")
    ap.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--list", action="store_true", help="print the runs and exit")
    ap.add_argument("--vcd", action="store_true", help="dump the 12 Power Analyzer VCDs (design 10.2)")
    ap.add_argument("--hybrid-grid", action="store_true", help="add tb_hybrid_cordic on every legal grid point")
    ap.add_argument("--elab-wrappers", action="store_true", help="elaborate every wrapper with -Wall instead of simulating")
    ap.add_argument("--py-dir", default=C.DATA_PY_DIR)
    ap.add_argument("--rtl-dir", default=C.DATA_RTL_DIR)
    ap.add_argument("--reports-dir", default=os.path.join(C.REPORTS_DIR, "run_all"))
    ap.add_argument("--summary", default=SUMMARY_MD)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    groups = [g.strip() for g in a.groups.split(",") if g.strip()]
    bad = [g for g in groups if g not in ALL_GROUPS]
    if bad:
        print(f"run_all: unknown group(s) {bad}; valid: {', '.join(ALL_GROUPS)}", file=sys.stderr)
        return 2
    missing = check_generated_packages()
    if missing:
        print("run_all: generated package(s) missing:\n  " + "\n  ".join(missing) +
              "\nrun python -m python.gen_all", file=sys.stderr)
        return 2
    hash_msgs = check_cfg_hash()
    if hash_msgs:
        print("run_all: cfg_hash mismatch (stale generated package / table):\n  " + "\n  ".join(hash_msgs) +
              "\nre-run python -m python.experiments.experiment_final (or python -m python.gen_all) and regenerate the golden sets",
              file=sys.stderr)
        return 1
    if not os.access(RUN_SH, os.X_OK):
        print(f"run_all: {RUN_SH} is not executable", file=sys.stderr)
        return 2

    if a.elab_wrappers:
        wrappers = all_wrappers()
        t0 = time.time()
        print(f"run_all: elaborating {len(wrappers)} wrappers with iverilog -g2012 -Wall, -j {a.jobs}", flush=True)
        with cf.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
            results = list(ex.map(elaborate, wrappers))
        wall = time.time() - t0
        summary = os.path.join(os.path.dirname(a.summary), "elab_wrappers_summary.md")
        os.makedirs(os.path.dirname(summary), exist_ok=True)
        with open(summary, "w") as fh:
            fh.write(render_elab_summary(results, wall))
        n_ok = sum(r["ok"] for r in results)
        for r in results:
            if not r["ok"]:
                print(f"  FAIL: {r['wrapper']} (exit {r['exit']}): " + " | ".join(r["bad"][:3]))
        print(f"run_all: {n_ok}/{len(results)} wrappers elaborate warning-free, wall {wall:.1f} s -> {summary}")
        return 0 if n_ok == len(results) else 1

    runs = build_runs(groups, a.vcd, a.hybrid_grid)
    if a.list:
        for r in runs:
            print(f"{r.group:4s} {r.tb:24s} {r.wrapper:28s} {r.case:40s} {' '.join(r.extra)}")
        return 0
    t0 = time.time()
    flags = (" --vcd" if a.vcd else "") + (" --hybrid-grid" if a.hybrid_grid else "")
    print(f"run_all: {len(runs)} runs, groups {groups}{flags}, -j {a.jobs}", flush=True)
    with cf.ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        futs = {ex.submit(execute, r, a.py_dir, a.rtl_dir, a.reports_dir, not a.quiet): i for i, r in enumerate(runs)}
        ordered: dict[int, dict] = {}
        for f in cf.as_completed(futs):
            ordered[futs[f]] = f.result()
    results = [ordered[i] for i in range(len(runs))]
    wall = time.time() - t0
    os.makedirs(os.path.dirname(a.summary), exist_ok=True)
    with open(a.summary, "w") as fh:
        fh.write(render_summary(results, groups, wall, a.jobs, flags))
    n_fail = sum(r["status"] != "PASS" for r in results)
    n_pass = len(results) - n_fail
    print(f"run_all: {n_pass}/{len(results)} pass, wall {wall:.1f} s -> {a.summary}")
    for g, p, n, _f in group_counts(results):
        print(f"  group {g:4s} {p}/{n}")
    for r in results:
        if r["status"] != "PASS":
            print(f"  {r['status']}: {r['run'].name}: {r['detail']}")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
