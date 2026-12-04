# Equations

Every formula the design and the code rely on, in the order of the design document, each with a
one-sentence explanation of what it does and where it is used. Notation: W is a signal word length,
ANG_W an angle word length, L the interpolation factor, R the CIC rate change, N the CIC order (3).
Numerical values quoted here are measured values from `results/tables/` (or design constants); FPGA
figures are `TBM`.

## 1. Test signal (design 2.1)

$$
B = (1+\alpha)\,R_{sym} = \frac{(1+\alpha)\, f_{in}}{SPS_{in}},\qquad \alpha = 0.22
$$

The occupied two-sided bandwidth of the RRC-shaped M-QAM signal relative to the input sample rate; with
SPS_in = 10 / 4 / 2 it gives B/f_in = 0.122 / 0.305 / 0.610 for the 20 / 50 / 100 MHz classes.

$$
N_{in} = N_{SYM}\cdot SPS_{in},\qquad N_{out} = N_{in}\cdot L
$$

The number of input and output samples of a case (N_SYM = 2048 shipped, 512 for sweeps).

## 2. Fixed-point formats (design 2.2)

$$
x_{Q1.(W-1)} = \mathrm{round}\!\left(x \cdot 2^{W-1}\right),\qquad
\phi_{BAM} = \mathrm{round}\!\left(\frac{\phi}{2\pi} \cdot 2^{ANG\_W}\right) \bmod 2^{ANG\_W}
$$

Signals are two's-complement fractions in [−1, 1) and angles are unsigned integers where one full turn
is 2^ANG_W, so angle wrap-around is free modular arithmetic.

$$
A_7 = \min\!\big(127,\ \mathrm{rnd\_shr}(A_{int},\ W-8)\big)
$$

The 7-bit amplitude output; the shift count is zero at W = 8 and the clamp fires only when rounding
pushes the value to 128.

## 3. CIC width and normalization (design 2.3)

$$
B_{max} = B_{in} + N \log_2(R M) = 16 + 3 \log_2 4 = 22\ \text{bits}
$$

Hogenauer's register-growth bound for the widest CIC register with differential delay M = 1; the design
uses `CIC_W = CIC_IN_W + 6` (22 at BASE, 17 at OPT), two bits above the tighter interpolator-specific
bound.

$$
G_{CIC}(R) = \frac{(RM)^N}{R} = R^{N-1} = \begin{cases} 4 & R = 2 \\ 16 & R = 4\end{cases}
$$

The DC gain of a zero-stuffing CIC interpolator is an exact power of two, so normalization is a shift.

$$
s(R) = (N-1)\log_2 R \;-\; (W_{OUT} - W_{IN}),\qquad
dout = \begin{cases}
\mathrm{sat\_s}_{W_{OUT}}\!\big(\mathrm{rnd\_shr}(acc,\ s)\big) & s \ge 0\\[4pt]
\mathrm{sat\_s}_{W_{OUT}}\!\big(acc \ll (-s)\big) & s < 0
\end{cases}
$$

The single two-direction constant shift that folds the gain normalization and the width change
W_IN → W_OUT into one operation with at most one rounding; s = 2 / 4 at BASE (R 2 / 4) and 0 / 2 at OPT
(11 → 13 bits), and s = −4 in the directed test (10 → 16 bits, R 2).

## 4. Rounding and saturation contract (design 2.4)

$$
\mathrm{rnd\_shr}(x, s) = \left\lfloor \frac{x + 2^{s-1}}{2^{s}} \right\rfloor \ (s \ge 1),\qquad \mathrm{rnd\_shr}(x, 0) = x
$$

Round-half-up right shift, the one rounding rule of the whole design; a negative count is a usage error
in both Python (`ValueError`) and RTL (`$fatal`).

