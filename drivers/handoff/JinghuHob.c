/* Bounded, detached FDT checks only. No HOB generation, firmware calls or media I/O. */
#include "JinghuHob.h"

#define FDT_LIMIT 2097152U
#define SECTOR 512ULL
#define PAGE_BYTES 4096ULL
#define LOW_LIMIT 4294967296ULL

static uint32_t be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

static uint64_t be64(const uint8_t *p)
{
    return ((uint64_t)be32(p) << 32) | be32(p + 4);
}

static int same(const uint8_t *str, uint32_t length, const char *key)
{
    uint32_t i;
    for (i = 0; i < length; ++i)
        if (!key[i] || str[i] != (uint8_t)key[i])
            return 0;
    return key[length] == 0;
}

static int extent(uint64_t start, uint64_t length)
{
    return length && length <= UINT64_MAX - start;
}

static int intersects(uint64_t a, uint64_t na, uint64_t b, uint64_t nb)
{
    return a < b + nb && b < a + na;
}

/* Read the v17 header, with independently bounded reserve, structure and string sections. */
static int layout(const uint8_t *b, uint32_t n, uint32_t *pos, uint32_t *end, uint32_t *strings, uint32_t *strings_end)
{
    uint32_t st = be32(b + 8), names = be32(b + 12), r = be32(b + 16), sl = be32(b + 36), nl = be32(b + 32);
    if (be32(b) != 0xd00dfeedU || be32(b + 4) != n || be32(b + 20) != 17 || !be32(b + 24) || be32(b + 24) > 17 ||
        r < 40 || r % 8 || r >= st || st % 4 || st >= names || names > n || sl % 4 || sl > names - st || nl > n - names)
        return 0;
    while (st - r >= 16)
    {
        uint64_t a = be64(b + r), size = be64(b + r + 8);
        if (!a && !size)
        {
            *pos = st;
            *end = st + sl;
            *strings = names;
            *strings_end = names + nl;
            return 1;
        }
        if (!extent(a, size))
            return 0;
        r += 16;
    }
    return 0;
}

/* Independent bounded extraction of the two unsigned big-endian /chosen cells.
   Other node semantics and ownership are checked separately by the receipt verifier. */
static int chosen(const uint8_t *b, uint32_t pos, uint32_t end, uint32_t strings, uint32_t names_end, uint64_t *start,
                  uint64_t *finish)
{
    uint32_t depth = 0, nodes = 0, width = 0, seen = 0, targets = 0, in_chosen = 0;
    uint8_t children[64] = {0};
    while (pos < end)
    {
        uint32_t tok = be32(b + pos);
        pos += 4;
        if (tok == 4)
            continue;
        if (tok == 1)
        {
            uint32_t z = pos, name_len;
            while (z < end && z - pos < 256 && b[z])
                ++z;
            if (depth >= 64 || z >= end || z - pos >= 256 || nodes >= 32768)
                return 0;
            name_len = z - pos;
            if (!depth)
            {
                if (nodes || name_len)
                    return 0;
            }
            else
            {
                if (!name_len)
                    return 0;
                children[depth - 1U] = 1;
                if (same(b + pos, name_len, "chosen"))
                {
                    if (depth != 1 || ++targets != 1)
                        return 0;
                    in_chosen = 1;
                }
                else if (name_len > 6 && b[pos + 6] == '@' && same(b + pos, 6, "chosen"))
                {
                    return 0;
                }
            }
            ++nodes;
            children[depth++] = 0;
            pos = (z + 4U) & ~3U;
        }
        else if (tok == 2)
        {
            if (!depth)
                return 0;
            if (depth == 2)
                in_chosen = 0;
            --depth;
        }
        else if (tok == 3)
        {
            uint32_t len, off, z, key, keylen, bit;
            if (!depth || children[depth - 1U] || end - pos < 8U)
                return 0;
            len = be32(b + pos);
            off = be32(b + pos + 4);
            pos += 8;
            if (len > end - pos || off >= names_end - strings)
                return 0;
            key = strings + off;
            z = key;
            while (z < names_end && z - key < 256 && b[z])
                ++z;
            if (z == key || z >= names_end || z - key >= 256)
                return 0;
            keylen = z - key;
            if (depth == 1 && same(b + key, keylen, "#address-cells"))
            {
                if (width || len != 4)
                    return 0;
                width = be32(b + pos);
                if (width != 1 && width != 2)
                    return 0;
            }
            bit = same(b + key, keylen, "linux,initrd-start") ? 1U
                                                              : (same(b + key, keylen, "linux,initrd-end") ? 2U : 0U);
            if (bit)
            {
                uint64_t value;
                if (depth != 2 || !in_chosen || (seen & bit) || !width || len != width * 4U)
                    return 0;
                value = len == 4 ? be32(b + pos) : be64(b + pos);
                if (bit == 1)
                    *start = value;
                else
                    *finish = value;
                seen |= bit;
            }
            pos = (pos + len + 3U) & ~3U;
        }
        else if (tok == 9)
        {
            return pos == end && !depth && targets == 1 && seen == 3;
        }
        else
            return 0;
    }
    return 0;
}

