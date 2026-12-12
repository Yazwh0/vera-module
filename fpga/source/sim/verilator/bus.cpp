// Bus test bench: runs VERA's 25MHz clock and a 65C02 bus at 8MHz, driven by scripts.
//
//   obj_bus/Vtb_bus <script> [<script>...]
//
// Script lines (numbers are hex, # starts a comment):
//   w <addr> <value>      a CPU write cycle. addr is $9F20-$9F3F or just the register, 00-1F
//   r <addr> [<value>]    a CPU read cycle. With a value, it's checked and a mismatch is a failure
//   cpu <MHz>             the CPU clock for what follows, 8 by default (the X16's), for checking how fast VERA can be
//                         driven. 'idle' and 'gap' count cycles at this speed
//   gap <n>               CPU cycles with no VERA access before each access (default 3, as for sta/lda abs)
//   idle <n>              n CPU cycles with no VERA access
//   mark                  start counting CPU cycles for 'at' from here
//   at <n>                idle until n CPU cycles after the mark (decimal). An access straight after, with gap 0,
//                         is on that cycle. It's an error if that cycle has already gone
//   vsync                 idle until vsync starts
//   frame <file.ppm>      idle until the next whole frame has been drawn, and write it (640x480, 4 bits a channel)
//   vram <file>           load 128K of VRAM, and the palette and sprite attributes from it, straight into the RTL
//   poke <file>           set state that can't be reached over the bus: lines of 'fx_cache <hex>', 'fx_accumulator <hex>'
//   print <text>          print a line
// File names are relative to the script. Exits 1 if any read didn't match, or on an error.
//
// Bus timing, from the start of a cycle (phi2 falling): address and chip select at +30ns, phi2 rises half way through,
// write data 25ns after that, phi2 falls at the end of the cycle (read data is sampled just before), address and data
// released 10ns into the next cycle. VERA sees phi2 through its read and write strobes, as on the X16.

#include "Vtb_bus.h"
#include "verilated.h"

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

typedef uint64_t ps_t;

static const ps_t ClockHalf = 20000;   // 25MHz
static ps_t Cycle = 125000;            // CPU cycle, 8MHz unless changed with 'cpu'

// 65C02 bus timing within a cycle (W65C02S datasheet, which allows up to 14MHz)
static const ps_t AddressSetup = 30000; // address valid, from phi2 falling
static const ps_t DataSetup = 25000;    // write data valid, from phi2 rising
static const ps_t Hold = 10000;         // address and data held after phi2 falls

static Vtb_bus* tb;
static ps_t now = 0;
static ps_t nextEdge = ClockHalf;
static ps_t cycleStart = 0;
static int gap = 3;
static const ps_t FrameTime = 800ull * 525 * ClockHalf * 2;   // one frame
static int failures = 0;
static uint64_t cpuCycles = 0;
static uint64_t markCycle = 0;

// frame capture: 800x525 samples from the start of vsync
static bool vsyncPrev = true;
static bool vsyncSeen = false;
static bool capturing = false;
static bool captureArmed = false;
static std::vector<uint16_t> frame;

static void onPosedge()
{
    bool vsync = tb->vga_vsync;
    bool vsyncStart = vsyncPrev && !vsync;
    vsyncPrev = vsync;

    if (vsyncStart)
        vsyncSeen = true;

    if (captureArmed && vsyncStart)
    {
        captureArmed = false;
        capturing = true;
        frame.clear();
    }

    if (capturing)
    {
        frame.push_back((tb->vga_r << 8) | (tb->vga_g << 4) | tb->vga_b);
        if (frame.size() == 800 * 525)
            capturing = false;
    }
}

// run the clock up to time t. Inputs set after this take effect at t.
static void advanceTo(ps_t t)
{
    while (nextEdge <= t)
    {
        now = nextEdge;
        tb->clk = !tb->clk;
        tb->eval();
        if (tb->clk)
            onPosedge();
        nextEdge += ClockHalf;
    }
    now = t;
}

static void release()
{
    advanceTo(cycleStart + Hold);
    tb->cs_n = 1;
    tb->d_oe = 0;
    tb->a = 0;
    tb->eval();
}