$$
\mathrm{sat\_s}_W(v) = \min\!\left(2^{W-1}-1,\ \max\!\left(-2^{W-1},\ v\right)\right),\qquad
\mathrm{sat\_u}(v, N) = \min\!\left(2^{N}-1,\ \max\!\left(0,\ v\right)\right)
$$

Signed saturation to a W-bit range and unsigned saturation to an N-bit *ceiling* (used as
`sat_u(·, W−1)` for the magnitude and `sat_u(·, ANG_W−2)` for θ).

$$
\mathrm{resize\_q}(x, W_{in}, W_{out}) = \begin{cases} x \ll (W_{out} - W_{in}) & W_{out} \ge W_{in}\\ \mathrm{sat\_s}_{W_{out}}\!\left(\mathrm{rnd\_shr}(x,\ W_{in} - W_{out})\right) & W_{out} < W_{in}\end{cases}
$$

Width conversion between Q1.(W−1) formats: exact left shift when widening, one rounding plus saturation
when narrowing.

$$
d = \begin{cases} -1 & y \ge 0 \\ +1 & y < 0 \end{cases}
$$

The CORDIC direction rule shared by both languages (RTL tests the sign bit, Python uses
`np.where(y >= 0, -1, 1)`, never `np.sign`), so the y = 0 case rotates like a positive value.

## 5. Half-band filter design (design 4.2)

$$
y[2n] = \sum_{j=0}^{2K-1} h[2j]\, x[n-j],\qquad y[2n+1] = x[n-(K-1)]
$$

The polyphase form of an N = 4K − 1 tap half-band interpolator after scaling by 2: the even output phase
is a K-multiplier FIR over the non-zero taps, the odd phase a pure delay (centre tap exactly 1).

$$
f_p(k) = \frac{B / f_{in}}{2^{\,k+1}},\qquad f_s(k) = \tfrac{1}{2} - f_p(k),\qquad
h = \mathrm{remez}\big(N_k,\ [0,\ f_p(k),\ f_s(k),\ 0.5],\ [1,\ 0],\ fs = 1.0\big)
$$

Band edges in cycles/sample at stage k's output rate for the widest class B/f_in = 0.61 (the one design
point used for every class): f_p = 0.1525 / 0.07625 / 0.038125 for HBF1/2/3 (19 / 11 / 7 taps), giving
measured quantized stopbands of 62.34 / 76.98 / 74.45 dB.

$$
A \approx 8 + 2.285\,\Delta\omega\, N
$$

The Kaiser estimate of the achievable stopband attenuation for a transition width Δω and N taps, used
only to sanity-check the tap counts (≈ 61 / 63 / 50 dB).

## 6. HBF RTL arithmetic (design 4.3)

$$
y_{even} = \mathrm{sat\_s}_{W_{OUT}}\!\Big(\mathrm{rnd\_shr}\Big(\sum_{j} h[2j]\,(x[n-j] + x[n-(2K-1-j)]),\ (COEF\_W-1) + (W_{IN}-1) - (W_{OUT}-1)\Big)\Big)
$$

The even phase: symmetric pre-adds, K constant multiplications (Q1.15 coefficients), a full-width sum
and exactly one rounding/saturation to the output width.

$$
y_{odd} = \mathrm{resize\_q}\big(x[n-(K-1)],\ W_{IN},\ W_{OUT}\big)
$$

The odd phase: the delayed input converted to the output width (a pure shift at BASE, one rounding when
the sweep narrows the stage).

## 7. CIC RTL (design 4.4)

$$
H(z) = \left[\frac{1 - z^{-R}}{1 - z^{-1}}\right]^N
\quad\Longrightarrow\quad
\text{combs } (1-z^{-1})^N \text{ at } f,\ \ \uparrow R,\ \ \text{integrators } \frac{1}{(1-z^{-1})^N} \text{ at } Rf
$$

The third-order CIC interpolator realized as three combs at the low rate, zero-stuffing by R and three
wrap-around integrators at the high rate (DC gain R^(N−1), group delay 3(R − 1)/2 output samples).

