/* Offline checking only. Every pointer is a bounded local copy, never a hardware address. */
#ifndef JINGHU_BOOT_H
#define JINGHU_BOOT_H
#include "../display/JinghuGop.h"
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

    typedef struct
    {
        uint64_t start, end; /* half-open */
    } JhBootSpan;

    typedef struct
    {
        uint64_t kernel_va, kernel_end_va, kernel_pa, top_pa, allocation_end;
        uint64_t low_end, main_start, main_end, expected_window, dram_base, dram_bytes;
        uint32_t page_size, tree_length, automatic, excluded_slots, outside_slots;
        JhGopMode gop;
    } JhBootObserved;

    typedef struct
    {
        uint64_t window, excluded, actual, outside, head, tree_pa, video_bytes, whole_page_bytes;
    } JhBootSummary;

    typedef enum
    {
        JH_BOOT_OK,
        JH_BOOT_ARGUMENT,
        JH_BOOT_SPAN,
        JH_BOOT_ABI,
        JH_BOOT_REDACTION,
        JH_BOOT_MEMORY,
        JH_BOOT_TREE,
        JH_BOOT_VIDEO,
        JH_BOOT_TABLE,
        JH_BOOT_COVERAGE
    } JhBootStatus;

    /* The ADT view is a detached projection, not a bootable tree. tree_length is
       the original byte length. allowed includes a verified loader-owned head. */
    JhBootStatus jh_boot_review(const uint8_t *args, size_t args_size, const uint8_t *view, size_t view_size,
                                const JhBootObserved *obs, const JhBootSpan *allowed, size_t count, JhBootSummary *out);
#ifdef __cplusplus
}
#endif
#endif
