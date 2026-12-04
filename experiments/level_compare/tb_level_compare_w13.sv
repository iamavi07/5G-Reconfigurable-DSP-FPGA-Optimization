`timescale 1ns/1ps
module tb_level_compare_w13;
logic clk=0,rst_n=0,in_valid=0,force_top=0; logic [12:0] mag_in=0; logic valid_ref,sat_ref,valid_dut,sat_dut; logic [2:0] level_ref,level_dut; logic [12:0] t_ref,t_dut; integer a,f,errors=0,checks=0; always #5 clk=~clk;
level_select_ref #(.W(13),.N_LEVELS(4),.LVL_W(3)) r(.clk,.rst_n,.in_valid,.force_top,.mag_in,.out_valid(valid_ref),.sat_flag_lvl(sat_ref),.level_out(level_ref),.t_out(t_ref)); level_select_opt #(.W(13),.N_LEVELS(4),.LVL_W(3)) d(.clk,.rst_n,.in_valid,.force_top,.mag_in,.out_valid(valid_dut),.sat_flag_lvl(sat_dut),.level_out(level_dut),.t_out(t_dut));
initial begin repeat(2) @(negedge clk); rst_n=1; in_valid=1; for(f=0;f<2;f=f+1) begin force_top=f; for(a=0;a<8192;a=a+1) begin mag_in=a; @(posedge clk); #1; checks=checks+1; if({valid_ref,level_ref,t_ref,sat_ref} !== {valid_dut,level_dut,t_dut,sat_dut}) begin errors=errors+1; if(errors<=10) $display("MISMATCH a=%0d force=%0b",mag_in,force_top); end @(negedge clk); end end in_valid=0; if(errors==0) $display("PASS: %0d comparisons",checks); else $display("FAIL: %0d mismatches in %0d comparisons",errors,checks); $finish; end endmodule



