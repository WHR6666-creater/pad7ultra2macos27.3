/* SPDX-License-Identifier: MIT
 * Narrow read-only GPT profile. Reject unfamiliar layouts rather than
 * inferring owner, sector size, partition role or a safe empty interval.
 */
#include "O80Dual.h"

static uint32_t le32(const uint8_t *p)
{
    return p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t le64(const uint8_t *p)
{
    return le32(p) | ((uint64_t)le32(p + 4) << 32);
}

static int same(const uint8_t *a, const uint8_t *b, size_t n)
{
    for (size_t i = 0; i < n; ++i) if (a[i] != b[i]) return 0;
    return 1;
}

static int zero(const uint8_t *a, size_t n)
{
    for (size_t i = 0; i < n; ++i) if (a[i]) return 0;
    return 1;
}

static uint32_t checksum(const uint8_t *bytes, size_t n, int header)
{
    uint32_t v = UINT32_MAX;
    for (size_t i = 0; i < n; ++i) {
        if (!header || i < 16u || i >= 20u) v ^= bytes[i];
        for (uint32_t j = 0; j < 8u; ++j)
            v = (v >> 1) ^ ((v & 1u) ? UINT32_C(0xedb88320) : 0);
    }
    return ~v;
}

static int header_ok(const uint8_t *h)
{
    return same(h, (const uint8_t *)"EFI PART", 8) && le32(h+8) == 0x10000u &&
           le32(h+12) == 92u && !le32(h+20) && !zero(h+56, 16) &&
           le32(h+84) == O80_GPT_ENTRY && checksum(h, 92, 1) == le32(h+16) &&
           zero(h+92, O80_GPT_SECTOR-92u);
}

static int role(const uint8_t *p, const char *text)
{
    for (uint32_t i = 0; i < 36u; ++i) {
        if (p[2u*i+1u] || p[2u*i] != (uint8_t)text[i]) return 0;
        if (!text[i]) return zero(p+2u*i, 72u-2u*i);
    }
    return 0;
}

int o80_gpt_review(const uint8_t *front, size_t front_size, const uint8_t *rear,
                   size_t rear_size, const uint8_t *capacity, size_t capacity_size,
                   uint64_t session, uint32_t lun, O80StorageLayout *out)
{
    const uint32_t b = O80_GPT_SECTOR, e = O80_GPT_ENTRY;
    if (!out) return O80_GPT_INPUT;
    *out = (O80StorageLayout){0};
    if (!session || lun > 7u || !front || !rear || !capacity || capacity_size != 32u ||
        front_size < 6u*b || rear_size < 5u*b || rear_size > 17u*b || front_size != rear_size + b ||
        !zero(capacity, 4) || !zero(capacity+8, 2) || capacity[10] != 16u || capacity[11])
        return O80_GPT_INPUT;
    uint32_t last = 0;
    for (uint32_t i = 4; i < 8; ++i) last = (last << 8) | capacity[i];
    if (last < 12u) return O80_GPT_RANGE;
    if (front[510] != 0x55u || front[511] != 0xaau || front[446] ||
        front[450] != 0xeeu || le32(front+454) != 1u || le32(front+458) != last ||
        !zero(front+462, 48) || !zero(front+512, b-512u)) return O80_GPT_MBR;
    const uint8_t *h = front+b, *k = rear+rear_size-b, *table = h+b;
    if (!header_ok(h) || !header_ok(k)) return O80_GPT_CRC;
    uint32_t count = le32(h+80);
    if (count < 128u || count > O80_GPT_MAX || (count % 32u) ||
        (size_t)count*e != rear_size-b) return O80_GPT_RANGE;
    size_t bytes = count*e;
    uint64_t first = le64(h+40), end = le64(h+48);
    if (le64(h+24) != 1u || le64(h+32) != last || le64(h+72) != 2u ||
        le64(k+24) != last || le64(k+32) != 1u || le64(k+72) > last ||
        last - le64(k+72) != bytes/b || first < 2u+bytes/b || first > end || end >= le64(k+72))
        return O80_GPT_RANGE;
    if (!same(h+40, k+40, 32) || !same(h+80, k+80, 12) || !same(table, rear, bytes))
        return O80_GPT_MIRROR;
    if (le32(h+88) != checksum(table, bytes, 0)) return O80_GPT_CRC;
    O80StorageLayout v = {0};
    v.total_bytes = ((uint64_t)last+1u)*b;
    v.session = session;
    v.lun = lun;
    for (uint32_t i = 0; i < count; ++i) {
        const uint8_t *p = table+i*e;
        if (zero(p, 16)) {
            if (!zero(p, e)) return O80_GPT_ID;
            continue;
        }
        if (zero(p+16, 16) || same(p+16, h+56, 16)) return O80_GPT_ID;
        uint64_t lo = le64(p+32), hi = le64(p+40);
        if (lo < first || lo > hi || hi > end) return O80_GPT_RANGE;
        for (uint32_t j = 0; j < i; ++j) {
            const uint8_t *q = table+j*e;
            if (zero(q, 16)) continue;
            if (same(p+16, q+16, 16)) return O80_GPT_ID;
            if (lo <= le64(q+40) && le64(q+32) <= hi) return O80_GPT_OVERLAP;
        }
        ++v.entries;
        uint64_t length = (hi-lo+1u)*b;
        v.occupied_bytes += length;
        if (role(p+56, "userdata")) {
            if (v.userdata_bytes) return O80_GPT_ROLE;
            v.userdata_bytes = length;
        }
        /* Reserved project label for a separately proven, pre-existing area.
         * A name alone never authorizes its use. No generic Linux/ESP reuse. */
        if (role(p+56, "O80_macOS")) {
            if (v.dedicated_bytes || le64(p+48) || (lo % 256u) || ((hi+1u) % 256u))
                return O80_GPT_ROLE;
            v.dedicated_bytes = length;
        }
    }
    if (!v.userdata_bytes) return O80_GPT_ROLE;
    *out = v;
    return O80_GPT_OK;
}

int o80_storage_budget(const O80StorageLayout *v, const O80Space *p, O80Budget *out)
{
    if (!out) return 0;
    *out = (O80Budget){0};
    const uint32_t common = O80_STORAGE_FS | O80_STORAGE_OTA_CLEAR | O80_STORAGE_STOCK_INTACT;
    if (!v || !p || !v->session || v->session != p->session || v->lun > 7u ||
        v->lun != p->lun || !v->entries || v->entries > O80_GPT_MAX ||
        ((v->total_bytes | v->occupied_bytes | v->userdata_bytes) & 4095u) ||
        (v->dedicated_bytes & 1048575u) || (v->dedicated_bytes && v->entries < 2u) ||
        v->total_bytes > (UINT64_C(1) << 44) || v->occupied_bytes >= v->total_bytes ||
        v->userdata_bytes > v->occupied_bytes || v->dedicated_bytes > v->occupied_bytes-v->userdata_bytes ||
        !p->fs_total || p->fs_total > v->userdata_bytes || p->fs_free > p->fs_total ||
        !p->ota_headroom || p->ota_headroom > p->fs_total || !p->mac_required ||
        (p->proof & common) != common || p->proof > O80_STORAGE_PROVED)
        return 0;
    out->session = p->session;
    out->lun = p->lun;
    uint64_t needed = O80_HYPEROS_FLOOR + p->ota_headroom;
    if (p->fs_free < needed) {
        out->shortfall = needed - p->fs_free;
        out->status = O80_STORAGE_LOW;
        return 1;
    }
    /* Surplus belongs to HyperOS. Do not add it to the macOS budget. */
    out->stock_surplus = p->fs_free - needed;
    if (!v->dedicated_bytes || p->proof != O80_STORAGE_PROVED) {
        out->status = O80_STORAGE_SEPARATE;
        return 1;
    }
    out->separate_capacity = v->dedicated_bytes;
    out->status = v->dedicated_bytes < p->mac_required ? O80_STORAGE_TOO_SMALL : O80_STORAGE_FITS;
    return 1;
}

uint32_t o80_boot_choice(uint32_t event, uint32_t proof, uint64_t session,
                         uint32_t lun, const O80Budget *budget)
{
    /* Once firmware services are gone no in-place switch is possible. */
    if (event >= O80_AFTER_EXIT) return O80_STOP;
    if (event != O80_SELECT_MAC || proof != O80_BOOT_REQUIRED || !session || !budget ||
        session != budget->session || lun > 7u || lun != budget->lun ||
        budget->status != O80_STORAGE_FITS || !budget->separate_capacity || budget->shortfall)
        return O80_STOCK;
    return O80_MAC_REQUEST;
}

uint32_t o80_boot_key(O80BootMenu *menu, uint32_t key, uint32_t proof,
                      uint64_t session, uint32_t lun, const O80Budget *budget)
{
    if (!menu) return O80_STOCK;
    if (menu->finished) return O80_STOP;
    if (session && session == menu->session && lun == menu->lun && menu->armed <= 1u &&
        o80_boot_choice(O80_SELECT_MAC, proof, session, lun, budget) == O80_MAC_REQUEST) {
        if (key == O80_KEY_MAC) {
            menu->armed = 1;
            return 0;
        }
        if (key == O80_KEY_CONFIRM && menu->armed) {
            menu->armed = 0;
            menu->finished = 1;
            return O80_MAC_REQUEST;
        }
    }
    menu->armed = 0;
    menu->finished = 1;
    return O80_STOCK;
}
