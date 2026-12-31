/* SPDX-License-Identifier: MIT
 * Only invented byte arrays. No raw media reads or generated disk image. */
#include "O80Dual.h"
#if !defined(O80_LINUX_ENTRY)
#include <stdio.h>
#endif

#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
#define B O80_GPT_SECTOR
#define GIB (UINT64_C(1)<<30)
#define LAST (UINT32_C(896)*262144u-1u)
static uint8_t front[B*6], rear[B*5], capacity[32];

static void wr(uint8_t *p, uint64_t v, uint32_t n)
{
    for (uint32_t i = 0; i < n; ++i) p[i] = (uint8_t)(v >> (i*8u));
}

static uint32_t crc(const uint8_t *p, uint32_t n)
{
    uint32_t out = 0xffffffffu;
    while (n--) {
        uint32_t t = ((out ^ *p++) & 0xffu);
        for (unsigned k = 0; k < 8; ++k) {
            if (t & 1u) t = (t >> 1) ^ 0xedb88320u;
            else t >>= 1;
        }
        out = (out>>8)^t;
    }
    return ~out;
}

static void entry(int index, uint32_t lo, uint32_t end, const char *text)
{
    uint8_t *p = front + 2*B + index*O80_GPT_ENTRY;
    p[0] = 1;
    p[16] = (uint8_t)(index+8);
    wr(p+32, lo, 8);
    wr(p+40, end-1u, 8);
    for (uint32_t i = 0; text[i]; ++i) p[56+i*2u] = (uint8_t)text[i];
}

static void finish(void)
{
    for (uint32_t i = 0; i < B*4; ++i) rear[i] = front[2*B+i];
    for (uint32_t copy = 0; copy < 2; ++copy) {
        uint8_t *p = copy ? rear + 4*B : front + B;
        wr(p+16, 0, 4);
        wr(p+88, crc(rear, 4*B), 4);
        wr(p+16, crc(p, 92), 4);
    }
}

static void build(const char *label)
{
    for (uint32_t i = 0; i < 6u*B; ++i) front[i] = 0;
    for (uint32_t i = 0; i < 5u*B; ++i) rear[i] = 0;
    for (uint32_t i = 0; i < 4; ++i) capacity[7u-i] = (uint8_t)(LAST>>(i*8u));
    capacity[10] = 16;
    front[510] = 0x55; front[511] = 0xaa; front[450] = 0xee;
    wr(front+454, 1, 4); wr(front+458, LAST, 4);
    for (uint32_t copy = 0; copy < 2; ++copy) {
        uint8_t *h = copy ? rear + B*4 : front + B;
        for (uint32_t i = 0; i < 8; ++i) h[i] = (uint8_t)"EFI PART"[i];
        wr(h+8, 0x10000, 4); wr(h+12, 92, 4); h[56] = 11;
        wr(h+24, copy ? LAST : 1u, 8); wr(h+32, copy ? 1u : LAST, 8);
        wr(h+40, 6, 8); wr(h+48, LAST-5, 8);
        wr(h+72, copy ? LAST-4 : 2, 8); wr(h+80, 128, 4); wr(h+84, 128, 4);
    }
    entry(0, 256, 512, "boot_a");
    entry(1, 512, 1024, "boot_b");
    entry(2, 1024, 1u << 22, "super");
    entry(4, 16u<<18, 336u<<18, "userdata");
    entry(5, 336u<<18, 784u<<18, label);
    finish();
}

static int review(O80StorageLayout *v)
{
    return o80_gpt_review(front, sizeof(front), rear, sizeof(rear),
                          capacity, sizeof(capacity), 91, 4, v);
}

