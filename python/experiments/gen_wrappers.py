"""Generate the dsp_top wrapper families, their Quartus revisions and the compile list (design 8,
plan D3; FEAT-004 item 30).

    python -m python.experiments.gen_wrappers [--no-precision] [--rtl-top-dir rtl/top]
                                              [--quartus-dir quartus] [--quiet]

From ONE template this writes, for the current precision_config_pkg / hybrid_points_pkg:

  (a) hybrid-grid wrappers  rtl/top/dsp_top_exp_hybrid_<aw>_<ih>.sv    (INTERP_SEL_SOURCE 0, L = 16)
                            rtl/top/dsp_top_exp_hybrid_<aw>_<ih>_rt.sv (INTERP_SEL_SOURCE 1)
      for LUT_ADDR_W 6..10 x ITER_H {4, 6, 8, 10} (spec section 15 values) filtered by the useful-
      iteration cap I0 + ITER_H <= ANG_W - 1 at BASE_ANG_W, plus the OPT point when it is not in
      that set; BASE_* widths. These are the Experiment C resource grid / Experiment F "hybrid only"
      rung (synthesis-only, design 8 finding 8; `run_all.py --hybrid-grid` simulates the module).
  (b) precision wrappers (default on; --no-precision skips them so a run stays argument-free)
      rtl/top/dsp_top_exp_prec_<key>_<w>_rt.sv for key in {hbf1, hbf2, hbf3, cic_in, cordic, ang},
      w in {16, 14, 12, 10, 8} minus the ACOS_GATE_OK / cap refusals of precision_sweep.Refusals,
      one key at a time at BASE_* widths with the OPT hybrid point, plus
      rtl/top/dsp_top_exp_prec_joint_rt.sv (the OPT widths, i.e. the Experiment D result).
  (c) one quartus/<wrapper>.qsf per wrapper (hand-written AND generated) from
      quartus/templates/measurement.qsf.tmpl, the PROJECT_REVISION lines of quartus/de1_soc.qpf
      (revision `de1_soc` = demo top + one revision per wrapper, named after the wrapper),
      rtl/top/generated_wrappers.f (nested -f of rtl/filelist.f) and results/tables/wrappers.csv
      (name, family, source, hybrid, point, widths -- no FPGA numbers).

Stale generated wrappers / .qsf files from a previous OPT point are removed first (only files
matching dsp_top_exp_hybrid_* / dsp_top_exp_prec_*). Exit 0 on success, 1 on a template or
package problem, 2 on usage errors.
"""
from __future__ import annotations

import argparse
import csv
import glob
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.cordic.acos_reference import acos_constants  # noqa: E402
from python.cordic.hybrid_cordic import hybrid_point  # noqa: E402
from python.fixed_point.precision_sweep import Refusals  # noqa: E402

RTL_TOP_DIR = C.root_path("rtl", "top")
QUARTUS_DIR = C.root_path("quartus")
QSF_TEMPLATE = os.path.join(QUARTUS_DIR, "templates", "measurement.qsf.tmpl")
QPF_PATH = os.path.join(QUARTUS_DIR, "de1_soc.qpf")
GENERATED_F = os.path.join(RTL_TOP_DIR, "generated_wrappers.f")
WRAPPERS_CSV = os.path.join(C.TABLES_DIR, "wrappers.csv")
FILELIST_F = C.root_path("rtl", "filelist.f")

