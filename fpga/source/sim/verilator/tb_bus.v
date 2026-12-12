// Bus test bench top: VERA with its pins brought out to bus.cpp, which drives the 25MHz clock and the 65C02 bus.
// Built with --public-flat-rw so bus.cpp can preload VRAM and set state that isn't reachable over the bus.

module tb_bus(
    input  wire       clk,

    input  wire       cs_n,
    input  wire       rd_n,
    input  wire       wr_n,
    input  wire [4:0] a,
    input  wire [7:0] d_wr,
    input  wire       d_oe,     // the CPU is driving the data bus
    output wire [7:0] d_rd,
    output wire       irq_n,

    output wire [3:0] vga_r,
    output wire [3:0] vga_g,
    output wire [3:0] vga_b,
    output wire       vga_hsync,
    output wire       vga_vsync);

    wire [7:0] extbus_d = d_oe ? d_wr : 8'bZ;
    assign d_rd = extbus_d;

    top top(
        .clk25(clk),
        .extbus_cs_n(cs_n),
        .extbus_rd_n(rd_n),
        .extbus_wr_n(wr_n),
        .extbus_a(a),
        .extbus_d(extbus_d),
        .extbus_irq_n(irq_n),
        .vga_r(vga_r),
        .vga_g(vga_g),
        .vga_b(vga_b),
        .vga_hsync(vga_hsync),
        .vga_vsync(vga_vsync),
        .spi_sck(),
        .spi_mosi(),
        .spi_miso(1'b1),
        .spi_ssel_n_sd(),
        .audio_lrck(),
        .audio_bck(),
        .audio_data());

endmodule
