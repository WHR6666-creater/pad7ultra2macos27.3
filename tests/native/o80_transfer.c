/* Synthetic EFI provider. Uses no UEFI calls and never executes a Mach-O. */
#include "O80Transfer.h"
#include "O80PAuth.h"
#if !defined(O80_LINUX_ENTRY)
#include <stdio.h>
#endif
#define MB (1ULL << 20)
#define GB (1ULL << 30)
#define MAIN 0x10c000000ULL
#define END 0x2ffffe000ULL
#define EFI_FAIL UINT64_C(0x8000000000000007)
#define CASE(x) do { if (!(x)) return __LINE__; } while (0)

#ifndef O80_KERNEL_BASE
#define O80_KERNEL_BASE UINT64_C(0xfffffe0000000000)
#define O80_KERNEL_END (O80_KERNEL_BASE + 22u * MB)
#define O80_KERNEL_ENTRY (O80_KERNEL_BASE + MB)
#define O80_TEXT_START (O80_KERNEL_BASE + MB)
#define O80_TEXT_END (O80_KERNEL_BASE + 12u * MB)
#endif

typedef enum {
    OK, NO_LOW, DIRTY, MISSING, SHORT_BUFFER, IO_ERROR, NO_DRAIN, BAD_SESSION,
    BAD_VERSION, BAD_STRIDE, EXTENDED, OVERLAP, HIGH_OVERFLOW, UNALIGNED, ZERO_PAGES,
    WRONG_OWNER, NO_HEAD, HEAD_PART, VIRTUAL, HELD_RAM, WRONG_ATTR, WINDOW_HOLE,
    EXHAUSTED, REUSE, EXIT_FAIL, TWO_RETRIES, NEW_HOLE, FAILED_RETRY, NO_HIGH_BANK
} Scenario;

typedef struct {
    Scenario scenario;
    uint32_t phase, reads, exits, wrong;
    uint64_t load, head_end, limit;
} Trial;

static O80Scratch scratch;
static O80Transfer out;
static JhBootSpan grants[] = {
    {0x11400000, 0x20000000}, {0x4a400000, 0x5dc80000},
    {0x75810000, 0xa0000000}, {0xa1100000, 0xb4000000},
    {MAIN, END}, {0x800000000ULL, 0x840000000ULL}
};

static O80Plan make_plan(void)
{
    O80Plan p = {0};
    p.image = (O80Image){O80_KERNEL_BASE, O80_KERNEL_END, O80_KERNEL_ENTRY, O80_TEXT_START, O80_TEXT_END};
    p.load = MAIN + 32 * MB + p.image.base % (32 * MB);
    p.window = 6 * GB;
    p.tree_size = 32768;
    p.session = 1;
    p.payload_sizes[0] = MB + 7;
    p.payload_sizes[1] = 9876;
    p.display = (JhGopMode){0x20000000, 32 * MB, 3200, 2136, 3264, 1, 0};
    p.live_main_end = END;
    p.dram_bytes = 12 * GB;
    p.grant_count = 5;
    p.grants = grants;
    p.outside_slots = 64;
    p.excluded_slots = 64;
    return p;
}

static void word(uint8_t *b, uint64_t x, unsigned n)
{
    for (unsigned i = 0; i < n; ++i) b[i] = (uint8_t)(x >> (8 * i));
}

static void append(O80Map *m, uint8_t *dst, uint32_t kind, uint64_t a, uint64_t b, uint64_t attr)
{
    uint8_t *row = dst + m->size;
    word(row, kind, 4);
    word(row+8, a, 8);
    word(row+24, (b-a)/4096, 8);
    word(row+32, attr, 8);
    for (uint32_t j = 40; j < m->stride; ++j) row[j] = 0xcc;
    m->size += m->stride;
}

