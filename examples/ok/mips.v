`timescale 1ns / 1ps

module mips(
    input  wire        clk,
    input  wire        reset
);

    reg  [31:0] pc;
    reg  [31:0] grf [0:31];
    wire [31:0] next_pc;

    assign next_pc = pc + 32'd4;

    integer i;
    initial begin
        for (i = 0; i < 32; i = i + 1) begin
            grf[i] = 32'b0;
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            pc <= 32'h0000_3000;
        end else begin
            pc       <= next_pc;
            grf[1]   <= pc;
        end
    end

endmodule
