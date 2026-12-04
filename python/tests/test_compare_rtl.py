"""compare_rtl.py (design 10.3): self-copy passes; 1-LSB perturbation fails on the right stage;
length mismatch is a hard failure; cfg_hash mismatch exits 1; directed sets compare exactly."""
import json
import os
import shutil

import numpy as np
import pytest

from python import config as C
from python.fixed_point.fixed_point_model import export_case, export_cic_directed
from python.fixed_point.quantizer import emit_vectors
from python.verify import hexio
from python.verify.compare_rtl import EXIT_FAIL, EXIT_PASS, EXIT_USAGE, compare_case

N_SYM = 256
CASE = "qam64_bw100_L16_base_cordic"
CASE_M0 = "qam64_bw100_L8_opt_hybrid_m0"


@pytest.fixture(scope="module")
def golden(tmp_path_factory):
    root = tmp_path_factory.mktemp("cmp")
    py_dir, in_dir, rtl_dir, rep_dir = (str(root / d) for d in ("py", "in", "rtl", "reports"))
    export_case(CASE, N_SYM, C.SEED, py_dir, in_dir, verbose=False)
    export_case(CASE_M0, N_SYM, C.SEED, py_dir, in_dir, verbose=False)
    export_cic_directed(N_SYM, C.SEED, py_dir, verbose=False)
    emit_vectors(os.path.join(py_dir, "common"))
    return {"py": py_dir, "in": in_dir, "rtl": rtl_dir, "rep": rep_dir}


def _copy(golden, case, rtl_name=None):
    dst = os.path.join(golden["rtl"], rtl_name or case)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(os.path.join(golden["py"], case), dst)
    for f in ("meta.json", "meta.plusargs", "bounds.json"):
        p = os.path.join(dst, f)
        if os.path.exists(p):
            os.remove(p)
    return dst


def test_self_copy_passes(golden):
    _copy(golden, CASE)
    with open(os.path.join(golden["rtl"], CASE, "latency.txt"), "w") as fh:
        fh.write("out_valid=55\niq_valid=18\n")
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_PASS, rep["hard_failures"]
    assert rep["tier1_pass"] and rep["tier2"]["pass"] and rep["top_sel"]["pass"]
    assert all(r["e_max"] == 0 for r in rep["stages"].values())
    assert rep["tier2"]["evm_pass"] and rep["tier2"]["aclr_pass"]
    assert rep["tier2"]["rmse"]["top"]["rmse_rtl"] == pytest.approx(rep["tier2"]["rmse"]["top"]["rmse_fxp"])
    assert rep["latency"] == {"out_valid": 55, "iq_valid": 18}
    assert os.path.exists(os.path.join(golden["rep"], f"compare_{CASE}.json"))
    assert os.path.exists(os.path.join(golden["rep"], f"compare_{CASE}.md"))