static uint64_t read_map(void *opaque, O80Map *m, uint8_t *buf, size_t cap)
{
    Trial *t = opaque;
    if (cap < 4096 || t->phase || t->reads != t->exits) { t->wrong = 1; return EFI_FAIL; }
    t->phase = 1;
    ++t->reads;
    Scenario k = t->scenario;
    if (k == SHORT_BUFFER) return O80_SMALL_MAP;
    if (k == IO_ERROR || (k == FAILED_RETRY && t->reads > 1)) return EFI_FAIL;
    m->version = k == BAD_VERSION ? 2 : 1;
    m->stride = k == EXTENDED ? 128 : 48;
    m->conditions = k == NO_DRAIN ? O80_EXPECTED & ~O80_UFS_DRAINED : O80_EXPECTED;
    m->session = k == BAD_SESSION ? 999 : 1;
    m->key = k == REUSE ? 0 : t->reads - 1u;
    if (k == MISSING) return 0;
    if (k != NO_HEAD) {
        append(m, buf, k == WRONG_OWNER ? 7 : 1, t->load,
               t->head_end - (k == HEAD_PART ? 4096 : 0), k == WRONG_ATTR ? 0 : 8);
    }
    if (k == VIRTUAL) word(buf + 16, 0x1000, 8);
    if (k == ZERO_PAGES) word(buf + 24, 0, 8);
    if (k == HIGH_OVERFLOW) word(buf + 24, UINT64_MAX, 8);
    if (k == UNALIGNED) word(buf + 8, t->load + 1, 8);
    if (k == OVERLAP) append(m, buf, 7, t->load, t->head_end, 8);
    if (k == WINDOW_HOLE || (k == NEW_HOLE && t->reads == 2)) {
        uint64_t cut = t->load + 2 * GB + 4096;
        append(m, buf, 7, cut + 4096, t->limit, 8);
        append(m, buf, 4, cut, cut + 4096, 8);
        append(m, buf, 7, t->head_end, cut, 8);
    } else {
        append(m, buf, 7, t->head_end, t->limit, 8);
    }
    if (k != NO_HIGH_BANK) append(m, buf, 7, 0x800000000ULL, 0x840000000ULL, 8);
    append(m, buf, 7, MAIN, t->load, 8);
    if (k != NO_LOW) {
        for (int i = 3; i >= 0; --i) {
            append(m, buf, 7, grants[i].start, grants[i].end,
                   k == HELD_RAM ? UINT64_C(0x8000000000000008) : 15);
        }
    }
    if (k == BAD_STRIDE) m->stride = 39;
    if (k == DIRTY) m->conditions |= 256;
    return 0;
}

static uint64_t accept(void *opaque, uint64_t key)
{
    Trial *t = opaque;
    if (!t->phase || t->reads != t->exits + 1 || key != t->exits) {
        t->wrong = 1;
        return EFI_FAIL;
    }
    t->phase = 0;
    ++t->exits;
    switch (t->scenario) {
    case EXIT_FAIL: return EFI_FAIL;
    case EXHAUSTED: return O80_STALE_KEY;
    case TWO_RETRIES: return t->reads < 3 ? O80_STALE_KEY : 0;
    case NEW_HOLE: case REUSE: case FAILED_RETRY: return t->reads == 1 ? O80_STALE_KEY : 0;
    default: return 0;
    }
}

static int all_zero(const void *b, size_t size)
{
    for (size_t i = 0; i < size; ++i) if (((const uint8_t *)b)[i]) return 0;
    return 1;
}

static int check(const O80Plan *p, Scenario k, O80TransferStatus expected, uint32_t reads, uint32_t exits)
{
    O80Layout layout;
    O80TransferStatus init = o80_transfer_layout(p, &layout);
    if (init && !all_zero(&layout, sizeof(layout))) return 0;
    Trial t = {k, 0, 0, 0, 0, p->load, layout.observed.allocation_end, END};
    out.args[111] = 0xcc;
    O80TransferStatus status = o80_transfer_replay(p, read_map, accept, &t, &scratch, &out);
    if (status != expected || t.reads != reads || t.exits != exits || t.wrong) {
#if !defined(O80_LINUX_ENTRY)
        fprintf(stderr, "scenario=%d rc=%d expected=%d reads=%u exits=%u\n",
                (int)k, (int)status, (int)expected, t.reads, t.exits);
#endif
        return 0;
    }
    if (expected) return all_zero(&out, sizeof(out));
    return out.attempts == reads && out.review.actual == p->window - out.review.excluded &&
           out.review.whole_page_bytes == out.review.actual && !out.args[111] &&
           out.review.outside == out.bank0_offered + out.bank1_lower_offered &&
           out.layout.entry_offset == p->image.entry - p->image.base &&
           out.layout.tree_offset == out.layout.args_offset + 16384;
}

