/* Host-only O80 read planner. No MMIO, system calls, physical pointer casts,
 * controller commands, partition discovery or externally supplied CDBs. */
#include "JinghuUfs.h"

static uint64_t be_number(const uint8_t *bytes, unsigned count)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < count; ++i)
        value = (value << 8) | bytes[i];
    return value;
}

static void big32(uint8_t *dst, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        dst[i] = (uint8_t)(value >> (24u - 8u * i));
}

static void little(uint8_t *dst, uint64_t value, unsigned count)
{
    for (unsigned i = 0; i < count; ++i)
        dst[i] = (uint8_t)(value >> (8u * i));
}

static int dma_valid(const JhUfsEvidence *ev, const JhUfsSpan *cuts, uint32_t n)
{
    const uint64_t page = JH_UFS_BLOCK_BYTES;
    const uint64_t start = ev->scratch.start;
    const uint64_t end = ev->scratch.end;
    if ((n && !cuts) || n > JH_UFS_MAX_RESERVED)
        return 0;
    if (ev->bank != JH_UFS_BANK0 && ev->bank != JH_UFS_BANK1)
        return 0;
    if (ev->address_bits != 32 && ev->address_bits != 64)
        return 0;
    /* Only a single contiguous, explicitly delegated aperture can serve this
       request. Include the leading and trailing guard page in every check. */
    if (start < page || start >= end || end > UINT64_MAX - page ||
        start % page || end % page || end - start > JH_UFS_MAX_BLOCKS * page)
        return 0;
    const uint64_t lo = start - page;
    const uint64_t hi = end + page;
    if (ev->allowed.start > lo || hi > ev->allowed.end)
        return 0;
    if (ev->address_bits == 32 && hi > (UINT64_C(1) << 32))
        return 0;
    for (uint32_t i = 0; i < n; ++i) {
        if (cuts[i].start >= cuts[i].end || (cuts[i].start < hi && lo < cuts[i].end))
            return 0;
    }
    return 1;
}

int jh_ufs_open(JhUfsPlan *p, const JhUfsRequest *r, const JhUfsEvidence *ev,
                const JhUfsSpan *cuts, uint32_t count)
{
    /* Direction gate runs before reading any storage or DMA metadata. */
    if (!r)
        return JH_UFS_BAD_ARGUMENT;
    if (r->direction != JH_UFS_READ)
        return JH_UFS_RO;
    if (!p || !ev)
        return JH_UFS_BAD_ARGUMENT;
    if (p->state != JH_UFS_FRESH)
        return JH_UFS_STATE;
    if (ev->flags != JH_UFS_REQUIREMENTS || ev->queue_mode != JH_UFS_LEGACY ||
        !r->token || !r->session ||
        ev->session != r->session || ev->capacity_session != r->session ||
        ev->slice_session != r->session || ev->dma_session != r->session ||
        ev->lun > 3 || ev->lun != r->lun || ev->lun != ev->slice_lun)
        return JH_UFS_UNKNOWN;

    const uint64_t last = be_number(ev->capacity16, 8);
    const uint64_t size = be_number(ev->capacity16 + 8, 4);
    if (last < 8 || last > UINT32_MAX || size != JH_UFS_BLOCK_BYTES)
        return JH_UFS_CAPACITY;
    /* No whole-LUN fallback. Retain both the first and the final block.
       Other table/metadata exclusions must already be outside the slice. */
    if (ev->slice.start == 0 || ev->slice.start >= ev->slice.end ||
        ev->slice.end > last)
        return JH_UFS_RANGE;
    const uint64_t len = ev->slice.end - ev->slice.start;
    if (!r->blocks || r->relative_lba >= len || r->blocks > len - r->relative_lba ||
        r->blocks > UINT64_MAX / size || r->blocks * size != r->buffer_bytes)
        return JH_UFS_RANGE;
    if (!dma_valid(ev, cuts, count))
        return JH_UFS_DMA;

    JhUfsPlan result = {0};
    result.state = JH_UFS_READY;
    result.token = r->token;
    result.base_lba = ev->slice.start + r->relative_lba;
    result.total = r->blocks;
    result.lun = ev->lun;
    result.scratch = ev->scratch.start;
    result.limit = (uint32_t)((ev->scratch.end - ev->scratch.start) / size);
    *p = result;
    return JH_UFS_OK;
}