GRID_ITER_H = (4, 6, 8, 10)                 # spec section 15 ITER_H values
PREC_WIDTHS = (16, 14, 12, 10, 8)
HAND_WRITTEN = ("dsp_top_baseline", "dsp_top_baseline_rt", "dsp_top_exp_opt_hybrid_rt", "dsp_top_proposed")
DEMO_TOP = "de1_soc_demo_top"
DEMO_REVISION = "de1_soc"
# design-8 short revision names (plan item 33): thin alias revisions of the two headline wrappers,
# identical .qsf content except the revision name / output directory (FEAT-005).
ALIAS_REVISIONS = {"baseline": "dsp_top_baseline", "proposed": "dsp_top_proposed"}
# Power Analyzer toggle source per hand-written wrapper: the headline VCD case of run_all.py --vcd
# (design 10.2: group a on the baseline wrappers, b on exp_opt_hybrid_rt, c on proposed). Generated
# experiment wrappers are synthesis-only (design 8 finding 8) and get the vectorless default.
VCD_CASE = {"dsp_top_baseline": "qam64_bw100_L16_base_cordic",
            "dsp_top_baseline_rt": "qam64_bw100_L4_base_cordic",
            "dsp_top_exp_opt_hybrid_rt": "qam64_bw100_L16_opt_hybrid",
            "dsp_top_proposed": "qam64_bw100_Q1_opt_hybrid"}

# (direction, type, name, is_bus) -- the dsp_top port list, shared by every wrapper and the .qsf VIRTUAL_PIN list
PORTS = [
    ("input", "logic              ", "clk", False),
    ("input", "logic              ", "rst_n", False),
    ("input", "logic              ", "in_valid", False),
    ("input", "logic signed [15:0]", "i_in", True),
    ("input", "logic signed [15:0]", "q_in", True),
    ("input", "logic [1:0]        ", "mode_sel", True),
    ("input", "logic [1:0]        ", "mod_sel", True),
    ("input", "logic [1:0]        ", "bw_sel", True),
    ("input", "logic [1:0]        ", "quality_profile", True),
    ("input", "logic [1:0]        ", "interp_sel_port", True),
    ("output", "logic              ", "iq_valid", False),
    ("output", "logic [15:0]       ", "iq_i_out", True),
    ("output", "logic [15:0]       ", "iq_q_out", True),
    ("output", "logic              ", "out_valid", False),
    ("output", "logic [6:0]        ", "amp_out", True),
    ("output", "logic [6:0]        ", "phase_out", True),
    ("output", "logic [6:0]        ", "theta_out", True),
    ("output", "logic [6:0]        ", "phase1_out", True),
    ("output", "logic [6:0]        ", "phase2_out", True),
    ("output", "logic [2:0]        ", "level_out", True),
    ("output", "logic [1:0]        ", "interp_sel_out", True),
    ("output", "logic              ", "sel_fallback", False),
    ("output", "logic [5:0]        ", "sat_flags", True),
]
WIDTH_PARAMS = (("hbf1", "HBF1_W"), ("hbf2", "HBF2_W"), ("hbf3", "HBF3_W"), ("cic_in", "CIC_IN_W"),
                ("cordic", "CORDIC_W"), ("ang", "ANG_W"))

WRAPPER_TEMPLATE = """// rtl/top/{name}.sv -- GENERATED by python/experiments/gen_wrappers.py; do not edit.
// gen_hash = {gen_hash}   cfg_hash = {cfg_hash}
// ---------------------------------------------------------------------------------------------
// Purpose   : {purpose}
//             Thin wrapper around rtl/top/dsp_top.sv (design 8): USE_HYBRID_CORDIC 1,
//             INTERP_SEL_SOURCE {source} ({source_txt}), hybrid point LUT_ADDR_W {aw_txt} / ITER_H {ih_txt}
//             (I0 / KINV_H from hybrid_points_pkg; LUT hex chosen by angle_lut from LUT_ADDR_W),
//             widths {widths_txt}.
// Parameters: none (configuration fixed by localparams, exposed for tb_dsp_top).
// Ports     : identical to dsp_top.
// Latency   : in_valid -> iq_valid 7 / 10 / 18 / 18 (L 4 / 8 / 16 / 32); out_valid = iq + ITER_H + 26.
// Mirrors   : synthesis-only revision (design 8 finding 8); bit-exactness of the generic modules is
//             established by the regression at the OPT point and `run_all.py --hybrid-grid`.
// ---------------------------------------------------------------------------------------------
module {name} (
{ports}
);
  import precision_config_pkg::*;

  localparam int USE_HYBRID_CORDIC = 1;
  localparam int INTERP_SEL_SOURCE = {source};
  localparam int FIXED_INTERP_SEL  = 2;
  localparam int LUT_ADDR_W = {aw_expr};
  localparam int ITER_H     = {ih_expr};
  localparam int I0         = hybrid_points_pkg::i0_of(LUT_ADDR_W, ITER_H);
  localparam logic [15:0] KINV_H = hybrid_points_pkg::kinv_h_of(LUT_ADDR_W, ITER_H);

  dsp_top #(
    .USE_HYBRID_CORDIC(USE_HYBRID_CORDIC), .INTERP_SEL_SOURCE(INTERP_SEL_SOURCE), .FIXED_INTERP_SEL(FIXED_INTERP_SEL),
    {width_params},
    .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H)
  ) u_core (
    .clk, .rst_n, .in_valid, .i_in, .q_in, .mode_sel, .mod_sel, .bw_sel, .quality_profile, .interp_sel_port,
    .iq_valid, .iq_i_out, .iq_q_out, .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
    .level_out, .interp_sel_out, .sel_fallback, .sat_flags
  );
endmodule
"""

