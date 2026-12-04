# run_all summary

Generated 2026-11-30 13:17:11 by `python -m python.verify.run_all --groups a,b,c,d1,d2,d3,unit -j 8 --vcd`; cfg_hash `53c2ac036aba4e9883d020326866d5ef3d6ebfed`; iverilog `Icarus Verilog version 13.0 (stable) (v13_0-dirty)`; wall 854.0 s.

**62 pass, 0 fail, 0 skipped** of 62 runs (45/45 top-level runs). Tier 1 = bit-exact (e_max 0 LSB on every field of every compared stage); Tier 2 = RTL vs float golden model within the derived bounds (directed sets: exact match only). Latency = first in_valid -> first out_valid (and -> first iq_valid for tb_dsp_top) in cycles from latency.txt; top_sel = {interp_sel_out}/{sel_fallback} sampled at the first out_valid (Q* cases carry the model's expectation).

| group | pass | total | not passing |
|---|---|---|---|
| a | 12 | 12 | 0 |
| b | 12 | 12 | 0 |
| c | 12 | 12 | 0 |
| d1 | 3 | 3 | 0 |
| d2 | 3 | 3 | 0 |
| d3 | 3 | 3 | 0 |
| unit | 17 | 17 | 0 |

| group | testbench / wrapper | case | stage(s) | Tier 1 e_max | Tier 2 | latency | top_sel | wall (s) | status | note |
|---|---|---|---|---|---|---|---|---|---|---|
| a | dsp_top_baseline_rt | qam64_bw20_L4_base_cordic | hbf1,hbf2,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=44 iq=7 | 0/0 | 180.4 | PASS |  |
| a | dsp_top_baseline_rt | qam64_bw20_L8_base_cordic | hbf1,hbf2,hbf3,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=47 iq=10 | 1/0 | 252.5 | PASS |  |
| a | dsp_top_baseline | qam64_bw20_L16_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 316.9 | PASS |  |
| a | dsp_top_baseline_rt | qam64_bw20_L32_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 3/0 | 388.8 | PASS |  |
| a | dsp_top_baseline_rt | qam64_bw50_L4_base_cordic | hbf1,hbf2,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=44 iq=7 | 0/0 | 84.5 | PASS |  |
| a | dsp_top_baseline_rt | qam64_bw50_L8_base_cordic | hbf1,hbf2,hbf3,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=47 iq=10 | 1/0 | 100.1 | PASS |  |
| a | dsp_top_baseline | qam64_bw50_L16_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 114.3 | PASS |  |
| a | dsp_top_baseline_rt | qam64_bw50_L32_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 3/0 | 164.6 | PASS |  |
| a | dsp_top_baseline_rt +VCD=data/rtl_output/qam64_bw100_L4_base_cordic/dsp_top_baseline_rt.vcd | qam64_bw100_L4_base_cordic | hbf1,hbf2,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=44 iq=7 | 0/0 | 106.8 | PASS |  |
| a | dsp_top_baseline_rt +VCD=data/rtl_output/qam64_bw100_L8_base_cordic/dsp_top_baseline_rt.vcd | qam64_bw100_L8_base_cordic | hbf1,hbf2,hbf3,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=47 iq=10 | 1/0 | 146.6 | PASS |  |
| a | dsp_top_baseline +VCD=data/rtl_output/qam64_bw100_L16_base_cordic/dsp_top_baseline.vcd | qam64_bw100_L16_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 213.0 | PASS |  |
| a | dsp_top_baseline_rt +VCD=data/rtl_output/qam64_bw100_L32_base_cordic/dsp_top_baseline_rt.vcd | qam64_bw100_L32_base_cordic | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 3/0 | 242.9 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw20_L4_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 187.7 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw20_L8_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 224.8 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw20_L16_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 268.5 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw20_L32_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 369.8 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw50_L4_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 74.6 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw50_L8_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 82.6 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw50_L16_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 100.6 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt | qam64_bw50_L32_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 124.8 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt +VCD=data/rtl_output/qam64_bw100_L4_opt_hybrid/dsp_top_exp_opt_hybrid_rt.vcd | qam64_bw100_L4_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 58.7 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt +VCD=data/rtl_output/qam64_bw100_L8_opt_hybrid/dsp_top_exp_opt_hybrid_rt.vcd | qam64_bw100_L8_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 81.4 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt +VCD=data/rtl_output/qam64_bw100_L16_opt_hybrid/dsp_top_exp_opt_hybrid_rt.vcd | qam64_bw100_L16_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 133.0 | PASS |  |
| b | dsp_top_exp_opt_hybrid_rt +VCD=data/rtl_output/qam64_bw100_L32_opt_hybrid/dsp_top_exp_opt_hybrid_rt.vcd | qam64_bw100_L32_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 231.9 | PASS |  |
| c | dsp_top_proposed | qam64_bw20_Q0_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 169.1 | PASS |  |
| c | dsp_top_proposed | qam64_bw20_Q1_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 189.5 | PASS |  |
| c | dsp_top_proposed | qam64_bw20_Q2_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 228.1 | PASS |  |
| c | dsp_top_proposed | qam64_bw20_Q3_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 340.4 | PASS |  |
| c | dsp_top_proposed | qam64_bw50_Q0_opt_hybrid | hbf1,hbf2,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=41 iq=7 | 0/0 | 70.6 | PASS |  |
| c | dsp_top_proposed | qam64_bw50_Q1_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 101.8 | PASS |  |
| c | dsp_top_proposed | qam64_bw50_Q2_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 121.2 | PASS |  |
| c | dsp_top_proposed | qam64_bw50_Q3_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 132.2 | PASS |  |
| c | dsp_top_proposed +VCD=data/rtl_output/qam64_bw100_Q0_opt_hybrid/dsp_top_proposed.vcd | qam64_bw100_Q0_opt_hybrid | hbf1,hbf2,hbf3,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=44 iq=10 | 1/0 | 94.7 | PASS |  |
| c | dsp_top_proposed +VCD=data/rtl_output/qam64_bw100_Q1_opt_hybrid/dsp_top_proposed.vcd | qam64_bw100_Q1_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 132.1 | PASS |  |
| c | dsp_top_proposed +VCD=data/rtl_output/qam64_bw100_Q2_opt_hybrid/dsp_top_proposed.vcd | qam64_bw100_Q2_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 177.2 | PASS |  |
| c | dsp_top_proposed +VCD=data/rtl_output/qam64_bw100_Q3_opt_hybrid/dsp_top_proposed.vcd | qam64_bw100_Q3_opt_hybrid | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 3/0 | 175.3 | PASS |  |
| d1 | dsp_top_baseline | qam64_bw100_L16_base_cordic_m0 | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 38.1 | PASS |  |
| d1 | dsp_top_baseline | qam64_bw100_L16_base_cordic_m1 | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 38.5 | PASS |  |
| d1 | dsp_top_baseline | qam64_bw100_L16_base_cordic_m2 | hbf1,hbf2,hbf3,cic_in,cic,interp,cordic,acos,scs,top,top_iq | 0 | pass | out=55 iq=18 | 2/0 | 44.6 | PASS |  |
| d2 | dsp_top_exp_opt_hybrid_rt | qam64_bw100_L16_opt_hybrid_m0 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 42.5 | PASS |  |
| d2 | dsp_top_exp_opt_hybrid_rt | qam64_bw100_L16_opt_hybrid_m1 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 42.8 | PASS |  |
| d2 | dsp_top_exp_opt_hybrid_rt | qam64_bw100_L16_opt_hybrid_m2 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 47.6 | PASS |  |
| d3 | dsp_top_proposed | qam64_bw100_Q1_opt_hybrid_m0 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 42.4 | PASS |  |
| d3 | dsp_top_proposed | qam64_bw100_Q1_opt_hybrid_m1 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 41.5 | PASS |  |
| d3 | dsp_top_proposed | qam64_bw100_Q1_opt_hybrid_m2 | hbf1,hbf2,hbf3,cic_in,cic,interp,hybrid,acos,scs,top,top_iq | 0 | pass | out=52 iq=18 | 2/0 | 47.4 | PASS |  |
| unit | tb_dsp_common | common | dsp_common_vectors | 0 | directed set: exact match only | - | - | 0.8 | PASS |  |
| unit | tb_hbf -P tb_hbf.STAGE=1 | qam64_bw100_L16_base_cordic | hbf1 | 0 | pass | 3 | 2/0 | 3.6 | PASS |  |
| unit | tb_hbf -P tb_hbf.STAGE=2 | qam64_bw100_L16_base_cordic | hbf2 | 0 | pass | 3 | 2/0 | 4.2 | PASS |  |
| unit | tb_hbf -P tb_hbf.STAGE=3 | qam64_bw100_L16_base_cordic | hbf3 | 0 | pass | 3 | 2/0 | 5.3 | PASS |  |
| unit | tb_cic | qam64_bw100_L16_base_cordic | cic | 0 | pass | 8 | 2/0 | 8.0 | PASS |  |
| unit | tb_cic | qam64_bw100_L32_base_cordic | cic | 0 | pass | 8 | 3/0 | 10.3 | PASS |  |
| unit | tb_cic -P tb_cic.W_IN=10 -P tb_cic.W_OUT=16 | cic_directed/w10_w16_r2 | cic | 0 | directed set: exact match only | - | - | 7.3 | PASS |  |
| unit | tb_interpolator | qam64_bw100_L4_base_cordic | interp | 0 | pass | 7 | 0/0 | 11.4 | PASS |  |
| unit | tb_interpolator | qam64_bw100_L8_base_cordic | interp | 0 | pass | 10 | 1/0 | 16.1 | PASS |  |
| unit | tb_interpolator | qam64_bw100_L16_base_cordic | interp | 0 | pass | 18 | 2/0 | 18.7 | PASS |  |
| unit | tb_interpolator | qam64_bw100_L32_base_cordic | interp | 0 | pass | 18 | 3/0 | 19.5 | PASS |  |
| unit | tb_cordic | qam64_bw100_L16_base_cordic | cordic | 0 | pass | 18 | 2/0 | 4.2 | PASS |  |
| unit | tb_acos | qam64_bw100_L16_base_cordic | acos | 0 | pass | 17 | 2/0 | 6.3 | PASS |  |
| unit | tb_hybrid_cordic -P tb_hybrid_cordic.USE_OPT=1 | qam64_bw100_L16_opt_hybrid | hybrid | 0 | pass | 15 | 2/0 | 6.8 | PASS |  |
| unit | tb_scs -DSCS_VARIANT=scs_baseline | qam64_bw100_L16_base_cordic | scs | 0 | pass | 37 | 2/0 | 10.3 | PASS |  |
| unit | tb_scs -DSCS_VARIANT=scs_optimized | qam64_bw100_L16_opt_hybrid | scs | 0 | pass | 34 | 2/0 | 11.1 | PASS |  |
| unit | tb_interpolation_selector | selector | decisions | 0 | directed set: exact match only | - | - | 0.5 | PASS |  |
