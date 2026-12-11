# Confirm the actual unified netlist contains the native timestamp path and
# one mixed-width memory pair / one SIMD lane block for both FFT readers.
proc inspect_timing_receiver {out} {
    set fd [open $out/timing-receiver-cells.txt w]
    foreach {label kind pattern want} {
        shared_fft_scratch RAMB36E1 *fft_scratch*storage 2
        shared_fft_butterfly DSP48E1 *fft_butterfly*lanes 1
        edge_reference RAMB36E1 *pilot_rom* 2
        native_peak_state FD* *scorer*winner_reg* 0
        native_result FD* *tracker*result_offset_reg* 0
    } {
        set hits [get_cells -quiet -hierarchical -filter "REF_NAME =~ $kind && NAME =~ $pattern"]
        puts $fd "$label [llength $hits] $hits"
        if {($want>0 && [llength $hits]!=$want) || ![llength $hits]} {error "Missing physical $label evidence"}
    }
    set rows [get_cells -quiet -hierarchical -filter {REF_NAME =~ FD* && NAME =~ "*tracker*result_offset_reg*"}]
    set sinks [all_fanout -flat -endpoints_only -from [get_pins -of_objects $rows -filter {REF_PIN_NAME == Q}]]
    puts $fd "native result fanout [lsort -unique $sinks]"
    set phase [get_cells -quiet -hierarchical -filter {REF_NAME =~ FD* && NAME =~ "*engines/phase_reg*"}]
    set sink2 [all_fanout -flat -endpoints_only -from [get_pins -of_objects $phase -filter {REF_PIN_NAME == Q}]]
    puts $fd "phase register to RAM [lsearch -all -inline -glob $sink2 *record_mem_reg*/DI*]"
    if {![llength $phase] || ![llength [lsearch -all -inline -glob $sinks *phase_reg*/D]] ||
        ![llength [lsearch -all -inline -glob $sink2 *record_mem_reg*/DI*]]} {error "Missing native timestamp-to-record RAM path"}
    close $fd
}