$$
\text{integrator}:\ s[m] = \Big(\big(s[m-1] + u[m] + 2^{CIC\_W-1}\big) \bmod 2^{CIC\_W}\Big) - 2^{CIC\_W-1}
$$

Modular accumulation in CIC_W bits; wrap-around is harmless because the output bound fits the register
(the standard CIC argument), and Python mirrors it with `cumsum` plus a modular sign restore.

## 8. Baseline vectoring CORDIC (design 5.1)

$$
x_{i+1} = x_i - d_i\, y_i\, 2^{-i},\qquad
y_{i+1} = y_i + d_i\, x_i\, 2^{-i},\qquad
z_{i+1} = z_i - d_i\, \alpha_i(ANG\_W),\qquad i = 0..ITER-1
$$

One micro-rotation in vectoring mode: drive y to zero while accumulating the rotation angle in z (shifts
are arithmetic on W+2-bit Q3.(W−1) registers after a quadrant fold by π when x < 0).

$$
\alpha^{(16)}_i = \mathrm{round}\!\left(\frac{\arctan 2^{-i}}{2\pi}\, 2^{16}\right),\qquad
\alpha_i(ANG\_W) = \mathrm{rnd\_shr}\!\left(\alpha^{(16)}_i,\ 16 - ANG\_W\right)
$$

Width-independent angle constants: one 16-bit table (8192, 4836, 2555, 1297, 651, 326, 163, 81, 41, 20,
10, 5, 3, 1, 1, 0, …; Σ_{i<15} = 18182) narrowed by the common rounding rule, so Python and RTL see
identical constants for every ANG_W in 8..16.

$$
K = \prod_{i=0}^{ITER-1}\sqrt{1+2^{-2i}} \approx 1.646760,\qquad
K^{-1}_{Q1.15} = \mathrm{round}(0.607253 \cdot 2^{15}) = 19898,\qquad
A = \mathrm{sat\_u}\!\big(\mathrm{rnd\_shr}(x_{ITER} \cdot K^{-1}_{Q1.15},\ 15),\ W-1\big)
$$

The CORDIC gain and its Q1.15 reciprocal, applied once at the end to recover the magnitude
A ≤ 2^(W−1) − 1.

$$
\phi = (\varphi_0 + z_{ITER}) \bmod 2^{ANG\_W},\qquad
\phi(0, 0) = \sum_{i=0}^{ITER-1}\alpha_i(ANG\_W) = 18\,182 \text{ at } ANG\_W = 16
$$

The output phase including the quadrant-fold offset; the zero vector is a don't-care (magnitude 0) that
both languages reproduce bit-exactly.

$$
\left|\hat\phi - \phi\right| \;\le\; 2^{-(ITER-1)} + c \cdot ITER \cdot \frac{2^{-(W-1)}}{|v|},\quad c = 2
$$

The accepted angle-error bound of the *integer* CORDIC on |v| ≥ 0.25 (positional truncation adds a
1/|v| term to the algorithmic 2^−(ITER−1)); measured maximum at ITER 15: 4.78e-4 rad = 5.0 BAM16 LSB,
0 violations on 20 000 vectors.

## 9. acos by double-iteration CORDIC (design 5.2)

$$
\begin{aligned}
x_0 &= 1,\ y_0 = 0,\ z_0 = 0,\ t_0 = t,\qquad d_s = \begin{cases} +1 & x_s \ge t_s \\ -1 & x_s < t_s \end{cases}\\
(x, y) &\leftarrow (x - d_s y 2^{-i_s},\ y + d_s x 2^{-i_s}) \quad\text{applied twice, } i_s = \mathrm{ACOS\_SCHED}[s]\\
z_{s+1} &= z_s + 2\, d_s\, \alpha_{i_s}(ANG\_W),\qquad t_{s+1} = t_s + t_s 2^{-2 i_s}
\end{aligned}
\qquad\Longrightarrow\qquad z_{S} \approx \arccos t
$$

