/* One arm per acquisition. The little-endian archive contains only completed
 * records, in hardware sample order. Dumping frozen RAM never pops a record. */
#define _POSIX_C_SOURCE 200809L
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error The binary output contract requires a little-endian host
#endif

enum {
    REG_MAGIC=0, CONTROL=4, STATUS=8, COUNT=12, DROPPED=16, CAPACITY=20,
    STRIDE=28, ARM_LO=32, STOP_LO=40, FORMAT=48, PARTIAL=52,
    ROWS=0x1000,
    RECORD_WORDS=16, MAX_RECORDS=40, MAP_BYTES=0x10000, BASE=0x7c460000,
    BIT1=0x42495431, BITS_V1=0x00010001
};
static volatile uint32_t *reg;
static uint32_t rd(unsigned address) { return reg[address/4]; }
static void wr(unsigned address,uint32_t value) {
    reg[address/4]=value;
    __sync_synchronize();
}
static int wait_for(unsigned expected) {
    const struct timespec delay={.tv_nsec=1000000};
    for (int i=0;i<500;i++) {
        if ((rd(STATUS)&3)==expected) return 0;
        nanosleep(&delay,0);
    }
    fprintf(stderr,"BIT1 handshake timeout, status=%" PRIu32 "\n",rd(STATUS));
    return 1;
}
static int frozen_table(int fields_only) {
    if (wait_for(2)) return 1;
    /* Header followed by 16 little-endian words per committed decision. */
    uint32_t header[] = {rd(REG_MAGIC),rd(FORMAT),rd(CAPACITY),rd(COUNT),rd(STATUS),rd(DROPPED),rd(PARTIAL),rd(STRIDE),
                         rd(ARM_LO),rd(ARM_LO+4),rd(STOP_LO),rd(STOP_LO+4)};
    if (header[3]>MAX_RECORDS) return 1;
    if (fields_only && (header[5] || header[6])) {
        fputs("acquisition dropped or interrupted a frame\n",stderr);
        return 1;
    }
    if (!fields_only && fwrite(header,sizeof(header),1,stdout)!=1) return 1;
    unsigned first=fields_only ? 4 : 0;
    for (unsigned record=0;record<header[3];record++) {
        uint32_t row[RECORD_WORDS];
        for(unsigned k=first;k<RECORD_WORDS;k++)
            row[k]=rd(ROWS+4*(RECORD_WORDS*record+k));
        if (fwrite(row+first,sizeof(row[0]),RECORD_WORDS-first,stdout)!=RECORD_WORDS-first)
            return 1;
    }
    return fflush(stdout)!=0;
}
int main(int argc,char **argv) {
    if (argc!=2) return 2;
    int fd=open("/dev/mem",O_RDWR|O_SYNC);
    if(fd<0) {perror("open");return 1;}
    reg=mmap(NULL,MAP_BYTES,PROT_READ|PROT_WRITE,MAP_SHARED,fd,BASE);
    close(fd);
    if(reg==MAP_FAILED) {perror("mmap");return 1;}
    if(rd(REG_MAGIC)!=BIT1 || rd(FORMAT)!=BITS_V1 || rd(CAPACITY)!=MAX_RECORDS || rd(STRIDE)!=RECORD_WORDS) {
        fprintf(stderr,"unexpected BIT1 geometry magic=%08" PRIx32 " format=%08" PRIx32 " capacity=%" PRIu32 " stride=%" PRIu32 "\n",
                rd(REG_MAGIC),rd(FORMAT),rd(CAPACITY),rd(STRIDE));return 1;
    }
    if(!strcmp(argv[1],"info")) {
        printf("{\"magic\":%u,\"format\":%u,\"capacity\":%u,\"words\":%u,\"control\":%u,\"status\":%u}\n",
               rd(REG_MAGIC),rd(FORMAT),rd(CAPACITY),rd(STRIDE),rd(CONTROL),rd(STATUS));return 0;
    }
    if(!strcmp(argv[1],"arm")) {
        if(rd(CONTROL) || (rd(STATUS)&1)) {fputs("already armed\n",stderr);return 1;}
        wr(CONTROL,1);
        if(wait_for(1)) return 1;
        puts("{\"armed\":true}");return 0;
    }
    if(!strcmp(argv[1],"stop") || !strcmp(argv[1],"stop-fields")) {
        if(!rd(CONTROL)) {fputs("not armed\n",stderr);return 1;}
        wr(CONTROL,0);
        return frozen_table(!strcmp(argv[1],"stop-fields"));
    }
    if(!strcmp(argv[1],"dump")) return frozen_table(0);
    if(!strcmp(argv[1],"fields")) return frozen_table(1);
    return 2;
}