static void idleCycle()
{
    release();
    cycleStart += Cycle;
    cpuCycles++;
}

static uint8_t access(bool write, int reg, uint8_t value)
{
    for (int i = 0; i < gap; i++)
        idleCycle();

    release();

    advanceTo(cycleStart + std::min(AddressSetup, Cycle / 2 - 1000));
    tb->a = reg;
    tb->cs_n = 0;
    tb->eval();

    advanceTo(cycleStart + Cycle / 2);  // phi2 rises
    if (write)
        tb->wr_n = 0;
    else
        tb->rd_n = 0;
    tb->eval();

    if (write)
    {
        advanceTo(cycleStart + Cycle / 2 + std::min(DataSetup, Cycle / 2 - 1000));
        tb->d_wr = value;
        tb->d_oe = 1;
        tb->eval();
    }

    advanceTo(cycleStart + Cycle - 1);
    uint8_t read = tb->d_rd;

    advanceTo(cycleStart + Cycle);  // phi2 falls
    tb->wr_n = 1;
    tb->rd_n = 1;
    tb->eval();

    cycleStart += Cycle;
    cpuCycles++;
    return read;
}

static std::string dirOf(const std::string& path)
{
    auto i = path.find_last_of("/\\");
    return i == std::string::npos ? "" : path.substr(0, i + 1);
}

static std::string resolve(const std::string& base, const std::string& file)
{
    return !file.empty() && (file[0] == '/' || (file.size() > 1 && file[1] == ':')) ? file : base + file;
}

static int regOf(const std::string& text)
{
    unsigned v = std::stoul(text, nullptr, 16);
    if (v >= 0x9f20 && v <= 0x9f3f)
        return v - 0x9f20;
    if (v <= 0x1f)
        return v;
    throw std::runtime_error("not a VERA register: " + text);
}

