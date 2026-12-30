/* No memory mapping, logging, allocation, hardware reads or control transfer. */
#include "O80Transfer.h"
#include "JinghuSpan.h"

#define MIB (1ULL << 20)
#define GRANULE 16384u
#define EFI_UNIT 4096u

_Static_assert(2 * O80_RUN_MAX + O80_FIXED_LIMIT + O80_MAP_MAX + 2 <= JH_MAX_RECORDS,
               "scratch must cover all inputs");
#define BLOCK (32u * MIB)
#define LOW_END 0xc0000000ULL
#define MAIN 0x10c000000ULL
#define LEGACY_MAX_MAIN 0x2ffffe000ULL
#define ALIGN_UP(a,b) (((a) + (b) - 1ULL) & ~((uint64_t)(b) - 1ULL))

static uint32_t rd32(const uint8_t *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}
static uint64_t rd64(const uint8_t *b) { return rd32(b) | ((uint64_t)rd32(b+4) << 32); }
static void put(uint8_t *b, uint64_t n, size_t len)
{
    for (size_t i = 0; i < len; ++i) b[i] = (uint8_t)(n >> (8u * i));
}
static void empty(void *ptr, size_t size)
{
    uint8_t *b = (uint8_t *)ptr;
    for (size_t i = 0; i < size; ++i) b[i] = 0;
}
static int contains(uint64_t a, uint64_t b, JhBootSpan span)
{
    return a <= span.start && span.start < span.end && span.end <= b;
}

static int permitted(const O80Plan *p)
{
    /* Same four low ceilings as the checked 12 GiB source map. A ceiling never
       grants RAM on its own. A grant must be contained in exactly one interval. */
    const JhBootSpan low[4] = {
        {0x11400000, 0x20000000}, {0x4a400000, 0x5dc80000},
        {0x75810000, 0xa0000000}, {0xa1100000, 0xb4000000}
    };
    if (!p->grant_count || !p->grants || p->grant_count > O80_RUN_MAX ||
        p->held_count > O80_RUN_MAX || (p->held_count && !p->held)) return 0;
    for (uint32_t i = 0; i < p->grant_count; ++i) {
        JhBootSpan s = p->grants[i];
        int found = contains(MAIN, p->live_main_end, s);
        if (s.start < p->dram_base || s.end > p->dram_base + p->dram_bytes ||
            (i && s.start < p->grants[i-1].end)) return 0;
        for (size_t j = 0; j < 4; ++j) found += contains(low[j].start, low[j].end, s);
        if (found != 1) return 0;
    }
    for (uint32_t i = 0; i < p->held_count; ++i)
        if (p->held[i].start >= p->held[i].end) return 0;
    return 1;
}

