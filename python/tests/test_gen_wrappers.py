"""gen_wrappers.py (plan D3) and the run_all.py run inventory (design 10.2) -- structural checks
against the committed packages (no simulation)."""
import os
import re

import pytest

from python import config as C
from python.cordic.acos_reference import acos_constants, gate_ok_bit
from python.cordic.hybrid_cordic import hybrid_point
from python.experiments import gen_wrappers as G
from python.verify import run_all as R


@pytest.fixture(scope="module")
def plan():
    profiles = C.read_profiles()
    gate_ok = acos_constants()["gate_ok"]
    wrappers, refused = G.plan_wrappers(profiles, gate_ok, precision=True)
    return profiles, gate_ok, wrappers, refused


def test_hybrid_grid_family_is_cap_filtered(plan):
    profiles, _gate, wrappers, refused = plan
    grid = [w for w in wrappers if w["family"] == "hybrid_grid"]
    ang = int(profiles["BASE"]["ang"])
    points = {(w["aw"], w["ih"]) for w in grid}
    for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1):
        for ih in G.GRID_ITER_H:
            i0, _ = hybrid_point(aw, ih)
            assert ((aw, ih) in points) == (i0 + ih <= ang - 1)
    opt = (int(profiles["OPT"]["lut_addr_w"]), int(profiles["OPT"]["iter_h"]))
    assert opt in points                                    # the OPT point is always present
    for p in points:                                        # source 0 and source 1 for every point
        names = {w["name"] for w in grid if (w["aw"], w["ih"]) == p}
        assert names == {f"dsp_top_exp_hybrid_{p[0]}_{p[1]}", f"dsp_top_exp_hybrid_{p[0]}_{p[1]}_rt"}
    assert any(k.startswith("hybrid_") for k, _, _ in refused) == any(
        hybrid_point(aw, ih)[0] + ih > ang - 1 for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1) for ih in G.GRID_ITER_H)


def test_precision_family_matches_refusal_rules(plan):
    profiles, gate_ok, wrappers, refused = plan
    prec = [w for w in wrappers if w["family"] == "precision"]
    names = {w["name"] for w in prec}
    assert "dsp_top_exp_prec_joint_rt" in names
    base = profiles["BASE"]
    opt_aw, opt_ih = int(profiles["OPT"]["lut_addr_w"]), int(profiles["OPT"]["iter_h"])
    i0, _ = hybrid_point(opt_aw, opt_ih)
    for key in C.PROFILE_KEYS:
        for w in G.PREC_WIDTHS:
            cordic = w if key == "cordic" else int(base["cordic"])
            ang = w if key == "ang" else int(base["ang"])
            admissible = True
            if key in ("cordic", "ang") and not gate_ok_bit(gate_ok, cordic, ang):
                admissible = False
            if key == "ang" and w < i0 + opt_ih + 1:
                admissible = False
            assert (f"dsp_top_exp_prec_{key}_{w}_rt" in names) == admissible, (key, w)
    for w in prec:
        if w["override"]:
            (k, v), = w["override"].items()
            assert w["widths"][dict(G.WIDTH_PARAMS)[k]] == str(v)
            assert all(e.startswith("BASE_") for p, e in w["widths"].items() if p != dict(G.WIDTH_PARAMS)[k])
    assert all(r[0].startswith(("prec_", "hybrid_")) for r in refused)


def test_rendered_wrapper_is_well_formed(plan):
    profiles, _gate, wrappers, _ = plan
    w = wrappers[0]
    text = G.render_wrapper(w["name"], w["purpose"], w["source"], w["aw_expr"], w["ih_expr"], str(w["aw"]), str(w["ih"]),
                            w["widths"], w["widths_txt"], "0" * 40, profiles["CFG_HASH"])
    assert text.count(f"module {w['name']} (") == 1 and text.rstrip().endswith("endmodule")
    assert f"INTERP_SEL_SOURCE = {w['source']};" in text
    for _, _, port, _ in G.PORTS:
        assert re.search(rf"\b{port}\b", text)
    assert "{" not in text.replace("{\n", "").split("module ")[1].split("(")[0]   # no unexpanded placeholders in the name


def test_committed_generated_set_is_current():
    """The committed rtl/top/generated_wrappers.f, quartus/*.qsf and de1_soc.qpf agree with the plan."""
    profiles = C.read_profiles()
    wrappers, _ = G.plan_wrappers(profiles, acos_constants()["gate_ok"], precision=True)
    names = [w["name"] for w in wrappers]
    with open(G.GENERATED_F) as fh:
        listed = [os.path.splitext(os.path.basename(l.strip()))[0] for l in fh if l.strip() and not l.startswith("#")]
    assert listed == names
    for n in names + list(G.HAND_WRITTEN):
        assert os.path.exists(os.path.join(G.RTL_TOP_DIR, n + ".sv")), n
        qsf = os.path.join(G.QUARTUS_DIR, n + ".qsf")
        assert os.path.exists(qsf), qsf
        with open(qsf) as fh:
            q = fh.read()
        assert f"TOP_LEVEL_ENTITY {n}" in q and "VIRTUAL_PIN ON -to clk" not in q and "VIRTUAL_PIN ON -to i_in[*]" in q
        assert "SEARCH_PATH .." in q and 'VERILOG_MACRO "SYNTHESIS=1"' in q and "SDC_FILE de1_soc.sdc" in q
    with open(G.QPF_PATH) as fh:
        revs = re.findall(r'PROJECT_REVISION = "([^"]+)"', fh.read())
    assert revs[0] == G.DEMO_REVISION and set(revs[1:]) == set(names) | set(G.HAND_WRITTEN) | set(G.ALIAS_REVISIONS)
    for rev, top in G.ALIAS_REVISIONS.items():
        with open(os.path.join(G.QUARTUS_DIR, rev + ".qsf")) as fh:
            q = fh.read()
        assert f"TOP_LEVEL_ENTITY {top}" in q and f"PROJECT_OUTPUT_DIRECTORY output_files/{rev}" in q


def test_run_all_inventory():
    assert len(R.VCD_CASES) == 12
    assert len({(w, c) for _, w, c in R.VCD_CASES}) == 12
    top = R.top_runs(list(R.TOP_GROUPS), vcd=True)
    assert len(top) == 45
    assert sum(any(e.startswith("+VCD=") for e in r.extra) for r in top) == 12
    assert len(R.grid_runs()) == 36
    unit = R.unit_runs()
    assert {r.tb for r in unit} >= {"tb_scs", "tb_interpolation_selector", "tb_dsp_common", "tb_hybrid_cordic"}
    assert len(R.all_wrappers()) == len(G.HAND_WRITTEN) + 65 + 1
    assert R.check_cfg_hash() == []
