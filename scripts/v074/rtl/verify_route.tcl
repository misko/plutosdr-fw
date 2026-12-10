report_utilization -file $out/utilization.rpt
report_utilization -hierarchical -file $out/hierarchical.rpt
report_timing_summary -file $out/timing.rpt
report_route_status -file $out/route.rpt
report_drc -file $out/drc.rpt
report_cdc -details -file $out/cdc.rpt
check_timing -verbose -file $out/constraints.rpt
report_clock_interaction -file $out/clocks.rpt
set gate_file [open $out/forecast-cells.txt w]
set forecast [get_cells -hierarchical -quiet -filter {IS_PRIMITIVE && NAME =~ "*forecast*"}]
puts $gate_file "forecast_primitives [llength $forecast]"
foreach {name pat} {history "*forecast*signs_reg*" templates "*forecast*coeffs*masks_reg*" angle "*forecast*angle_table*data_reg*"} {
  set pr [get_cells -hierarchical -quiet -filter "REF_NAME =~ RAMB* && NAME =~ \"$pat\""]
  puts $gate_file "$name $pr"
  if {[llength $pr]!=1} {close $gate_file; error "Expected exactly one routed $name block RAM, got $pr"}
}
set row [get_cells -quiet -hierarchical -filter {REF_NAME =~ FD* && NAME =~ "*row_guided_reg"}]
if {[llength $row] != 1} {close $gate_file; error "missing stored forecast provenance"}
set sources [all_fanin -quiet -flat -startpoints_only -to [get_pins $row/D]]
set destinations [all_fanout -quiet -flat -endpoints_only -from [get_pins $row/Q]]
if {[lsearch -glob $sources "*forecast/publish_reg/C"] < 0 ||
    [lsearch -glob $destinations "*record_mem_reg*/DI*"] < 0} {
    close $gate_file
    error "no routed forecast publication path into sealed row BRAM"
}
puts $gate_file "forecast_source [lsearch -inline -glob $sources *forecast/publish_reg/C]"
puts $gate_file "row_record_ports [lsearch -all -inline -glob $destinations *record_mem_reg*/DI*]"
close $gate_file
if {[llength $forecast] < 50} {error "forecast search primitive set absent"}
foreach mode {setup hold} {
    set margin [get_property SLACK [get_timing_paths -$mode -max_paths 1]]
    puts "FULL_DEVICE_MARGIN $mode $margin"; if {$margin < 0} {error "negative $mode slack"}
}
if {[llength [get_nets -hierarchical -filter {ROUTE_STATUS=="UNROUTED" || ROUTE_STATUS=="PARTIAL"}]]} {error {incomplete route}}
puts FULL_DEVICE_ROUTE_PASS
# Trace the additional qualifier into acceptance and its row flag to the record memory.
set binding [open $out/strong-binding.txt w]
proc evidence {channel name values} {
    puts $channel "$name [llength $values] $values"
    if {![llength $values]} {error "Missing routed strong checker evidence $name"}
}
set core [get_cells -hierarchical -quiet -filter {IS_PRIMITIVE && NAME =~ "*strong_check*"}]
evidence $binding strong_primitives $core
set rom [get_cells -quiet -hierarchical -filter {REF_NAME =~ RAMB* && NAME =~ "*strong_check*templates*"}]
set ram [get_cells -quiet -hierarchical -filter {REF_NAME =~ RAMB* && NAME =~ "*strong_check*samples*"}]
evidence $binding coefficients_bram $rom
evidence $binding captured_symbols_bram $ram
set ff [get_cells -quiet -hierarchical -filter {REF_NAME =~ FD* && NAME =~ "*strong_check*qualified_reg*"}]
set pins [get_pins -quiet -of_objects $ff -filter {REF_PIN_NAME == "Q"}]
set path [all_fanout -flat -endpoints_only -from $pins]
evidence $binding qualified_to_inflight [lsearch -all -inline -glob $path "*in_flight_reg/*"]
set rowflag [get_cells -quiet -hierarchical -filter {REF_NAME =~ FD* && NAME =~ "*row_strong_reg*"}]
set flagpins [get_pins -quiet -of_objects $rowflag -filter {REF_PIN_NAME == "Q"}]
set flags [all_fanout -flat -endpoints_only -from $flagpins]
evidence $binding flag_to_row_memory [lsearch -all -inline -glob $flags "*record_mem_reg*/DI*"]
close $binding
source [file join [file dirname [info script]] shared_dsp.tcl]
