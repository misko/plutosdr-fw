#include "Vbit_pipeline.h"
#include <array>
#include <cstdint>
#include <iostream>
#include <iomanip>
#include <stdexcept>

// Input is a stream of little-endian CFO (i32), then 768 interleaved CI16 pairs.
// Clock each independent job without resetting the design between jobs.
int main() {
    Vbit_pipeline dut;
    auto tick = [&](){dut.clk=0; dut.eval(); dut.clk=1; dut.eval();};
    dut.rst=1; dut.start=0; dut.sample_valid=0;
    for(int n=0;n<5;n++) tick();
    dut.rst=0;
    std::int32_t cfo;
    std::array<std::int16_t,1536> lanes;
    while(std::cin.read(reinterpret_cast<char*>(&cfo),sizeof(cfo))) {
        if(!std::cin.read(reinterpret_cast<char*>(lanes.data()),sizeof(lanes))) return 2;
        dut.cfo_hz=cfo; dut.start=1; tick(); dut.start=0;
        for(int idx=0;idx<768;idx++){
            dut.sample_valid=1; dut.sample_index=idx;
            dut.sample_i=lanes[idx*2]; dut.sample_q=lanes[idx*2+1]; tick();
        }
        dut.sample_valid=0;
        int cycles=769;
        while(!dut.done && cycles<82000) { tick(); ++cycles; }
        if(!dut.done) throw std::runtime_error("decoder did not finish");
        std::cout<<std::dec<<cycles;
        for(auto word : {dut.x_bits,dut.x_mask,dut.y_bits,dut.y_mask,dut.z_bits,dut.z_mask})
            std::cout<<" "<<std::hex<<std::setfill('0')<<std::setw(16)<<word;
        std::cout<<'\n';
        tick();
    }
}
