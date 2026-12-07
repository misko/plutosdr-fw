set d [lindex $argv 0]
set_property include_dirs [list $d] [current_fileset]
read_verilog $d/id_d24_decode.v
synth_design -mode out_of_context -top id_d24_decode -part xc7z010clg400-1 -flatten_hierarchy rebuilt
create_clock -name sys -period 8.135 [get_ports clk]
opt_design
place_design
phys_opt_design
route_design
report_utilization -file placed-util.txt
report_timing_summary -file placed-timing.txt
