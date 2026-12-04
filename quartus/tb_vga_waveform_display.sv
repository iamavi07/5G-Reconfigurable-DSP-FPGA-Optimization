`timescale 1ns/1ps
module tb_vga_waveform_display;

    logic clk_50 = 1'b0;
    logic rst_n = 1'b0;
    logic capture_done = 1'b0;

    logic [9:0] sample_addr;
    logic sample_rd_en;
    logic signed [12:0] sample_i = 13'sd0;
    logic signed [12:0] sample_q = 13'sd0;

    logic VGA_CLK, VGA_HS, VGA_VS, VGA_BLANK_N, VGA_SYNC_N;
    logic [7:0] VGA_R, VGA_G, VGA_B;

    logic signed [12:0] mem_i [0:1023];
    logic signed [12:0] mem_q [0:1023];

    integer n;
    integer errors = 0;
    logic green_seen = 1'b0;
    logic cyan_seen = 1'b0;
    logic hsync_seen = 1'b0;
    logic vsync_seen = 1'b0;

    always #10 clk_50 = ~clk_50;

    vga_waveform_display dut (
        .clk_50(clk_50),
        .rst_n(rst_n),
        .capture_done(capture_done),
        .sample_i(sample_i),
        .sample_q(sample_q),
        .sample_addr(sample_addr),
        .sample_rd_en(sample_rd_en),
        .VGA_CLK(VGA_CLK),
        .VGA_HS(VGA_HS),
        .VGA_VS(VGA_VS),
        .VGA_BLANK_N(VGA_BLANK_N),
        .VGA_SYNC_N(VGA_SYNC_N),
        .VGA_R(VGA_R),
        .VGA_G(VGA_G),
        .VGA_B(VGA_B)
    );

    // Model the synchronous read interface used by the VGA RAMs.
    always_ff @(posedge clk_50) begin
        if (sample_rd_en) begin
            sample_i <= mem_i[sample_addr];
            sample_q <= mem_q[sample_addr];
        end
    end

    initial begin
        for (n = 0; n < 1024; n = n + 1) begin
            mem_i[n] = 13'sd0;
            mem_q[n] = 13'sd0;
        end

        // At x=100: I should appear at y=200, Q at y=260.
        mem_i[100] = 13'sd1280;   // signed [12:5] = +40; y = 240 - 40
        mem_q[100] = -13'sd640;  // signed [12:5] = -20; y = 240 - (-20)

        $display("Starting VGA waveform renderer test.");
        repeat (4) @(posedge clk_50);
        @(negedge clk_50);
        rst_n = 1'b1;
        capture_done = 1'b1;

        // Observe slightly more than one complete 800x525 frame.
        repeat (850000) begin
            @(negedge clk_50);

            if (dut.active_pipe && dut.capture_pipe &&
                dut.h_pipe == 10'd100 && dut.v_pipe == 10'd200) begin
                if ({VGA_R, VGA_G, VGA_B} === 24'h00FF00) begin
                    if (!green_seen) $display("PASS: I trace green at (100,200).");
                    green_seen = 1'b1;
                end else begin
                    if (errors < 10)
                        $display("FAIL: expected green at (100,200), RGB=%06h",
                                 {VGA_R, VGA_G, VGA_B});
                    errors = errors + 1;
                end
            end

            if (dut.active_pipe && dut.capture_pipe &&
                dut.h_pipe == 10'd100 && dut.v_pipe == 10'd260) begin
                if ({VGA_R, VGA_G, VGA_B} === 24'h00FFFF) begin
                    if (!cyan_seen) $display("PASS: Q trace cyan at (100,260).");
                    cyan_seen = 1'b1;
                end else begin
                    if (errors < 10)
                        $display("FAIL: expected cyan at (100,260), RGB=%06h",
                                 {VGA_R, VGA_G, VGA_B});
                    errors = errors + 1;
                end
            end

            if (dut.h_pipe == 10'd700 && dut.v_pipe == 10'd100 && VGA_HS == 1'b0)
                hsync_seen = 1'b1;

            if (dut.h_pipe == 10'd10 && dut.v_pipe == 10'd490 && VGA_VS == 1'b0)
                vsync_seen = 1'b1;
        end

        if (!green_seen) begin
            $display("FAIL: green I trace was not detected.");
            errors = errors + 1;
        end
        if (!cyan_seen) begin
            $display("FAIL: cyan Q trace was not detected.");
            errors = errors + 1;
        end
        if (!hsync_seen) begin
            $display("FAIL: horizontal sync pulse was not detected.");
            errors = errors + 1;
        end
        if (!vsync_seen) begin
            $display("FAIL: vertical sync pulse was not detected.");
            errors = errors + 1;
        end

        if (VGA_SYNC_N !== 1'b0) begin
            $display("FAIL: VGA_SYNC_N should be tied low.");
            errors = errors + 1;
        end

        if (errors == 0)
            $display("PASS: VGA renderer generated I/Q traces and sync signals.");
        else
            $display("FAIL: VGA renderer test found %0d errors.", errors);

        $finish;
    end

    initial begin
        #20000000;
        $display("TIMEOUT: VGA renderer test did not finish.");
        $finish;
    end
endmodule
