"""Build the v0.66 reader with the shared processed-capture lease."""

import argparse
import hashlib
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
INPUT = ROOT / "scripts/v066/bit-rx.c"


def replace_one(src, old, new):
    if src.count(old) != 1:
        raise ValueError(f"v0.66 reader changed near {old!r}")
    return src.replace(old, new)


def source():
    src = INPUT.read_text()
    src = replace_one(
        src, "#include <sys/mman.h>", "#include <sys/mman.h>\n#include <sys/file.h>"
    )
    src = replace_one(
        src,
        '    int fd=open("/dev/mem"',
        '''    /* The daemon holds the same lock from CLAIM through restore.  An arm
     * outlives this command: CLAIM also checks the hardware arm and busy bits. */
    int lockfd=-1;
    if(strcmp(argv[1],"info")) {
        lockfd=open("/run/lock/bit-rx.lock",O_CREAT|O_RDWR|O_NOFOLLOW|O_CLOEXEC,0600);
        if(lockfd<0 || flock(lockfd,LOCK_EX|LOCK_NB)<0) {
            perror("BIT1 capture owner"); return 1;
        }
    }
    int fd=open("/dev/mem"''',
    )
    src = replace_one(
        src,
        "        wr(CONTROL,1);",
        """        if(rd(0x38)==0x53434e31) {
            wr(0x40,0);
            if(rd(0x40)!=0) { fputs("legacy mode refused\\n",stderr); return 1; }
        }
        wr(CONTROL,1);""",
    )
    src = replace_one(
        src,
        '    if(!strcmp(argv[1],"stop")',
        """    if(rd(0x38)==0x53434e31 && rd(0x50)!=0) {
        fputs("table belongs to a processed scan\\n",stderr); return 1;
    }
    if(!strcmp(argv[1],"stop")""",
    )
    return src


def compile_reader(gcc, output):
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "bit-rx.c"
        f.write_text(source())
        subprocess.run(
            [gcc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f, "-o", output],
            check=True,
        )
    print(hashlib.sha256(output.read_bytes()).hexdigest(), output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gcc", required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    compile_reader(a.gcc, a.output)
