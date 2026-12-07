`timescale 1ns/1ps
// 4-bit counter with enable; wraps from 15 to 0.
module counter (
    input  logic       clk,
    input  logic       rst,
    input  logic       en,
    input  logic       spare,   // unused on purpose: produces a synthesis warning for the reader tests
    output logic [3:0] q
);
    always_ff @(posedge clk) begin
        if (rst)      q <= 4'd0;
        else if (en)  q <= q + 4'd1;
    end
endmodule