/* Reading only detached little-endian records avoids alignment assumptions. */
static uint32_t little32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t little64(const uint8_t *p)
{
    return little32(p) | ((uint64_t)little32(p + 4) << 32);
}

static JhHobStatus table_view(const JhTableSnapshot *snap, const JhHobEvidence *e)
{
    /* EFI_DTB_TABLE_GUID. The host ABI probe uses the pinned Mu GUID macro. */
    static const uint8_t dtb[16] = {0xd5, 0x21, 0xb6, 0xb1, 0x9c, 0xf1, 0xa5, 0x41,
                                    0x83, 0x0b, 0xd9, 0x15, 0x2c, 0x69, 0xaa, 0xe0};
    uint64_t cursor = e->copy_start, end = cursor + e->copy_size, prev = 0;
    uint32_t i, found = 0;
    if (!snap->tables || !snap->table_count || snap->table_count > 1024 || snap->table_bytes != 24U * snap->table_count)
        return JH_HOB_CONFIG;
    for (i = 0; i < snap->table_count; ++i)
    {
        const uint8_t *p = snap->tables + i * 24U;
        uint64_t value = little64(p + 16);
        uint32_t j = 0;
        while (j < 16 && p[j] == dtb[j])
            ++j;
        if (j == 16)
        {
            if (found || value != e->copy_start)
                return JH_HOB_CONFIG;
            found = 1;
        }
        else if (value >= e->copy_start && value < end)
        {
            return JH_HOB_CONFIG;
        }
    }
    if (!found)
        return JH_HOB_CONFIG;
    if (!snap->descriptors || snap->version != 1 || snap->stride < 40 || snap->stride > 4096 || snap->stride % 8 ||
        !snap->map_bytes || snap->map_bytes > 8U * 1024U * 1024U || snap->map_bytes % snap->stride ||
        snap->map_bytes / snap->stride > 8192)
        return JH_HOB_DESCRIPTOR;
    for (i = 0; i < snap->map_bytes; i += snap->stride)
    {
        const uint8_t *p = snap->descriptors + i;
        uint64_t a = little64(p + 8), pages = little64(p + 24), b;
        if (a % PAGE_BYTES || !pages || pages > (UINT64_MAX - a) / PAGE_BYTES || a < prev || little64(p + 16))
            return JH_HOB_DESCRIPTOR;
        b = a + pages * PAGE_BYTES;
        prev = b;
        if (a >= end || b <= e->copy_start)
            continue;
        /* UEFI 2.11 section 4.6.1.3 requires EfiACPIReclaimMemory (9).
         * Requiring WB-only (8), zero VirtualStart, ordered, non-overlapping
         * records is the narrower comparison policy of this board project. */
        if (a > cursor || little32(p) != 9 || little64(p + 32) != 8)
            return JH_HOB_LIFETIME;
        cursor = b < end ? b : end;
    }
    return cursor == end ? JH_HOB_OK : JH_HOB_LIFETIME;
}