static O80TransferStatus layout_for(const O80Plan *p, const O80Inventory *inv, O80Layout *out)
{
    O80Layout t = {0};
    JhGopLayout gop;
    JhSpanBound bound;
    if (!out) return O80_ARGUMENT;
    empty(out, sizeof(*out));
    if (!p || !p->session) return O80_ARGUMENT;
    uint64_t end_limit = LEGACY_MAX_MAIN, installed = 12ULL * 1024 * MIB;
    if (inv) {
        O80Capacity c;
        if (o80_capacity_review(inv, p->session, &c) != O80_CAP_OK ||
            p->dram_base || p->dram_bytes != c.installed || p->live_main_end != c.main_end_4k)
            return O80_POLICY;
        end_limit = c.main_end_4k;
        installed = c.installed;
    }
    const O80Image *im = &p->image;
    if (!im->base || im->base % GRANULE || im->base > im->code_base ||
        im->code_base > im->entry || im->entry % 4 || im->entry >= im->code_end ||
        im->code_end - im->entry < 4 || im->code_end > im->end ||
        im->end - im->base > 254u * MIB || p->window > UINT64_MAX - im->base)
        return O80_IMAGE;
    if (p->live_main_end <= MAIN || p->live_main_end > end_limit || p->live_main_end % EFI_UNIT ||
        p->load < MAIN || p->load >= p->live_main_end || p->load % BLOCK != im->base % BLOCK ||
        p->window > p->live_main_end - p->load || p->dram_base > MAIN ||
        !p->dram_bytes || p->dram_bytes > UINT64_MAX - p->dram_base ||
        p->dram_base + p->dram_bytes < p->live_main_end ||
        p->dram_base + p->dram_bytes > installed ||
        !p->tree_size || p->tree_size % 4 || p->tree_size > 2 * MIB ||
        !p->excluded_slots || !p->outside_slots || p->excluded_slots > O80_SLOTS ||
        p->outside_slots > O80_SLOTS || jh_gop_validate(&p->display, &gop) != JH_GOP_OK ||
        p->display.format != 1 || !((p->display.width == 3200 && p->display.height == 2136) ||
                                    (p->display.width == 2136 && p->display.height == 3200)))
        return O80_LAYOUT;
    if (!permitted(p)) return O80_POLICY;
    t.entry_offset = im->entry - im->base;
    t.args_offset = ALIGN_UP(im->end - im->base, GRANULE);
    t.tree_offset = t.args_offset + GRANULE;
    uint64_t bytes = ALIGN_UP(t.tree_offset + p->tree_size, GRANULE);
    for (size_t i = 0; i < 4; ++i) {
        if (bytes > p->window || p->payload_sizes[i] > p->window - bytes) return O80_LAYOUT;
        bytes = ALIGN_UP(bytes + p->payload_sizes[i], GRANULE);
    }
    JhSpanRequest req = {GRANULE, p->dram_base, p->dram_bytes, MAIN, p->live_main_end - MAIN,
                         p->load, p->window, bytes};
    if (jh_span_bound(&req, &bound) != JH_SPAN_OK || bound.trimmed_bytes) return O80_LAYOUT;
    t.low_hold = bound.low_hold_bytes;
    JhBootObserved *o = &t.observed;
    o->kernel_va = im->base;
    o->kernel_end_va = im->end;
    o->kernel_pa = p->load;
    o->top_pa = p->load + bytes;
    o->allocation_end = p->load + bound.head_bytes;
    o->low_end = LOW_END;
    o->main_start = MAIN;
    o->main_end = p->live_main_end;
    o->expected_window = p->window;
    o->dram_base = p->dram_base;
    o->dram_bytes = p->dram_bytes;
    o->page_size = GRANULE;
    o->tree_length = p->tree_size;
    o->excluded_slots = p->excluded_slots;
    o->outside_slots = p->outside_slots;
    o->gop = p->display;
    *out = t;
    return O80_TRANSFER_OK;
}

O80TransferStatus o80_transfer_layout(const O80Plan *p, O80Layout *out)
{
    return layout_for(p, NULL, out);
}

static O80TransferStatus collect(const O80Plan *p, const O80Inventory *inv, const O80Map *m,
                                 O80Scratch *s, O80Transfer *out)
{
    size_t n = 0, count = 0;
    const uint64_t alloc = out->layout.observed.allocation_end;
    uint64_t loader_bytes = 0;
    if (m->session != p->session || m->conditions != O80_EXPECTED) return O80_POLICY;
    if (m->version != 1 || m->stride < 40 || m->stride > O80_STRIDE_MAX || m->stride % 8 ||
        !m->size || m->size > sizeof(s->map) || m->size % m->stride ||
        m->size / m->stride > O80_MAP_MAX) return O80_MAP_SIZE;
    out->descriptors = m->size / m->stride;
    for (uint32_t i = 0; i < p->grant_count; ++i) {
        JhBootSpan g = p->grants[i];
        s->input[n++] = (jh_span){g.start, g.end, g.end <= LOW_END ? JH_RAM0 : JH_RAM1};
    }
    for (uint32_t i = 0; i < p->held_count; ++i)
        s->input[n++] = (jh_span){p->held[i].start, p->held[i].end, JH_HELD};
    /* Fixed low reservations must also be subtracted if the caller did not
     * repeat them in held[]. Double coverage is a union, never extra RAM. */
    if (inv) {
        for (uint32_t i = 0; i < inv->fixed_count; ++i)
            s->input[n++] = (jh_span){inv->fixed[i].start, inv->fixed[i].end, JH_HELD};
    }
    /* Quarantine the whole GOP allocation, including unused stride and tail. */
    s->input[n++] = (jh_span){p->display.base, p->display.base + p->display.size, JH_HELD};
    if (out->layout.low_hold)
        s->input[n++] = (jh_span){p->load - out->layout.low_hold, p->load, JH_HELD};
    for (uint32_t i = 0; i < out->descriptors; ++i) {
        const uint8_t *b = s->map + i * m->stride;
        uint32_t type = rd32(b);
        uint64_t start = rd64(b + 8), pages = rd64(b + 24), attr = rd64(b + 32);
        if (!pages || start % EFI_UNIT || rd64(b + 16) || pages > (UINT64_MAX - start) / EFI_UNIT)
            return O80_MAP_SHAPE;
        uint64_t end = start + pages * EFI_UNIT;
        for (uint32_t j = 0; j < i; ++j)
            if (start < s->bounds[j].end && s->bounds[j].start < end) return O80_MAP_OVERLAP;
        s->bounds[i] = (JhBootSpan){start, end};
        /* Only ordinary write-back-capable RAM, or the known loader-owned prefix.
         * A partially overlapping allocation cannot be inferred to belong to us. */
        int wb = (attr & 8u) && !(attr & ~UINT64_C(15));
        int head = start < alloc && end > p->load;
        if (head) {
            if (!wb || type != 1 || start < p->load || end > alloc) return O80_MAP_OWNER;
            loader_bytes += end - start;
        }
        s->input[n++] = (jh_span){start, end, (head || (wb && type == 7)) ?
                                               JH_CONVENTIONAL : JH_RESTRICTED};
    }
    if (loader_bytes != alloc - p->load) return O80_MAP_OWNER;
    if (jh_plan(s->input, n, GRANULE, s->runs, JH_MAX_RECORDS, &count) != JH_OK)
        return O80_MAP_COVERAGE;
    out->eligible_runs = (uint32_t)count;
    int covered = 0;
    for (size_t i = 0; i < count; ++i) {
        jh_span r = s->runs[i];
        s->allowed[i] = (JhBootSpan){r.begin, r.end};
        if (r.begin <= p->load && r.end >= alloc) covered = 1;
    }
    return covered ? O80_TRANSFER_OK : O80_MAP_COVERAGE;
}

