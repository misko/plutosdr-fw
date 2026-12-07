#include "Vedge_receiver.h"
#include <cinttypes>
#include <cstdio>
#include <cstring>

int main(int argc, char **argv) {
    if (argc != 3 || (std::strcmp(argv[1], "lower") && std::strcmp(argv[1], "upper"))) return 2;
    FILE *in = std::fopen(argv[2], "rb");
    if (!in) return 1;
    Vedge_receiver top;
    auto tick = [&]() { top.clk = 0; top.eval(); top.clk = 1; top.eval(); };
    top.upper = !std::strcmp(argv[1], "upper"); top.reset = 1; top.sample_valid = 0; tick();
    top.reset = 0; top.sample_valid = 1;
    int16_t iq[2];
    uint64_t n = 0;
    while (std::fread(iq, sizeof(iq), 1, in) == 1) {
        top.sample_count = n++;
        top.adc_i = iq[0] & 4095; top.adc_q = iq[1] & 4095; tick();
        if (top.event_valid) {
            std::printf("%" PRIu64 " %d %" PRIu64 " %u %d %u %u %u %" PRIu64 "\n",
                static_cast<uint64_t>(top.event_start), static_cast<int32_t>(top.cfo_hz),
                static_cast<uint64_t>(top.period_q16), top.missed_slots, static_cast<int16_t>(top.slip_samples),
                top.new_lock, top.exact_score, top.control_score, static_cast<uint64_t>(top.phase_q16));
        }
    }
    const bool bad = std::ferror(in) || !std::feof(in);
    std::fclose(in);
    return bad;
}
