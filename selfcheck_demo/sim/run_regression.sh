#!/usr/bin/env bash
# The 8 normal-control cases (quality profile 1 and 3 x SCS mode 0..3). About 20-35 s per case.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p build
iverilog -g2012 -o build/selfcheck.vvp -s tb_selfcheck $(cat selfcheck_demo/sim/files.f) selfcheck_demo/tb/tb_selfcheck.sv 2>&1 | grep -i "error" || true
for q in 1 0; do for m in 0 1 2 3; do
  sw=$(printf "%03x" $(( (q<<2) | m )))
  vvp -n build/selfcheck.vvp +SW=$sw +TAG="SW2=${q}_mode${m}" | grep RESULT
done; done
