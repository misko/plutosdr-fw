#include "Vedge_receiver.h"
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <cerrno>

int main(int argc, char **argv) {
    if ((argc != 3 && argc != 4) || (std::strcmp(argv[1], "lower") && std::strcmp(argv[1], "upper"))) return 2;
    uint64_t limit = UINT64_MAX;
    if (argc == 4) {
        char *end = nullptr;
        errno = 0;
        limit = std::strtoull(argv[3], &end, 10);
        if (errno || !*argv[3] || *end || *argv[3] == '-') return 2;
    }
    FILE *in = std::fopen(argv[2], "rb");
    if (!in) return 1;
    Vedge_receiver top;
    auto tick = [&]() { top.clk = 0; top.eval(); top.clk = 1; top.eval(); };
    auto emit = [&]() {
        if (top.event_valid) {
            std::printf("%" PRIu64 " %d %" PRIu64 " %u %d %u %u %u %" PRIu64 "\n",
                static_cast<uint64_t>(top.event_start), static_cast<int32_t>(top.cfo_hz),
                static_cast<uint64_t>(top.period_q16), top.missed_slots, static_cast<int16_t>(top.slip_samples),
                top.new_lock, top.exact_score, top.control_score, static_cast<uint64_t>(top.phase_q16));
        }
    };
    top.upper = !std::strcmp(argv[1], "upper");
    top.finish_input = 0; top.reset = 1; top.sample_valid = 0; tick();
    top.reset = 0; top.sample_valid = 1;
    int16_t iq[2];
    uint64_t n = 0;
    while (n < limit && std::fread(iq, sizeof(iq), 1, in) == 1) {
        top.sample_count = n++;
        top.adc_i = iq[0] & 4095; top.adc_q = iq[1] & 4095;
        tick(); emit();
    }
    top.sample_valid = 0;
    bool drained = false;
    for (unsigned cycle = 0; cycle < 131072; ++cycle) {
        top.finish_input = cycle == 63;
        top.sample_count = n + cycle;
        top.adc_i = cycle & 4095; top.adc_q = ~cycle & 4095;
        tick(); emit();
        if (cycle >= 128 && !top.drain_busy) { drained = true; break; }
    }
    const bool bad = std::ferror(in) || (n < limit && !std::feof(in)) || !drained;
    std::fclose(in);
    return bad;
}