static int add_pair(uint8_t *table, uint32_t *count, uint32_t cap, uint64_t start, uint64_t end)
{
    if (*count >= cap || start >= end) return 0;
    put(table + *count * 16, start, 8);
    put(table + *count * 16 + 8, end - start, 8);
    ++*count;
    return 1;
}

static O80TransferStatus tables(const O80Plan *p, O80Scratch *s, O80Transfer *out, uint64_t *actual)
{
    uint64_t cursor = p->load, limit = p->load + p->window;
    *actual = 0;
    empty(s->holes, sizeof(s->holes));
    empty(s->lower, sizeof(s->lower));
    for (uint32_t i = 0; i < out->eligible_runs; ++i) {
        uint64_t a = s->allowed[i].start, b = s->allowed[i].end;
        if (a < p->load) {
            uint64_t lo = ALIGN_UP(a, 65536u);
            uint64_t hi = (b < p->load ? b : p->load) & ~UINT64_C(65535);
            if (hi > lo && hi - lo >= MIB) {
                if (!add_pair(s->lower, &out->outside_count, p->outside_slots, lo, hi))
                    return O80_TABLE_FULL;
                if (s->runs[i].kind == JH_RAM0) out->bank0_offered += hi - lo;
                else out->bank1_lower_offered += hi - lo;
            }
        }
        /* The current XNU outside-window machinery can only consume lower ranges. */
        if (b > limit) out->withheld_upper += b - (a > limit ? a : limit);
        if (b <= p->load || a >= limit) continue;
        if (a < p->load) a = p->load;
        if (b > limit) b = limit;
        if (a > cursor && !add_pair(s->holes, &out->excluded_count, p->excluded_slots, cursor, a))
            return O80_TABLE_FULL;
        *actual += b - a;
        cursor = b;
    }
    if (cursor < limit && !add_pair(s->holes, &out->excluded_count, p->excluded_slots, cursor, limit))
        return O80_TABLE_FULL;
    return O80_TRANSFER_OK;
}

static int prop(O80Transfer *out, const char *key, const uint8_t *value, size_t len)
{
    uint32_t pos = out->view_length;
    if (pos > O80_VIEW - 36 || !len || len > O80_VIEW - pos - 36 ||
        ALIGN_UP(len, 4) > O80_VIEW - pos - 36) return 0;
    uint8_t *dst = out->view + pos;
    size_t j = 0;
    for (; j < 32 && key[j]; ++j) dst[j] = (uint8_t)key[j];
    if (j == 32) return 0;
    put(dst+32, len, 4);
    for (j = 0; j < len; ++j) dst[36 + j] = value[j];
    out->view_length += 36u + (uint32_t)ALIGN_UP(len, 4);
    return 1;
}

static int scalar(O80Transfer *out, const char *key, uint64_t value)
{
    uint8_t b[8];
    put(b, value, 8);
    return prop(out, key, b, 8);
}

