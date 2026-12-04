#!/usr/bin/env bash
# tb/run_iverilog.sh -- compile one testbench with iverilog -g2012 -Wall and run it on one case.
#
#   tb/run_iverilog.sh <tb> <top_wrapper|-> <case> [extra args: -P tb_hbf.STAGE=2 -DFOO ... | +VCD=path ...]
#
# * extra arguments starting with '+' are run-time plusargs appended to the vvp command line
#   (e.g. +VCD=data/rtl_output/<case>/<wrapper>.vcd for run_all.py --vcd); every other extra
#   argument goes to iverilog (-P / -D compile-time control, plan D2);
# * always runs from the project root (cd to the script's parent), so rtl/filelist.f and every
#   hex path inside the testbenches resolve;
# * creates build/ and data/rtl_output/<case>/;
# * compiles  iverilog -g2012 -Wall -f rtl/filelist.f -s <tb> [-DTOP_WRAPPER=<w>] <extra> -o build/<vvp> tb/<tb>.sv
#   (-s <tb>: only the testbench is a root, so the wrappers / demo top listed in filelist.f are
#   parsed but not elaborated)
#   where <vvp> = <tb>_<wrapper|none>_<case>[_<extra args>] with '/' and spaces mapped to '_'
#   (unique per run so parallel invocations never share a build artefact);
# * runs      vvp -n build/<vvp> $(cat data/python_output/<case>/meta.plusargs) [+extra plusargs]
# * exit status: 2 on usage / missing golden set, otherwise the iverilog or vvp status
#   (a $fatal inside the testbench makes vvp exit non-zero).
set -euo pipefail

if [ $# -lt 3 ]; then
  echo "usage: tb/run_iverilog.sh <tb> <top_wrapper|-> <case> [extra iverilog args]" >&2
  exit 2
fi
tb="$1"; wrapper="$2"; case_name="$3"; shift 3

cd "$(dirname "$0")/.."

plusfile="data/python_output/${case_name}/meta.plusargs"
if [ ! -f "$plusfile" ]; then
  echo "run_iverilog.sh: ${plusfile} missing -- generate the golden set first" >&2
  echo "  (python -m python.fixed_point.fixed_point_model --case ${case_name}, or --emit-vectors / --emit)" >&2
  exit 2
fi
if [ ! -f "tb/${tb}.sv" ]; then
  echo "run_iverilog.sh: tb/${tb}.sv not found" >&2
  exit 2
fi

mkdir -p build "data/rtl_output/${case_name}"

defs=()
tag="none"
if [ "$wrapper" != "-" ]; then
  defs=("-DTOP_WRAPPER=${wrapper}")
  tag="$wrapper"
fi
iv_args=()
vvp_args=()
for arg in "$@"; do
  case "$arg" in
    +*) vvp_args+=("$arg") ;;
    *)  iv_args+=("$arg") ;;
  esac
done
extra_tag=""
if [ ${#iv_args[@]} -gt 0 ]; then
  extra_tag="_$(printf '%s' "${iv_args[*]}" | tr -c 'A-Za-z0-9.=_-' '_')"
fi
vvp_file="build/${tb}_${tag}_$(printf '%s' "$case_name" | tr '/' '_')${extra_tag}.vvp"
echo "[run_iverilog] iverilog -g2012 -Wall -Wno-timescale -f rtl/filelist.f -s ${tb} ${defs[*]:-} ${iv_args[*]:-} -o ${vvp_file} tb/${tb}.sv"
iverilog -g2012 -Wall -Wno-timescale -f rtl/filelist.f -s "${tb}" "${defs[@]+"${defs[@]}"}" "${iv_args[@]+"${iv_args[@]}"}" -o "${vvp_file}" "tb/${tb}.sv"
# shellcheck disable=SC2046  # the plusargs line is deliberately word-split
echo "[run_iverilog] vvp -n ${vvp_file} $(cat "$plusfile") ${vvp_args[*]:-}"
vvp -n "${vvp_file}" $(cat "$plusfile") "${vvp_args[@]+"${vvp_args[@]}"}"
