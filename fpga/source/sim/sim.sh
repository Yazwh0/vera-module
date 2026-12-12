#!/bin/bash
set -e

# pmi_dsp.v wraps the SB_MAC16 model from Yosys; pull just that module out of
# its cells_sim.v (the rest of the file needs SystemVerilog).
YOSYS_DATDIR=$(yosys-config --datdir 2>/dev/null || true)
[ -f "$YOSYS_DATDIR/ice40/cells_sim.v" ] || YOSYS_DATDIR="$(dirname "$(command -v yosys)")/../share/yosys"
sed -n '/^module SB_MAC16/,/^endmodule/p' "$YOSYS_DATDIR/ice40/cells_sim.v" > sb_mac16.v

iverilog -Wall -Wno-timescale -Wno-implicit-dimensions -g2001 -gno-xtypes -gstrict-ca-eval -gstrict-expr-width -y. -y.. -y../video -y../graphics -y../uart -y../spi -y../audio tb.v sb_mac16.v
vvp a.out
rm -f a.out sb_mac16.v