int o80_dual_tests(void)
{
    O80StorageLayout v;
    O80Budget b;
    O80Space p = {91, 300u*GIB, O80_HYPEROS_FLOOR + 16u*GIB, 16u*GIB, 400u*GIB, 4, 31};
    _Static_assert(O80_HYPEROS_FLOOR == 62500000u*UINT64_C(4096), "256 decimal GB");
    CHECK(crc((const uint8_t *)"123456789", 9) == 0xcbf43926u);
    build("O80_macOS");
    CHECK(review(&v) == O80_GPT_OK);
    CHECK(v.total_bytes == 896u*GIB && v.userdata_bytes == 320u*GIB && v.entries == 5u);
    CHECK(v.dedicated_bytes == 448u*GIB && v.session == p.session && v.lun == p.lun);
    CHECK(o80_storage_budget(&v, &p, &b) && b.status == O80_STORAGE_FITS);
    CHECK(!b.shortfall && !b.stock_surplus && b.separate_capacity == v.dedicated_bytes);
    for (uint32_t i = 0; i < 64; ++i) {
        O80BootMenu menu = {91, 4, 0, 0};
        CHECK(o80_boot_choice(O80_DEFAULT, i, 91, 4, &b) == O80_STOCK);
        CHECK(o80_boot_choice(O80_RETURNED, i, 91, 4, &b) == O80_STOCK);
        CHECK(o80_boot_choice(O80_AFTER_EXIT, i, 91, 4, &b) == O80_STOP);
        CHECK(o80_boot_key(&menu, O80_KEY_MAC, i, 91, 4, &b) == (i == 63u ? 0u : O80_STOCK));
        CHECK(o80_boot_key(&menu, O80_KEY_CONFIRM, 63, 91, 4, &b) ==
              (uint32_t)(i == 63u ? O80_MAC_REQUEST : O80_STOP));
        CHECK(o80_boot_key(&menu, O80_KEY_CONFIRM, 63, 91, 4, &b) == O80_STOP);
    }
    for (uint32_t i = 0; i < 6; ++i) {
        O80BootMenu menu = {91,4,0,0};
        CHECK(!o80_boot_key(&menu, O80_KEY_MAC, 63, 91, 4, &b));
        uint32_t key = i == 0 ? O80_KEY_TIMEOUT : i == 1 ? O80_KEY_CANCEL :
                       i == 2 ? O80_KEY_STOCK : O80_KEY_CONFIRM;
        CHECK(o80_boot_key(&menu, key, i == 3 ? 31 : 63, i == 4 ? 92 : 91, i == 5 ? 3 : 4, &b)
              == O80_STOCK);
    }
    --p.fs_free;
    CHECK(o80_storage_budget(&v, &p, &b) && b.shortfall == 1u && b.status == O80_STORAGE_LOW);
    CHECK(o80_boot_choice(O80_SELECT_MAC, 63, 91, 4, &b) == O80_STOCK);
    p.fs_free = p.fs_total;
    p.mac_required = 448u*GIB+1u;
    CHECK(o80_storage_budget(&v, &p, &b) && b.stock_surplus && b.status == O80_STORAGE_TOO_SMALL);
    p.mac_required = 64u*GIB;
    for (uint32_t i = 0; i < 31; ++i) {
        p.proof = i;
        int r = o80_storage_budget(&v, &p, &b);
        CHECK((r && b.status == O80_STORAGE_SEPARATE) || (!r && !b.session));
        CHECK(o80_boot_choice(O80_SELECT_MAC, 63, 91, 4, &b) == O80_STOCK);
    }
    p.proof = 31; p.session++;
    CHECK(!o80_storage_budget(&v, &p, &b) && !b.session);
    p.session--; p.lun++;
    CHECK(!o80_storage_budget(&v, &p, &b));
    p.lun--; p.ota_headroom = 0;
    CHECK(!o80_storage_budget(&v, &p, &b));
    p.ota_headroom = UINT64_MAX;
    CHECK(!o80_storage_budget(&v, &p, &b));
    p.ota_headroom = 16u*GIB;
    build("linux");
    CHECK(review(&v) == 1 && !v.dedicated_bytes);
    CHECK(o80_storage_budget(&v, &p, &b) && b.status == O80_STORAGE_SEPARATE);
    for (uint32_t i = 0; i < 14; ++i) {
        build("O80_macOS");
        switch (i) {
        case 0: rear[0] ^= 1; break;
        case 1: rear[4u*B+16] ^= 1; break;
        case 2: front[B+16] ^= 1; break;
        case 3: front[446] = 0x80; break;
        case 4: wr(front+2u*B+32, 0, 8); finish(); break;
        case 5: wr(front+2u*B+40, 512, 8); finish(); break;
        case 6: wr(front+2u*B+40, LAST, 8); finish(); break;
        case 7: entry(3, 800u<<18, 801u<<18, "userdata"); front[2u*B+3u*128u+16u]=99; finish(); break;
        case 8: front[2u*B+16] = 9; finish(); break;
        case 9: wr(rear+4u*B+72, UINT64_MAX, 8); finish(); break;
        case 10: front[B*2+3*128+16] = 1; finish(); break;
        case 11: front[512] = 1; break;
        case 12: front[B*2+2] ^= 1; rear[2] ^= 1; break;
        default: capacity[10] = 2; break;
        }
        CHECK(review(&v) < 0 && !v.session && !v.entries && !v.dedicated_bytes);
    }
    CHECK(o80_gpt_review(NULL, 0, rear, 0, capacity, 32, 1, 7, &v) < 0);
    return 0;
}

#if !defined(O80_LINUX_ENTRY)
int main(void)
{
    int n = o80_dual_tests();
    if (n) fprintf(stderr, "dual failed at line %d\n", n);
    else puts("PASS dual: mirror, protected areas, 256 GB floor and selection");
    return n != 0;
}
#endif
