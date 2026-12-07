# Emit the Zynq configuration engine's native compressed stream from the final route.
if {$argc != 2} {error "expected routed checkpoint and output .bit"}
open_checkpoint [lindex $argv 0]
set_property BITSTREAM.GENERAL.COMPRESS true [current_design]
write_bitstream -force [lindex $argv 1]
close_design
