
module vga_waveform_display (
    input  logic        clk_50,
    input  logic        rst_n,

    // Capture status
    input  logic        capture_done,

    // Synchronous I/Q sample data from capture memory
    input  logic signed [12:0] sample_i,
    input  logic signed [12:0] sample_q,

    // Capture memory read interface
    output logic [9:0] sample_addr,
    output logic       sample_rd_en,

    // VGA outputs
    output logic       VGA_CLK,
    output logic       VGA_HS,
    output logic       VGA_VS,
    output logic       VGA_BLANK_N,
    output logic       VGA_SYNC_N,

    output logic [7:0] VGA_R,
    output logic [7:0] VGA_G,
    output logic [7:0] VGA_B
);

    // ------------------------------------------------------------
    // VGA 640 x 480 @ 60 Hz (DE1-SoC specified 25 MHz pixel clock)
    // ------------------------------------------------------------

    localparam int H_ACTIVE = 640;
    localparam int H_FRONT  = 16;
    localparam int H_SYNC   = 96;
    localparam int H_BACK   = 48;
    localparam int H_TOTAL  = 800;

    localparam int V_ACTIVE = 480;
    localparam int V_FRONT  = 10;
    localparam int V_SYNC   = 2;
    localparam int V_BACK   = 33;
    localparam int V_TOTAL  = 525;

    // ------------------------------------------------------------
    // 50 MHz to 25 MHz pixel clock divider
    // ------------------------------------------------------------

    logic pixel_clk_reg;

    assign VGA_CLK = pixel_clk_reg;

    // Advance VGA timing and sample reads on the falling
    // edge of the generated pixel clock.
    assign sample_rd_en =
        pixel_clk_reg &&
        (h_count < H_ACTIVE) &&
        (v_count < V_ACTIVE) &&
        capture_done;

    // ------------------------------------------------------------
    // Horizontal and vertical counters
    // ------------------------------------------------------------

    logic [9:0] h_count;
    logic [9:0] v_count;

    // One-pixel pipeline registers
    logic [9:0] h_pipe;
    logic [9:0] v_pipe;

    logic active_pipe;
    logic capture_pipe;

    logic hs_pipe;
    logic vs_pipe;

    // ------------------------------------------------------------
    // Sample memory address
    // Display first 640 captured samples.
    // ------------------------------------------------------------

    always_comb begin
        if (h_count < H_ACTIVE)
            sample_addr = h_count;
        else
            sample_addr = 10'd0;
    end

    // ------------------------------------------------------------
    // VGA timing generator
    // ------------------------------------------------------------

    always_ff @(posedge clk_50 or negedge rst_n) begin

        if (!rst_n) begin

            pixel_clk_reg <= 1'b0;

            h_count <= 10'd0;
            v_count <= 10'd0;

            h_pipe <= 10'd0;
            v_pipe <= 10'd0;

            active_pipe <= 1'b0;
            capture_pipe <= 1'b0;

            hs_pipe <= 1'b1;
            vs_pipe <= 1'b1;

        end
        else begin

            pixel_clk_reg <= ~pixel_clk_reg;

            // Update pixel coordinates on the falling
            // edge of the VGA pixel clock.
            if (pixel_clk_reg) begin

                h_pipe <= h_count;
                v_pipe <= v_count;

                active_pipe <=
                    (h_count < H_ACTIVE) &&
                    (v_count < V_ACTIVE);

                capture_pipe <= capture_done;

                // Horizontal negative sync
                hs_pipe <= ~(
                    (h_count >= H_ACTIVE + H_FRONT) &&
                    (h_count < H_ACTIVE + H_FRONT + H_SYNC)
                );

                // Vertical negative sync
                vs_pipe <= ~(
                    (v_count >= V_ACTIVE + V_FRONT) &&
                    (v_count < V_ACTIVE + V_FRONT + V_SYNC)
                );

                // Horizontal counter
                if (h_count == H_TOTAL - 1) begin

                    h_count <= 10'd0;

                    // Vertical counter
                    if (v_count == V_TOTAL - 1)
                        v_count <= 10'd0;
                    else
                        v_count <= v_count + 1'b1;

                end
                else begin
                    h_count <= h_count + 1'b1;
                end

            end
        end
    end

    // ------------------------------------------------------------
    // VGA synchronization outputs
    // ------------------------------------------------------------

    assign VGA_HS = hs_pipe;
    assign VGA_VS = vs_pipe;

    assign VGA_BLANK_N = active_pipe && capture_pipe;

    // Composite sync is not used; separate H/V sync is provided.
    assign VGA_SYNC_N = 1'b0;

    // ------------------------------------------------------------
    // Convert signed I/Q samples into vertical pixel positions
    // ------------------------------------------------------------

    logic signed [8:0] i_sample_scaled;
    logic signed [8:0] q_sample_scaled;

    logic signed [9:0] i_y_calc;
    logic signed [9:0] q_y_calc;

    logic [9:0] i_y_pos;
    logic [9:0] q_y_pos;

    always_comb begin

        // 13-bit signed input shifted right by 5.
        // Approximate display amplitude range: +/-128 pixels.

        i_sample_scaled = {{1{sample_i[12]}}, sample_i[12:5]};
        q_sample_scaled = {{1{sample_q[12]}}, sample_q[12:5]};

        i_y_calc = 10'sd240 - i_sample_scaled;
        q_y_calc = 10'sd240 - q_sample_scaled;

        i_y_pos = i_y_calc;
        q_y_pos = q_y_calc;

    end

    // ------------------------------------------------------------
    // Detect I and Q waveform pixels
    // ------------------------------------------------------------

    logic i_trace;
    logic q_trace;

    always_comb begin

        i_trace = 1'b0;
        q_trace = 1'b0;

        if (active_pipe && capture_pipe) begin

            // I waveform: green
            if (
                (v_pipe >= i_y_pos ? v_pipe - i_y_pos :
                                     i_y_pos - v_pipe) <= 10'd1
            )
                i_trace = 1'b1;

            // Q waveform: cyan
            if (
                (v_pipe >= q_y_pos ? v_pipe - q_y_pos :
                                     q_y_pos - v_pipe) <= 10'd1
            )
                q_trace = 1'b1;

        end
    end

    // ------------------------------------------------------------
    // Grid and waveform rendering
    // ------------------------------------------------------------

    always_comb begin

        VGA_R = 8'd0;
        VGA_G = 8'd0;
        VGA_B = 8'd0;

        if (active_pipe && capture_pipe) begin

            // I and Q overlap: white
            if (i_trace && q_trace) begin

                VGA_R = 8'hFF;
                VGA_G = 8'hFF;
                VGA_B = 8'hFF;

            end

            // I waveform: green
            else if (i_trace) begin

                VGA_R = 8'h00;
                VGA_G = 8'hFF;
                VGA_B = 8'h00;

            end

            // Q waveform: cyan
            else if (q_trace) begin

                VGA_R = 8'h00;
                VGA_G = 8'hFF;
                VGA_B = 8'hFF;

            end

            // Horizontal and vertical reference axes
            else if (
                (v_pipe == 10'd240) ||
                (h_pipe == 10'd32)
            ) begin

                VGA_R = 8'h80;
                VGA_G = 8'h80;
                VGA_B = 8'h80;

            end

            // Background grid
            else if (
                (h_pipe[6:0] == 7'd0) ||
                (v_pipe[5:0] == 6'd0)
            ) begin

                VGA_R = 8'h18;
                VGA_G = 8'h18;
                VGA_B = 8'h30;

            end

        end

    end

endmodule
