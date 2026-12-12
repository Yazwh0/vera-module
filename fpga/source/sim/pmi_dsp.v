// Simulation model for the Radiant pmi_dsp (iCE40UP MAC16) block.
// Wraps the SB_MAC16 model from Yosys (share/yosys/ice40/cells_sim.v),
// which has the same ports and parameters.
module pmi_dsp (
    input  wire        CLK, CE,
    input  wire [15:0] C, A, B, D,
    input  wire        AHOLD, BHOLD, CHOLD, DHOLD,
    input  wire        IRSTTOP, IRSTBOT,
    input  wire        ORSTTOP, ORSTBOT,
    input  wire        OLOADTOP, OLOADBOT,
    input  wire        ADDSUBTOP, ADDSUBBOT,
    input  wire        OHOLDTOP, OHOLDBOT,
    input  wire        CI, ACCUMCI, SIGNEXTIN,
    output wire [31:0] O,
    output wire        CO, ACCUMCO, SIGNEXTOUT);

    parameter [0:0] NEG_TRIGGER              = 0;
    parameter [0:0] C_REG                    = 0;
    parameter [0:0] A_REG                    = 0;
    parameter [0:0] B_REG                    = 0;
    parameter [0:0] D_REG                    = 0;
    parameter [0:0] TOP_8x8_MULT_REG         = 0;
    parameter [0:0] BOT_8x8_MULT_REG         = 0;
    parameter [0:0] PIPELINE_16x16_MULT_REG1 = 0;
    parameter [0:0] PIPELINE_16x16_MULT_REG2 = 0;
    parameter [1:0] TOPOUTPUT_SELECT         = 0;
    parameter [1:0] TOPADDSUB_LOWERINPUT     = 0;
    parameter [0:0] TOPADDSUB_UPPERINPUT     = 0;
    parameter [1:0] TOPADDSUB_CARRYSELECT    = 0;
    parameter [1:0] BOTOUTPUT_SELECT         = 0;
    parameter [1:0] BOTADDSUB_LOWERINPUT     = 0;
    parameter [0:0] BOTADDSUB_UPPERINPUT     = 0;
    parameter [1:0] BOTADDSUB_CARRYSELECT    = 0;
    parameter [0:0] MODE_8x8                 = 0;
    parameter [0:0] A_SIGNED                 = 0;
    parameter [0:0] B_SIGNED                 = 0;

    SB_MAC16 #(
        .NEG_TRIGGER(NEG_TRIGGER), .C_REG(C_REG), .A_REG(A_REG), .B_REG(B_REG), .D_REG(D_REG),
        .TOP_8x8_MULT_REG(TOP_8x8_MULT_REG), .BOT_8x8_MULT_REG(BOT_8x8_MULT_REG),
        .PIPELINE_16x16_MULT_REG1(PIPELINE_16x16_MULT_REG1), .PIPELINE_16x16_MULT_REG2(PIPELINE_16x16_MULT_REG2),
        .TOPOUTPUT_SELECT(TOPOUTPUT_SELECT), .TOPADDSUB_LOWERINPUT(TOPADDSUB_LOWERINPUT),
        .TOPADDSUB_UPPERINPUT(TOPADDSUB_UPPERINPUT), .TOPADDSUB_CARRYSELECT(TOPADDSUB_CARRYSELECT),
        .BOTOUTPUT_SELECT(BOTOUTPUT_SELECT), .BOTADDSUB_LOWERINPUT(BOTADDSUB_LOWERINPUT),
        .BOTADDSUB_UPPERINPUT(BOTADDSUB_UPPERINPUT), .BOTADDSUB_CARRYSELECT(BOTADDSUB_CARRYSELECT),
        .MODE_8x8(MODE_8x8), .A_SIGNED(A_SIGNED), .B_SIGNED(B_SIGNED)
    ) mac (
        .CLK(CLK), .CE(CE), .C(C), .A(A), .B(B), .D(D),
        .AHOLD(AHOLD), .BHOLD(BHOLD), .CHOLD(CHOLD), .DHOLD(DHOLD),
        .IRSTTOP(IRSTTOP), .IRSTBOT(IRSTBOT), .ORSTTOP(ORSTTOP), .ORSTBOT(ORSTBOT),
        .OLOADTOP(OLOADTOP), .OLOADBOT(OLOADBOT), .ADDSUBTOP(ADDSUBTOP), .ADDSUBBOT(ADDSUBBOT),
        .OHOLDTOP(OHOLDTOP), .OHOLDBOT(OHOLDBOT), .CI(CI), .ACCUMCI(ACCUMCI), .SIGNEXTIN(SIGNEXTIN),
        .O(O), .CO(CO), .ACCUMCO(ACCUMCO), .SIGNEXTOUT(SIGNEXTOUT));

endmodule
