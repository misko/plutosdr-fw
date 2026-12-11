# Usage: vivado -mode batch -source build.tcl -tclargs synth|route STAGING_DIRECTORY [REFERENCE_DCP]
set mode [lindex $argv 0]
set root [file normalize [lindex $argv 1]]
set board $root/hdl/projects/pluto
set name system_i_frame_sync_0
set gen $board/pluto.gen/sources_1/bd/system/ip/$name
set part xc7z010clg400-1
if {[version -short] ne "2022.2"} {error "This release uses Vivado 2022.2"}
create_project -in_memory -part $part
if {$mode eq "route"} {set_property design_mode GateLvl [current_fileset]}
set_param project.singleFileAddWarning.threshold 0
set_param project.compositeFile.enableAutoGeneration 0
set_property XPM_LIBRARIES {XPM_CDC XPM_FIFO XPM_MEMORY} [current_project]
set_property ip_repo_paths [list $root/hdl/library $root/hdl-quantulum] [current_project]
update_ip_catalog
set_property ip_cache_permissions disable [current_project]

if {$mode eq "synth"} {
    set_param synth.vivado.isSynthRun true
    set_property default_lib xil_defaultlib [current_project]
    set_property target_language Verilog [current_project]
    set inputs [lsort [glob $root/core/*.v]]
    read_verilog -library xil_defaultlib [concat $inputs [list $root/wrapper/sync_recorder_axi.v]]
    read_ip -quiet $board/pluto.srcs/sources_1/bd/system/ip/$name/$name.xci
    foreach checkpoint [get_files -quiet -all -filter {file_type == "Design Checkpoint"}] {
        set_property used_in_implementation false $checkpoint
    }
    set_param project.isImplRun false
    set_param ips.enableIPCacheLiteLoad 1
    synth_design -top $name -part $part -directive AreaOptimized_medium -flatten_hierarchy full -resource_sharing on -control_set_opt_threshold 2 -incremental_mode off -mode out_of_context
    report_utilization -file $root/receiver-utilization.rpt
    rename_ref -prefix_all ${name}_
    set_param constraints.enableBinaryConstraints false
    write_checkpoint -force $gen/$name.dcp
} elseif {$mode eq "route"} {
    if {![file exists $gen/$name.dcp]} {error "Run receiver synthesis first"}
    set_param chipscope.maxJobs 2
    add_files -quiet $board/pluto.runs/synth_1/system_top.dcp
    set_param project.isImplRun true
    add_files $board/pluto.srcs/sources_1/bd/system/system.bd
    set_param project.isImplRun false
    read_xdc $board/system_constr.xdc
    set_param project.isImplRun true
    link_design -top system_top -part $part
    foreach instance {axi_spi axi_iic_main} {
        set leaves [get_cells -quiet -hier -filter "NAME =~ */$instance/* && IS_PRIMITIVE"]
        if {[llength $leaves] != 16} {error "Rev.C DECERR leaf mismatch for $instance"}
    }
    set_param project.isImplRun false
    opt_design
    report_utilization -file $root/linked-utilization.rpt
    write_checkpoint -force $root/optimized.dcp
    set_param drc.disableLUTOverUtilError 1
    set seed [file normalize [lindex $argv 2]]
    if {![file isfile $seed] || [lindex [exec sha256sum $seed] 0] ne "b77e634f6a29f929230ec6516521a85240611ad55a66297a61f25cf7c461c3f1"} {
        error "Expected the released FIR-Q5 incremental reference checkpoint"
    }
    read_checkpoint -incremental $seed
    place_design -directive ExtraPostPlacementOpt
    phys_opt_design
    route_design -directive Explore
    # BEGIN POST-ROUTE REFINEMENT
    write_checkpoint -force $root/refinement_1.dcp
    close_design
    open_checkpoint $root/refinement_1.dcp
    phys_opt_design -directive AggressiveExplore
    # END POST-ROUTE REFINEMENT
    write_checkpoint -force $root/system_top_routed.dcp
    set out $root
    source [file join [file dirname [info script]] ../../v074/rtl/verify_route.tcl]
    report_bus_skew -file $root/bus-skew.rpt
    if {[llength [get_drc_violations -quiet -filter {SEVERITY == Error || SEVERITY == "Critical Warning"}]]} {error "Severe DRC"}
    set_property BITSTREAM.GENERAL.COMPRESS true [current_design]
    write_bitstream -force $root/processed.bit
} else {
    error "Expected synth or route"
}
