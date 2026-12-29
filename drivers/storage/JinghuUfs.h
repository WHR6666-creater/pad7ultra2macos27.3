/* Offline O80 UFS block protocol model. This API has no hardware transport. */
#ifndef JINGHU_UFS_H
#define JINGHU_UFS_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum {
    JH_UFS_BLOCK_BYTES = 4096,
    JH_UFS_MAX_BLOCKS = 16,
    JH_UFS_MAX_RESERVED = 64,
    JH_UFS_READ = 1,
    JH_UFS_LEGACY = 1,
    /* Named values reject raw bank ordinals, including 0-initialized metadata. */
    JH_UFS_BANK0 = 0xB0,
    JH_UFS_BANK1 = 0xB1
};

enum {
    JH_UFS_SYNTHETIC = 1,
    JH_UFS_NORMAL_LUN = 2,
    JH_UFS_OBSERVED_CAPACITY = 4,
    JH_UFS_EXPLICIT_SLICE = 8,
    JH_UFS_EXCLUSIVE_SCRATCH = 16,
    JH_UFS_DIRECT_DMA = 32,
    JH_UFS_CACHE_SYNCED = 64,
    JH_UFS_QUEUE_IDLE = 128,
    JH_UFS_REQUIREMENTS = 255
};

enum {
    JH_UFS_OK = 0, JH_UFS_FINISHED = 1,
    JH_UFS_RO = -1, JH_UFS_UNKNOWN = -2, JH_UFS_CAPACITY = -3,
    JH_UFS_RANGE = -4, JH_UFS_DMA = -5, JH_UFS_STATE = -6,
    JH_UFS_QUARANTINED = -7, JH_UFS_BAD_ARGUMENT = -8
};

enum {
    JH_UFS_FRESH, JH_UFS_READY, JH_UFS_IN_FLIGHT, JH_UFS_DONE, JH_UFS_FAULT
};

typedef struct {
    uint64_t start, end;
} JhUfsSpan;

typedef struct {
    uint64_t session, capacity_session, slice_session, dma_session;
    JhUfsSpan slice;          /* Explicit [first block, exclusive end block). */
    JhUfsSpan allowed;        /* Exclusive synthetic byte aperture, no aliasing. */
    JhUfsSpan scratch;        /* Payload only. Guard page required on either side. */
    uint32_t flags, lun, slice_lun, bank, address_bits, queue_mode;
    uint8_t capacity16[32];   /* Detached READ CAPACITY(16) payload, big endian. */
} JhUfsEvidence;

typedef struct {
    uint64_t session, token, relative_lba, blocks, buffer_bytes;
    uint32_t direction, lun;
} JhUfsRequest;

/* Caller owns one zero-initialized plan per serialized, immutable request. */
typedef struct {
    uint64_t token, ordinal, base_lba, total, completed, scratch;
    uint32_t state, lun, limit, pending, tag;
} JhUfsPlan;

typedef struct {
    uint64_t token, ordinal, output_offset;
    uint32_t byte_count;
    uint8_t upiu[32], prdt[16];
} JhUfsChunk;

typedef struct {
    uint64_t token, ordinal;
    uint32_t received, ocs, guards_intact, finished;
    uint8_t response[32];
} JhUfsReply;

int jh_ufs_open(JhUfsPlan *plan, const JhUfsRequest *request, const JhUfsEvidence *evidence,
                const JhUfsSpan *reserved, uint32_t count);
int jh_ufs_next(JhUfsPlan *plan, JhUfsChunk *chunk);
int jh_ufs_complete(JhUfsPlan *plan, const JhUfsReply *reply);

#ifdef __cplusplus
}
#endif
#endif