static O80TransferStatus encode(const O80Plan *p, O80Scratch *s, O80Transfer *t, uint64_t actual)
{
    uint8_t *b = t->args;
    const O80Layout *layout = &t->layout;
    put(b, 0x00020002, 4);
    put(b+8, p->image.base, 8);
    put(b+16, p->load, 8);
    put(b+24, p->window, 8);
    put(b+32, layout->observed.top_pa, 8);
    put(b+40, p->display.base, 8);
    put(b+48, 1, 8);
    put(b+56, (uint64_t)p->display.pixels_per_line * 4u, 8);
    put(b+64, p->display.width, 8);
    put(b+72, p->display.height, 8);
    put(b+80, 32, 8);
    put(b+96, p->image.base + layout->tree_offset, 8);
    put(b+104, p->tree_size, 4);
    put(b+1144, actual, 8);
    put(t->view, 1, 4);
    put(t->view+4, 1, 4);
    t->view_length = 8;
    if (!prop(t, "name", (const uint8_t *)"device-tree", 12)) return O80_WIRE;
    put(t->view + t->view_length, 7, 4);
    t->view_length += 8;
    if (!prop(t, "name", (const uint8_t *)"chosen", 7) ||
        !scalar(t, "darwinboot-memory-size", p->window) ||
        !scalar(t, "darwinboot-memory-floor", MAIN) ||
        !prop(t, "darwinboot-memory-excluded", s->holes, 16u * p->excluded_slots) ||
        !prop(t, "darwinboot-memory-outside", s->lower, 16u * p->outside_slots) ||
        !scalar(t, "dram-base", p->dram_base) || !scalar(t, "dram-size", p->dram_bytes))
        return O80_WIRE;
    if (jh_boot_review(t->args, O80_ARGS, t->view, t->view_length, &layout->observed, s->allowed,
                       t->eligible_runs, &t->review) != JH_BOOT_OK ||
        t->review.actual != actual ||
        t->review.outside != t->bank0_offered + t->bank1_lower_offered ||
        t->review.whole_page_bytes != actual) return O80_WIRE;
    return O80_TRANSFER_OK;
}

static O80TransferStatus replay_for(const O80Plan *p, const O80Inventory *inv, O80ReadMap read_map,
                                    O80TryExit try_exit, void *ctx, O80Scratch *s, O80Transfer *out)
{
    O80Layout layout;
    uint64_t rejected[O80_TRIES] = {0};
    if (!out) return O80_ARGUMENT;
    empty(out, sizeof(*out));
    if (s) empty(s, sizeof(*s));
    if (!p || !read_map || !try_exit || !s) return O80_ARGUMENT;
    O80TransferStatus rc = layout_for(p, inv, &layout);
    if (rc != O80_TRANSFER_OK) return rc;
    for (uint32_t i = 0; i < O80_TRIES; ++i) {
        O80Map m = {0};
        uint64_t actual = 0;
        empty(out, sizeof(*out));
        if (i) empty(s, sizeof(*s));
        out->layout = layout;
        out->attempts = i + 1;
        uint64_t status = read_map(ctx, &m, s->map, sizeof(s->map));
        if (status) {
            rc = status == O80_SMALL_MAP ? O80_MAP_SIZE : O80_MAP_IO;
            break;
        }
        rc = O80_STALE;
        for (uint32_t j = 0; j < i; ++j) if (m.key == rejected[j]) goto failed;
        rc = collect(p, inv, &m, s, out);
        if (rc != O80_TRANSFER_OK) break;
        rc = tables(p, s, out, &actual);
        if (rc != O80_TRANSFER_OK) break;
        rc = encode(p, s, out, actual);
        if (rc != O80_TRANSFER_OK) break;
        /* Only the key belonging to this exact map reaches the exit test double. */
        status = try_exit(ctx, m.key);
        if (!status) return O80_TRANSFER_OK;
        if (status != O80_STALE_KEY) { rc = O80_EXIT_ERROR; break; }
        rejected[i] = m.key;
        rc = O80_EXIT_EXHAUSTED;
    }
failed:
    empty(out, sizeof(*out));
    empty(s, sizeof(*s));
    return rc;
}

O80TransferStatus o80_transfer_replay(const O80Plan *p, O80ReadMap read_map, O80TryExit try_exit,
                                      void *ctx, O80Scratch *s, O80Transfer *out)
{
    return replay_for(p, NULL, read_map, try_exit, ctx, s, out);
}

O80TransferStatus o80_profile_replay(const O80Plan *p, const O80Inventory *inv,
                                     O80ReadMap read_map, O80TryExit try_exit,
                                     void *ctx, O80Scratch *s, O80Transfer *out)
{
    if (!inv) {
        if (s) empty(s, sizeof(*s));
        if (out) empty(out, sizeof(*out));
        return O80_ARGUMENT;
    }
    return replay_for(p, inv, read_map, try_exit, ctx, s, out);
}
