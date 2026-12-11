/* Receive-only fixed-tuning diagnostic. The stock local iiOD owns each
 * metadata-enabled ADC burst. This process separately owns only the SCN1 table.
 * Adapted from the v0.72 validated rooftop panel, selecting exactly one reader. */
#define _GNU_SOURCE
#include <iio.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#define RATE 60000000
static volatile uint32_t *regs;
static volatile sig_atomic_t interrupted;
static void stop_handler(int signal) { (void)signal; interrupted=1; }
struct exposure {
    const char *name;
    unsigned mode, samples, frames, window;
    long long channel2_if;
};
static const struct exposure exposures[]={
    {"edge-lower",5,1500000,5,6000000,1209687500},
    {"edge-upper",4,1500000,5,6000000,1440312500},
    {"xyz",1,1500000,5,6000000,1341810376},
    {"id",2,1500000,5,6000000,1308476563}
};

static uint32_t reg(unsigned off) {
    uint32_t v=regs[off/4];
    __sync_synchronize();
    return v;
}
static void wr(unsigned off,uint32_t v) {
    regs[off/4]=v;
    __sync_synchronize();
}
static uint64_t counter(unsigned off) {
    return reg(off)|((uint64_t)reg(off+4)<<32);
}
static double monotonic(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC,&now);
    return now.tv_sec+now.tv_nsec*1e-9;
}
static int blob(const char *file,const void *data,size_t length) {
    FILE *f=fopen(file,"wb");
    if (!f) return -1;
    int bad=fwrite(data,1,length,f)!=length;
    return fclose(f) || bad ? -1 : 0;
}
struct recorder { const char *dma; const char *name; int status; uint64_t start, end; };
static void *monitor(void *arg) {
    struct recorder *a=arg;
    int fd=open(a->dma,O_RDONLY|O_CLOEXEC);
    if (fd<0) return NULL;
    double deadline=monotonic()+3;
    char c=0;
    while (monotonic()<deadline) {
        if (pread(fd,&c,1,0)!=1) break;
        if (c=='1') break;
        usleep(100);
    }
    close(fd);
    if (c!='1') return NULL;
    /* Allow ADC startup; keep the 100 ms hardware arm inside 125 ms of raw. */
    usleep(36000);
    uint64_t old=counter(0x20);
    struct timespec before, after;
    clock_gettime(CLOCK_MONOTONIC, &before);
    wr(4,1);
    deadline=monotonic()+1;
    while (monotonic()<deadline && (reg(8)&3)!=1 && counter(0x20)==old) usleep(50);
    clock_gettime(CLOCK_MONOTONIC, &after);
    while (monotonic()<deadline && (reg(8)&3)!=2) usleep(50);
    wr(4,0);
    while (monotonic()<deadline && (reg(8)&3)!=2) usleep(50);
    uint32_t rows=reg(12), status=reg(8), drops=reg(16), partial=reg(0x34);
    uint64_t first=counter(0x20),end=counter(0x28);
    uint32_t table[96*32];
    if ((status&3)!=2 || rows>96 || first==old || end-first!=6000000) return NULL;
    for (unsigned w=0;w<rows*32;w++) table[w]=reg(0x4000+w*4);
    /* Certify the selected lower reader even when the dwell is completely silent. */
    if (!strcmp(a->name,"edge-lower")) {
        uint32_t mode=reg(0x40), window=reg(0x44), signature=reg(0x8c), cues=reg(0x54);
        if (mode!=5 || window!=6000000 || signature!=0x45544631 || cues!=0) return NULL;
        for (unsigned i=0; i<rows; ++i)
            if (table[32*i+5]!=signature || (table[32*i+3]&8)) return NULL;
        uint32_t evidence[]={mode,window,signature,cues};
        if (blob("edge-lower.etf",evidence,sizeof(evidence))) return NULL;
    }
    char file[80];
    snprintf(file,sizeof(file),"%s.table",a->name);
    if (blob(file,table,rows*128)) return NULL;
    snprintf(file,sizeof(file),"%s.scn",a->name);
    FILE *f=fopen(file,"w");
    if (!f) return NULL;
    fprintf(f,"%"PRIu64" %"PRIu64" %u %u %u %u\n",first,end,rows,status,drops,partial);
    if (fclose(f)) return NULL;
    snprintf(file,sizeof(file),"%s.clock",a->name);
    f=fopen(file,"w");
    if (!f) return NULL;
    fprintf(f,"%"PRIu64" %"PRIu64"\n",
            (uint64_t)before.tv_sec*1000000000u+before.tv_nsec,
            (uint64_t)after.tv_sec*1000000000u+after.tv_nsec);
    if (fclose(f)) return NULL;
    a->start=first;a->end=end;a->status=0;
    return NULL;
}
/* Keep the same fixed transfer budget after reserving a local frame on
 * both sides of the possible trigger offset. Preserve the unused SPC1 stamp. */