/* The legacy 12 GiB route and the profiled route must remain distinct. */
static int inventory_tests(void)
{
    O80Plan p = make_plan();
    JhBootSpan runs[6];
    for (unsigned i = 0; i < 6; ++i) runs[i] = grants[i];
    p.grants = runs;
    p.payload_sizes[0] = p.payload_sizes[1] = 0;
    O80Inventory f = {0};
    f.session = p.session;
    f.checks = O80_INVENTORY_REQUIRED;
    f.bank[0] = (JhBootSpan){0, 3*GB};
    word(f.handoff, UINT64_C(0x314d41524e59444f), 8);
    O80Capacity c;
    for (unsigned i = 0; i < 6; ++i) {
        unsigned gib = i == 0 ? 12 : 16;
        unsigned main = i == 0 ? 8 : 7+i;
        f.ram_gib = gib;
        f.storage_gb = i ? 1024 : 512;
        f.bank[1] = (JhBootSpan){4*GB, (4+main)*GB};
        f.bank[2] = (JhBootSpan){32*GB, (32+gib-main-3)*GB};
        p.live_main_end = runs[4].end = f.bank[1].end - 8192;
        p.dram_bytes = gib * GB;
        p.window = (p.live_main_end-p.load) / (2*MB) * (2*MB);
        word(f.handoff+8, p.live_main_end, 8);
        word(f.handoff+16, p.dram_bytes, 8);
        word(f.handoff+24, main * GB, 8);
        CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_OK);
        CASE(c.installed == p.dram_bytes && c.main_end_4k == p.live_main_end &&
             c.main_end_16k == p.live_main_end-8192 && c.high_excluded == (gib-main-3)*GB);
        uint64_t used = ((p.image.end-p.image.base + 16383)/16384 + 1)*16384 + p.tree_size;
        uint64_t head = (used + p.window/64 + 16383)/16384*16384;
        Trial t = {NEW_HOLE, 0, 0, 0, 0, p.load, p.load+head, p.live_main_end};
        CASE(o80_profile_replay(&p, &f, read_map, accept, &t, &scratch, &out) == O80_TRANSFER_OK);
        CASE(!t.wrong && out.attempts == 2 && out.review.excluded == 16384 &&
             out.review.actual == p.window-16384 && out.review.head == head);
        uint64_t low = out.bank0_offered;
        JhBootSpan cut = {runs[0].start, runs[0].start+MB};
        f.fixed = &cut;
        f.fixed_count = 1;
        t.scenario = OK;
        t.reads = t.exits = 0;
        CASE(o80_profile_replay(&p, &f, read_map, accept, &t, &scratch, &out) == O80_TRANSFER_OK);
        CASE(out.bank0_offered + MB == low && out.review.actual == p.window);
        f.fixed_count = 0;
        f.fixed = NULL;
        t.exits = t.reads = 0;
        p.grant_count = 6;
        CASE(o80_profile_replay(&p, &f, read_map, accept, &t, &scratch, &out) == O80_POLICY);
        CASE(!t.reads && all_zero(&out, sizeof(out)));
        p.grant_count = 5;
        if (i) {
            CASE(o80_transfer_replay(&p, read_map, accept, &t, &scratch, &out) == O80_LAYOUT);
            CASE(!t.reads && all_zero(&out, sizeof(out)));
        }
        for (unsigned n = 0; n < 32; ++n) {
            f.handoff[n] ^= 1;
            CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_HANDOFF && all_zero(&c, sizeof(c)));
            CASE(o80_profile_replay(&p, &f, read_map, accept, &t, &scratch, &out) == O80_POLICY);
            CASE(!t.reads && !t.exits && all_zero(&out, sizeof(out)));
            f.handoff[n] ^= 1;
        }
    }
    for (unsigned i = 0; i < 5; ++i) {
        O80Inventory v = f;
        v.checks ^= 1u << i;
        CASE(o80_capacity_review(&v, 1, &c) == O80_CAP_IDENTITY);
    }
    CASE(o80_capacity_review(&f, 2, &c) == O80_CAP_IDENTITY);
    f.storage_gb = 512;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_IDENTITY);
    f.storage_gb = 1024;
    f.bank[2].end = UINT64_MAX;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_GEOMETRY);
    f.bank[2].end = 33*GB;
    JhBootSpan reserved = {MAIN - 4096, MAIN + MB};
    f.fixed = &reserved;
    f.fixed_count = 1;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_FIXED);
    reserved.start = MAIN;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_TOO_SMALL);
    reserved.start = 11*GB+4095;
    reserved.end = 11*GB+MB;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_HANDOFF);
    word(f.handoff+8, 11*GB, 8);
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_OK && c.main_end_4k == 11*GB);
    CASE(o80_profile_replay(&p, &f, read_map, accept, NULL, &scratch, &out) == O80_POLICY);
    f.fixed_count = 33;
    CASE(o80_capacity_review(&f, 1, &c) == O80_CAP_INPUT);
    CASE(o80_profile_replay(&p, NULL, read_map, accept, NULL, &scratch, &out) == O80_ARGUMENT);
    return 0;
}