Mazenc–Merrheim–Muller: rotate the unit vector until its x component equals the target t, applying each
micro-rotation twice so the norm growth (1 + 2^−2i) can be applied to t exactly with one shift-add.

$$
\mathrm{ACOS\_SCHED} = [0,0,1,1,2,2,3,4,5,6,7,8,9,10,11],\qquad S = 15
$$

The generated schedule with repeated early indices that repairs convergence near t = 1 (the plain
schedule 0..14 fails with a 0.44 rad error; the default's measured maximum is 1.408e-3 rad at (16,16)).

$$
\max_{t} \left| \theta(t) - \arccos t \right| \le \frac{\pi}{128}\ \text{rad}
\quad\land\quad
\min_{s, t} z_s(t) \ge -2^{ANG\_W-2}
$$

The blocking acceptance gate, evaluated exhaustively over all 2^(W−1) + 1 values of t for every (W,
ANG_W) in 8..16² and stored as `ACOS_GATE_OK`.

$$
G_{sched} = \prod_{s} \left(1 + 2^{-2 i_s}\right) = 7.2033,\qquad
ACOS\_INT\_BITS = \left\lceil \log_2 G_{sched} \right\rceil = 3,\qquad
\theta_{out} = \mathrm{sat\_u}(z_S,\ ANG\_W - 2)
$$

The norm growth of the default schedule fixes the three integer bits of the acos datapath; the output
clamp keeps θ in [0, π/2).

### acos gate map (`results/tables/acos_gate.csv`, decision D4)

Rows W (CORDIC width), columns ANG_W; 1 = the default schedule passes the π/128 gate in integer
arithmetic. Pass count 36/81. The map fails for W ∈ {8, 9, 11} at every ANG_W and for ANG_W ≤ 10 at
every W; `precision_sweep.py` refuses these pairs, which is why the sweep's `cordic` axis skipped 11, 9
and 8 and the `ang` axis skipped 10, 9 and 8.

| W \ ANG_W | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 |
|---|---|---|---|---|---|---|---|---|---|
| 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 9 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 10 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 11 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 12 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 13 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 14 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 15 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |
| 16 | 0 | 0 | 0 | 1 | 1 | 1 | 1 | 1 | 1 |

## 10. Outphasing and multilevel outphasing (design 5.3)

$$
k = \left\lfloor \frac{A_{int}\, N_{LEVELS} + 2^{W-1} - 1}{2^{W-1}} \right\rfloor,\qquad
t_k = \min\!\left(2^{W-1},\ \mathrm{rnd\_shr}\!\left(A_{int} \cdot RCP[k],\ W-1\right)\right)
$$

Level selection: k = ceil(A·N) (N unconditionally in mode 2) and the acos argument t = A·N/k computed
with an integer reciprocal instead of a divider.

$$
RCP[k] = \left\lfloor \frac{N_{LEVELS}\cdot 2^{W} + k}{2k} \right\rfloor = \mathrm{round}\!\left(\frac{N_{LEVELS}\, 2^{W-1}}{k}\right)
$$

The integer reciprocal table, a legal constant expression for any (W, N) in both languages
(RCP[1] = 131072 at W 16, N 4).

$$
\phi_1 = \phi + \theta,\quad \phi_2 = \phi - \theta \pmod{2^{ANG\_W}},\qquad
\phi^{(7)} = \left\lfloor \frac{\phi + 2^{ANG\_W-8}}{2^{ANG\_W-7}} \right\rfloor \bmod 128
$$

The two outphasing branch angles and the common 7-bit BAM rounding of every angle output.

$$
\frac{A_k}{2}\left(e^{j\phi_1} + e^{j\phi_2}\right) = A_k \cos\theta\, e^{j\phi} = A\, e^{j\phi},\qquad A_k = \frac{k}{N_{LEVELS}}
$$

The reconstruction identity: two constant-amplitude phasors at ±θ around φ sum to the original vector
exactly, so the SCS adds no L-dependent distortion of its own.

## 11. Hybrid LUT-CORDIC (design 5.5)

$$
B_X = \left\lfloor \frac{LUT\_ADDR\_W - 1}{2} \right\rfloor,\qquad B_Y = LUT\_ADDR\_W - B_X
$$

The address split between the x and y top bits after normalization; y gets the extra bit because the
residual angle is more sensitive to y (verified equal to the brute-force best split for sizes 6..10).

$$
\phi_c(a_x, a_y) = \arctan\frac{(a_y + 0.5)\, 2^{W-B_Y}}{2^{W-1} + (a_x + 0.5)\, 2^{W-1-B_X}}
$$

The coarse angle stored for a LUT cell: the angle at the cell centre of the normalized octant (x MSB = 1,
0 ≤ y ≤ x).

$$
x' = \mathrm{rnd\_shr}(x_n \cos\phi_c + y_n \sin\phi_c,\ 15),\qquad
y' = \mathrm{rnd\_shr}(y_n \cos\phi_c - x_n \sin\phi_c,\ 15)
$$

The pre-rotation by −φ_c with the Q1.15 cos/sin from the same LUT entry, leaving a residual angle
|atan(y'/x')| ≤ Δ_max.

$$
\Delta_{max} = \max_{cells}\ \max_{(x,y)\in \text{cell corners}} \left|\arctan\frac{y}{x} - \phi_c\right|,\qquad
I_0 = \max\left\{ i_0 \ge 1 : \sum_{i=i_0}^{i_0+ITER_H-1} \arctan 2^{-i} + \arctan 2^{-(i_0+ITER_H-1)} \ \ge\ \Delta_{max} \right\}
$$

The largest residual any cell can leave and the latest CORDIC start index whose range (standard
condition Σα + α_last ≥ Δ_max) still covers it; measured Δ_max = 0.0949 / 0.0730 / 0.0490 / 0.0371 /
0.0249 rad and I0 = 4 / 4 / 5 / 5 / 6 for LUT_ADDR_W 6..10, with a ≥ 20 % coverage margin asserted for
every W in 8..16.

$$
I_0 + ITER_H \;\le\; ANG\_W - 1
$$

The useful-iteration cap: α_i(ANG_W) = 0 for i ≥ ANG_W − 1, so later micro-rotations would only add
truncation error; at ANG_W 16 and I0 4 this allows ITER_H ≤ 11, and it is why the OPT ANG_W could not go
below 13.

$$
K_H = \prod_{i=I_0}^{I_0+ITER_H-1}\sqrt{1 + 2^{-2i}},\qquad
A = \mathrm{sat\_u}\!\big(\mathrm{rnd\_shr}(\mathrm{rnd\_shr}(x_{end}\, K_H^{-1}{}_{Q1.15},\ 15),\ lz),\ W-1\big)
$$

The reduced gain of the residual CORDIC (K_H ≤ 1.0026 for I0 ≥ 4, KINV_H = 32683 at the OPT point) and
the magnitude recovery that also undoes the normalization shift lz.

$$
\phi_{oct} = \phi_c + z_{end},\qquad
\phi = \pm\big(\ \pi\cdot s_x \pm (\tfrac{\pi}{2}\cdot s_w \pm \phi_{oct})\ \big) \bmod 2^{ANG\_W}
$$

Unfolding the octant: add the coarse angle back, then undo the swap, the x sign and the y sign.

## 12. Precision acceptance rule (design 6.3)

$$
\mathrm{accept}(w) \iff \forall c \in \mathrm{SWEEP\_SET}:\ 
\begin{cases}
EVM_{opt}(c) \le EVM_{base}(c)\,(1 + m_{evm}) \\
ACLR_{opt}(c) \le ACLR_{base}(c) + m_{aclr} \\
EVM_{opt}(c) \le EVM^{guard}[1] \ \land\ ACLR_{opt}(c) \le ACLR^{guard}[1]
\end{cases}
\qquad m_{evm} = 0.05,\ m_{aclr} = 0.5\ \text{dB}
$$

A candidate width is accepted when, on every one of the six SWEEP_SET cases ({64-, 256-QAM} × three
bandwidth classes, L 16, mode 3), its EVM is at most 5 % worse and its ACLR at most 0.5 dB worse than the
BASE profile at the same hybrid point, and both stay inside the profile-1 guard; the selected width is
the minimum accepted one (measured: 11/11/11/11/13/14).

## 13. Interpolation table, targets and selector (design 7.1, 7.2)

$$
evm\_x100 = \mathrm{round}(100\cdot EVM_\%),\qquad aclr\_x10 = \mathrm{round}(10\cdot ACLR_{dB})
$$

The integer ROM entries compared by both the Python selector and the RTL (no float comparison exists
anywhere).

$$
EVM^{tgt}_{p} = \min\!\Big(EVM^{guard}_{p},\ \sqrt{E(L_p)\,E(2L_p)}\Big),\qquad
ACLR^{tgt}_{p} = \min\!\Big(ACLR^{guard}_{p},\ \tfrac{1}{2}\big(A(L_p) + A(2L_p)\big)\Big),\qquad
(L_0, L_1, L_2) = (4, 8, 16)
$$

Derived quality-profile targets: the geometric midpoint of the measured EVM (arithmetic midpoint in dB
for ACLR) between adjacent L values at the reference configuration (64-QAM, 100 MHz class), capped by
the guards; measured 0.3891 / 0.2960 / 0.2451 % and −46.80 / −49.73 / −52.18 dB → integers 39 / 30 / 25
and −468 / −497 / −522.

$$
ok_l = \big(EVM_{x100}[m,b,l] \le EVM^{tgt}_{x100}[p]\big) \land \big(ACLR_{x10}[m,b,l] \le ACLR^{tgt}_{x10}[p]\big),\qquad
interp\_sel = \min\{l : ok_l\}
$$

The selection rule for profiles 0–2 (ACLR is negative, so "better" is "≤"; the RTL compares the slices as
`$signed`); no satisfying l → interp_sel = 3 with `sel_fallback = 1`; profile 3 → 3 unconditionally.

$$
\mathcal{D} = \{\, \mathrm{select}(m, b, p) : m \in 0..3,\ b \in 0..2,\ p \in 0..2 \,\},\ |\mathcal{D}| \ge 2;\qquad
\mathcal{R} = \{\, \mathrm{select}(2, 2, p) : p \in 0..2 \,\},\ |\mathcal{R}| \ge 2
$$

The degenerate-selector gate over the 36 profile-0..2 decisions and the three profiles at the reference
configuration (measured |𝒟| = 4 values {0,1,2,3}, |ℛ| = 3 values {1,2,3}).

## 14. Metrics (design 9.1–9.3)

$$
\hat{x}[m] = \begin{cases}
I[m] + jQ[m] & \text{Cartesian}\\
\dfrac{A_7[m]}{128}\, e^{j 2\pi \phi_7[m]/128} & \text{polar}\\
\dfrac{k[m]}{2 N_{LEVELS}}\left(e^{j 2\pi \phi_{1,7}[m]/128} + e^{j 2\pi \phi_{2,7}[m]/128}\right) & \text{(multilevel) outphasing}
\end{cases}
$$

Reconstruction of the complex output from the quantized SCS fields, using the identity of section 10.

$$
EVM_{\%} = 100\sqrt{\frac{\sum_k |g\,\hat{s}_k - s_k|^2}{\sum_k |s_k|^2}},\qquad g = \frac{\sum_k \hat{s}_k^{*} s_k}{\sum_k |\hat{s}_k|^2}
$$

Error vector magnitude after a receive matched filter, symbol sampling and one complex least-squares gain
(first and last 64 symbols excluded).

$$
D_{chain} = \underbrace{\tfrac{SPAN}{2}\, SPS_{in}\, L}_{D_{tx}} \;+\; \underbrace{\sum_{k\ \text{active}} \frac{N_k - 1}{2}\cdot\frac{L}{2^{k}}}_{D_{hbf}} \;+\; \underbrace{\begin{cases}\tfrac{3(R-1)}{2} & L \ge 16 \\ 0 & L \le 8\end{cases}}_{D_{cic}},
\qquad D_{int} = \lfloor D_{chain} \rfloor,\quad D_{frac} = D_{chain} - D_{int} \in \{0,\ \tfrac12\}
$$

The exact rational group delay of the chain in output samples (279 / 561 / 1123.5 / 2248.5 at bw100 for
L 4 / 8 / 16 / 32); the CIC makes it half-integer for L ≥ 16.

$$
h_{rx}[n] = rrc\!\left(\frac{n - N_c - D_{frac}}{SPS_{out}}\right),\qquad
m_k = D_{int} + N_c + 2D_{frac} + \delta + k\, SPS_{out},\qquad \delta \in \{-2,\dots,2\}
$$

The half-sample-shifted matched filter that absorbs D_frac so the symbol instants fall on integer
indices, and the ±2 integer search that guards against an off-by-one (δ = 0 measured on every case;
ignoring D_frac would cost 2.31 % EVM at bw100/L16).

$$
\delta^\star = \arg\max_\delta \frac{\left|\sum_k \hat{s}_k^{*}(\delta)\, s_k\right|^2}{\sum_k |\hat{s}_k(\delta)|^2}
$$

The normalized-correlation criterion of the δ search (amended from the raw correlation, which was
measured to pick δ = +1 on a float chain at SPS_out = 320).

$$
n_{perseg} = M \cdot SPS_{out},\qquad M = \min\!\left(256,\ 2^{\lfloor \log_2 (n_{sym}/8) \rfloor}\right)
$$

The Welch segment length of the ACLR estimator (amended from the design's `min(4096, 2^floor(log2(N/8)))`
so the frequency grid is 1/M symbol rates for every oversampling ratio; estimator floor ≈ −65 dB at
n_sym 2048).

$$
ACLR_{dB} = 10 \log_{10}\frac{\max\!\left(P_{adj,+},\ P_{adj,-}\right)}{P_{ch}},\qquad P = \int_{band} S_{\hat{x}}(f)\, df,\qquad
\text{channel } [-\tfrac{B}{2}, \tfrac{B}{2}],\ \text{adjacent } \pm[\tfrac{B}{2}, \tfrac{3B}{2}]
$$

Adjacent-channel leakage ratio from the Welch PSD; the worse adjacent channel is reported and a guard
requires 1.5 B inside the Nyquist band.

## 15. Verification bounds (design 10.3)

$$
e[n] = RTL[n] - FXP[n],\qquad RMSE = \sqrt{\tfrac{1}{N}\sum_n e[n]^2},\qquad e_{max} = \max_n |e[n]|
$$

Per-field comparison of RTL and fixed-point golden words (angles differenced modulo 2^ANG_W); Tier 1
requires e_max = 0, Tier 2 requires RMSE(RTL vs float) ≤ 1.05·RMSE_fxp, EVM_RTL ≤ EVM_fxp + 0.05 % and
ACLR_RTL ≤ ACLR_fxp + 0.2 dB.

$$
\mathrm{cfg\_hash} = \mathrm{sha1}\big(\text{JSON}(\text{OPT dict} \,\|\, \text{hybrid point} \,\|\, \text{ACOS\_SCHED} \,\|\, \text{HBF taps} \,\|\, N_{SYM}^{sweep} \,\|\, \text{seed})\big)
$$

The configuration hash embedded in the generated packages and tables so a stale table is refused rather
than silently compared.
