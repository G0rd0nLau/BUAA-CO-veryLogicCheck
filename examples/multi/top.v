`timescale 1ns / 1ps

module top(
    input  wire        clk,
    input  wire        reset,
    output wire [31:0] out
);

    wire [31:0] value;

    sub u_sub(
        .clk   (clk),
        .reset (reset),
        .value (value)
    );

    assign out = value;

endmodule
