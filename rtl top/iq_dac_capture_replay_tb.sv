`timescale 1ns/1ps

module iq_dac_capture_replay_tb;

    logic clk;
    logic rst_n;
    logic iq_valid;
    logic [15:0] iq_i_out;
    logic [15:0] iq_q_out;

    logic [3:0] dac_i;
    logic [3:0] dac_q;
    logic capture_done;

    integer i;
    integer errors;

    logic [3:0] expected_i [0:3];
    logic [3:0] expected_q [0:3];

    iq_dac_capture_replay #(
        .DEPTH(4),
        .REPLAY_DIV(2)
    ) dut (
        .clk(clk),
        .rst_n(rst_n),
        .iq_valid(iq_valid),
        .iq_i_out(iq_i_out),
        .iq_q_out(iq_q_out),
        .dac_i(dac_i),
        .dac_q(dac_q),
        .capture_done(capture_done)
    );

    initial clk = 0;
    always #10 clk = ~clk;

    initial begin

        errors = 0;

        expected_i[0] = 4'h8;
        expected_i[1] = 4'h9;
        expected_i[2] = 4'h0;
        expected_i[3] = 4'h7;

        expected_q[0] = 4'h7;
        expected_q[1] = 4'h0;
        expected_q[2] = 4'h9;
        expected_q[3] = 4'h8;

        rst_n = 0;
        iq_valid = 0;
        iq_i_out = 0;
        iq_q_out = 0;

        repeat (3) @(posedge clk);
        @(negedge clk);
        rst_n = 1;

        $display("Starting capture test...");

        for (i = 0; i < 4; i = i + 1) begin
            @(negedge clk);
            iq_valid = 1;

            case (i)
                0: begin iq_i_out = 16'h0000; iq_q_out = 16'hF000; end
                1: begin iq_i_out = 16'h1000; iq_q_out = 16'h8000; end
                2: begin iq_i_out = 16'h8000; iq_q_out = 16'h1000; end
                3: begin iq_i_out = 16'hF000; iq_q_out = 16'h0000; end
            endcase

            @(posedge clk);
        end

        @(negedge clk);
        iq_valid = 0;

        wait (capture_done == 1'b1);

        $display("Capture completed. Starting replay test...");

        for (i = 0; i < 8; i = i + 1) begin

            repeat (2) @(posedge clk);
            #1;

            if (dac_i !== expected_i[i % 4] ||
                dac_q !== expected_q[i % 4]) begin

                $display("FAIL: Sample %0d | I=%h expected=%h | Q=%h expected=%h",
                    i, dac_i, expected_i[i % 4],
                    dac_q, expected_q[i % 4]);

                errors = errors + 1;
            end
            else begin
                $display("PASS: Sample %0d | I=%h | Q=%h",
                    i, dac_i, dac_q);
            end
        end

        if (errors == 0)
            $display("TEST PASSED: All replay samples are correct.");
        else
            $display("TEST FAILED: %0d errors detected.", errors);

        $finish;
    end

endmodule