SOURCE_TXT = {0: "constant FIXED_INTERP_SEL = 2, L 16", 1: "interp_sel_port", 2: "interpolation_selector"}


def ports_block() -> str:
    lines = []
    for i, (d, t, n, _) in enumerate(PORTS):
        comma = "," if i < len(PORTS) - 1 else ""
        lines.append(f"  {d:6s} {t} {n}{comma}")
    return "\n".join(lines)


def width_exprs(profile: str, override: dict[str, int] | None = None) -> dict[str, str]:
    """SystemVerilog expressions for the six width parameters."""
    pre = "BASE_" if profile == "base" else "OPT_"
    out = {}
    for key, pname in WIDTH_PARAMS:
        if override and key in override:
            out[pname] = str(int(override[key]))
        else:
            out[pname] = f"{pre}{pname}"
    return out


def render_wrapper(name: str, purpose: str, source: int, aw_expr: str, ih_expr: str, aw_txt: str, ih_txt: str,
                   widths: dict[str, str], widths_txt: str, gen_hash: str, cfg_hash: str) -> str:
    wp = ", ".join(f".{p}({e})" for p, e in widths.items())
    return WRAPPER_TEMPLATE.format(name=name, purpose=purpose, source=source, source_txt=SOURCE_TXT[source],
                                   aw_expr=aw_expr, ih_expr=ih_expr, aw_txt=aw_txt, ih_txt=ih_txt,
                                   widths_txt=widths_txt, width_params=wp, ports=ports_block(),
                                   gen_hash=gen_hash, cfg_hash=cfg_hash)


