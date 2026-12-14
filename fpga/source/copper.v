//`default_nettype none

// The copper: a list of instructions in VRAM, run in step with the display, that writes VERA's registers and VRAM
// on chosen lines. Each instruction is one 32-bit word, the operation in bits 31:29:
//
//   000 MOVE   two register writes: [28] then wait for the next line, [27:22] register A, [21:14] value A,
//              [13:8] register B, [7:0] value B
//   001 POKE   a VRAM byte: [25] then wait for the next line, [24:8] address, [7:0] the byte
//   010 POKE2  two bytes at an even address in $1F000-$1FFFF (palette, sprite attributes, PSG): [27] then wait
//              for the next line, [26:16] address bits 11:1, [15:0] the bytes, low first
//   011 WAIT   [20] beam, [18:10] line, [9:0] dot. Without beam: until the line is about to be rendered (lines 2 and
//              up: the instructions before the first WAIT run in vertical blank, so they're for lines 0 and 1).
//              With beam: until the display reaches that line and dot (dots 0-639 visible, 640-799 blank)
//   100 JUMP   [14:0] the word address to continue from
//   101 END    stop until the next frame
//   110 IRQ    raise the line interrupt (ISR bit 1, enabled by IEN bit 1)
//   111 (spare, skipped)
//
// A line event comes at dot 639 of each display line, 160 dots before the renderers start the line after next, so
// "line L is about to be rendered" is the line event of display line L - 2, and the writes land in the horizontal
// blank. Registers used live as the screen is drawn (the border, the palette) change on the next display line.
// The copper starts again from list_addr at the line event of display line 480, the start of vertical blank.
//
// Registers are numbered with their DCSEL page, so the copper never needs CTRL:
//   0-31: $9F20-$9F3F on DCSEL page 0; 0-5 (CTRL, ADDR0/1, DATA0/1) are not written, so the CPU's DCSEL, ADDRSEL
//         and addresses are never disturbed (POKE writes VRAM instead)
//   32-63: $9F29-$9F2C of DCSEL page (number - 32) / 4

