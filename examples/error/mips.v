`timescale 1ns / 1ps

// 这个文件故意包含语法错误，用来演示检查器的报错效果。
module mips(
    input  wire        clk,
    input  wire        reset
);

    reg [31:0] pc
    reg [31:0] grf [0:31];

    always @(posedge clk) begin
        if (reset) begin
            pc <= 32'h0000_3000;
        end else begin
            pc <= pc + 32'd4;
            grf[1] <= pc
        end
    end

endmodule
