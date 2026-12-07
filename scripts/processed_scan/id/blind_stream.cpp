// Stream the entire file without supplying the receiver a frame time or CFO.
#include "Vid_blind_receiver.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>

int main(int argc, char** argv) {
    if (argc != 4) return 2;
    FILE* source = std::fopen(argv[1],"rb");
    if (!source) return 2;
    const uint64_t restart = std::strtoull(argv[2],nullptr,10);
    const bool id_mode = std::atoi(argv[3]) != 0;
    Vid_blind_receiver dut;
    uint64_t sample = 0, base = 0, last_start = 0;
    auto tick = [&] {
        dut.clk=0; dut.eval(); dut.clk=1; dut.eval();
        if (dut.event_valid) {
            last_start = base + dut.event_start;
            std::printf("E,%llu,%llu,%d,%d\n",(unsigned long long)sample,(unsigned long long)last_start,
                        int32_t(dut.event_cfo),int(dut.event_info >> 31));
        }
        if (dut.result_valid)
            std::printf("I,%llu,%llu,%x,%x,%x,%x,%d\n",(unsigned long long)sample,(unsigned long long)last_start,
                        dut.cv,dut.cm,dut.fv,dut.fm,int(dut.marker_ok));
    };
    dut.id_mode=id_mode; dut.valid=0; dut.rst=1; dut.arm=0; tick(); tick();
    uint8_t bytes[4];
    for (;;) {
        size_t n=std::fread(bytes,1,4,source);
        if (!n) break;
        if (n!=4) return 2;
        if (sample==restart) { dut.valid=0; dut.rst=1; dut.arm=0; tick(); tick(); base=sample; }
        dut.rst=0; dut.arm=1; dut.valid=1; dut.sample_counter=sample-base;
        dut.iq_i=bytes[0] | (uint16_t(bytes[1])<<8);
        dut.iq_q=bytes[2] | (uint16_t(bytes[3])<<8);
        tick();
        dut.valid=0; tick();
        ++sample;
    }
    return std::ferror(source) ? 2 : 0;
}