static void loadVram(const std::string& path)
{
    std::ifstream f(path, std::ios::binary);
    std::vector<uint8_t> v((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    if (v.size() != 0x20000)
        throw std::runtime_error(path + " isn't 128K");

    auto word = [&](int i) { return (uint32_t)v[i] | (uint32_t)v[i + 1] << 8 | (uint32_t)v[i + 2] << 16 | (uint32_t)v[i + 3] << 24; };

    for (int i = 0; i < 16384; i++)
    {
        tb->tb_bus__DOT__top__DOT__vram_if__DOT__main_ram__DOT__blk10[i] = word(i * 4);
        tb->tb_bus__DOT__top__DOT__vram_if__DOT__main_ram__DOT__blk32[i] = word(0x10000 + i * 4);
    }
    for (int i = 0; i < 256; i++)
    {
        tb->tb_bus__DOT__top__DOT__palette_ram__DOT__mem[i] = v[0x1fa00 + i * 2] | v[0x1fa00 + i * 2 + 1] << 8;
        tb->tb_bus__DOT__top__DOT__sprite_attr_ram__DOT__mem[i] = word(0x1fc00 + i * 4);
    }
    tb->eval();
}

static void poke(const std::string& path)
{
    std::ifstream f(path);
    std::string name, value;
    while (f >> name >> value)
    {
        uint32_t v = std::stoul(value, nullptr, 16);
        if (name == "fx_cache")
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__ib_cache32_r = v;
        else if (name == "fx_accumulator")
        {
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__mult_accum__DOT__i_mult16x16__DOT__mac__DOT__rQ = v >> 16;
            tb->tb_bus__DOT__top__DOT__addr_data__DOT__mult_accum__DOT__i_mult16x16__DOT__mac__DOT__rS = v & 0xffff;
        }
        else
            throw std::runtime_error("unknown poke: " + name);
    }
    tb->eval();
}

static void writeFrame(const std::string& path)
{
    // vsync starts at line 490, so visible line y is (y + 35) lines in
    FILE* f = fopen(path.c_str(), "w");
    if (!f)
        throw std::runtime_error("can't write " + path);
    fprintf(f, "P3\n640 480\n15\n");
    for (int y = 0; y < 480; y++)
        for (int x = 0; x < 640; x++)
        {
            uint16_t p = frame[(y + 35) * 800 + x];
            fprintf(f, "%d %d %d\n", (p >> 8) & 15, (p >> 4) & 15, p & 15);
        }
    fclose(f);
}

static void run(const std::string& script)
{
    std::ifstream f(script);
    if (!f)
        throw std::runtime_error("can't open " + script);

    auto base = dirOf(script);
    std::string line;
    int lineNumber = 0;

    while (std::getline(f, line))
    {
        lineNumber++;
        auto hash = line.find('#');
        if (hash != std::string::npos)
            line = line.substr(0, hash);

        std::istringstream in(line);
        std::string cmd;
        if (!(in >> cmd))
            continue;

        std::string a, b;
        in >> a >> b;

        if (cmd == "w")
            access(true, regOf(a), std::stoul(b, nullptr, 16));
        else if (cmd == "r")
        {
            uint8_t v = access(false, regOf(a), 0);
            if (!b.empty() && b != "?" && v != std::stoul(b, nullptr, 16))
            {
                printf("%s:%d: read %s gave %02X, expected %s\n", script.c_str(), lineNumber, a.c_str(), v, b.c_str());
                failures++;
            }
            else if (b == "?")
                printf("%s:%d: read %s = %02X\n", script.c_str(), lineNumber, a.c_str(), v);
        }
        else if (cmd == "cpu")
        {
            double mhz = std::stod(a);
            if (mhz < 1 || mhz > 20)
                throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": CPU speed should be 1 to 20MHz");
            Cycle = (ps_t)(1000000.0 / mhz + 0.5);
        }
        else if (cmd == "gap")
            gap = std::stoi(a);
        else if (cmd == "mark")
            markCycle = cpuCycles;
        else if (cmd == "at")
        {
            uint64_t target = markCycle + std::stoull(a);
            if (cpuCycles > target)
                throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": cycle " + a + " has already gone, it's " +
                    std::to_string(cpuCycles - markCycle) + " (is gap 0?)");
            while (cpuCycles < target)
                idleCycle();
        }
        else if (cmd == "idle")
            for (int i = 0, n = std::stoi(a); i < n; i++)
                idleCycle();
        else if (cmd == "vsync")
        {
            vsyncSeen = false;
            for (ps_t start = cycleStart; !vsyncSeen; idleCycle())
                if (cycleStart - start > FrameTime * 2)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": no vsync, is the video output on?");
        }
        else if (cmd == "frame")
        {
            captureArmed = true;
            capturing = false;
            for (ps_t start = cycleStart; captureArmed || capturing; idleCycle())
                if (cycleStart - start > FrameTime * 3)
                    throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": no vsync, is the video output on?");
            writeFrame(resolve(base, a));
            printf("wrote %s\n", resolve(base, a).c_str());
        }
        else if (cmd == "vram")
            loadVram(resolve(base, a));
        else if (cmd == "poke")
            poke(resolve(base, a));
        else if (cmd == "print")
            printf("%s\n", line.substr(line.find("print") + 6).c_str());
        else
            throw std::runtime_error(script + ":" + std::to_string(lineNumber) + ": unknown command " + cmd);
    }
}

int main(int argc, char** argv)
{
    Verilated::commandArgs(argc, argv);
    setvbuf(stdout, nullptr, _IONBF, 0);
    tb = new Vtb_bus;

    tb->clk = 0;
    tb->cs_n = 1;
    tb->rd_n = 1;
    tb->wr_n = 1;
    tb->d_oe = 0;
    tb->eval();

    try
    {
        // let VERA come out of its power-on reset (128 clocks) before anything is written
        while (tb->tb_bus__DOT__top__DOT__reset)
            idleCycle();
        for (int i = 0; i < 4; i++)
            idleCycle();

        for (int i = 1; i < argc; i++)
            if (argv[i][0] != '+')
                run(argv[i]);
    }
    catch (const std::exception& e)
    {
        fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }

    printf("%llu CPU cycles (%.3f ms), %d failed reads\n", (unsigned long long)cpuCycles, cycleStart / 1e9, failures);
    tb->final();
    delete tb;
    return failures ? 1 : 0;
}
