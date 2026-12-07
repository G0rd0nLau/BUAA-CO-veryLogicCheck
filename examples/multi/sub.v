`timescale 1ns / 1ps

module sub(
    input  wire        clk,
    input  wire        reset,
    output reg  [31:0] value
);

    always @(posedge clk) begin
        if (reset) begin
            value <= 32'b0;
        end else begin
            value <= value + 32'd1;
        end
    end

endmodule
