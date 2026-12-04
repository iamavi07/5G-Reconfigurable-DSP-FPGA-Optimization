`timescale 1ns/1ps
module tb_vga_capture_ram;
    localparam integer DEPTH = 1024;
    logic clk = 1'b0, rst_n = 1'b0, iq_valid = 1'b0;
    logic [15:0] iq_i_out = 16'd0, iq_q_out = 16'd0;
    logic capture_done;
    logic [9:0] sample_addr = 10'd0;
    logic sample_rd_en = 1'b0;
    logic signed [12:0] sample_i, sample_q;
    integer k, errors = 0;
    integer signed expected_i, expected_q;
    always #10 clk = ~clk;

    iq_dac_capture_replay #(.DEPTH(DEPTH), .REPLAY_DIV(2)) dut (
        .clk(clk), .rst_n(rst_n), .iq_valid(iq_valid),
        .iq_i_out(iq_i_out), .iq_q_out(iq_q_out),
        .dac_i(), .dac_q(), .capture_done(capture_done),
        .sample_addr(sample_addr), .sample_rd_en(sample_rd_en),
        .sample_i(sample_i), .sample_q(sample_q)
    );

    function automatic integer signed pattern_i(input integer n);
        pattern_i = ((n * 37) % 3001) - 1500;
    endfunction
    function automatic integer signed pattern_q(input integer n);
        pattern_q = ((n * 53) % 2801) - 1400;
    endfunction

    initial begin
        $display("VGA capture RAM test: DEPTH=%0d", DEPTH);
        repeat (4) @(posedge clk);
        @(negedge clk); rst_n = 1'b1;

        for (k = 0; k < DEPTH; k = k + 1) begin
            @(negedge clk);
            iq_valid = 1'b1;
            iq_i_out = pattern_i(k) <<< 3;
            iq_q_out = pattern_q(k) <<< 3;
            @(posedge clk);
        end

        @(negedge clk);
        iq_valid = 1'b0;
        iq_i_out = 16'd0;
        iq_q_out = 16'd0;
        wait (capture_done === 1'b1);
        $display("Capture complete. Starting VGA RAM readback.");

        for (k = 0; k < DEPTH; k = k + 1) begin
            @(negedge clk);
            sample_addr = k[9:0];
            sample_rd_en = 1'b1;
            @(posedge clk);
            #1;
            expected_i = pattern_i(k);
            expected_q = pattern_q(k);
            if ($signed(sample_i) !== expected_i || $signed(sample_q) !== expected_q) begin
                if (errors < 20)
                    $display("FAIL addr=%0d I=%0d expected_I=%0d Q=%0d expected_Q=%0d",
                             k, $signed(sample_i), expected_i, $signed(sample_q), expected_q);
                errors = errors + 1;
            end
        end

        @(negedge clk); sample_rd_en = 1'b0;
        if (errors == 0)
            $display("PASS: all %0d VGA I/Q RAM samples read back correctly.", DEPTH);
        else
            $display("FAIL: %0d mismatches across %0d VGA samples.", errors, DEPTH);
        $finish;
    end

    initial begin
        #1000000;
        $display("TIMEOUT: test did not complete.");
        $finish;
    end
endmodule