int o80_transfer_tests(void)
{
    int proof = inventory_tests();
    if (proof) return proof;
    O80Plan p = make_plan();
    CASE(check(&p, OK, O80_TRANSFER_OK, 1, 1));
    uint64_t covered = out.review.actual, lower = out.bank0_offered, extra = out.bank1_lower_offered;
    CASE(covered == 6 * GB && lower && extra == 32 * MB && out.withheld_upper != 0);
    CASE(out.review.actual + out.review.outside < 10 * GB);
    CASE(check(&p, NO_HIGH_BANK, O80_TRANSFER_OK, 1, 1));
    CASE(out.review.actual == covered && out.bank0_offered == lower);
    CASE(check(&p, NO_LOW, O80_TRANSFER_OK, 1, 1) && out.bank0_offered == 0);
    CASE(check(&p, HELD_RAM, O80_TRANSFER_OK, 1, 1) && out.bank0_offered == 0);
    CASE(check(&p, NEW_HOLE, O80_TRANSFER_OK, 2, 2));
    CASE(out.review.excluded == 16384 && out.review.actual == covered - 16384);
    CASE(check(&p, TWO_RETRIES, O80_TRANSFER_OK, 3, 3) && out.review.excluded == 0);
    CASE(check(&p, EXTENDED, O80_TRANSFER_OK, 1, 1));
    CASE(check(&p, REUSE, O80_STALE, 2, 1));
    CASE(check(&p, EXHAUSTED, O80_EXIT_EXHAUSTED, 3, 3));
    CASE(check(&p, EXIT_FAIL, O80_EXIT_ERROR, 1, 1));
    CASE(check(&p, FAILED_RETRY, O80_MAP_IO, 2, 1));
    static const struct { Scenario scenario; O80TransferStatus failure; } cases[] = {
        {DIRTY, O80_POLICY}, {NO_DRAIN, O80_POLICY}, {BAD_SESSION, O80_POLICY},
        {MISSING, O80_MAP_SIZE}, {SHORT_BUFFER, O80_MAP_SIZE}, {IO_ERROR, O80_MAP_IO},
        {BAD_VERSION, O80_MAP_SIZE}, {BAD_STRIDE, O80_MAP_SIZE}, {OVERLAP, O80_MAP_OVERLAP},
        {HIGH_OVERFLOW, O80_MAP_SHAPE}, {UNALIGNED, O80_MAP_SHAPE}, {ZERO_PAGES, O80_MAP_SHAPE},
        {WRONG_OWNER, O80_MAP_OWNER}, {NO_HEAD, O80_MAP_OWNER}, {HEAD_PART, O80_MAP_OWNER},
        {VIRTUAL, O80_MAP_SHAPE}, {WRONG_ATTR, O80_MAP_OWNER}
    };
    for (size_t j = 0; j < sizeof(cases)/sizeof(cases[0]); ++j)
        CASE(check(&p, cases[j].scenario, cases[j].failure, 1, 0));

    JhBootSpan held[2] = {{p.load + GB, p.load + GB + 1}, {p.load + 3*GB, p.load + 3*GB + 1}};
    p.held = held;
    p.held_count = 2;
    CASE(check(&p, WINDOW_HOLE, O80_TRANSFER_OK, 1, 1) && out.excluded_count == 3);
    CASE(out.review.excluded == 3 * 16384);
    p.excluded_slots = 2;
    CASE(check(&p, WINDOW_HOLE, O80_TABLE_FULL, 1, 0));
    held[0].start = p.load;
    CASE(check(&p, OK, O80_MAP_COVERAGE, 1, 0));

#define BAD(statement, expected, reads) do { \
    p = make_plan(); statement; CASE(check(&p, OK, expected, reads, 0)); \
} while (0)
    BAD(p.outside_slots = 1, O80_TABLE_FULL, 1);
    BAD(p.outside_slots = 65, O80_LAYOUT, 0);
    BAD(p.tree_size = 128, O80_WIRE, 1);
    BAD(p.image.entry = p.image.code_end, O80_IMAGE, 0);
    BAD(p.image.entry++, O80_IMAGE, 0);
    BAD(p.image.end = UINT64_MAX, O80_IMAGE, 0);
    BAD(p.image.code_base = 0, O80_IMAGE, 0);
    BAD(p.load += 16384, O80_LAYOUT, 0);
    BAD(p.grant_count = 6, O80_POLICY, 0);
    BAD(p.session = 0, O80_ARGUMENT, 0);
    BAD(p.display.size = 100, O80_LAYOUT, 0);
    BAD(p.display.base = p.load, O80_MAP_COVERAGE, 1);
    BAD(p.payload_sizes[1] = UINT64_MAX, O80_LAYOUT, 0);
    BAD(p.live_main_end += 8192, O80_LAYOUT, 0);
    BAD(p.dram_bytes = 16 * GB, O80_LAYOUT, 0);
    BAD(p.window = 129 * MB, O80_LAYOUT, 0);
    BAD(p.window = 8 * GB, O80_LAYOUT, 0);
    BAD(p.grants = NULL, O80_POLICY, 0);
#undef BAD
    p = make_plan();
    p.display.width = 2136;
    p.display.height = 3200;
    p.display.pixels_per_line = 2176;
    CASE(check(&p, OK, O80_TRANSFER_OK, 1, 1));
    CASE(o80_transfer_replay(NULL, read_map, accept, NULL, &scratch, &out) == O80_ARGUMENT);
    CASE(all_zero(&out, sizeof(out)));
    CASE(o80_transfer_replay(&p, NULL, accept, NULL, &scratch, &out) == O80_ARGUMENT);
    CASE(o80_transfer_replay(&p, read_map, NULL, NULL, &scratch, &out) == O80_ARGUMENT);
    CASE(o80_transfer_replay(&p, read_map, accept, NULL, NULL, &out) == O80_ARGUMENT);
    CASE(o80_transfer_replay(&p, read_map, accept, NULL, &scratch, NULL) == O80_ARGUMENT);
    return 0;
}

#if !defined(O80_LINUX_ENTRY)
int main(void)
{
    int status = o80_transfer_tests();
    if (status) fprintf(stderr, "transfer test failed at line %d\n", status);
    else puts("PASS transfer: synthetic final map, stale keys, DMA, owner and ABI checks");
    return status;
}
#endif
