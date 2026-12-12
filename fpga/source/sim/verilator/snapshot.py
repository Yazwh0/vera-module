"""Turn a BitMagic snapshot (.x16snap) into a starting state for the bus test bench.

    python3 snapshot.py <snapshot.x16snap> <X16Emulator.cs> <out folder>

Writes to the out folder:
    vram.bin        the 128K of VRAM (palette and sprite attributes included)
    restore.txt     a script for the bus test bench (bus.cpp): loads the VRAM, then bus writes that put VERA's
                    registers, both data ports and the FX registers back the way the emulator had them, then the pokes
    poke.txt        state that can't be written over the bus, set directly in the RTL: the FX cache and accumulator
    reference.png   the emulator's screen when the snapshot was taken

cpu_state.bin is the emulator's CpuState struct as raw bytes. Its layout is read from the struct in X16Emulator.cs
(sequential, Pack = 1), so this has to be given the source the snapshot's emulator was built from. Snapshots aren't
meant to last, so a change to the struct breaking old ones is fine.
"""
import json
import os
import re
import struct
import sys
import zipfile

SIZES = {"byte": ("B", 1), "ushort": ("H", 2), "int": ("i", 4), "uint": ("I", 4), "ulong": ("Q", 8), "long": ("q", 8)}


def cpu_state_layout(source):
    """Field name -> (offset, struct format), from 'public struct CpuState' up to its constructor."""
    with open(source, encoding="utf-8") as f:
        text = f.read()
    start = text.index("public struct CpuState")
    end = text.index("public CpuState()", start)
    layout, offset = {}, 0
    for m in re.finditer(r"^\s*public (unsafe )?([A-Za-z0-9_]+\*?) ([A-Za-z0-9_]+)\s*[=;]", text[start:end], re.M):
        ftype, name = m.group(2), m.group(3)
        if ftype.endswith("*"):
            fmt, size = "Q", 8
        else:
            fmt, size = SIZES[ftype]
        layout[name] = (offset, fmt)
        offset += size
    return layout, offset


INCREMENTS = [0, 1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 40, 80, 160, 320, 640]


def port_writes(n, address, step, nibble, nibble_incr):
    step = step if step < 1 << 63 else step - (1 << 64)  # ulong holding a signed step
    decr = step < 0
    if abs(step) not in INCREMENTS:
        raise ValueError(f"DATA{n} step {step} isn't one VERA can do")
    h = (INCREMENTS.index(abs(step)) << 4) | (decr << 3) | ((nibble_incr != 0) << 2) | ((nibble & 1) << 1) | ((address >> 16) & 1)
    return [f"w 9F25 {n:02X}         # ADDRSEL={n}",
            f"w 9F20 {address & 0xff:02X}         # ADDR{n}",
            f"w 9F21 {(address >> 8) & 0xff:02X}",
            f"w 9F22 {h:02X}"]


