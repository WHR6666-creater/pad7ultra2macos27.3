#ifndef JINGHU_RAW_H
#define JINGHU_RAW_H
#include "JinghuThp.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Distinct captured representations. Neither value selects or configures a bus. */
enum { JH_LINUX_FIELD_LE = 1, JH_WOA_FULL_LE = 2 };
typedef struct {
    uint32_t source, sequence, matrix_offset;
    int16_t cells[JH_CELLS];
} JhRaw;
typedef struct {
    int32_t delta[JH_CELLS];
} JhFilterScratch;

typedef enum {
    JH_RAW_OK, JH_RAW_ARGUMENT, JH_RAW_LENGTH, JH_RAW_HEADER,
    JH_RAW_CHECKSUM, JH_RAW_TLV, JH_RAW_SAMPLES
} JhRawStatus;

JhRawStatus jh_raw_decode(uint32_t source, const uint8_t *data, uint32_t size, JhRaw *out);
JhRawStatus jh_raw_filter(const JhRaw *raw, const int16_t *baseline, uint32_t count,
                         JhFilterScratch *scratch, uint16_t *out, uint32_t flip_rows);

#ifdef __cplusplus
}
#endif
#endif
