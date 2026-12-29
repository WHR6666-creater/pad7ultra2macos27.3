/* Detached low-window reconciliation. Integer ranges only, no physical accesses. */
#include "JinghuOutside.h"

#define JH_MIB 1048576ULL
#define JH_APERTURE_MAX (4096ULL * JH_MIB)

static int valid(const JhOutsideSpan *v, uint32_t count, uint64_t align)
{
    uint64_t end=0;
    uint32_t i;
    for (i=0; i<count; ++i) {
        uint64_t start=v[i].start, size=v[i].size;
        if (!size || start<end || size>UINT64_MAX-start || start%align || size%align) return 0;
        end=start+size;
    }
    return 1;
}

/* Every upper endpoint here is bounded by a page-aligned wire endpoint.
   A partial page on either side of an unaligned reservation is discarded. */
static int emit(JhOutsideSummary *s, uint64_t a, uint64_t b, uint64_t page)
{
    uint64_t rem=a%page;
    JhOutsideSpan *run;
    if (rem) {
        uint64_t delta=page-rem;
        if (delta>=b-a) return 1;
        a+=delta;
    }
    b-=b%page;
    if (a>=b) return 1;
    if (s->run_count>=JH_OUTSIDE_SLOTS) return 0;
    run=&s->runs[s->run_count++];
    run->start=a;
    run->size=b-a;
    /* Disjoint, validated wire ranges bound this sum by UINT64_MAX. */
    s->eligible_bytes+=run->size;
    return 1;
}

static int subtract_held(JhOutsideSummary *s, uint64_t lo, uint64_t hi, uint64_t page,
                         const JhOutsideSpan *held, uint32_t count)
{
    uint32_t i;
    for (i=0; i<count; ++i) {
        uint64_t begin=held[i].start, end=begin+held[i].size;
        if (begin>=hi) break;
        if (end<=lo) continue;
        if (begin>lo && !emit(s,lo,begin,page)) return 0;
        if (end>=hi) return 1;
        lo=end;
    }
    return emit(s,lo,hi,page);
}

static int aperture(JhOutsideSummary *s, uint64_t page, uint64_t pa)
{
    uint64_t twig, lower, upper, rem;
    const JhOutsideSpan *last;
    if (!s->run_count) return 1;
    twig=page*(page/8U);
    last=&s->runs[s->run_count-1U];
    lower=s->runs[0].start/ twig * twig;
    upper=last->start+last->size;
    rem=upper%twig;
    if (rem) {
        uint64_t delta=twig-rem;
        if (delta>UINT64_MAX-upper) return 0;
        upper+=delta;
    }
    if (upper>pa || upper-lower>JH_APERTURE_MAX) return 0;
    s->aperture_bytes=upper-lower;
    return 1;
}

/* A managed interval may cross adjacent wire slots, but never a single missing page. */
static int coverage(JhOutsideSummary *s, const JhOutsideSpan *managed, uint32_t count)
{
    uint32_t i;
    uint64_t j=0;
    for (i=0; i<count; ++i) {
        uint64_t cursor=managed[i].start, end=cursor+managed[i].size;
        while (cursor<end) {
            const JhOutsideSpan *run;
            uint64_t limit;
            if (j>=s->run_count) return 0;
            run=&s->runs[j];
            limit=run->start+run->size;
            if (limit<=cursor) { ++j; continue; }
            if (run->start>cursor) return 0;
            cursor=limit<end ? limit : end;
        }
        s->adopted_bytes+=managed[i].size;
    }
    return 1;
}

JhOutsideStatus jh_outside_account(const JhOutsideRecord *r,
                                    const JhOutsideSpan *wire, uint32_t nw,
                                    const JhOutsideSpan *held, uint32_t nh,
                                    const JhOutsideSpan *managed, uint32_t nm,
                                    JhOutsideSummary *out)
{
    JhOutsideSummary s={0};
    uint64_t page, pa, limit;
    uint32_t i;
    if (!out) return JH_OUTSIDE_ARGUMENT;
    *out=s;
    if (!r || (nw && !wire) || (nh && !held) || (nm && !managed) ||
        nw>JH_OUTSIDE_SLOTS || nh>JH_OUTSIDE_SLOTS || nm>JH_OUTSIDE_MANAGED_MAX ||
        r->enabled>1 || r->has_report_limit>1) return JH_OUTSIDE_ARGUMENT;
    page=r->page_size;
    pa=r->kernel_pa;
    if ((page!=4096 && page!=16384) || !pa || pa%page) return JH_OUTSIDE_ARGUMENT;
    if (!r->dram_bytes || r->dram_bytes>UINT64_MAX-r->dram_base ||
        pa<r->dram_base || pa>r->dram_base+r->dram_bytes) return JH_OUTSIDE_DRAM;
    if (!valid(wire,nw,page)) return JH_OUTSIDE_WIRE;
    if (!valid(held,nh,1)) return JH_OUTSIDE_HELD;
    if (!valid(managed,nm,page)) return JH_OUTSIDE_MANAGED;
    for (i=0; i<nw; ++i) {
        uint64_t lo=wire[i].start, hi=lo+wire[i].size;
        s.raw_bytes+=wire[i].size;
        /* Ignore the whole entry if it straddles either boundary. Never clip. */
        if (lo<r->dram_base || hi>pa) {
            s.ignored_bytes+=wire[i].size;
        } else if (r->enabled && !subtract_held(&s,lo,hi,page,held,nh)) {
            return JH_OUTSIDE_CAPACITY;
        }
    }
    s.held_or_disabled_bytes=s.raw_bytes-s.ignored_bytes-s.eligible_bytes;
    if (!aperture(&s,page,pa)) return JH_OUTSIDE_APERTURE;
    if (!coverage(&s,managed,nm)) return JH_OUTSIDE_MANAGED;
    if (r->adopted_pages>UINT32_MAX || r->refused_pages>UINT32_MAX ||
        r->adopted_pages*page!=s.adopted_bytes ||
        r->refused_pages*page!=s.eligible_bytes-s.adopted_bytes) return JH_OUTSIDE_COUNTS;
    s.refused_bytes=r->refused_pages*page;
    if (r->report_limit_mib>UINT32_MAX || (!r->has_report_limit && r->report_limit_mib))
        return JH_OUTSIDE_REPORT;
    limit=r->has_report_limit ? r->report_limit_mib*JH_MIB : UINT64_MAX;
    s.reported_increment_bytes=s.adopted_bytes<limit ? s.adopted_bytes : limit;
    if (r->reported_increment_bytes!=s.reported_increment_bytes) return JH_OUTSIDE_REPORT;
    *out=s;
    return JH_OUTSIDE_OK;
}
