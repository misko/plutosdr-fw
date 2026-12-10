set mf [open $out/shared-dsp.txt w]
set mac [get_cells -quiet -hierarchical -filter {REF_NAME == DSP48E1 && NAME =~ "*shared_mac*"}]
puts $mf "shared_primitives [llength $mac] $mac"
if {[llength $mac] != 4} {close $mf; error "Expected four shared complex MAC DSP48E1"}
set leaves {}
set cascaded {}
set starts {}
foreach block $mac {
    set p [get_pins -quiet -of_objects $block -filter {REF_PIN_NAME =~ "P*"}]
    set cascade [get_pins -quiet -of_objects $block -filter {REF_PIN_NAME =~ "PCOUT*"}]
    foreach pin $cascade {
        foreach dst [get_pins -quiet -leaf -of_objects [get_nets -quiet -segments -of_objects $pin] -filter {DIRECTION == IN && REF_PIN_NAME =~ "PCIN*"}] {lappend cascaded $dst}
    }
    set ab [get_pins -quiet -of_objects $block -filter {REF_PIN_NAME =~ "A*" || REF_PIN_NAME =~ "B*"}]
    foreach item [all_fanin -quiet -flat -startpoints_only -to $ab] {lappend starts $item}
    foreach item [all_fanout -quiet -flat -endpoints_only -from $p] {lappend leaves $item}
}
set leaves [lsort -unique $leaves]
set starts [lsort -unique $starts]
set detail [open $out/shared-dsp-endpoints.txt w]
puts $detail "STARTS\n[join $starts \n]\nENDS\n[join $leaves \n]"
close $detail
foreach {tag pins pat} [list edge_input $starts "*edge*" payload_input $starts "*fft*" edge_result $leaves "*edge*" payload_result $leaves "*fft*" cascade_pins $cascaded "*shared_mac*"] {
    set hit [lsearch -all -inline -glob $pins $pat]
    puts $mf "$tag [llength $hit] [lrange $hit 0 6]"
    if {![llength $hit]} {close $mf; error "Missing $tag in shared edge/payload MAC"}
}
close $mf
set timingfile [open $out/shared-dsp-timing.txt w]
foreach test {setup hold} {
    foreach side {to from} {
        if {$side eq "to"} {
            set pins [get_pins -quiet -of_objects $mac -filter {DIRECTION == IN && (REF_PIN_NAME =~ "A*" || REF_PIN_NAME =~ "B*")}]
        } else {
            set pins [get_pins -quiet -of_objects $mac -filter {DIRECTION == OUT && REF_PIN_NAME =~ "P*"}]
        }
        set path [get_timing_paths -quiet -$test -$side $pins -max_paths 1]
        if {[llength $path]} {
            puts $timingfile "$test $side [get_property SLACK $path] [get_property STARTPOINT_PIN $path] [get_property ENDPOINT_PIN $path]"
        }
    }
}
close $timingfile
