"""Work out the VERA accesses a program made between two snapshots, from the instruction history.

    python3 trace.py <start.x16snap> <end.x16snap> <X16Emulator.cs> <trace.txt>

end.x16snap needs its instruction history (X16E --snapshot-history). The result is a script for the bus test bench
(bus.cpp) that makes the same reads and writes on the same CPU cycles, counted from the start snapshot, then draws a
frame. Reads into A, X or Y are checked against what the emulator read.

The history records each instruction's registers and clock before it runs. A load or store touches memory on its
last cycle, so the access is on the next instruction's clock less one. Only absolute addressing (abs, abs,X, abs,Y)
can be followed: indirect addressing needs zero page as it was at the time, which isn't recorded, so those are counted
and reported. Read-modify-write instructions on VERA (inc $9F23 and the like) stop it, as the value they write isn't
known.
"""
import struct
import sys
import zipfile

sys.path.insert(0, __file__.rsplit("/", 1)[0] if "/" in __file__ else ".")
from snapshot import cpu_state_layout  # noqa: E402

# opcode -> (kind, index register). kind: 'w' store, 'r' read into A/X/Y (checked), 'x' other read, 'm' read-modify-write
ABSOLUTE = {}
for op, idx in [(0x8D, None), (0x9D, "X"), (0x99, "Y")]:
    ABSOLUTE[op] = ("w", idx, "A")
ABSOLUTE[0x8E] = ("w", None, "X")
ABSOLUTE[0x8C] = ("w", None, "Y")
for op, idx in [(0x9C, None), (0x9E, "X")]:
    ABSOLUTE[op] = ("w", idx, "0")
for op, idx in [(0xAD, None), (0xBD, "X"), (0xB9, "Y")]:
    ABSOLUTE[op] = ("r", idx, "A")
for op, idx in [(0xAE, None), (0xBE, "Y")]:
    ABSOLUTE[op] = ("r", idx, "X")
for op, idx in [(0xAC, None), (0xBC, "X")]:
    ABSOLUTE[op] = ("r", idx, "Y")
for base in [0x6D, 0xED, 0x2D, 0x0D, 0x4D, 0xCD]:     # ADC SBC AND ORA EOR CMP: abs, abs,X, abs,Y
    ABSOLUTE[base] = ("x", None, None)
    ABSOLUTE[base + 0x10] = ("x", "X", None)
    ABSOLUTE[base + 0x0C] = ("x", "Y", None)
for op, idx in [(0xEC, None), (0xCC, None), (0x2C, None), (0x3C, "X")]:  # CPX CPY BIT
    ABSOLUTE[op] = ("x", idx, None)
for op, idx in [(0xEE, None), (0xFE, "X"), (0xCE, None), (0xDE, "X"), (0x0E, None), (0x1E, "X"), (0x4E, None),
                (0x5E, "X"), (0x2E, None), (0x3E, "X"), (0x6E, None), (0x7E, "X"), (0x0C, None), (0x1C, None)]:
    ABSOLUTE[op] = ("m", idx, None)

# indirect addressing: (zp),Y (zp,X) (zp) for the loads, stores and ALU ops
INDIRECT = {0x91, 0x81, 0x92, 0xB1, 0xA1, 0xB2, 0x71, 0x61, 0x72, 0xF1, 0xE1, 0xF2, 0x31, 0x21, 0x32,
            0x11, 0x01, 0x12, 0x51, 0x41, 0x52, 0xD1, 0xC1, 0xD2}

ENTRY = struct.Struct("<HBBBBBBHBBHHQQ")  # EmulatorHistory, 32 bytes


def main():
    start_path, end_path, source, out = sys.argv[1:5]
    layout, size = cpu_state_layout(source)

    def state(z):
        raw = z.read("cpu_state.bin")
        if len(raw) != size:
            sys.exit("cpu_state.bin doesn't match CpuState in " + source)
        return {name: struct.unpack_from("<" + fmt, raw, off)[0] for name, (off, fmt) in layout.items()}

    with zipfile.ZipFile(start_path) as z:
        start = state(z)
    with zipfile.ZipFile(end_path) as z:
        end = state(z)
        if "memory/history.bin" not in z.namelist():
            sys.exit(f"{end_path} has no instruction history, save it with --snapshot-history")
        history = z.read("memory/history.bin")

    count = len(history) // 32
    pos = end["History_Pos"] // 32
    start_clock, end_clock = start["Clock"], end["Clock"]

    # oldest to newest, back from the end snapshot to the start one
    entries, reached = [], False
    for i in range(1, count + 1):
        e = ENTRY.unpack_from(history, ((pos - i) % count) * 32)
        if e == ENTRY.unpack(bytes(32)):
            break
        if e[12] < start_clock:
            reached = True
            break
        entries.append(e)
    entries.reverse()

    if not reached:
        sys.exit("the history doesn't go back as far as the start snapshot")

    lines = [f"# VERA accesses between {start_path.rsplit('/', 1)[-1]} and {end_path.rsplit('/', 1)[-1]}, "
             f"{end_clock - start_clock} CPU cycles", "gap 0", "mark"]
    accesses = indirect = 0

    for i, e in enumerate(entries):
        pc, opcode, _, _, a, x, y, params, _, _, _, _, clock, _ = e
        if opcode in INDIRECT:
            indirect += 1
            continue
        if opcode not in ABSOLUTE:
            continue

        kind, index, reg = ABSOLUTE[opcode]
        regs = {"A": a, "X": x, "Y": y}
        address = (params + (regs[index] if index else 0)) & 0xffff
        if not 0x9f20 <= address <= 0x9f3f:
            continue

        following = entries[i + 1] if i + 1 < len(entries) else None
        cycle = (following[12] if following else end_clock) - 1 - start_clock

        if kind == "m":
            sys.exit(f"${pc:04X}: a read-modify-write of ${address:04X}, which can't be replayed")

        lines.append(f"at {cycle}")
        if kind == "w":
            value = 0 if reg == "0" else regs[reg]
            lines.append(f"w {address:04X} {value:02X}         # ${pc:04X}")
        elif kind == "r" and following:
            got = {"A": following[4], "X": following[5], "Y": following[6]}[reg]
            lines.append(f"r {address:04X} {got:02X}         # ${pc:04X}")
        else:
            lines.append(f"r {address:04X}         # ${pc:04X}")
        accesses += 1

    lines += [f"at {end_clock - start_clock}", "frame frame.ppm"]
    with open(out, "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    print(f"{len(entries)} instructions, {accesses} VERA accesses" +
          (f", {indirect} indirect loads/stores not followed (they might have been to VERA)" if indirect else ""))


if __name__ == "__main__":
    main()
