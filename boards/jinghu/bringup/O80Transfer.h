/* Replay a detached final EFI map. This is a value-only host interface, not an EFI entry. */
#ifndef O80_TRANSFER_H
#define O80_TRANSFER_H

#include "JinghuBoot.h"
#include "JinghuMemory.h"
#include "O80Capacity.h"

#ifdef __cplusplus
extern "C" {
#endif

enum {
    O80_MAP_MAX = 512, O80_STRIDE_MAX = 128, O80_RUN_MAX = 128,
    O80_TRIES = 3, O80_ARGS = 1152, O80_VIEW = 4096, O80_SLOTS = 64
};
enum {
    O80_MAC_ROUTE = 1, O80_VOLUME_RESOLVED = 2, O80_LOADER_V2 = 4, O80_LIVE_FDT = 8,
    O80_HELD_COMPLETE = 16, O80_UFS_DRAINED = 32, O80_OTHER_DMA_QUIET = 64,
    O80_EXPECTED = 127
};

#define O80_STALE_KEY UINT64_C(0x8000000000000002)
#define O80_SMALL_MAP UINT64_C(0x8000000000000005)

typedef enum {
    O80_TRANSFER_OK, O80_ARGUMENT, O80_IMAGE, O80_LAYOUT, O80_POLICY,
    O80_MAP_IO, O80_MAP_SIZE, O80_MAP_SHAPE, O80_MAP_OVERLAP, O80_MAP_OWNER,
    O80_STALE, O80_MAP_COVERAGE, O80_TABLE_FULL, O80_WIRE,
    O80_EXIT_ERROR, O80_EXIT_EXHAUSTED
} O80TransferStatus;

typedef struct {
    uint64_t base, end, entry, code_base, code_end;
} O80Image;

typedef struct {
    O80Image image;                        /* verified file bounds, never dereferenced */
    uint64_t session, load, window, live_main_end, dram_base, dram_bytes;
    uint64_t payload_sizes[4];             /* RAM disk, trust, add-on, policy, in that order */
    JhGopMode display;
    uint32_t tree_size, excluded_slots, outside_slots;
    uint32_t grant_count, held_count;
    const JhBootSpan *grants, *held;        /* verified owner windows and all exclusions */
} O80Plan;

typedef struct {
    uint64_t session, key;
    uint32_t size, stride, version, conditions;
} O80Map;

/* Supply test doubles working solely with copies, not Boot Services pointers.
 * Arrays, plan, output and workspace must be independent and stable for the call. */
typedef uint64_t (*O80ReadMap)(void *ctx, O80Map *description, uint8_t *copy, size_t capacity);
typedef uint64_t (*O80TryExit)(void *ctx, uint64_t key);

typedef struct {
    JhBootObserved observed;
    uint64_t args_offset, tree_offset, entry_offset, low_hold;
} O80Layout;

typedef struct {
    uint8_t map[O80_MAP_MAX * O80_STRIDE_MAX];
    jh_span input[JH_MAX_RECORDS], runs[JH_MAX_RECORDS];
    JhBootSpan allowed[JH_MAX_RECORDS];
    JhBootSpan bounds[O80_MAP_MAX];
    uint8_t holes[16 * O80_SLOTS], lower[16 * O80_SLOTS];
} O80Scratch;

typedef struct {
    O80Layout layout;
    JhBootSummary review;
    uint64_t bank0_offered, bank1_lower_offered, withheld_upper;
    uint32_t attempts, descriptors, eligible_runs, excluded_count, outside_count, view_length;
    uint8_t args[O80_ARGS], view[O80_VIEW]; /* redacted ABI and detached two-node ADT projection */
} O80Transfer;

O80TransferStatus o80_transfer_layout(const O80Plan *plan, O80Layout *layout);
O80TransferStatus o80_transfer_replay(const O80Plan *plan, O80ReadMap read_map, O80TryExit try_exit,
                                      void *ctx, O80Scratch *scratch, O80Transfer *out);
/* The legacy call stays capped at the original 12 GiB layout. This entry
 * additionally requires independent inventory evidence from the same boot. */
O80TransferStatus o80_profile_replay(const O80Plan *plan, const O80Inventory *inventory,
                                     O80ReadMap read_map, O80TryExit try_exit,
                                     void *ctx, O80Scratch *scratch, O80Transfer *out);
#ifdef __cplusplus
}
#endif
#endif
