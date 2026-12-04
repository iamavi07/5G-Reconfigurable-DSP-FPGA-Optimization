"""Golden exporter (design 10.1; D2): hex round-trip exactness, meta.plusargs == meta.json, line counts."""
import json
import os

import numpy as np
import pytest

from python import config as C
from python.fixed_point.fixed_point_model import (export_case, export_cic_directed, export_hybrid_grid,
                                                   legal_hybrid_points)
from python.signal_generator import read_iq_hex
from python.verify import hexio

N_SYM = 256   # the smallest legal stimulus (edge exclusion) keeps the test fast


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    root = tmp_path_factory.mktemp("golden")
    py_dir, in_dir = str(root / "python_output"), str(root / "input")
    cases = ["qam64_bw100_L16_base_cordic", "qam64_bw50_L4_opt_hybrid_m0", "qam64_bw20_L32_base_cordic_m1"]
    summaries = {c: export_case(c, N_SYM, C.SEED, py_dir, in_dir, verbose=False) for c in cases}
    return {"py_dir": py_dir, "in_dir": in_dir, "cases": cases, "summaries": summaries}


def _meta(ex, case):
    with open(os.path.join(ex["py_dir"], case, "meta.json")) as fh:
        return json.load(fh)


def test_pack_unpack_roundtrip():
    rng = np.random.default_rng(1)
    pk = hexio.iq_packing(12)
    i = rng.integers(-2048, 2048, size=1000)
    q = rng.integers(-2048, 2048, size=1000)
    w = hexio.pack_fields(pk, {"i": i, "q": q})
    u = hexio.unpack_fields(pk, w)
    assert np.array_equal(u["i"], i) and np.array_equal(u["q"], q)
    pk2 = hexio.scs_packing()
    vals = {"amp7": rng.integers(0, 128, 50), "phase7": rng.integers(0, 128, 50), "theta7": rng.integers(0, 33, 50),
            "phase1_7": rng.integers(0, 128, 50), "phase2_7": rng.integers(0, 128, 50), "level3": rng.integers(0, 5, 50),
            "pad6": np.zeros(50, dtype=np.int64)}
    u2 = hexio.unpack_fields(pk2, hexio.pack_fields(pk2, vals))
    for k, v in vals.items():
        assert np.array_equal(u2[k], v), k


def test_hex_roundtrip_exact(exported, tmp_path):
    ex = exported
    case = ex["cases"][0]
    meta = _meta(ex, case)
    for st in meta["stages"]:
        w = meta["word_w"][st]
        words = hexio.read_hex(os.path.join(ex["py_dir"], case, f"{st}.hex"), w)
        p = str(tmp_path / f"{st}.hex")
        hexio.write_hex(p, words, w)
        assert np.array_equal(hexio.read_hex(p, w), words)
        assert np.all(words >= 0) and np.all(words < (1 << w))
    # input hex round-trips through signal_generator's reader and the exporter's writer
    i, q = read_iq_hex(os.path.join(ex["in_dir"], f"{case}_iq.hex"))
    assert len(i) == meta["N_in"] and np.all(np.abs(i) <= 32767) and np.all(np.abs(q) <= 32767)
    # the unpadded "%0h" convention: no leading zeros
    with open(os.path.join(ex["py_dir"], case, "top.hex")) as fh:
        first = [fh.readline().strip() for _ in range(20)]
    assert all(s == format(int(s, 16), "x") for s in first)


@pytest.mark.parametrize("idx", [0, 1, 2])
def test_line_counts_match_meta(exported, idx):
    ex = exported
    case = ex["cases"][idx]
    meta = _meta(ex, case)
    pc = C.parse_case(case)
    sps = C.BW_CLASSES[pc["bw_sel"]]["sps"]
    assert meta["N_in"] == N_SYM * sps and meta["N_out"] == meta["N_in"] * meta["L"]
    assert meta["mode"] == pc["mode"] and meta["L"] == pc["L"]
    expect = {"hbf1": 2, "hbf2": 4, "hbf3": 8, "cic_in": 8, "cic": meta["L"], "interp": meta["L"],
              "cordic": meta["L"], "hybrid": meta["L"], "acos": meta["L"], "scs": meta["L"], "top": meta["L"], "top_iq": meta["L"]}
    for st in meta["stages"]:
        n = hexio.count_lines(os.path.join(ex["py_dir"], case, f"{st}.hex"))
        assert n == meta["N_in"] * expect[st] == meta["counts"][st], st
    # stage list follows the mode / L / cordic rules of design 10.1
    assert ("hbf3" in meta["stages"]) == (meta["L"] >= 8)
    assert ("cic" in meta["stages"]) == (meta["L"] >= 16) and ("cic_in" in meta["stages"]) == (meta["L"] >= 16)
    assert ("acos" in meta["stages"]) == (meta["mode"] >= 2)
    assert ("hybrid" in meta["stages"]) == pc["hybrid"] and ("cordic" in meta["stages"]) == (not pc["hybrid"])
    assert meta["widths"]["cic_out_w"] == meta["widths"]["OUT_W"] == meta["cfg"]["cordic"]


