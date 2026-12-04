"""Tests for python/config.py: case grammar, regression list, hashes, OPT block writer."""
import os
import re
import tempfile

import pytest

from python import config as C


def test_constants():
    assert C.N_SYM == 2048 and C.SEED == 0x5A5A and C.RRC_SPAN == 64 and C.RRC_ALPHA == 0.22
    assert C.P_IN == 32 and C.INTERP_MAP == {0: 4, 1: 8, 2: 16, 3: 32}
    assert [C.BW_CLASSES[b]["sps"] for b in range(4)] == [10, 4, 2, 2]
    assert C.HBF_NTAPS == (19, 11, 7) and C.N_LEVELS == 4
    assert C.SWEEP_N_SYM == 512 and C.M_EVM == 0.05 and C.M_ACLR == 0.5
    assert len(C.SWEEP_SET) == 6 and all(L == 16 and m == 3 for _, _, L, m in C.SWEEP_SET)
    assert C.EVM_GUARD_PCT == [12.5, 8.0, 3.5] and C.ACLR_GUARD_DB == [-25, -30, -40]
    assert (C.W_MIN, C.W_MAX) == (8, 16)


@pytest.mark.parametrize("name,exp", [
    ("qam64_bw100_L16_base_cordic", dict(mod_sel=2, bw_sel=2, L=16, qp=None, profile="base", cordic="cordic", mode=3)),
    ("qam64_bw100_L16_base_cordic_m0", dict(mod_sel=2, bw_sel=2, L=16, qp=None, profile="base", cordic="cordic", mode=0)),
    ("qam64_bw100_Q1_opt_hybrid_m2", dict(mod_sel=2, bw_sel=2, L=None, qp=1, profile="opt", cordic="hybrid", mode=2)),
    ("qpsk_bw20_L4_opt_hybrid", dict(mod_sel=0, bw_sel=0, L=4, qp=None, profile="opt", cordic="hybrid", mode=3)),
    ("qam256_bw50_Q3_base_cordic", dict(mod_sel=3, bw_sel=1, L=None, qp=3, profile="base", cordic="cordic", mode=3)),
])
def test_parse_case_roundtrip(name, exp):
    p = C.parse_case(name)
    for k, v in exp.items():
        assert p[k] == v, k
    assert C.canonical_case(p["mod_sel"], p["bw_sel"], L=p["L"], qp=p["qp"], profile=p["profile"],
                            cordic=p["cordic"], mode=p["mode"]) == name


@pytest.mark.parametrize("bad", [
    "qam64_bw100_L16_base_cordic_m3",   # explicit _m3 rejected
    "qam64_bw100_L16_base_cordic_m4",
    "qam64_bw100_L12_base_cordic",
    "qam64_bw100_Q4_base_cordic",
    "qam64_bw100_L16_fast_cordic",
    "qam64_bw100_L16_base_lut",
    "qam128_bw100_L16_base_cordic",
    "qam64_bw30_L16_base_cordic",
    "qam64_bw100_L16_base_cordic_",
    "",
])
def test_parse_case_rejects(bad):
    with pytest.raises(C.UsageError):
        C.parse_case(bad)


def test_parse_case_or_exit_code():
    with pytest.raises(SystemExit) as ei:
        C.parse_case_or_exit("qam64_bw100_L16_base_cordic_m3")
    assert ei.value.code == 2


def test_canonical_case_rejects():
    with pytest.raises(C.UsageError):
        C.canonical_case(2, 2)                 # neither L nor qp
    with pytest.raises(C.UsageError):
        C.canonical_case(2, 2, L=16, qp=1)     # both
    with pytest.raises(C.UsageError):
        C.canonical_case(2, 3, L=16)           # bw_sel 3 has no case label


def test_regression_cases():
    cases = C.REGRESSION_CASES
    assert len(cases) == 45
    assert len({c["case"] for c in cases}) == 45
    groups = {}
    for c in cases:
        groups.setdefault(c["group"], 0)
        groups[c["group"]] += 1
        C.parse_case(c["case"])  # all valid
    assert groups == {"a": 12, "b": 12, "c": 12, "d1": 3, "d2": 3, "d3": 3}
    a16 = [c for c in cases if c["group"] == "a" and "_L16_" in c["case"]]
    assert all(c["wrapper"] == "dsp_top_baseline" for c in a16) and len(a16) == 3


def test_read_profiles_and_hash_stable():
    prof = C.read_profiles()
    assert prof["BASE"]["iter"] == 15
    assert all(prof["BASE"][k] == 16 for k in C.PROFILE_KEYS)
    assert all(k in prof["OPT"] for k in C.OPT_KEYS)
    h1 = C.cfg_hash()
    h2 = C.cfg_hash()
    assert h1 == h2 and re.fullmatch(r"[0-9a-f]{40}", h1)
    assert prof["CFG_HASH"] == h1, "precision_config.sv must carry the current cfg_hash"
    # hash depends on the OPT dict
    other = dict(prof["OPT"])
    other["hbf1"] = 12
    assert C.cfg_hash(other) != h1


def test_gen_hash_deterministic():
    assert C.gen_hash({"a": 1, "b": [1, 2]}) == C.gen_hash({"b": [1, 2], "a": 1})
    assert C.gen_hash({"a": 1}) != C.gen_hash({"a": 2})


def test_write_opt_block_only_touches_generated_block():
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "precision_config.sv")
        C.write_opt_block({}, path=path)
        before = open(path).read()
        opt = C.write_opt_block({"hbf1": 12, "iter_h": 6}, path=path)
        assert opt["hbf1"] == 12 and opt["iter_h"] == 6 and opt["hbf2"] == 16
        after = open(path).read()
        prof = C.read_profiles(path)
        assert prof["OPT"]["hbf1"] == 12 and prof["OPT"]["iter_h"] == 6
        assert prof["CFG_HASH"] == C.cfg_hash(prof["OPT"])
        # Lines outside the generated block are unchanged
        def outside(txt):
            lines = txt.split("\n")
            b, e = lines.index(C.GEN_BEGIN), lines.index(C.GEN_END)
            return lines[:b] + lines[e + 1:]
        assert outside(before) == outside(after)
        with pytest.raises(ValueError):
            C.write_opt_block({"hbf1": 7}, path=path)
        with pytest.raises(ValueError):
            C.write_opt_block({"bogus": 1}, path=path)


def test_evm_floor_missing_file_message(monkeypatch):
    monkeypatch.setattr(C, "EVM_FLOOR_CSV", "/nonexistent/evm_floor.csv")
    C.reset_evm_floor_cache()
    with pytest.raises(FileNotFoundError, match="metrics --floor"):
        C.evm_floor(2, 16)
    C.reset_evm_floor_cache()