static int retain_span(const struct exposure *e,unsigned shift) {
    char old[80],new[80];
    unsigned omit=shift?0:e->frames;
    snprintf(old,sizeof(old),"%s-%u.iq",e->name,omit);
    if (unlink(old)) return -1;
    snprintf(old,sizeof(old),"%s-%u.meta",e->name,omit);
    snprintf(new,sizeof(new),"%s-pad.meta",e->name);
    if (rename(old,new)) return -1;
    if (shift) {
        for (unsigned i=0;i<e->frames;i++) {
            const char *suffixes[]={"iq","meta"};
            for (unsigned j=0;j<2;j++) {
                snprintf(old,sizeof(old),"%s-%u.%s",e->name,i+1,suffixes[j]);
                snprintf(new,sizeof(new),"%s-%u.%s",e->name,i,suffixes[j]);
                if (rename(old,new)) return -1;
            }
        }
    }
    snprintf(new,sizeof(new),"%s.trim",e->name);
    FILE *f=fopen(new,"w");
    if (!f) return -1;
    fprintf(f,"%u %u %u\n",e->frames+1,shift,omit);
    return fclose(f)?-1:0;
}
static int one(struct iio_device *adc,struct iio_channel *lo,const char *dma,int id,int ch) {
    const struct exposure *e=&exposures[id];
    const char *name=e->name;
    const unsigned frame_bytes=e->samples*4;
    long long desired=e->channel2_if+((long long)ch-2)*250000000,actual;
    if (iio_channel_attr_write_longlong(lo,"frequency",desired) ||
        iio_channel_attr_read_longlong(lo,"frequency",&actual) || llabs(desired-actual)>4) return -1;
    usleep(20000);
    char file[80];
    snprintf(file,sizeof(file),"%s.if",name);
    FILE *freq=fopen(file,"w");
    if (!freq) return -1;
    fprintf(freq,"%lld\n",actual);
    if (fclose(freq)) return -1;
    if (reg(4) || (reg(8)&1) || reg(0x54)) return -1;
    wr(0x40,e->mode); wr(0x44,e->window);
    if (reg(0x40)!=e->mode || reg(0x44)!=e->window) return -1;
    struct recorder monitor_state={dma,name,-1,0,0};
    uint64_t first_source=0;
    pthread_t thread;
    if (pthread_create(&thread,NULL,monitor,&monitor_state)) return -1;
    /* Standard SPFC1 request with released sealed-DDR extension (little-endian arm). */
    uint32_t request[16]={0x43465053,0x00200001,7,3,RATE,e->samples,0,0,
                         0x42524653,0x00200001,1,0,frame_bytes*(e->frames+1),0,0,0};
    struct iio_buffer *buffer=iio_device_create_buffer_with_metadata(adc,e->samples,request,sizeof(request));
    int rc=buffer ? 0 : -errno;
    for (unsigned i=0; !rc && i<=e->frames; i++) {
        uint8_t metadata[80];size_t length=0;
        ssize_t bytes=iio_buffer_refill_with_metadata(buffer,metadata,sizeof(metadata),&length);
        if (bytes!=(ssize_t)frame_bytes || length!=sizeof(metadata)) {rc=bytes<0?(int)bytes:-EPROTO;break;}
        if (!i) memcpy(&first_source,metadata+32,sizeof(first_source));
        snprintf(file,sizeof(file),"%s-%u.meta",name,i);
        if (blob(file,metadata,length)) {rc=-EIO;break;}
        snprintf(file,sizeof(file),"%s-%u.iq",name,i);
        if (blob(file,iio_buffer_start(buffer),bytes)) {rc=-EIO;break;}
    }
    if (buffer) iio_buffer_destroy(buffer);
    if (pthread_join(thread,NULL)) return -1;
    if (!rc) {
        int32_t delta=(int32_t)((uint32_t)monitor_state.start-(uint32_t)first_source);
        unsigned shift=monitor_state.status==0 && delta>=(int32_t)e->samples;
        if (retain_span(e,shift)) rc=-EIO;
    }
    fprintf(stderr,"%s channel=%d rf=%lld dma=%d scn=%d\n",name,ch,actual,rc,monitor_state.status);
    return rc || monitor_state.status;
}
static int attr_eq(struct iio_channel *ch,const char *name,long long expected) {
    long long n;
    return ch && !iio_channel_attr_read_longlong(ch,name,&n) && n==expected;
}
int main(int argc,char **argv) {
    const char *const pinned_release = "v0.75-plutoplus-spf-unified";
    if (argc == 3 && !strcmp(argv[1], "--check-firmware"))
        return strcmp(argv[2], pinned_release) ? 2 : 0;
    if (argc != 6 || strcmp(argv[5], pinned_release)) return 2;
    signal(SIGTERM,stop_handler);signal(SIGHUP,stop_handler);signal(SIGINT,stop_handler);
    const char *serial=argv[1],*dma=argv[3];
    int selected=-1;
    for (int k=0;k<4;k++) if (strcmp(argv[4],exposures[k].name)==0) selected=k;
    if (selected<0) return 2;
    int channel=atoi(argv[2]);
    if (channel<1||channel>4) return 2;
    int fl=open("/run/lock/bit-rx.lock",O_RDWR|O_CREAT,0600);
    if (fl<0||flock(fl,LOCK_EX|LOCK_NB)) return 1;
    int fd=open("/dev/mem",O_RDWR|O_SYNC);
    if (fd<0) return 1;
    regs=mmap(0,0x10000,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0x7c460000);
    close(fd);
    if (regs==MAP_FAILED||reg(0)!=0x42495431||reg(0x38)!=0x53434e31||
        reg(0x48)!=96||reg(0x4c)!=32||reg(4)||(reg(8)&1)||reg(0x54)) return 1;
    struct iio_context *ctx=iio_create_context_from_uri("ip:127.0.0.1");
    if (!ctx) {perror("local iiOD");return 1;}
    if (iio_context_set_timeout(ctx,5000)) return 1;
    const char *id=iio_context_get_attr_value(ctx,"hw_serial"),*fw=iio_context_get_attr_value(ctx,"fw_version");
    if (!id||strcmp(id,serial)||!fw||strcmp(fw,argv[5])) return 1;
    struct iio_device *phy=iio_context_find_device(ctx,"ad9361-phy"),*adc=iio_context_find_device(ctx,"cf-ad9361-lpc");
    if (!phy || !adc) return 1;
    struct iio_channel *rx=iio_device_find_channel(phy,"voltage0",false);
    struct iio_channel *tx=iio_device_find_channel(phy,"altvoltage1",true);
    struct iio_channel *lo=iio_device_find_channel(phy,"altvoltage0",true);
    struct iio_channel *i=iio_device_find_channel(adc,"voltage0",false),*q=iio_device_find_channel(adc,"voltage1",false);
    if (!i||!q||!rx||!tx||!lo||iio_device_find_channel(adc,"voltage2",false)||
        !attr_eq(tx,"powerdown",1)||!attr_eq(rx,"sampling_frequency",RATE)||!attr_eq(i,"sampling_frequency",RATE)||
        !attr_eq(rx,"rf_bandwidth",56000000)||!attr_eq(rx,"filter_fir_en",0)) return 1;
    int old_depth=iio_device_get_kernel_buffers_count(adc);
    long long old_lo;
    if (old_depth<=0 || iio_channel_attr_read_longlong(lo,"frequency",&old_lo)) return 1;
    iio_channel_enable(i); iio_channel_enable(q);
    if (iio_device_get_sample_size(adc)!=4 || iio_device_set_kernel_buffers_count(adc,4)) return 1;
    uint32_t old_mode=reg(0x40),old_window=reg(0x44);
    int rc=interrupted ? 1 : one(adc,lo,dma,selected,channel);
    wr(4,0);wr(0x40,old_mode);wr(0x44,old_window);
    int bad=reg(0x40)!=old_mode||reg(0x44)!=old_window||reg(4)||(reg(8)&1)||reg(0x54);
    if (iio_channel_attr_write_longlong(lo,"frequency",old_lo)) bad=1;
    if (iio_device_set_kernel_buffers_count(adc,old_depth)) bad=1;
    if (!attr_eq(tx,"powerdown",1)) bad=1;
    iio_channel_disable(i);iio_channel_disable(q);
    iio_context_destroy(ctx);
    munmap((void*)regs,0x10000);
    close(fl);
    return rc||bad||interrupted;
}