static JhHobStatus review_detached(const JhHobEvidence *e, const uint8_t *origin, uint32_t n, const uint8_t *copy,
                                   uint32_t nc, const uint8_t *live, uint32_t nl, const JhHobSpan *denied, uint32_t nd,
                                   const JhTableSnapshot *snapshots, uint32_t snapshot_count, JhHobSummary *out)
{
    JhHobSummary result = {0};
    uint64_t start = 0, finish = 0, reserved_end, previous = 0;
    uint32_t i, pos, end, names, names_end;
    if (!out)
        return JH_HOB_ARGUMENT;
    *out = result;
    if (!e || !origin || !copy || !live || !denied || !nd || nd > 8192 || n < 40 || n > FDT_LIMIT || nc != n || nl != n)
        return JH_HOB_ARGUMENT;
    if (!e->epoch || e->origin_epoch != e->epoch || e->hob_epoch != e->epoch || e->copy_epoch != e->epoch ||
        e->live_epoch != e->epoch || e->table_epoch != e->epoch || e->owner_epoch != e->epoch || e->table_count != 1 ||
        e->fresh_origin != 1 || e->chosen_plain != 1 || e->mailbox_excluded != 1)
        return JH_HOB_SOURCE;
    if (snapshots)
    {
        if (snapshot_count != 3 || e->entry_count || e->entry_x0 || e->entry_value_bytes)
            return JH_HOB_SOURCE;
        if (e->table_ns >= e->lookup_ns)
            return JH_HOB_ORDER;
    }
    else if (e->entry_count != 1 || e->entry_value_bytes != 8)
        return JH_HOB_SOURCE;
    if (!e->prepi_ns || e->table_ns <= e->prepi_ns || e->table_ns >= e->final_ns || e->lookup_ns <= e->prepi_ns ||
        e->lookup_ns >= e->final_ns)
        return JH_HOB_ORDER;
    if (e->origin_start < 1048576ULL || e->origin_start >= LOW_LIMIT || e->origin_start % 8 ||
        e->handoff_x0 != e->origin_start || (!snapshots && e->entry_x0 != e->origin_start) || e->origin_size < n ||
        e->origin_size > LOW_LIMIT - e->origin_start)
        return JH_HOB_ORIGIN;
    if (!e->copy_start || e->copy_start % PAGE_BYTES || e->table_copy != e->copy_start ||
        e->live_copy != e->copy_start || e->copy_size != (n + PAGE_BYTES - 1U) / PAGE_BYTES * PAGE_BYTES ||
        !extent(e->copy_start, e->copy_size) ||
        intersects(e->origin_start, e->origin_size, e->copy_start, e->copy_size))
        return JH_HOB_COPY;
    if (snapshots)
    {
        for (i = 0; i < 3; ++i)
        {
            JhHobStatus status;
            uint64_t when = i == 0 ? e->table_ns : (i == 1 ? e->lookup_ns : e->final_ns);
            if (snapshots[i].epoch != e->epoch || snapshots[i].stage != i + 1 || snapshots[i].time_ns != when)
                return JH_HOB_ORDER;
            status = table_view(&snapshots[i], e);
            if (status != JH_HOB_OK)
                return status;
        }
    }
    for (i = 0; i < n; ++i)
        if (origin[i] != copy[i] || origin[i] != live[i])
            return JH_HOB_TREE;
    if (!layout(origin, n, &pos, &end, &names, &names_end))
        return JH_HOB_TREE;
    if (!chosen(origin, pos, end, names, names_end, &start, &finish) || !start || finish <= start ||
        start != e->observed_start || finish != e->observed_end)
        return JH_HOB_CHOSEN;
    result.fdt_bytes = n;
    result.source_bytes = finish - start;
    result.padding_bytes = (SECTOR - result.source_bytes % SECTOR) % SECTOR;
    if (result.padding_bytes > UINT64_MAX - finish || e->padding_bytes != result.padding_bytes ||
        e->padding_confirmed != (result.padding_bytes ? 1ULL : 0ULL))
        return JH_HOB_PADDING;
    result.rounded_bytes = result.source_bytes + result.padding_bytes;
    if (!e->owner_start || !extent(e->owner_start, e->owner_size))
        return JH_HOB_OWNER;
    reserved_end = e->owner_start + e->owner_size;
    if (e->owner_start > start || finish + result.padding_bytes > reserved_end ||
        intersects(e->owner_start, e->owner_size, e->origin_start, e->origin_size) ||
        intersects(e->owner_start, e->owner_size, e->copy_start, e->copy_size))
        return JH_HOB_OWNER;
    for (i = 0; i < nd; ++i)
    {
        uint64_t a = denied[i].start, size = denied[i].size;
        if (a < previous || !extent(a, size) || intersects(a, size, e->owner_start, e->owner_size))
            return JH_HOB_DENIED;
        previous = a + size;
    }
    result.sector_count = result.rounded_bytes / SECTOR;
    result.last_sector = result.sector_count - 1U;
    *out = result;
    return JH_HOB_OK;
}

JhHobStatus jh_hob_review(const JhHobEvidence *e, const uint8_t *origin, uint32_t n, const uint8_t *copy, uint32_t nc,
                          const uint8_t *live, uint32_t nl, const JhHobSpan *denied, uint32_t nd, JhHobSummary *out)
{
    return review_detached(e, origin, n, copy, nc, live, nl, denied, nd, 0, 0, out);
}

JhHobStatus jh_table_review(const JhHobEvidence *e, const uint8_t *origin, uint32_t n, const uint8_t *copy, uint32_t nc,
                            const uint8_t *live, uint32_t nl, const JhHobSpan *denied, uint32_t nd,
                            const JhTableSnapshot *snapshots, uint32_t snapshot_count, JhHobSummary *out)
{
    if (!snapshots || snapshot_count != 3)
    {
        if (out)
        {
            JhHobSummary empty = {0};
            *out = empty;
        }
        return JH_HOB_ARGUMENT;
    }
    return review_detached(e, origin, n, copy, nc, live, nl, denied, nd, snapshots, snapshot_count, out);
}
