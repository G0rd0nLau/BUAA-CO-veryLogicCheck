`timescale 1ns / 1ps

module tb_top;
    reg clk = 0;
    reg reset = 1;
    wire [31:0] out;

    top dut(.clk(clk), .reset(reset), .out(out));

    always #5 clk = ~clk;

    initial begin
        repeat (2) @(negedge clk);
        reset = 0;
        repeat (5) @(negedge clk);
        $display("out=%0d", out);
        $finish;
    end
endmodule