module copper(
    input  wire        rst,
    input  wire        clk,

    input  wire        enabled,
    input  wire [14:0] list_addr,
    output wire [14:0] list_pos,

    input  wire        line_event,
    input  wire  [9:0] display_line,
    input  wire  [9:0] display_dot,

    // VRAM, reading the list
    output wire [14:0] bus_addr,
    input  wire [31:0] bus_rddata,
    output wire        bus_strobe,
    input  wire        bus_ack,

    // Register writes: wr_req held until wr_grant
    output wire        wr_req,
    output wire  [4:0] wr_addr,
    output wire  [2:0] wr_dcsel,
    output wire  [7:0] wr_data,
    input  wire        wr_grant,

    // VRAM writes (POKE, POKE2): poke_req held until poke_grant
    output wire        poke_req,
    output wire [16:0] poke_addr,
    output wire  [7:0] poke_data,
    input  wire        poke_grant,

    // IRQ: a pulse
    output wire        irq);

    localparam
        STOPPED    = 3'd0,
        FETCH      = 3'd1,
        WAIT_FETCH = 3'd2,
        DECODE     = 3'd3,
        WRITE_A    = 3'd4,     // MOVE's first register, POKE's byte, or POKE2's first
        WRITE_B    = 3'd5,     // MOVE's second register, or POKE2's second byte
        WAITING    = 3'd6,
        WAIT_LINE  = 3'd7;

    reg  [2:0] state_r;
    reg [14:0] pc_r;
    reg [31:0] ir_r;
    reg        bus_strobe_r;

    assign bus_strobe = bus_strobe_r && !bus_ack;
    assign bus_addr   = pc_r;     // it doesn't change while a fetch is waiting
    assign list_pos   = pc_r;

    wire [2:0] op        = ir_r[31:29];
    wire       is_move   = op == 3'b000;
    wire       is_poke   = op == 3'b001;
    wire       is_poke2  = op == 3'b010;
    wire       next_line = is_move ? ir_r[28] : is_poke ? ir_r[25] : ir_r[27];

    // MOVE: register numbers 0-5 are no write
    wire       a_none    = ir_r[27:22] < 6'd6;
    wire       b_none    = ir_r[13:8]  < 6'd6;

    // register writes (MOVE): the number's own bits give the bus address and DCSEL page
    wire [5:0] reg_num = state_r == WRITE_A ? ir_r[27:22] : ir_r[13:8];
    assign wr_data     = state_r == WRITE_A ? ir_r[21:14] : ir_r[7:0];
    assign wr_req      = is_move && (state_r == WRITE_A || state_r == WRITE_B);
    assign wr_addr     = reg_num[5] ? {3'b010, reg_num[1:0]} + 5'd1 : reg_num[4:0];   // $09-$0C, or the address
    assign wr_dcsel    = reg_num[5] ? reg_num[4:2] : 3'd0;

    // VRAM writes (POKE, POKE2)
    assign poke_req  = !is_move && (state_r == WRITE_A || state_r == WRITE_B);
    assign poke_addr = is_poke ? ir_r[24:8] : {5'b11111, ir_r[26:16], state_r == WRITE_B};
    assign poke_data = is_poke ? ir_r[7:0] : state_r == WRITE_A ? ir_r[7:0] : ir_r[15:8];
    wire   granted   = is_move ? wr_grant : poke_grant;

    assign irq = state_r == DECODE && op == 3'b110;

    // WAIT: line L is the line event of display line L - 2; a beam wait is the display position itself
    wire wait_done = ir_r[20] ? display_line == {1'b0, ir_r[18:10]} && display_dot == ir_r[9:0]
                              : line_event && display_line + 10'd2 == {1'b0, ir_r[18:10]};

    wire frame_start = line_event && display_line == 10'd480;

    always @(posedge clk or posedge rst) begin
        if (rst) begin
            state_r      <= STOPPED;
            pc_r         <= 0;
            ir_r         <= 0;
            bus_strobe_r <= 0;
        end else begin
            case (state_r)
                STOPPED: begin
                end

                FETCH: begin
                    bus_strobe_r <= 1;
                    state_r      <= WAIT_FETCH;
                end

                WAIT_FETCH: begin
                    if (bus_ack) begin
                        ir_r         <= bus_rddata;
                        bus_strobe_r <= 0;
                        pc_r         <= pc_r + 15'd1;
                        state_r      <= DECODE;
                    end
                end

                DECODE: begin
                    case (op)
                        3'b000: state_r <= !a_none ? WRITE_A : !b_none ? WRITE_B : ir_r[28] ? WAIT_LINE : FETCH;
                        3'b001,
                        3'b010: state_r <= WRITE_A;
                        3'b011: state_r <= WAITING;
                        3'b100: begin
                            pc_r    <= ir_r[14:0];
                            state_r <= FETCH;
                        end
                        3'b101: state_r <= STOPPED;
                        default: state_r <= FETCH;
                    endcase
                end

                WRITE_A: begin
                    if (granted)
                        state_r <= (is_poke2 || (is_move && !b_none)) ? WRITE_B : next_line ? WAIT_LINE : FETCH;
                end

                WRITE_B: begin
                    if (granted)
                        state_r <= next_line ? WAIT_LINE : FETCH;
                end

                WAITING: begin
                    if (wait_done)
                        state_r <= FETCH;
                end

                WAIT_LINE: begin
                    if (line_event)
                        state_r <= FETCH;
                end
            endcase

            // the start of each frame, at the start of vertical blank: back to the list's start
            if (frame_start || !enabled) begin
                pc_r         <= list_addr;
                bus_strobe_r <= 0;
                state_r      <= enabled ? FETCH : STOPPED;
            end
        end
    end

endmodule