def plan_wrappers(profiles: dict, gate_ok: int, precision: bool) -> tuple[list[dict], list[tuple[str, int, str]]]:
    """List of wrapper descriptors (generated families) and the refusal log."""
    base, opt = profiles["BASE"], profiles["OPT"]
    ang_base = int(base["ang"])
    opt_aw, opt_ih = int(opt["lut_addr_w"]), int(opt["iter_h"])
    out: list[dict] = []
    refused: list[tuple[str, int, str]] = []
    # (a) hybrid grid at BASE widths
    points = [(aw, ih) for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1) for ih in GRID_ITER_H]
    if (opt_aw, opt_ih) not in points:
        points.append((opt_aw, opt_ih))
    for aw, ih in points:
        i0, kinv = hybrid_point(aw, ih)
        if i0 + ih > ang_base - 1:
            refused.append((f"hybrid_{aw}_{ih}", ih, f"cap I0+ITER_H={i0 + ih} > ANG_W-1={ang_base - 1}"))
            continue
        for source in (0, 1):
            suffix = "_rt" if source == 1 else ""
            out.append({"name": f"dsp_top_exp_hybrid_{aw}_{ih}{suffix}", "family": "hybrid_grid", "source": source,
                        "aw": aw, "ih": ih, "i0": i0, "kinv_h": kinv, "profile": "base", "override": {},
                        "aw_expr": str(aw), "ih_expr": str(ih),
                        "purpose": (f"Experiment C / F hybrid-point wrapper (LUT_ADDR_W {aw}, ITER_H {ih}, I0 {i0}) at "
                                    f"BASE widths, {'runtime-selectable L (Experiment F hybrid-only rung)' if source else 'constant L = 16 (fixed-L companion)'}."),
                        "widths": width_exprs("base"), "widths_txt": "BASE_*"})
    # (b) precision one-at-a-time + joint, OPT hybrid point
    if precision:
        i0_opt, _ = hybrid_point(opt_aw, opt_ih)
        ref = Refusals(gate_ok, i0_opt, opt_ih, dict(base))
        base_widths = {k: int(base[k]) for k in C.PROFILE_KEYS}
        for key in C.PROFILE_KEYS:
            for w in PREC_WIDTHS:
                reason = ref.reason(key, w, base_widths)
                if reason is not None:
                    refused.append((f"prec_{key}", w, reason))
                    continue
                out.append({"name": f"dsp_top_exp_prec_{key}_{w}_rt", "family": "precision", "source": 1,
                            "aw": opt_aw, "ih": opt_ih, "i0": i0_opt, "kinv_h": hybrid_point(opt_aw, opt_ih)[1],
                            "profile": "base", "override": {key: w},
                            "aw_expr": "OPT_LUT_ADDR_W", "ih_expr": "OPT_ITER_H",
                            "purpose": f"Experiment D resource point: {key} = {w} bits, every other width BASE, OPT hybrid point.",
                            "widths": width_exprs("base", {key: w}), "widths_txt": f"BASE_* except {key.upper()} = {w}"})
        out.append({"name": "dsp_top_exp_prec_joint_rt", "family": "precision", "source": 1,
                    "aw": opt_aw, "ih": opt_ih, "i0": i0_opt, "kinv_h": hybrid_point(opt_aw, opt_ih)[1],
                    "profile": "opt", "override": {}, "aw_expr": "OPT_LUT_ADDR_W", "ih_expr": "OPT_ITER_H",
                    "purpose": "Experiment D joint result: all OPT widths at the OPT hybrid point (runtime-selectable L).",
                    "widths": width_exprs("opt"), "widths_txt": "OPT_*"})
    return out, refused


def core_files() -> list[str]:
    """rtl/filelist.f entries that are not wrappers / demo top / nested -f (project-root relative)."""
    files = []
    with open(FILELIST_F) as fh:
        for line in fh:
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("-f"):
                continue
            if s.startswith("rtl/top/") and s != "rtl/top/dsp_top.sv":
                continue
            files.append(s)
    return files


def power_block(top: str) -> str:
    """POWER_* assignments: the headline VCD of the wrapper when run_all.py --vcd produces one, else vectorless."""
    case = VCD_CASE.get(top)
    if case is None:
        return ("# synthesis-only experiment wrapper: no RTL VCD is produced for it (design 8 finding 8); the\n"
                "# Power Analyzer uses the default toggle rates above (vectorless estimate, lower confidence).\n"
                "set_global_assignment -name POWER_USE_INPUT_FILES OFF")
    vcd = f"../data/rtl_output/{case}/{top}.vcd"
    return (f"# headline toggle source: `python -m python.verify.run_all --vcd` writes {vcd[3:]} (gitignored,\n"
            "# 74-280 MB per bw100 case); when the file is missing quartus_pow falls back to the default rates.\n"
            "set_global_assignment -name POWER_USE_INPUT_FILES ON\n"
            f"set_global_assignment -name POWER_INPUT_FILE_NAME {vcd} -section_id {top}_vcd\n"
            )


