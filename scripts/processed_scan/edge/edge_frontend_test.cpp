#include "Vedge_frontend.h"
#include <cstdint>
#include <cstdio>
#include <cstring>

int main(int argc, char **argv) {
    if (argc != 4 || (std::strcmp(argv[1], "lower") && std::strcmp(argv[1], "upper"))) return 2;
    FILE *in = std::fopen(argv[2], "rb"), *out = std::fopen(argv[3], "wb");
    if (!in || !out) return 2;
    Vedge_frontend top;
    auto tick = [&]() { top.clk = 0; top.eval(); top.clk = 1; top.eval(); };
    top.upper = !std::strcmp(argv[1], "upper"); top.reset = 1; top.sample_valid = 0; tick();
    top.reset = 0; top.sample_valid = 1;
    int16_t iq[2];
    uint64_t n = 0;
    while (std::fread(iq, sizeof(iq), 1, in) == 1) {
        top.sample_count = n++;
        top.adc_i = iq[0] & 4095; top.adc_q = iq[1] & 4095;
        tick();
        if (top.score_valid) {
            uint64_t start = top.frame_start;
            uint16_t metrics[] = {top.exact_score, top.control_score};
            if (std::fwrite(&start, sizeof(start), 1, out) != 1 ||
                std::fwrite(metrics, sizeof(metrics), 1, out) != 1) return 1;
        }
    }
    bool failed = std::ferror(in) || !std::feof(in);
    std::fclose(in);
    return std::fclose(out) || failed;
}