def test_mode0_self_copy_passes(golden):
    _copy(golden, CASE_M0)
    code, rep = compare_case(CASE_M0, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_PASS, rep["hard_failures"]
    assert "hybrid" in rep["stages"] and "acos" not in rep["stages"] and "cic" not in rep["stages"]
    assert "top" in rep["tier2"]["rmse"]


def test_one_lsb_perturbation_fails_on_right_stage(golden):
    _copy(golden, CASE)
    p = os.path.join(golden["rtl"], CASE, "hbf2.hex")
    with open(os.path.join(golden["py"], CASE, "meta.json")) as fh:
        meta = json.load(fh)
    words = hexio.read_hex(p, 32)
    words[123] ^= 1                        # 1 LSB on the Q field of word 123
    hexio.write_hex(p, words, 32)
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL
    assert not rep["stages"]["hbf2"]["tier1_pass"]
    assert rep["stages"]["hbf2"]["fields"]["q"]["e_max"] == 1 and rep["stages"]["hbf2"]["fields"]["q"]["first_mismatch"] == 123
    assert rep["stages"]["hbf2"]["fields"]["i"]["e_max"] == 0
    for st in meta["stages"]:
        if st != "hbf2":
            assert rep["stages"][st]["tier1_pass"], st
    # one LSB is well inside Tier 2 -> the report shows a Tier 1 failure that Tier 2 would accept
    assert rep["tier2"]["pass"]
    # angle perturbation on the cordic phase field wraps modulo 2^ANG_W: 0 <-> 0xFFFF is a 1-LSB error
    _copy(golden, CASE)
    p = os.path.join(golden["rtl"], CASE, "cordic.hex")
    words = hexio.read_hex(p, 32)
    ph = words[7] & 0xFFFF
    words[7] = (words[7] & ~0xFFFF) | ((ph - 1) & 0xFFFF)
    hexio.write_hex(p, words, 32)
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and rep["stages"]["cordic"]["fields"]["phase"]["e_max"] == 1


def test_length_mismatch_is_hard_failure(golden):
    _copy(golden, CASE)
    p = os.path.join(golden["rtl"], CASE, "top.hex")
    words = hexio.read_hex(p, 44)
    hexio.write_hex(p, words[:-5], 44)
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL
    assert any("length mismatch" in h and str(len(words)) in h and str(len(words) - 5) in h for h in rep["hard_failures"])


def test_top_sel_mismatch(golden):
    _copy(golden, CASE)
    with open(os.path.join(golden["rtl"], CASE, "top_sel.txt"), "w") as fh:
        fh.write("6\n")                   # interp_sel 3, fallback 0
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and not rep["top_sel"]["pass"]
    assert "selector chose L = 32" in rep["top_sel"]["message"] and "model expected L = 16" in rep["top_sel"]["message"]


def test_hash_and_rounding_refusals_and_plusargs(golden, tmp_path):
    py2 = str(tmp_path / "py2")
    shutil.copytree(golden["py"], py2)
    _copy(golden, CASE)
    mp = os.path.join(py2, CASE, "meta.json")
    with open(mp) as fh:
        meta = json.load(fh)
    meta["cfg_hash"] = "0" * 40
    with open(mp, "w") as fh:
        json.dump(meta, fh)
    code, rep = compare_case(CASE, py2, golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and any("cfg_hash" in h and "re-run experiment_final.py" in h for h in rep["hard_failures"])
    meta["cfg_hash"] = C.cfg_hash()
    meta["rounding"] = "truncate"
    with open(mp, "w") as fh:
        json.dump(meta, fh)
    code, rep = compare_case(CASE, py2, golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and any("rounding" in h for h in rep["hard_failures"])
    meta["rounding"] = "round_half_up"
    with open(mp, "w") as fh:
        json.dump(meta, fh)
    with open(os.path.join(py2, CASE, "meta.plusargs"), "w") as fh:
        fh.write("+CASE=qam64_bw100_L16_base_cordic +N_IN=1 +N_OUT=2 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0\n")
    code, rep = compare_case(CASE, py2, golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and any("meta.plusargs disagrees" in h for h in rep["hard_failures"])


def test_usage_errors(golden):
    code, rep = compare_case("qam64_bw100_L4_base_cordic", golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_USAGE
    _copy(golden, CASE)
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], ["nosuch"], golden["rep"], verbose=False)
    assert code == EXIT_USAGE


def test_stage_subset(golden):
    _copy(golden, CASE)
    code, rep = compare_case(CASE, golden["py"], golden["rtl"], ["hbf1", "top"], golden["rep"], verbose=False)
    assert code == EXIT_PASS and set(rep["stages"]) == {"hbf1", "top"}


def test_directed_sets(golden):
    _copy(golden, "cic_directed/w10_w16_r2")
    code, rep = compare_case("cic_directed/w10_w16_r2", golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_PASS and set(rep["stages"]) == {"cic"}
    p = os.path.join(golden["rtl"], "cic_directed/w10_w16_r2", "cic.hex")
    w = hexio.read_hex(p, 32)
    w[0] ^= 0x10000
    hexio.write_hex(p, w, 32)
    code, rep = compare_case("cic_directed/w10_w16_r2", golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_FAIL and rep["stages"]["cic"]["fields"]["i"]["e_max"] == 1
    # common: 136-bit words, comment lines skipped, exact match
    _copy(golden, "common")
    code, rep = compare_case("common", golden["py"], golden["rtl"], None, golden["rep"], verbose=False)
    assert code == EXIT_PASS and rep["stages"]["dsp_common_vectors"]["n"] == 406
    assert os.path.exists(os.path.join(golden["rep"], "compare_cic_directed_w10_w16_r2.md"))
