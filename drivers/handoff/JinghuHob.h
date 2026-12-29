/* Detached observation arithmetic, not a HOB layout or a firmware interface. */
#ifndef JINGHU_HOB_H
#define JINGHU_HOB_H
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

    typedef struct
    {
        uint64_t start, size;
    } JhHobSpan;

    /* Anonymous round tags and numeric observations. No address is dereferenced.
       Counts refer to independently identified EntryArg HOBs and standard FDT tables.
       The local subset needs a fresh x0 origin, an observed plain /chosen source and
       an explicit exclusion of the alternate mailbox path. Unknowns are not true. */
    typedef struct
    {
        uint64_t epoch, origin_epoch, hob_epoch, table_epoch, copy_epoch, live_epoch, owner_epoch;
        uint64_t origin_start, origin_size, handoff_x0, entry_x0, copy_start, copy_size, table_copy, live_copy;
        uint64_t owner_start, owner_size, observed_start, observed_end;
        uint64_t prepi_ns, table_ns, lookup_ns, final_ns;
        uint64_t entry_count, entry_value_bytes, table_count, fresh_origin, chosen_plain, mailbox_excluded;
        uint64_t padding_bytes, padding_confirmed;
    } JhHobEvidence;

    typedef struct
    {
        uint64_t fdt_bytes, source_bytes, rounded_bytes, padding_bytes, sector_count, last_sector;
    } JhHobSummary;

    typedef enum
    {
        JH_HOB_OK,
        JH_HOB_ARGUMENT,
        JH_HOB_SOURCE,
        JH_HOB_ORDER,
        JH_HOB_ORIGIN,
        JH_HOB_COPY,
        JH_HOB_TREE,
        JH_HOB_CHOSEN,
        JH_HOB_PADDING,
        JH_HOB_OWNER,
        JH_HOB_DENIED,
        JH_HOB_CONFIG,
        JH_HOB_DESCRIPTOR,
        JH_HOB_LIFETIME
    } JhHobStatus;

    /* All buffers are distinct, bounded local copies. Never pass real address values as pointers.
       The caller validates the source identity, full FDT structure and associated memory receipt.
       Denied spans are other owners and exclusions against the ENTIRE initrd reservation.
       This function only checks the observed chain, tree equality and plain extents.
       On failure, every field of a non-null output is zero. No image data is accepted. */
    JhHobStatus jh_hob_review(const JhHobEvidence *e, const uint8_t *origin, uint32_t origin_bytes, const uint8_t *copy,
                              uint32_t copy_bytes, const uint8_t *live, uint32_t live_bytes, const JhHobSpan *denied,
                              uint32_t denied_count, JhHobSummary *out);

    /* Independent O80 table consumer. A snapshot contains copies of the 64-bit
     * EFI_CONFIGURATION_TABLE records (24 bytes each) and the matching UEFI v1
     * descriptor array. All serialized uint64 values are *tokens*, not pointers.
     * A missing record must not be treated as an observed empty HOB inventory. */
    typedef struct
    {
        uint64_t epoch, time_ns;
        const uint8_t *tables, *descriptors;
        uint32_t table_count, table_bytes, map_bytes, stride, version, stage;
    } JhTableSnapshot;

    /* For a separately observed absence of entry-argument HOBs only.
     * Verifies snapshots of installation, lookup and final map in that order.
     * Requires the original, installed copy and final sanitized view to match.
     * No HOB is synthesized, no handle created and no firmware service invoked. */
    JhHobStatus jh_table_review(const JhHobEvidence *e, const uint8_t *origin, uint32_t origin_bytes,
                                const uint8_t *copy, uint32_t copy_bytes, const uint8_t *live, uint32_t live_bytes,
                                const JhHobSpan *denied, uint32_t denied_count, const JhTableSnapshot *snapshots,
                                uint32_t snapshot_count, JhHobSummary *out);

#ifdef __cplusplus
}
#endif
#endif
