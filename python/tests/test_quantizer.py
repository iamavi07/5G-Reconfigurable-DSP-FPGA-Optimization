"""Directed vectors for the fixed-point primitives (design 9.4, 2.4, 5.1, 5.3)."""
import math

import numpy as np
import pytest

from python import config as C
from python.fixed_point import quantizer as Q
from python.scs.scs_model import level_select, level_select_scalar


def test_rnd_shr_directed():
    assert Q.rnd_shr(5, 0) == 5
    assert Q.rnd_shr(5, 1) == 3      # 2.5 -> 3 (half up)
    assert Q.rnd_shr(-5, 1) == -2    # -2.5 -> -2 (half up)
    assert Q.rnd_shr(7, 2) == 2      # 1.75 -> 2
    assert Q.rnd_shr(-7, 2) == -2    # -1.75 -> -2
    assert Q.rnd_shr(-8, 3) == -1
    assert list(Q.rnd_shr(np.array([1, 2, 3, -1, -2, -3]), 1)) == [1, 1, 2, 0, -1, -1]
    with pytest.raises(ValueError):
        Q.rnd_shr(1, -1)


def test_rounding_modes():
    x = np.array([5, -5, 7, -7, 6, -6, 2, -2])
    assert list(Q.trunc_shr(x, 2)) == [1, -2, 1, -2, 1, -2, 0, -1]
    assert list(Q.conv_shr(x, 2)) == [1, -1, 2, -2, 2, -2, 0, 0]     # ties to even: 1.5->2, -1.5->-2, 0.5->0
    q = Q.Quantizer("convergent", "wrap")
    assert list(q.rnd_shr(x, 2)) == list(Q.conv_shr(x, 2))
    assert int(q.sat_s(130, 8)) == -126
    with pytest.raises(ValueError):
        Q.Quantizer("floor")


def test_sat_s_sat_u():
    assert int(Q.sat_s(32768, 16)) == 32767 and int(Q.sat_s(-32769, 16)) == -32768
    assert int(Q.sat_s(100, 16)) == 100
    for N in (7, 15):
        assert int(Q.sat_u(1 << N, N)) == (1 << N) - 1
        assert int(Q.sat_u(-1, N)) == 0
        assert int(Q.sat_u((1 << N) - 1, N)) == (1 << N) - 1
    assert Q.count_sat_s(np.array([32768, 0, -40000]), 16) == 2
    assert int(Q.wrap_s(32768, 16)) == -32768 and int(Q.wrap_s(-32769, 16)) == 32767


def test_resize_q_corners():
    assert int(Q.resize_q(1, 8, 16)) == 256
    assert int(Q.resize_q(-128, 8, 16)) == -32768
    assert int(Q.resize_q(32767, 16, 8)) == 127          # rnd_shr -> 128, saturated
    assert int(Q.resize_q(-32768, 16, 8)) == -128
    assert int(Q.resize_q(127, 16, 8)) == 0 and int(Q.resize_q(128, 16, 8)) == 1
    assert int(Q.resize_q(-128, 16, 8)) == 0 and int(Q.resize_q(-129, 16, 8)) == -1 and int(Q.resize_q(-384, 16, 8)) == -1
    y, n = Q.resize_q_count(np.array([32767, 0, 100]), 16, 8)
    assert n == 1 and list(y) == [127, 0, 0]


def test_to_q_to_bam_clz_dir():
    assert int(Q.to_q(0.5, 16)) == 16384 and int(Q.to_q(1.0, 16)) == 32767 and int(Q.to_q(-1.0, 16)) == -32768
    assert int(Q.to_bam(math.pi, 16)) == 32768 and int(Q.to_bam(2 * math.pi, 16)) == 0
    assert int(Q.to_bam(-math.pi / 2, 16)) == 49152
    assert list(Q.clz(np.array([0, 1, 2, 3, 32768, 65535]), 16)) == [16, 15, 14, 14, 0, 0]
    assert list(Q.cordic_dir(np.array([-1, 0, 1]))) == [1, -1, -1]
    assert list(Q.bam_diff(np.array([0, 65535, 1]), np.array([65535, 0, 32769]), 16)) == [1, -1, -32768]


def test_alpha_table_and_narrowing():
    assert list(Q.ALPHA16[:16]) == [8192, 4836, 2555, 1297, 651, 326, 163, 81, 41, 20, 10, 5, 3, 1, 1, 0]
    assert int(np.sum(Q.ALPHA16[:15])) == 18182
    for aw in range(8, 17):
        a = [int(Q.alpha(i, aw)) for i in range(aw)]
        assert all(v >= 1 for v in a[: aw - 1]), (aw, a)
        if aw == 15:
            assert a[aw - 1] == 1
        else:
            assert a[aw - 1] == 0, (aw, a)
        assert int(Q.alpha(0, aw)) == 1 << (aw - 3)
    assert int(Q.alpha(3, 12)) == int(Q.rnd_shr(1297, 4))
    with pytest.raises(ValueError):
        Q.alpha(0, 7)


@pytest.mark.parametrize("W", [8, 12, 16])
@pytest.mark.parametrize("N", [2, 4, 8])
def test_rcp_and_level_select_corner(W, N):
    for k in range(1, N + 1):
        assert Q.rcp(k, W, N) == int(round(N * (1 << (W - 1)) / k))
    assert Q.rcp(N, W, N) == 1 << (W - 1)
    A = (1 << (W - 1)) - 1
    k, t = level_select_scalar(A, W, N, False)
    assert (k, t) == (N, (1 << (W - 1)) - 1)
    kv, tv, nsat = level_select(np.array([A, 0, 1]), W, N, False)
    assert list(kv) == [N, 0, 1] and int(tv[0]) == (1 << (W - 1)) - 1 and int(tv[1]) == 1 << (W - 1)
    assert int(tv[2]) == min(1 << (W - 1), int(Q.rnd_shr(1 * Q.rcp(1, W, N), W - 1)))
    kf, tf, _ = level_select(np.array([0]), W, N, True)
    assert int(kf[0]) == N and int(tf[0]) == 0
    with pytest.raises(ValueError):
        Q.rcp(0, W, N)


def test_kinv():
    assert Q.kinv_q15(0, 15) == 19898
    assert Q.kinv_q15(5, 8) == 32747


def test_directed_vector_pack_roundtrip():
    vecs = Q.directed_vectors()
    assert len(vecs) > 300
    for t in vecs:
        w = Q.pack_vector(*t)
        assert 0 <= w < (1 << Q.VEC_WORD_BITS)
        op, a, b, c, e = Q.unpack_vector(w)
        assert op == t[0]
        assert (a, b, c, e) == tuple(((int(v) + 2**31) % 2**32) - 2**31 for v in t[1:])   # 32-bit two's complement
    muls = [t for t in vecs if t[0] == Q.OP_MUL]
    assert any(a < 0 and b < 0 for _, a, b, _, _ in muls)
    assert all(e == a * b for _, a, b, _, e in muls)
