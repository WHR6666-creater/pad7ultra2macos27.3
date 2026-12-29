#include "JinghuPlatform.h"
static uint32_t le32(const uint8_t *p) {
    return p[0] | ((uint32_t)p[1]<<8) | ((uint32_t)p[2]<<16) | ((uint32_t)p[3]<<24);
}
/* Reject torn ring records. The write pointer is the next slot, not the oldest byte unless full. */
int jh_log_read(const uint8_t *snapshot, size_t n, uint8_t *dst, size_t cap, size_t *used) {
    if (!used) return 0;
    *used=0;
    if (!snapshot || !dst || n <= 12 || n > UINT32_MAX || le32(snapshot)!=0x43474244u) return 0;
    size_t pos=le32(snapshot+4), count=le32(snapshot+8), size=n-12;
    if (count>cap || count>size || pos>=size || (count<size && pos!=count)) return 0;
    if (count<size) pos=0;
    for (size_t i=0;i<count;i++) {
        dst[i]=snapshot[12+pos];
        if (++pos==size) pos=0;
    }
    *used=count;
    return 1;
}

int jh_platform_check(const jh_platform *d,const jh_cpu_sample *s,size_t n) {
    if (!d || !s || n!=10 || d->virtual_ppi>15 || !d->gicd_size ||
        d->stride<131072 || ((d->gicd|d->gicr|d->stride)&65535) ||
        d->stride>UINT64_MAX/n || d->stride*n!=d->gicr_size ||
        d->gicd>UINT64_MAX-d->gicd_size || d->gicr>UINT64_MAX-d->gicr_size ||
        (d->gicd<d->gicr+d->gicr_size && d->gicr<d->gicd+d->gicd_size)) return 0;
    uint32_t seen=0;
    for (size_t i=0;i<n;i++) {
        if (s[i].ipi!=1 || s[i].intid!=d->virtual_ppi+16 || s[i].tick_before>=s[i].tick_after ||
            !s[i].frequency || s[i].frequency!=s[0].frequency ||
            (s[i].affinity & ~0xff00ffffffULL)) return 0;
        size_t j=0;
        while (j<n && d->mpidr[j]!=s[i].affinity) ++j;
        if (j==n || (seen&(1u<<j))) return 0;
        seen|=1u<<j;
    }
    return seen==1023;
}
