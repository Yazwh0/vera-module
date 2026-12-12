# VERA simulation

Everything here runs from Linux or WSL, with Verilator, and Yosys's `ice40/cells_sim.v` for the DSP model (set
`YOSYS_CELLS` if `yosys-config` isn't on the path). The tests also use BitMagic's X16D and X16E, built from the
BitMagic repo next to this one (set `BITMAGIC` if it's somewhere else).

## Tests against the emulator

```
./vera-test.sh tests/fx_cache_rect
```

A test is a BitMagic project. Its app runs from boot in X16E until a `stp`, and that's the starting state for the RTL:
VRAM, palette, sprites, every VERA register, both data ports and the FX state, including the cache and accumulator.

The app then carries on and does whatever's being tested, and ends with a second `stp`. The VERA reads and writes it
made in between are taken from the emulator's instruction history and made again on the RTL, on the same CPU cycles,
with reads checked. The RTL draws a frame, which is compared with the emulator's screen at the second `stp`.

Instead of the second half of the app, a test can have a `test.txt` script of bus accesses (see below), which is run
after the first `stp`.

Results go in the test folder: `frame.png`, `reference.png` and `diff.png` (differences in magenta).

## Bus scripts

`verilator/bus.sh <snapshot.x16snap> <script>...` starts from a BitMagic snapshot (saved from the debugger, the MCP or
`X16E --snapshot-on-stp`) and runs scripts of CPU bus accesses at 8MHz, or faster with `cpu`. The commands are listed
at the top of `verilator/bus.cpp`. `tests/data_speed.txt` is an example: writes to DATA0 and DATA1 with a CPU cycle
between them, read back.

## Other files

- `sim.sh`, `tb.v`: the original Icarus test bench, which writes `tb.vcd` for GTKWave.
- `pmi_dsp.v`, `palette_ram.v`, `sprite_ram.v`, `audio_attr_ram.v`: simulation models of the Lattice parts.
- `frame.py`: turns a frame into a PNG and compares it with a reference.
- `verilator/snapshot.py`: reads a snapshot. `cpu_state.bin` is read using the `CpuState` struct in BitMagic's
  `X16Emulator.cs`, so the snapshot and the source need to match; snapshots aren't meant to be kept.
- `verilator/trace.py`: gets the VERA accesses from a snapshot's instruction history.
