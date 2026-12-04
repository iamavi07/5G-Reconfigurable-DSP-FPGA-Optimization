
module iq_dac_capture_replay #(
    parameter int DEPTH = 1024,
    parameter int REPLAY_DIV = 500
) (
    input  logic        clk,
    input  logic        rst_n,
    input  logic        iq_valid,
    input  logic [15:0] iq_i_out,
    input  logic [15:0] iq_q_out,

    output logic [3:0]  dac_i,
    output logic [3:0]  dac_q,
    output logic        capture_done,

    // VGA sample memory read interface
    input  logic [9:0]  sample_addr,
    input  logic        sample_rd_en,
    output logic signed [12:0] sample_i,
    output logic signed [12:0] sample_q
);

    localparam int ADDR_W = $clog2(DEPTH);

    typedef enum logic {
        CAPTURE,
        REPLAY
    } state_t;

    state_t state;

    // --------------------------------------------------------
    // Existing DAC capture/replay memories
    // --------------------------------------------------------

    logic signed [12:0] mem_i [0:DEPTH-1];
    logic signed [12:0] mem_q [0:DEPTH-1];

    logic [ADDR_W-1:0] wr_addr;
    logic [ADDR_W-1:0] rd_addr;
    logic [31:0] replay_count;

    // --------------------------------------------------------
    // VGA dual-port RAM signals
    // --------------------------------------------------------

    logic vga_wr_en;

    logic [12:0] mem_i_vga_q;
    logic [12:0] mem_q_vga_q;

    assign vga_wr_en = rst_n && (state == CAPTURE) && iq_valid;

    // --------------------------------------------------------
    // VGA I sample RAM
    // Port A: synchronous write
    // Port B: synchronous read
    // --------------------------------------------------------

    vga_i_ram u_vga_i_ram (
        .clock      (clk),
        .data       (iq_i_out[15:3]),
        .rdaddress  (sample_addr),
        .rden       (sample_rd_en),
        .wraddress  (wr_addr),
        .wren       (vga_wr_en),
        .q          (mem_i_vga_q)
    );

    // --------------------------------------------------------
    // VGA Q sample RAM
    // Port A: synchronous write
    // Port B: synchronous read
    // --------------------------------------------------------

    vga_q_ram u_vga_q_ram (
        .clock      (clk),
        .data       (iq_q_out[15:3]),
        .rdaddress  (sample_addr),
        .rden       (sample_rd_en),
        .wraddress  (wr_addr),
        .wren       (vga_wr_en),
        .q          (mem_q_vga_q)
    );

    // --------------------------------------------------------
    // VGA sample outputs
    // --------------------------------------------------------

    assign sample_i = rst_n ? $signed(mem_i_vga_q) : 13'sd0;
    assign sample_q = rst_n ? $signed(mem_q_vga_q) : 13'sd0;

    // --------------------------------------------------------
    // Existing DAC capture and replay state machine
    // --------------------------------------------------------

    always_ff @(posedge clk or negedge rst_n) begin

        if (!rst_n) begin

            state        <= CAPTURE;
            wr_addr      <= '0;
            rd_addr      <= '0;
            replay_count <= '0;

            dac_i        <= 4'd8;
            dac_q        <= 4'd8;

            capture_done <= 1'b0;

        end
        else begin

            case (state)

                CAPTURE: begin

                    if (iq_valid) begin

                        mem_i[wr_addr] <= $signed(iq_i_out[15:3]);
                        mem_q[wr_addr] <= $signed(iq_q_out[15:3]);

                        if (wr_addr == DEPTH-1) begin

                            wr_addr      <= '0;
                            rd_addr      <= '0;
                            replay_count <= '0;

                            capture_done <= 1'b1;
                            state        <= REPLAY;

                        end
                        else begin

                            wr_addr <= wr_addr + 1'b1;

                        end

                    end

                end

                REPLAY: begin

                    if (replay_count == REPLAY_DIV-1) begin

                        replay_count <= '0;

                        dac_i <= mem_i[rd_addr][12:9] ^ 4'b1000;
                        dac_q <= mem_q[rd_addr][12:9] ^ 4'b1000;

                        if (rd_addr == DEPTH-1)
                            rd_addr <= '0;
                        else
                            rd_addr <= rd_addr + 1'b1;

                    end
                    else begin

                        replay_count <= replay_count + 1'b1;

                    end

                end

            endcase

        end

    end

endmodule
