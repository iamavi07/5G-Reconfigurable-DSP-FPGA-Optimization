#!/usr/bin/env bash
# Simulate the selfcheck revision with Icarus Verilog 13 (run from anywhere; it changes to the project root).
#   bash selfcheck_demo/sim/run_iverilog.sh <SW as 3 hex digits> [label]
# Example: switch SW2 on (quality profile 1) + mode 3  ->  SW = 007
#   bash selfcheck_demo/sim/run_iverilog.sh 007 Q1_mode3
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p build
iverilog -g2012 -Wall -o build/selfcheck.vvp -s tb_selfcheck $(cat selfcheck_demo/sim/files.f) selfcheck_demo/tb/tb_selfcheck.sv 2>&1 | grep -i "error" || true
vvp -n build/selfcheck.vvp +SW="${1:-000}" +TAG="${2:-run}" | grep RESULT
