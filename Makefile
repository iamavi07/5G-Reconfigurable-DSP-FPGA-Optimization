# Makefile -- 5G Reconfigurable DSP Transmitter FPGA Optimization (run from the project root)
#
#   make venv           create .venv (if missing) and install python/requirements.txt
#   make python-model   gen_all (all generated packages / tables) + pytest
#   make experiments    run_all_experiments (A-F Python side, golden export is separate)
#   make goldens        export all 45 golden sets + directed sets (fixed_point_model --all-cases ...)
#   make sim-<module>   one unit testbench on its default case (sim-dsp_common, sim-hbf, sim-cic,
#                       sim-interpolator, sim-cordic, sim-acos, sim-hybrid_cordic, sim-scs,
#                       sim-selector) + compare_rtl
#   make sim-dsp_top    tb_dsp_top on WRAPPER=dsp_top_baseline TOP_CASE=qam64_bw100_L16_base_cordic
#   make sim-all        every sim-<module> target (+ sim-dsp_top)
#   make elab-wrappers  run_all.py --elab-wrappers (every wrapper + demo top, iverilog -Wall, zero warnings)
#   make verify         full RTL regression (python/verify/run_all.py: 45 top-level runs + unit group), then
#                       results_summary.py so docs/results_summary.md section 9 copies the summary it just wrote
#                       (check-docs traces those numbers to results/reports/run_all_summary.md)
#   make verify-quick   run_all.py --groups a,d1,unit (summary to results/reports/run_all/verify_quick_summary.md so the
#                       committed full-regression summary results/reports/run_all_summary.md is only rewritten by `make verify`)
#   make verify-vcd     run_all.py --vcd --groups a,b,c (the 12 Power Analyzer traces, large files)
#   make verify-grid    run_all.py --hybrid-grid --groups unit (36 legal hybrid points)
#   make fpga-tables    quartus/extract_reports.py (--dry-run unless results/reports/quartus/ has reports): FPGA columns, TBM otherwise
#   make check-docs     python/verify/check_docs.py: CODE_MAP covers every file, results_summary numbers trace to CSVs, no invented FPGA numbers
#   make clean          remove build/, data/rtl_output/*, __pycache__, .pytest_cache
#
# Compile-time testbench control goes through iverilog -P/-D (plan D2); run-time control through
# data/python_output/<case>/meta.plusargs, which tb/run_iverilog.sh passes to vvp.

PY        ?= .venv/bin/python
RUN       := tb/run_iverilog.sh
COMPARE   := $(PY) -m python.verify.compare_rtl
UNIT_CASE ?= qam64_bw100_L16_base_cordic
OPT_CASE  ?= qam64_bw100_L16_opt_hybrid
JOBS      ?= 4
WRAPPER   ?= dsp_top_baseline
TOP_CASE  ?= qam64_bw100_L16_base_cordic

SIM_MODULES := dsp_common hbf cic interpolator cordic acos hybrid_cordic scs selector

.PHONY: venv python-model experiments goldens sim-all sim-dsp_top elab-wrappers verify verify-quick verify-vcd verify-grid fpga-tables check-docs clean $(addprefix sim-,$(SIM_MODULES))

venv:
	test -x $(PY) || python3 -m venv .venv
	$(PY) -m pip install -r python/requirements.txt

python-model:
	$(PY) -m python.gen_all
	$(PY) -m pytest python/tests -q

experiments:
	$(PY) -m python.experiments.run_all_experiments

goldens:
	$(PY) -m python.fixed_point.fixed_point_model --all-cases --cic-directed --hybrid-grid
	$(PY) -m python.fixed_point.quantizer --emit-vectors
	$(PY) -m python.adaptive.interpolation_selector --emit --reuse --derive-profiles

# ---------------------------------------------------------------- unit simulations
sim-dsp_common:
	$(RUN) tb_dsp_common - common
	$(COMPARE) --case common --quiet

sim-hbf:
	$(RUN) tb_hbf - $(UNIT_CASE) -P tb_hbf.STAGE=1
	$(RUN) tb_hbf - $(UNIT_CASE) -P tb_hbf.STAGE=2
	$(RUN) tb_hbf - $(UNIT_CASE) -P tb_hbf.STAGE=3
	$(COMPARE) --case $(UNIT_CASE) --stages hbf1,hbf2,hbf3 --quiet

sim-cic:
	$(RUN) tb_cic - $(UNIT_CASE)
	$(COMPARE) --case $(UNIT_CASE) --stages cic --quiet

sim-interpolator:
	$(RUN) tb_interpolator - $(UNIT_CASE)
	$(COMPARE) --case $(UNIT_CASE) --stages interp --quiet

sim-cordic:
	$(RUN) tb_cordic - $(UNIT_CASE)
	$(COMPARE) --case $(UNIT_CASE) --stages cordic --quiet

sim-acos:
	$(RUN) tb_acos - $(UNIT_CASE)
	$(COMPARE) --case $(UNIT_CASE) --stages acos --quiet

sim-hybrid_cordic:
	$(RUN) tb_hybrid_cordic - $(OPT_CASE) -P tb_hybrid_cordic.USE_OPT=1
	$(COMPARE) --case $(OPT_CASE) --stages hybrid --quiet

sim-scs:
	$(RUN) tb_scs - $(UNIT_CASE) -DSCS_VARIANT=scs_baseline
	$(COMPARE) --case $(UNIT_CASE) --stages scs --quiet
	$(RUN) tb_scs - $(OPT_CASE) -DSCS_VARIANT=scs_optimized
	$(COMPARE) --case $(OPT_CASE) --stages scs --quiet
sim-selector:
	$(RUN) tb_interpolation_selector - selector
	$(COMPARE) --case selector --quiet
sim-dsp_top:
	$(RUN) tb_dsp_top $(WRAPPER) $(TOP_CASE)
	$(COMPARE) --case $(TOP_CASE) --quiet
sim-all: $(addprefix sim-,$(SIM_MODULES)) sim-dsp_top
elab-wrappers:
	$(PY) -m python.verify.run_all --elab-wrappers -j $(JOBS)

# ---------------------------------------------------------------- regression
verify:
	$(PY) -m python.verify.run_all -j $(JOBS)
	$(PY) -m python.experiments.results_summary

verify-quick:
	$(PY) -m python.verify.run_all --groups a,d1,unit -j $(JOBS) --summary results/reports/run_all/verify_quick_summary.md
verify-vcd:
	$(PY) -m python.verify.run_all --vcd --groups a,b,c -j $(JOBS) --summary results/reports/run_all/vcd_summary.md
verify-grid:
	$(PY) -m python.verify.run_all --hybrid-grid --groups unit -j $(JOBS) --summary results/reports/run_all/hybrid_grid_summary.md

# ---------------------------------------------------------------- FPGA tables and documentation checks
fpga-tables:
	@if ls results/reports/quartus/*/*.fit.summary >/dev/null 2>&1; then $(PY) quartus/extract_reports.py; else $(PY) quartus/extract_reports.py --dry-run; fi
check-docs:
	$(PY) -m python.verify.check_docs
clean:
	rm -rf build
	find data/rtl_output -mindepth 1 ! -name .gitkeep -exec rm -rf {} +
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf .pytest_cache
