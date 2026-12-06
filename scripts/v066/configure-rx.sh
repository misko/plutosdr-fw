#!/bin/sh
# Configure the RF front end for the fixed channel-2 BIT1 FPGA receiver.
set -eu
usage() {
    echo 'Usage: xyz-configure [--channel 2] [--if-hz HZ] [--bandwidth-hz HZ] [--gain-db DB]'
    echo 'Defaults: channel 2, 1341810376 Hz IF, 56000000 Hz RF bandwidth, 40 dB manual gain, 60000000 complex samples/s.'
}
fail() { echo "xyz-configure: $*" >&2; exit 1; }
channel=2
center=1341810376
bandwidth=56000000
gain=40
rate=60000000
while [ "$#" -gt 0 ]; do
    case "$1" in -h|--help) usage; exit 0;; esac
    [ "$#" -ge 2 ] || fail "missing value for $1"
    case "$1" in
        --channel) channel=$2;;
        --if-hz) center=$2;;
        --bandwidth-hz) bandwidth=$2;;
        --gain-db) gain=$2;;
        *) fail "unknown option $1";;
    esac
    shift 2
done
[ "$channel" = 2 ] || fail 'the compiled XYZ profile supports channel 2'
for value in "$center" "$bandwidth"; do
    case "$value" in ''|0*|*[!0-9]*) fail 'IF and RF bandwidth must be positive integer Hz';; esac
done
case "${gain#-}" in ''|*[!0-9]*) fail 'manual gain must be an integer in dB';; esac

phy= adc= dac=
for device in /sys/bus/iio/devices/iio:device*; do
    [ -r "$device/name" ] || continue
    case "$(cat "$device/name")" in
        ad9361-phy) phy=$device;;
        cf-ad9361-lpc) adc=$device;;
        cf-ad9361-dds-core-lpc) dac=$device;;
    esac
done
[ -n "$phy" ] && [ -n "$adc" ] && [ -n "$dac" ] || fail 'missing AD9361 IIO devices'
set -- "$adc"/scan_elements/in_voltage*_en
[ "$#" -eq 2 ] && [ -f "$adc/scan_elements/in_voltage0_en" ] && [ -f "$adc/scan_elements/in_voltage1_en" ] || fail 'expected physical 1R1T I/Q layout'
[ "$(cat "$adc/buffer/enable")" = 0 ] && [ "$(cat "$dac/buffer/enable")" = 0 ] || fail 'stop active IIO buffers before tuning'
info=$(/usr/sbin/bit-rx info) || fail 'BIT1 receiver unavailable'
case "$info" in *'"control":0,'*) ;; *) fail 'stop the armed BIT1 capture before tuning';; esac

# A rejected RF setting must not leave a partially configured receiver.
rf_rate=$phy/in_voltage_sampling_frequency
pl_rate=$adc/in_voltage_sampling_frequency
fir=$phy/in_voltage_filter_fir_en
bw=$phy/in_voltage_rf_bandwidth
lo=$phy/out_altvoltage0_RX_LO_frequency
rx_pd=$phy/out_altvoltage0_RX_LO_powerdown
mode=$phy/in_voltage0_gain_control_mode
hwgain=$phy/in_voltage0_hardwaregain
old_rate=$(cat "$rf_rate")
old_pl=$(cat "$pl_rate")
old_fir=$(cat "$fir")
old_bw=$(cat "$bw")
old_lo=$(cat "$lo")
old_pd=$(cat "$rx_pd")
old_mode=$(cat "$mode")
old_gain=$(cat "$hwgain")
put() { printf '%s\n' "$2" > "$1"; }
rollback() {
    code=$?
    trap - EXIT HUP INT TERM
    if [ "$code" != 0 ]; then
        set +e
        put "$fir" 0
        put "$rf_rate" "$old_rate"
        put "$pl_rate" "$old_pl"
        put "$fir" "$old_fir"
        put "$bw" "$old_bw"
        put "$lo" "$old_lo"
        put "$mode" "$old_mode"
        if [ "$old_mode" = manual ]; then put "$hwgain" "${old_gain%% *}"; fi
        put "$rx_pd" "$old_pd"
    fi
    exit "$code"
}
trap rollback EXIT
trap 'exit 1' HUP INT TERM
put "$phy/out_altvoltage1_TX_LO_powerdown" 1
put "$fir" 0
put "$rf_rate" "$rate"
put "$pl_rate" "$rate"
put "$bw" "$bandwidth"
put "$lo" "$center"
put "$mode" manual
put "$hwgain" "$gain"
put "$rx_pd" 0
actual=$(cat "$lo")
actual_gain=$(cat "$hwgain")
[ "$(cat "$rf_rate")" = "$rate" ] && [ "$(cat "$pl_rate")" = "$rate" ] &&
    [ "$(cat "$fir")" = 0 ] && [ "$(cat "$bw")" = "$bandwidth" ] &&
    [ "$(cat "$mode")" = manual ] && [ "$(cat "$rx_pd")" = 0 ] &&
    [ "$(cat "$phy/out_altvoltage1_TX_LO_powerdown")" = 1 ] ||
    fail 'RFIC/FPGA configuration did not read back'
awk -v f="$actual" -v requested="$center" -v g="${actual_gain%% *}" -v gain="$gain" \
    'BEGIN { exit !((f-requested)<=4 && (requested-f)<=4 && g==gain) }' ||
    fail "hardware readback IF $actual Hz, gain $actual_gain"
printf 'Channel 2 XYZ, RX1, %s samples/s, %s Hz IF, %s Hz RF bandwidth, %s manual, TX powered down\n' \
    "$rate" "$actual" "$bandwidth" "$actual_gain"
