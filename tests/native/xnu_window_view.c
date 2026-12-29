/* Test-only adapter. The generated include contains exactly seven pure range
 * functions from the pinned candidate. All data lives in ordinary host RAM.
 * No pmap, register, firmware, page adoption or hardware access primitives. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef uint64_t pmap_paddr_t;
typedef unsigned DTEntry;
typedef struct
{
    uint64_t base, end;
} arm_vm_excluded_range_t;
typedef struct
{
    uint64_t topOfKernelData;
} boot_args;
enum
{
    kSuccess = 0,
    ARM_VM_OUTSIDE_RANGES = 64
};
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define ARM_VM_EXCLUDED_RESERVE(span) MAX((span) / 64, (uint64_t)32 * 1024 * 1024)

static uint64_t gDramBase, gDramSize, gPhysBase, mem_size, avail_start;
static uint64_t PAGE_MASK, ARM_TT_TWIG_OFFMASK;
static unsigned arm_vm_outside_count, arm_vm_excluded_count;
static uint64_t arm_vm_outside_base, arm_vm_outside_end, arm_vm_excluded_size, arm_vm_excluded_table_pa;
static arm_vm_excluded_range_t arm_vm_outside_table[64], scratch[64];
static arm_vm_excluded_range_t *arm_vm_excluded_table;
static uint32_t on;
static const uint8_t *properties[3];
static unsigned lengths[3];
static int rejected;

static bool PE_parse_boot_argn(const char *name, void *dst, size_t n)
{
    if (strcmp(name, "memory-outside") || n != sizeof(on))
        return false;
    memcpy(dst, &on, n);
    return true;
}
static int SecureDTLookupEntry(const void *root, const char *name, DTEntry *entry)
{
    if (root || strcmp(name, "/chosen"))
        return -1;
    *entry = 1;
    return 0;
}
static int SecureDTGetProperty(DTEntry entry, const char *name, const void **p, unsigned *n)
{
    const char *labels[] = {"darwinboot-memory-excluded", "darwinboot-memory-outside",
                            "darwinboot-memory-outside-kept"};
    if (entry != 1)
        return -1;
    for (unsigned k = 0; k < 3; k++)
        if (!strcmp(labels[k], name) && lengths[k])
        {
            *p = properties[k];
            *n = lengths[k];
            return 0;
        }
    return -1;
}
/* Return only the fixed test array, regardless of the numeric input. */
static void *phystokv(uint64_t token)
{
    if (token != avail_start)
        rejected = 1;
    return scratch;
}
#define panic(...)                                                                                                     \
    do                                                                                                                 \
    {                                                                                                                  \
        rejected = 1;                                                                                                  \
        return;                                                                                                        \
    } while (0)
#include "window-functions.inc"

/* params = page, pa, span, top, dram_base, dram_size, enabled.
 * Wire properties are (start, bytes), outputs are (start, exclusive end). */
int jh_window_oracle(const uint64_t p[7], const uint8_t *ex, unsigned nx, const uint8_t *low, unsigned nl,
                     const uint8_t *held, unsigned nh, uint64_t summary[6], uint64_t result_ex[128],
                     uint64_t result_low[128])
{
    boot_args args;
    uint64_t a, b, cur;
    if (!p || !ex || !low || !held || nx > 64 || nl > 64 || nh > 64 || !summary || !result_ex || !result_low ||
        (p[0] != 4096 && p[0] != 16384) || p[1] > (1ULL << 36) || !p[2] || p[2] > (1ULL << 34) || p[3] < p[1] ||
        p[3] > p[1] + p[2] || p[3] % p[0] || p[6] > 1)
        return -1;
    PAGE_MASK = p[0] - 1;
    ARM_TT_TWIG_OFFMASK = p[0] * (p[0] / 8) - 1;
    gPhysBase = p[1];
    mem_size = p[2];
    avail_start = args.topOfKernelData = p[3];
    gDramBase = p[4];
    gDramSize = p[5];
    on = (uint32_t)p[6];
    properties[0] = ex;
    properties[1] = low;
    properties[2] = held;
    lengths[0] = nx * 16;
    lengths[1] = nl * 16;
    lengths[2] = nh * 16;
    memset(scratch, 0, sizeof(scratch));
    memset(arm_vm_outside_table, 0, sizeof(arm_vm_outside_table));
    arm_vm_excluded_count = arm_vm_outside_count = 0;
    arm_vm_outside_base = arm_vm_outside_end = arm_vm_excluded_size = arm_vm_excluded_table_pa = 0;
    arm_vm_excluded_table = NULL;
    rejected = 0;
    arm_vm_excluded_init(&args);
    if (rejected)
        return 1;
    arm_vm_outside_init();
    if (arm_vm_excluded_count > 64 || arm_vm_outside_count > 64)
        return -2;
    cur = 0;
    for (unsigned i = 0; i < arm_vm_excluded_count; i++)
    {
        if (!arm_vm_excluded_range(cur, &a, &b) || a >= b || a < cur)
            return -3;
        result_ex[2 * i] = a;
        result_ex[2 * i + 1] = b;
        cur = b;
    }
    for (unsigned i = 0; i < arm_vm_outside_count; i++)
    {
        if (!arm_vm_outside_range(i, &a, &b))
            return -4;
        result_low[2 * i] = a;
        result_low[2 * i + 1] = b;
    }
    summary[0] = arm_vm_excluded_count;
    summary[1] = arm_vm_excluded_size;
    summary[2] = arm_vm_outside_count;
    summary[3] = arm_vm_outside_base;
    summary[4] = arm_vm_outside_end;
    summary[5] = avail_start - args.topOfKernelData;
    return 0;
}
