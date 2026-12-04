# Experiment F: baseline vs proposed ladder (skeleton)

cfg_hash `53c2ac036aba4e9883d020326866d5ef3d6ebfed`. EVM/ACLR from the Python fixed-point model on qam64_bw100_L16 mode 3 (2048 symbols); nominal latencies are design 3.3 values; this is a pre-extraction skeleton, and FPGA fields are populated later from available Quartus reports.

| rung | wrapper | widths | hybrid_point | evm_pct | aclr_db | latency_out_valid_nominal_clk | alm | registers | dsp_blocks | m10k_blocks | fmax_mhz | dyn_power_mw | latency_measured_clk |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| reference | dsp_top_baseline | hbf1=16/hbf2=16/hbf3=16/cic_in=16/cordic=16/ang=16 | - | 0.2664 | -51.5142 | 55 | TBM | TBM | TBM | TBM | TBM | TBM | TBM |
| 0 | dsp_top_baseline_rt | hbf1=16/hbf2=16/hbf3=16/cic_in=16/cordic=16/ang=16 | - | 0.2664 | -51.5142 | 55 | TBM | TBM | TBM | TBM | TBM | TBM | TBM |
| 1 | dsp_top_exp_hybrid_6_8_rt | hbf1=16/hbf2=16/hbf3=16/cic_in=16/cordic=16/ang=16 | lut_addr_w=6/iter_h=8 | 0.2645 | -51.4806 | 52 | TBM | TBM | TBM | TBM | TBM | TBM | TBM |
| 2 | dsp_top_exp_opt_hybrid_rt | hbf1=11/hbf2=11/hbf3=11/cic_in=11/cordic=13/ang=14 | lut_addr_w=6/iter_h=8 | 0.2713 | -51.3010 | 52 | TBM | TBM | TBM | TBM | TBM | TBM | TBM |
| 3 | dsp_top_proposed | hbf1=11/hbf2=11/hbf3=11/cic_in=11/cordic=13/ang=14 | lut_addr_w=6/iter_h=8 | 0.2713 | -51.3010 | 52 | TBM | TBM | TBM | TBM | TBM | TBM | TBM |

Notes:
- dsp_top_baseline: paper-inspired fixed-L (FIXED_INTERP_SEL=2) reference; plain CORDIC ITER 15
- dsp_top_baseline_rt: ladder start: runtime-selectable chain, no contribution; delta to the reference = cost of the port-driven interp_sel
- dsp_top_exp_hybrid_6_8_rt: contribution 1 only: hybrid LUT-CORDIC at the Experiment C point, BASE widths
- dsp_top_exp_opt_hybrid_rt: contributions 1+2: hybrid + Experiment D precision profile
- dsp_top_proposed: contributions 1+2+3: selector in the loop (profile_source=derived); decisions at (qam64,bw100): qp0->L8; qp1->L16; qp2->L32; qp3->L32; EVM/ACLR shown at L=16 for like-for-like
