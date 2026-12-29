#ifndef JINGHU_HID_H
#define JINGHU_HID_H
#include "JinghuThp.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Logical boundary for a future Darwin digitizer sink. Not a USB or IOHID wire ABI. */
typedef struct {
    uint32_t contact_id, phase, touching, x_absolute, y_absolute;
} JhDigitizerPoint;
typedef struct {
    uint64_t sequence;
    uint32_t active, count;
    JhDigitizerPoint points[JH_MAX_ID];
} JhDigitizerReport;

/* Returns 1 for a complete validated report, 0 for invalid input. */
int jh_hid_encode(const JhBatch *batch, JhDigitizerReport *report);

#ifdef __cplusplus
}
#endif
#endif
