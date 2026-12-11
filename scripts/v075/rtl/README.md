# Rebuild the v0.75 receiver and release images

Download the receiver-source input archive, board-input archive and unified ITB from the [v0.74 release](https://github.com/misko/plutosdr-fw/releases/tag/v0.74-plutoplus-spf-unified). The receiver input archive contains v0.73 sources. Applying the v0.74 delta first reconstructs the proper parent for the cumulative v0.75 patch. Download the incremental placement checkpoint and build evidence from the v0.75 release. Verify both releases' SHA256SUMS against the downloaded files.

Set `repo` to the v0.75 source checkout, `old` to the v0.74 download directory, and `assets` to the v0.75 download directory.

~~~sh
repo=$PWD
work=$(mktemp -d)
cd "$work"
mkdir v073 board
tar -xzf "$old/plutoplus-spf-unified-v074-receiver-source.tar.gz" -C v073
tar -xzf "$old/plutoplus-spf-unified-v074-board-inputs.tar.gz" -C board
python3 -B "$repo/scripts/v074/rtl/apply.py" v073 v074
cp -a v074/core v074/wrapper board/
python3 -B "$repo/scripts/v074/rtl/check_board.py" board
python3 -B "$repo/scripts/v075/rtl/apply.py" v074 v075
cp -a v075/core v075/wrapper board/
zstd -d "$assets/plutoplus-v075-incremental-reference.dcp.zst" -o reference.dcp
~~~

Use Vivado 2022.2 build 3671981 targeting the XC7Z010-1. The design links with the frozen v0.74 board and peripheral checkpoints. Build-host provenance strings were removed from the public incremental seed. Its placement and routing members are identical to the measured seed. The pin table records both file digests. The routing command checks the SHA-256 of the FIR-Q5 reference DCP before placement. The binding command reopens the resulting checkpoint and traces both the native result into row RAM and the new control into the sample divider and phase registers.

~~~sh
vivado -mode batch -source "$repo/scripts/v075/rtl/build.tcl" -tclargs synth "$work/board"
vivado -mode batch -source "$repo/scripts/v075/rtl/build.tcl" -tclargs route "$work/board" "$work/reference.dcp"
mkdir binding
vivado -mode batch -source "$repo/scripts/v075/rtl/bind.tcl" -tclargs "$work/board" "$work/binding" "$repo/scripts/v075/rtl/physical.tcl"
~~~

For byte-identical install images use the archived physical bitstream from the measured board run. Independent rebuilds can have different bitstream container timestamps. The release packager updates the two rootfs identity entries, verifies the complete FIT contents, checks first-bank capacity, and writes all three transport forms. The source SHA in artifact.json comes from the current checkout.

~~~sh
tar -xzf "$assets/build-evidence.tar.gz" processed-revc-1r1t.bit
python3 "$repo/scripts/v075/package.py" --parent "$old/plutoplus-spf-unified-v074-pluto.itb" \
    --bit processed-revc-1r1t.bit --output rebuilt
cmp rebuilt/plutoplus-spf-unified-v075-pluto.dfu "$assets/plutoplus-spf-unified-v075-pluto.dfu"
~~~

The ARM daemon and libiio binaries retain their v0.74 hashes. The v0.74 iiOD bundle provides the matching source. [Daemon build](../../v074/rtl/README.md) · [Pinned RTL and bitstream identities](pins.json)
