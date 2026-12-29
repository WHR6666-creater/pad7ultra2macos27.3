#ifndef JINGHU_PD_CAPTURE_H
#define JINGHU_PD_CAPTURE_H
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif
    /* Detached, normalized SOP records. Per packet: count, SOP type, little-endian
     * 16-bit header and zero to seven 32-bit objects. No CRC field or transport.
     * Caller supplies one complete SourceCaps/Request/Accept/PS_RDY transaction.
     * No GPIO, I2C, authentication, charging or message-sending facilities. */
    typedef struct
    {
        uint32_t kind, mv, ma, nominal_mw, unique_events, duplicates;
    } JhPdEvidence;
    int jh_pd_capture(const uint8_t *bytes, uint32_t size, uint32_t cable_ma, uint32_t marker_5a, uint32_t pdp_mw,
                      JhPdEvidence *result);
#ifdef __cplusplus
}
#endif
#endif
