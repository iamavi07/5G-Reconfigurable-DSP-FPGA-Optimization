
# Timing constraints for DE1-SoC research demo
# CLOCK_50 = 50 MHz
# VGA pixel clock = 25 MHz

create_clock -name CLOCK_50 -period 20.000 [get_ports {CLOCK_50}]

create_generated_clock -name VGA_PIXEL_CLK -source [get_ports {CLOCK_50}] -divide_by 2 [get_registers {*|pixel_clk_reg}]

derive_clock_uncertainty

# Asynchronous push-button inputs
set_false_path -from [get_ports {KEY[*]}]

# Status LED outputs
set_false_path -to [get_ports {LEDR[*]}]
