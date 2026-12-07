`timescale 1ns/1ps
module tb_counter;
    logic clk = 0, rst = 1, en = 0, spare = 0;
    logic [3:0] q;
    counter dut (.*);
    always #5 clk = ~clk;
    task tick(int n); repeat (n) @(posedge clk); #1; endtask
    initial begin
        tick(2); rst = 0; en = 1;
        tick(3);
        if (q == 3) $display("FORGE_TEST PASS test_REQ_001_a_counts_up");
        else        $display("FORGE_TEST FAIL test_REQ_001_a_counts_up expected 3 got %0d", q);
        tick(13);
        if (q == 0) $display("FORGE_TEST PASS test_REQ_001_b_wraps_to_zero");
        else        $display("FORGE_TEST FAIL test_REQ_001_b_wraps_to_zero expected 0 got %0d", q);
        en = 0; tick(4);
        if (q == 1) $display("FORGE_TEST PASS test_REQ_001_c_holds_when_disabled");
        else        $display("FORGE_TEST FAIL test_REQ_001_c_holds_when_disabled expected 1 got %0d", q);
        $finish;
    end
endmodule
