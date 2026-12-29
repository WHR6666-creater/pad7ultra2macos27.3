/* jinghu host prototype. Only normalised observations enter the interval engine.
 * No bus, boot-service or pmap calls. All arrays are caller-owned and disjoint.
 * Input and output units are bytes. A nonzero return invalidates ALL output. */
#ifndef JINGHU_MEMORY_H
#define JINGHU_MEMORY_H
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif


enum jh_kind { JH_RAM0, JH_RAM1, JH_QUARANTINE2, JH_CONVENTIONAL, JH_RESTRICTED, JH_HELD };
enum jh_error { JH_OK, JH_MEMORY_INVALID, JH_CONFLICT, JH_FULL, JH_EMPTY };
enum { JH_MAX_RECORDS = 1024 };
typedef struct { uint64_t begin, end; uint32_t kind; } jh_span;
int jh_plan(const jh_span *items, size_t n, uint32_t page, jh_span *runs,
            size_t capacity, size_t *used);

#ifdef __cplusplus
}
#endif
#endif
