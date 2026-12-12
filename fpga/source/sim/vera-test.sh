#!/bin/bash
# Runs a VERA test folder against the RTL, from Linux/WSL:
#
#   ./vera-test.sh tests/<name> [<name>...]
#
# A test folder has a BitMagic project (project.json). The app runs from boot in X16E until its first STP: that's the
# starting state. If it has a second STP, the emulator's screen there is the reference. The RTL starts from the first
# state and then either:
#   - runs test.txt, if the folder has one (see verilator/bus.cpp; it should end with 'frame frame.ppm'), or
#   - makes the same VERA reads and writes the app made between its two STPs, on the same cycles, taken from the
#     emulator's instruction history (verilator/trace.py, written to trace.txt). Reads are checked.
# The frame is compared with the reference. Results go in the test folder: start.x16snap, end.x16snap, frame.png,
# reference.png and diff.png.
#
# X16D and X16E default to the builds in BITMAGIC (../../../../BitMagic from here).
set -e
cd "$(dirname "$0")"
SIM=$(pwd)
BITMAGIC=${BITMAGIC:-$(realpath ../../../../BitMagic)}
X16D=${X16D:-$BITMAGIC/BitMagic.X16Debugger/X16D/bin/Debug/net10.0/X16D.exe}
X16E=${X16E:-$BITMAGIC/BitMagic.X16Emulator/X16E/bin/Release/net10.0/X16E.exe}
export BITMAGIC

win() { wslpath -w "$1"; }

failed=0
for t in "$@"; do
    t=$(realpath "$t")
    name=$(basename "$t")
    echo "== $name"
    rm -f "$t"/{start,end}.x16snap "$t"/frame.{ppm,png} "$t"/reference.png "$t"/diff.png

    "$X16D" --buildOnly --buildFolder "$(win "$t")" --buildTarget "$(win "$t/project.json")" > "$t/build.log" 2>&1 \
        || { echo "build failed, see $t/build.log"; failed=1; continue; }
    prg=$(ls "$t"/app/*.PRG "$t"/app/*.prg 2>/dev/null | head -1)

    # the second STP is optional: if the app only has one, X16E times out waiting for it
    script="$t/test.txt"
    history=
    [ -f "$script" ] || { script="$t/trace.txt"; history=--snapshot-history; }

    "$X16E" --prg "$(win "$prg")" --snapshot-on-stp "$(win "$t/start.x16snap")" "$(win "$t/end.x16snap")" $history \
        --timeout 30 > "$t/emulator.log" 2>&1 || true
    [ -f "$t/start.x16snap" ] || { echo "the app didn't reach a STP, see $t/emulator.log"; failed=1; continue; }

    if [ "$script" = "$t/trace.txt" ]; then
        [ -f "$t/end.x16snap" ] || { echo "no test.txt, so the app needs a second STP, see $t/emulator.log"; failed=1; continue; }
        python3 verilator/trace.py "$t/start.x16snap" "$t/end.x16snap" \
            "$BITMAGIC/BitMagic.X16Emulator/BitMagic.X16Emulator/X16Emulator.cs" "$script" || { failed=1; continue; }
    fi

    (cd verilator && ./bus.sh "$t/start.x16snap" "$script") || failed=1
    [ -f "$t/frame.ppm" ] || continue

    if [ -f "$t/end.x16snap" ]; then
        python3 -c "import zipfile,sys; open(sys.argv[2],'wb').write(zipfile.ZipFile(sys.argv[1]).read('screen.png'))" \
            "$t/end.x16snap" "$t/reference.png"
        python3 frame.py "$t/frame.ppm" "$t/frame.png" "$t/reference.png" "$t/diff.png" || failed=1
    else
        python3 frame.py "$t/frame.ppm" "$t/frame.png"
    fi
done
exit $failed
