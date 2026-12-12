#!/bin/bash
# Bus test bench (see bus.cpp). Run from Linux/WSL:
#
#   ./bus.sh <snapshot.x16snap> <script> [<script>...]
#
# Starts VERA in the state of a BitMagic snapshot, then runs the scripts. Needs the X16Emulator.cs the snapshot's
# emulator was built from (BITMAGIC, default ../../../../../BitMagic) and Yosys's ice40/cells_sim.v (YOSYS_CELLS).
set -e
cd "$(dirname "$0")"
SRC=../..
BITMAGIC=${BITMAGIC:-../../../../../BitMagic}

if [ -z "$YOSYS_CELLS" ]; then
    YOSYS_CELLS="$(yosys-config --datdir 2>/dev/null)/ice40/cells_sim.v"
fi

if [ ! -x obj_bus/Vtb_bus ] || [ -n "$(find $SRC ../*.v tb_bus.v bus.cpp -newer obj_bus/Vtb_bus \( -name '*.v' -o -name '*.cpp' \) 2>/dev/null)" ]; then
    sed -n '/^module SB_MAC16/,/^endmodule/p' "$YOSYS_CELLS" > sb_mac16.v
    # __ICARUS__ selects the behavioural RAM models instead of the Lattice primitives
    verilator --cc --exe -O3 --x-assign fast --x-initial fast -Wno-fatal -Wno-lint -Wno-style --public-flat-rw \
        +define+__ICARUS__ --top-module tb_bus -Mdir obj_bus \
        -y .. -y $SRC -y $SRC/video -y $SRC/graphics -y $SRC/spi -y $SRC/audio \
        tb_bus.v sb_mac16.v bus.cpp > /dev/null
    make -s -C obj_bus -f Vtb_bus.mk -j"$(nproc)" OPT_FAST="-O2" > /dev/null
fi

SNAP=$1
shift
STATE=obj_bus/state
python3 snapshot.py "$SNAP" "$BITMAGIC/BitMagic.X16Emulator/BitMagic.X16Emulator/X16Emulator.cs" $STATE
obj_bus/Vtb_bus $STATE/restore.txt "$@"