def restore_script(s, ram):
    w = []
    # display: DCSEL 0 and 1
    dc_video = (s["VideoOutput"] & 0x0f) | (s["Layer0_Enable"] << 4) | (s["Layer1_Enable"] << 5) | (s["Sprite_Enable"] << 6)
    w += ["w 9F25 00         # DCSEL=0",
          f"w 9F29 {dc_video:02X}         # DC_VIDEO",
          f"w 9F2A {(s['Dc_HScale'] >> 9) & 0xff:02X}         # HSCALE",
          f"w 9F2B {(s['Dc_VScale'] >> 9) & 0xff:02X}         # VSCALE",
          f"w 9F2C {s['Dc_Border']:02X}         # BORDER",
          "w 9F25 02         # DCSEL=1",
          f"w 9F29 {(s['Dc_HStart'] >> 2) & 0xff:02X}         # HSTART",
          f"w 9F2A {(s['Dc_HStop'] >> 2) & 0xff:02X}         # HSTOP",
          f"w 9F2B {(s['Dc_VStart'] >> 1) & 0xff:02X}         # VSTART",
          f"w 9F2C {(s['Dc_VStop'] >> 1) & 0xff:02X}         # VSTOP"]

    # layers, as the CPU last wrote them
    w += [f"w {a:04X} {ram[a]:02X}" + ("         # layer 0" if a == 0x9f2d else "         # layer 1" if a == 0x9f34 else "")
          for a in range(0x9f2d, 0x9f3b)]

    # interrupts
    line = s["Interrupt_LineNum"]
    w += [f"w 9F26 {(s['Interrupt_Mask'] & 0x0f) | ((line >> 8) & 1) << 7:02X}         # IEN",
          f"w 9F28 {line & 0xff:02X}         # IRQLINE"]

    # FX, with the address mode off so writing the positions doesn't move ADDR1
    fx_ctrl = (s["FxAddrMode"] & 3) | (s["Fx4BitMode"] << 2) | (s["Fx16BitHop"] << 3) | (s["FxOneByteCycling"] << 4) \
        | (s["FxCacheFill"] << 5) | (s["FxCacheWrite"] << 6) | (s["FxTransparancy"] << 7)
    tile = ((s["FxTileBase"] >> 9) & 0xfc) | (s["FxAffineClip"] << 1) | s["Fx2BitPolygon"]
    mapb = ((s["FxMapBase"] >> 9) & 0xfc) | ((s["FxMapShift"] - 1) // 2)
    mult = s["Fx2ByteCacheIncr"] | ((s["FxCacheIndex"] & 7) << 1) | (s["FxMultiplierEnable"] << 4) | (s["FxAccumulateDirection"] << 5)
    xi, yi, xp, yp = s["FxXIncrRaw"], s["FxYIncrRaw"], s["FxXPosition"], s["FxYPosition"]
    w += ["w 9F25 04         # DCSEL=2",
          f"w 9F29 {fx_ctrl & 0xfc:02X}         # FX_CTRL, address mode 0 for now",
          f"w 9F2A {tile:02X}         # FX_TILEBASE",
          f"w 9F2B {mapb:02X}         # FX_MAPBASE",
          f"w 9F2C {mult:02X}         # FX_MULT",
          "w 9F25 06         # DCSEL=3",
          f"w 9F29 {xi & 0xff:02X}         # FX_X_INCR",
          f"w 9F2A {(xi >> 8) & 0xff:02X}",
          f"w 9F2B {yi & 0xff:02X}         # FX_Y_INCR",
          f"w 9F2C {(yi >> 8) & 0xff:02X}",
          "w 9F25 08         # DCSEL=4",
          f"w 9F29 {(xp >> 16) & 0xff:02X}         # FX_X_POS",
          f"w 9F2A {((xp >> 24) & 7) | (xp & 0x80):02X}",
          f"w 9F2B {(yp >> 16) & 0xff:02X}         # FX_Y_POS",
          f"w 9F2C {((yp >> 24) & 7) | (yp & 0x80):02X}",
          "w 9F25 0A         # DCSEL=5",
          f"w 9F29 {(xp >> 8) & 0xff:02X}         # FX_X_POS_S",
          f"w 9F2A {(yp >> 8) & 0xff:02X}         # FX_Y_POS_S"]

    # data ports, then the real FX address mode, then DCSEL/ADDRSEL as they were
    w += port_writes(1, s["Data1_Address"], s["Data1_Step"], s["Data1_Nibble"], s["Data1_NibbleIncr"])
    w += port_writes(0, s["Data0_Address"], s["Data0_Step"], s["Data0_Nibble"], s["Data0_NibbleIncr"])
    w += ["w 9F25 04         # DCSEL=2",
          f"w 9F29 {fx_ctrl:02X}         # FX_CTRL",
          f"w 9F25 {(s['DcSel'] << 1) | s['AddrSel']:02X}         # CTRL as it was"]
    return w


def main():
    snap, source, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    layout, size = cpu_state_layout(source)

    with zipfile.ZipFile(snap) as z:
        info = json.loads(z.read("snapshot.json"))
        raw = z.read("cpu_state.bin")
        if len(raw) != size or info["cpuStateSize"] != size:
            sys.exit(f"cpu_state.bin is {len(raw)} bytes but CpuState in {source} is {size}: they're from different builds")
        ram = z.read("memory/ram.bin")
        with open(os.path.join(out, "vram.bin"), "wb") as f:
            f.write(z.read("memory/vram.bin"))
        if "screen.png" in z.namelist():
            with open(os.path.join(out, "reference.png"), "wb") as f:
                f.write(z.read("screen.png"))

    s = {name: struct.unpack_from("<" + fmt, raw, off)[0] for name, (off, fmt) in layout.items()}

    with open(os.path.join(out, "restore.txt"), "w") as f:
        f.write(f"# VERA as it was in {os.path.basename(snap)} (frame {info['frame']})\n")
        f.write("vram vram.bin\n")
        f.write("\n".join(restore_script(s, ram)) + "\n")
        f.write("poke poke.txt\n")

    with open(os.path.join(out, "poke.txt"), "w") as f:
        f.write(f"fx_cache {s['FxCache']:08X}\nfx_accumulator {s['FxAccumulator']:08X}\n")

    print(f"{snap}: frame {info['frame']}, DCSEL {s['DcSel']}, ADDR0 {s['Data0_Address']:05X}, ADDR1 {s['Data1_Address']:05X}, "
          f"FX mode {s['FxAddrMode']}, cache {s['FxCache']:08X}, accumulator {s['FxAccumulator']:08X}")


if __name__ == "__main__":
    main()