def test_plusargs_equal_meta(exported):
    ex = exported
    for case in ex["cases"]:
        meta = _meta(ex, case)
        with open(os.path.join(ex["py_dir"], case, "meta.plusargs")) as fh:
            line = fh.read()
        assert line.count("\n") == 1
        got = hexio.parse_plusargs(line)
        exp = {k: str(v) for k, v in hexio.plusargs_from_meta(meta).items()}
        assert got == exp
        assert list(got) == ["CASE", "N_IN", "N_OUT", "MODE", "MOD_SEL", "BW_SEL", "QP", "INTERP_SEL", "EXP_SEL", "EXP_FB"]
        with open(os.path.join(ex["py_dir"], case, "top_sel.txt")) as fh:
            w = int(fh.read().strip(), 16)
        assert w == (meta["expected_interp_sel"] << 1) | meta["expected_sel_fallback"]
        assert meta["cfg_hash"] == C.cfg_hash() and meta["rounding"] == "round_half_up"


def test_top_word_and_top_iq_packing(exported):
    ex = exported
    case = ex["cases"][0]
    meta = _meta(ex, case)
    top = hexio.read_hex(os.path.join(ex["py_dir"], case, "top.hex"), 44)
    scs = hexio.read_hex(os.path.join(ex["py_dir"], case, "scs.hex"), 44)
    assert np.array_equal(top, scs)
    f = hexio.unpack_fields(meta["packing"]["top"], top)
    assert np.all(f["pad6"] == 0) and np.all(f["theta7"] <= 32) and np.all(f["level3"] <= C.N_LEVELS)
    interp = hexio.unpack_fields(meta["packing"]["interp"], hexio.read_hex(os.path.join(ex["py_dir"], case, "interp.hex"), 32))
    tiq = hexio.unpack_fields(meta["packing"]["top_iq"], hexio.read_hex(os.path.join(ex["py_dir"], case, "top_iq.hex"), 32))
    sh = 16 - meta["widths"]["OUT_W"]
    assert np.array_equal(tiq["i"], np.left_shift(interp["i"], sh)) and np.array_equal(tiq["q"], np.left_shift(interp["q"], sh))
    # mode 0 case: the 44-bit word is all zero, top_iq is not
    m0 = ex["cases"][1]
    top0 = hexio.read_hex(os.path.join(ex["py_dir"], m0, "top.hex"), 44)
    tiq0 = hexio.read_hex(os.path.join(ex["py_dir"], m0, "top_iq.hex"), 32)
    assert np.all(top0 == 0) and np.any(tiq0 != 0)


def test_bounds_and_saturations(exported):
    ex = exported
    for case in ex["cases"]:
        with open(os.path.join(ex["py_dir"], case, "bounds.json")) as fh:
            b = json.load(fh)
        meta = _meta(ex, case)
        assert set(b["tier1"]) == set(meta["stages"]) and all(v == 0 for v in b["tier1"].values())
        t2 = b["tier2"]
        for k, v in t2["rmse_fxp"].items():
            assert t2["rmse_bound"][k] == pytest.approx(1.05 * v)
        assert t2["evm_bound_pct"] == pytest.approx(t2["evm_fxp_pct"] + 0.05)
        assert t2["aclr_bound_db"] == pytest.approx(t2["aclr_fxp_db"] + 0.2)
        sat = ex["summaries"][case]["sat"]
        assert all(sat[k] == 0 for k in ("hbf1", "hbf2", "hbf3", "cic")), (case, sat)


def test_cic_directed_and_hybrid_grid(tmp_path):
    py_dir = str(tmp_path / "py")
    meta = export_cic_directed(N_SYM, C.SEED, py_dir, verbose=False)
    d = os.path.join(py_dir, "cic_directed", "w10_w16_r2")
    assert meta["W_IN"] == 10 and meta["W_OUT"] == 16 and meta["R"] == 2 and meta["shift_s"] == -4
    assert hexio.count_lines(os.path.join(d, "cic_in.hex")) == meta["N_in"] == N_SYM * 2 * 8
    assert hexio.count_lines(os.path.join(d, "cic.hex")) == meta["N_out"] == N_SYM * 2 * 16
    assert np.all(hexio.read_hex(os.path.join(d, "cic_in.hex"), 20) < (1 << 20))
    with open(os.path.join(d, "meta.plusargs")) as fh:
        assert hexio.parse_plusargs(fh.read())["N_OUT"] == str(meta["N_out"])
    legal, skipped = legal_hybrid_points(16)
    assert len(legal) + len(skipped) == 60 and all(i0 + ih <= 15 for _, ih, i0, _ in legal)
    assert all(i0 + ih > 15 for _, ih, i0, _ in skipped)
    res = export_hybrid_grid(N_SYM, C.SEED, py_dir, verbose=False)
    assert len(res["written"]) == len(legal)
    dirs = sorted(os.listdir(os.path.join(py_dir, "hybrid_grid")))
    assert len(dirs) == len(legal)
    with open(os.path.join(py_dir, "hybrid_grid", "h8_8", "meta.json")) as fh:
        m = json.load(fh)
    assert m["I0"] == 5 and m["KINV_H"] == 32747 and m["LUT_FILE"].endswith("angle_lut_256.hex")
    assert hexio.count_lines(os.path.join(py_dir, "hybrid_grid", "h8_8", "hybrid.hex")) == N_SYM * 2 * 16 == m["N_out"]
