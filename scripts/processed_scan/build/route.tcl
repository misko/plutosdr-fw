set root [file normalize [lindex $argv 0]]
set runs $root/hdl/projects/pluto
cd $runs
open_project pluto.xpr
config_ip_cache -disable_cache
if {[file exists $root/adi-single]} {
    set bd [get_files */system.bd]
    open_bd_design $bd
    set transceiver [get_bd_cells axi_ad9361]
    if {[get_property CONFIG.MODE_1R1T $transceiver] != 0} {error "unexpected reference topology"}
    set_property CONFIG.MODE_1R1T 1 $transceiver
    if {[file exists $root/native-fdd]} {
        set_property CONFIG.TDD_DISABLE 1 $transceiver
        if {![llength [get_bd_cells axi_tdd_0]]} {error "board TDD missing"}
    }
    validate_bd_design
    save_bd_design
    generate_target all $bd
    export_ip_user_files -of_objects $bd -no_script -sync -force -quiet
}
set detector system_i_frame_sync_0_synth_1
reset_run impl_1
reset_run synth_1
reset_run $detector
set synth_directive [expr {[file exists $root/compact-edge] ? "AreaOptimized_medium" : "Default"}]
set_property STEPS.SYNTH_DESIGN.ARGS.DIRECTIVE $synth_directive [get_runs $detector]
set_property STEPS.SYNTH_DESIGN.ARGS.CONTROL_SET_OPT_THRESHOLD 16 [get_runs $detector]
set_property STEPS.OPT_DESIGN.ARGS.DIRECTIVE Default [get_runs impl_1]
set_property STEPS.PLACE_DESIGN.ARGS.DIRECTIVE ExtraPostPlacementOpt [get_runs impl_1]
set_property STEPS.POWER_OPT_DESIGN.IS_ENABLED false [get_runs impl_1]
set_property STEPS.POST_PLACE_POWER_OPT_DESIGN.IS_ENABLED false [get_runs impl_1]
proc run_checked {name {step {}}} {
    set command [list launch_runs $name -jobs 1]
    if {$step ne {}} {lappend command -to_step $step}
    {*}$command
    wait_on_run $name
    if {![string match "*Complete!" [get_property STATUS [get_runs $name]]]} {error "$name failed"}
}
if {[file exists $root/adi-single]} {
    set adi system_axi_ad9361_0_synth_1
    reset_run $adi
    run_checked $adi
}
if {[file exists $root/fixed-gain]} {
    set gain system_i_tandem_agc_0_synth_1
    reset_run $gain
    run_checked $gain
}
run_checked $detector
run_checked synth_1
run_checked impl_1 write_bitstream
open_run impl_1
report_utilization -hierarchical -file $root/utilization.rpt
report_timing_summary -file $root/timing.rpt
report_route_status -file $root/route.rpt
report_cdc -details -file $root/cdc.rpt
foreach mode {setup hold} {
    set margin [get_property SLACK [get_timing_paths -$mode -max_paths 1]]
    if {$margin < 0} {error "negative $mode $margin"}
}
if {[llength [get_nets -hierarchical -filter {ROUTE_STATUS == "UNROUTED" || ROUTE_STATUS == "PARTIAL"}]]} {
    error {incomplete FPGA routing}
}
write_hw_platform -fixed -force -include_bit -file $root/processed.xsa
puts SCN1_ROUTE_PASS