static int quarantine(JhUfsPlan *p)
{
    p->state = JH_UFS_FAULT;
    return JH_UFS_QUARANTINED;
}

int jh_ufs_next(JhUfsPlan *p, JhUfsChunk *out)
{
    if (!p || !out)
        return JH_UFS_BAD_ARGUMENT;
    if (p->state == JH_UFS_DONE)
        return JH_UFS_FINISHED;
    if (p->state == JH_UFS_FAULT)
        return JH_UFS_QUARANTINED;
    if (p->state != JH_UFS_READY)
        return JH_UFS_STATE;
    if (!p->token || !p->limit || p->limit > JH_UFS_MAX_BLOCKS || p->lun > 3 ||
        p->completed >= p->total || p->base_lba > UINT32_MAX ||
        p->total > (uint64_t)UINT32_MAX - p->base_lba || p->ordinal > p->completed)
        return quarantine(p);

    const uint64_t remaining = p->total - p->completed;
    const uint32_t blocks = remaining > p->limit ? p->limit : (uint32_t)remaining;
    const uint32_t bytes = blocks * JH_UFS_BLOCK_BYTES;
    /* Task tags cycle, but the software token and monotone ordinal do not. */
    p->tag = (uint32_t)(p->ordinal % 255u) + 1u;
    p->ordinal++;
    p->pending = blocks;
    p->state = JH_UFS_IN_FLIGHT;
    const JhUfsChunk empty = {0};
    *out = empty;
    out->token = p->token;
    out->ordinal = p->ordinal;
    out->output_offset = p->completed * JH_UFS_BLOCK_BYTES;
    out->byte_count = bytes;
    out->upiu[0] = 0x01; /* command */
    out->upiu[1] = 0x40; /* device to host */
    out->upiu[2] = (uint8_t)p->lun;
    out->upiu[3] = (uint8_t)p->tag;
    big32(out->upiu + 12, bytes);
    uint8_t *cdb = out->upiu + 16;
    cdb[0] = 0x28;  /* READ(10) is the only CDB this module can form. */
    big32(cdb + 2, (uint32_t)(p->base_lba + p->completed));
    cdb[7] = (uint8_t)(blocks >> 8);
    cdb[8] = (uint8_t)blocks;
    little(out->prdt, p->scratch, 8);
    little(out->prdt + 12, bytes - 1u, 4);
    return JH_UFS_OK;
}

int jh_ufs_complete(JhUfsPlan *p, const JhUfsReply *r)
{
    if (!p)
        return JH_UFS_BAD_ARGUMENT;
    if (p->state == JH_UFS_FAULT)
        return JH_UFS_QUARANTINED;
    if (p->state != JH_UFS_IN_FLIGHT)
        return JH_UFS_STATE;
    if (!r || r->token != p->token || r->ordinal != p->ordinal ||
        r->guards_intact != 1 || r->finished != 1 || r->ocs != 0 ||
        p->completed >= p->total || !p->pending || p->pending > JH_UFS_MAX_BLOCKS ||
        p->pending > p->total - p->completed ||
        r->received != p->pending * JH_UFS_BLOCK_BYTES)
        return quarantine(p);
    /* Accept only a canonical success response: no residual, sense data,
       status errors, vendor extensions or unrecognized flag bits. */
    /* Re-check the live plan at completion. Narrowing a damaged tag or LUN
       to uint8_t would silently accept a response for a different request. */
    if (!p->token || !p->limit || p->limit > JH_UFS_MAX_BLOCKS || p->lun > 3 ||
        p->base_lba > UINT32_MAX || p->total > (uint64_t)UINT32_MAX - p->base_lba ||
        p->completed % p->limit || p->ordinal != p->completed / p->limit + 1u ||
        p->tag != (p->ordinal - 1u) % 255u + 1u ||
        p->pending > p->limit || (p->pending != p->limit && p->pending != p->total - p->completed))
        return quarantine(p);
    if (r->response[0] != 0x21u || r->response[1] != 0u ||
        r->response[2] != p->lun || r->response[3] != p->tag)
        return quarantine(p);
    for (unsigned i = 4; i < sizeof(r->response); ++i)
        if (r->response[i] != 0)
            return quarantine(p);
    p->completed += p->pending;
    p->pending = 0;
    p->state = p->completed == p->total ? JH_UFS_DONE : JH_UFS_READY;
    return JH_UFS_OK;
}
