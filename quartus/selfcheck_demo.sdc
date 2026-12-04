# quartus/selfcheck_demo.sdc
# Timing constraints for the DE1-SoC integrated self-check and VGA demo.
# Board oscillator: 50 MHz.
# VGA pixel clock: 25 MHz (CLOCK_50 divided by 2).

# ----------------------------------------------------------------
# Main board clock
# ----------------------------------------------------------------

create_clock -name CLOCK_50 -period 20.000 [get_ports {CLOCK_50}]

# ----------------------------------------------------------------
# Generated VGA pixel clock
# ----------------------------------------------------------------

create_generated_clock -name VGA_PIXEL_CLK \
    -source [get_ports {CLOCK_50}] \
    -divide_by 2 \
    [get_registers {*|pixel_clk_reg}]

derive_clock_uncertainty

# ----------------------------------------------------------------
# Asynchronous inputs
# ----------------------------------------------------------------

set_false_path -from [get_ports {KEY[*]}]
set_false_path -from [get_ports {SW[*]}]

# ----------------------------------------------------------------
# Status outputs
# ----------------------------------------------------------------

set_false_path -to [get_ports {LEDR[*]}]
set_false_path -to [get_ports {HEX0[*]}]
set_false_path -to [get_ports {HEX1[*]}]
set_false_path -to [get_ports {HEX2[*]}]
set_false_path -to [get_ports {HEX3[*]}]
set_false_path -to [get_ports {HEX4[*]}]
set_false_path -to [get_ports {HEX5[*]}]