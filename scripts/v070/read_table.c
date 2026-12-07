/* Read the completed SCN1 result RAM without claiming or arming the FPGA. */
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <unistd.h>

int main(void)
{
    int lock = open("/run/lock/bit-rx.lock", O_RDWR | O_CLOEXEC);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
        return 2;
    int fd = open("/dev/mem", O_RDONLY | O_SYNC);
    if (fd < 0)
        return 3;
    volatile uint32_t *regs = mmap(NULL, 65536, PROT_READ, MAP_SHARED, fd, 0x7c460000);
    if (regs == MAP_FAILED || regs[0] != 0x42495431 || regs[14] != 0x53434e31 ||
        regs[18] != 96 || regs[19] != 32)
        return 4;
    unsigned int rows = regs[3];
    printf("status %u count %u arm %u %u end %u %u\n", regs[2], rows,
           regs[8], regs[9], regs[10], regs[11]);
    if ((regs[2] & 3) != 2 || rows > 96)
        return 5;
    for (unsigned int row = 0; row < rows; ++row) {
        for (unsigned int word = 0; word < 32; ++word)
            printf("%08x%c", regs[4096 + row * 32 + word], word == 31 ? '\n' : ' ');
    }
    munmap((void *)regs, 65536);
    close(fd);
    close(lock);
    return 0;
}