def render_qsf(template: str, top: str, wrapper_file: str, note: str, revision: str | None = None) -> str:
    files = core_files() + [wrapper_file]
    file_lines = "\n".join(f"set_global_assignment -name SYSTEMVERILOG_FILE ../{f}" for f in files)
    vp = []
    for _, _, n, bus in PORTS:
        if n in ("clk", "rst_n"):
            continue
        vp.append(f"set_instance_assignment -name VIRTUAL_PIN ON -to {n}{'[*]' if bus else ''}")
    return (template.replace("{revision}", revision or top).replace("{top}", top).replace("{files}", file_lines)
            .replace("{virtual_pins}", "\n".join(vp)).replace("{power}", power_block(top)).replace("{note}", note))


def render_qpf(revisions: list[str]) -> str:
    lines = ["# quartus/de1_soc.qpf -- Quartus project; the PROJECT_REVISION list is maintained by",
             "# python/experiments/gen_wrappers.py (one revision per dsp_top wrapper, named after the wrapper,",
             "# the design-8 short aliases `baseline` / `proposed` of the two headline wrappers, and the",
             "# DE1-SoC demo revision `de1_soc` whose .qsf carries the real pin assignments, D11).",
             "QUARTUS_VERSION = \"20.1\"",
             f"PROJECT_REVISION = \"{DEMO_REVISION}\""]
    lines += [f"PROJECT_REVISION = \"{r}\"" for r in ALIAS_REVISIONS]
    lines += [f"PROJECT_REVISION = \"{r}\"" for r in revisions]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="generate dsp_top wrapper families, .qsf revisions and the compile list")
    ap.add_argument("--precision", action="store_true", default=True, help="emit the precision family (default on)")
    ap.add_argument("--no-precision", dest="precision", action="store_false", help="skip the precision family")
    ap.add_argument("--rtl-top-dir", default=RTL_TOP_DIR)
    ap.add_argument("--quartus-dir", default=QUARTUS_DIR)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)

    if not os.path.exists(QSF_TEMPLATE):
        print(f"gen_wrappers: template missing: {QSF_TEMPLATE}", file=sys.stderr)
        return 1
    for p in (C.PRECISION_CONFIG_SV, C.HYBRID_POINTS_PKG_SV):
        if not os.path.exists(p):
            print(f"gen_wrappers: generated package missing: {p}\nrun python -m python.gen_all", file=sys.stderr)
            return 1
    profiles = C.read_profiles()
    cfg_hash = profiles["CFG_HASH"]
    gate_ok = acos_constants()["gate_ok"]
    wrappers, refused = plan_wrappers(profiles, gate_ok, a.precision)
    gen_hash = C.gen_hash({"generator": "gen_wrappers", "base": profiles["BASE"], "opt": profiles["OPT"],
                           "grid_iter_h": list(GRID_ITER_H), "prec_widths": list(PREC_WIDTHS),
                           "precision": bool(a.precision), "gate_ok": gate_ok})

    os.makedirs(a.rtl_top_dir, exist_ok=True)
    os.makedirs(a.quartus_dir, exist_ok=True)
    os.makedirs(C.TABLES_DIR, exist_ok=True)
    # remove stale generated outputs (only the generator's own name patterns)
    removed = 0
    for pat in ("dsp_top_exp_hybrid_*.sv", "dsp_top_exp_prec_*.sv"):
        for f in glob.glob(os.path.join(a.rtl_top_dir, pat)):
            os.remove(f)
            removed += 1
    for pat in ("dsp_top_exp_hybrid_*.qsf", "dsp_top_exp_prec_*.qsf"):
        for f in glob.glob(os.path.join(a.quartus_dir, pat)):
            os.remove(f)
            removed += 1

    with open(QSF_TEMPLATE) as fh:
        template = fh.read()
    names: list[str] = []
    for w in wrappers:
        text = render_wrapper(w["name"], w["purpose"], w["source"], w["aw_expr"], w["ih_expr"],
                              str(w["aw"]), str(w["ih"]), w["widths"], w["widths_txt"], gen_hash, cfg_hash)
        with open(os.path.join(a.rtl_top_dir, w["name"] + ".sv"), "w") as fh:
            fh.write(text)
        names.append(w["name"])
    # .qsf for every wrapper (hand-written first, then generated)
    all_wrappers = list(HAND_WRITTEN) + names
    for n in all_wrappers:
        note = ("hand-written wrapper" if n in HAND_WRITTEN else "generated wrapper") + f"; gen_hash {gen_hash}; cfg_hash {cfg_hash}"
        with open(os.path.join(a.quartus_dir, n + ".qsf"), "w") as fh:
            fh.write(render_qsf(template, n, f"rtl/top/{n}.sv", note))
    for rev, n in ALIAS_REVISIONS.items():
        note = f"alias revision of {n} (design-8 short name); gen_hash {gen_hash}; cfg_hash {cfg_hash}"
        with open(os.path.join(a.quartus_dir, rev + ".qsf"), "w") as fh:
            fh.write(render_qsf(template, n, f"rtl/top/{n}.sv", note, revision=rev))
    with open(os.path.join(a.quartus_dir, "de1_soc.qpf"), "w") as fh:
        fh.write(render_qpf(all_wrappers))
    with open(os.path.join(a.rtl_top_dir, "generated_wrappers.f"), "w") as fh:
        fh.write("# rtl/top/generated_wrappers.f -- GENERATED by python/experiments/gen_wrappers.py; do not edit.\n"
                 f"# {len(names)} wrappers; gen_hash {gen_hash}; cfg_hash {cfg_hash}. Included by rtl/filelist.f via a\n"
                 "# nested -f (entries are project-root relative).\n")
        for n in names:
            fh.write(f"rtl/top/{n}.sv\n")
    with open(WRAPPERS_CSV, "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["wrapper", "family", "interp_sel_source", "use_hybrid_cordic", "lut_addr_w", "iter_h", "i0", "kinv_h",
                     "profile", "override_key", "override_w", "qsf", "gen_hash", "cfg_hash"])
        base, opt = profiles["BASE"], profiles["OPT"]
        wr.writerow(["dsp_top_baseline", "hand_written", 0, 0, "", "", "", "", "base", "", "", "quartus/dsp_top_baseline.qsf", gen_hash, cfg_hash])
        wr.writerow(["dsp_top_baseline_rt", "hand_written", 1, 0, "", "", "", "", "base", "", "", "quartus/dsp_top_baseline_rt.qsf", gen_hash, cfg_hash])
        oi0, okinv = hybrid_point(int(opt["lut_addr_w"]), int(opt["iter_h"]))
        wr.writerow(["dsp_top_exp_opt_hybrid_rt", "hand_written", 1, 1, opt["lut_addr_w"], opt["iter_h"], oi0, okinv, "opt", "", "",
                     "quartus/dsp_top_exp_opt_hybrid_rt.qsf", gen_hash, cfg_hash])
        wr.writerow(["dsp_top_proposed", "hand_written", 2, 1, opt["lut_addr_w"], opt["iter_h"], oi0, okinv, "opt", "", "",
                     "quartus/dsp_top_proposed.qsf", gen_hash, cfg_hash])
        for w in wrappers:
            k, v = (next(iter(w["override"].items())) if w["override"] else ("", ""))
            wr.writerow([w["name"], w["family"], w["source"], 1, w["aw"], w["ih"], w["i0"], w["kinv_h"], w["profile"], k, v,
                         f"quartus/{w['name']}.qsf", gen_hash, cfg_hash])
    n_grid = sum(w["family"] == "hybrid_grid" for w in wrappers)
    n_prec = sum(w["family"] == "precision" for w in wrappers)
    if not a.quiet:
        for key, w, reason in refused:
            print(f"gen_wrappers: refused {key} w={w}: {reason}")
        print(f"gen_wrappers: wrote {len(names)} generated wrappers ({n_grid} hybrid-grid, {n_prec} precision), "
              f"{len(all_wrappers)} .qsf revisions (+ {DEMO_REVISION} demo in de1_soc.qpf), {GENERATED_F}, {WRAPPERS_CSV}; "
              f"removed {removed} stale files; gen_hash {gen_hash}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
