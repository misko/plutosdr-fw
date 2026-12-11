lassign $argv board out checks
open_checkpoint $board/system_top_routed.dcp
source $checks
inspect_timing_receiver $out
set fd [open $out/acquisition-cells.txt w]
foreach {pattern kind expected} {*/folded/coeff_reg RAMB18E1 1 */folded/folded_reg_* RAMB36E1 3 */folded/product_reg* DSP48E1 1} {
    set cells [get_cells -quiet -hierarchical -filter "REF_NAME == $kind && NAME =~ $pattern"]
    if {[llength $cells] != $expected} {error "Physical fold path $pattern expected $expected cells, saw [llength $cells]"}
    puts $fd "$pattern [llength $cells] $cells"
}
# Trace the new blind phase into actual state and timestamp endpoints.
foreach {reg_name consumers} {
    switch_grid {half_sample_reg second_grid_reg}
    second_grid {phase_reg}
} {
    set ffs [get_cells -quiet -hierarchical -filter "REF_NAME =~ FD* && NAME =~ */folded/${reg_name}_reg*"]
    if {![llength $ffs]} {error "No routed blind phase register $reg_name"}
    set pins [get_pins -of_objects $ffs -filter {REF_PIN_NAME == Q}]
    set endpoints [all_fanout -flat -endpoints_only -from $pins]
    foreach consumer $consumers {
        set hits [lsearch -all -inline -glob $endpoints "*/folded/${consumer}*/*"]
        if {![llength $hits]} {error "No routed $reg_name to $consumer path"}
        puts $fd "$reg_name->$consumer [llength $hits] $hits"
    }
}
close $fd
puts NATIVE_RECEIVER_BINDING_PASS
