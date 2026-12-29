#ifndef JINGHU_PPS_H
#define JINGHU_PPS_H
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

    /* Read-only: words from already exported SPR Source_Capabilities, decoded to
     * host byte order.  This library has no transport, register or control API. */
    enum JhPowerType
    {
        JH_FIXED = 1,
        JH_PPS = 2
    };
    enum JhPowerStatus
    {
        JH_INVALID = -1,
        JH_OTHER = 0,
        JH_DECODED = 1
    };
    typedef struct
    {
        uint32_t kind, min_mv, max_mv, max_ma, power_limited;
    } JhPowerOffer;
    typedef struct
    {
        uint32_t cable_ma;                 /* 0 unknown, 3000 or 5000 per cable identity */
        uint32_t marker_5a;                /* explicit evidence of 5 A capability */
        uint32_t source_pdp_mw;            /* 0 unknown; not the nameplate power */
        uint32_t observed_mv, observed_ma; /* previously observed contract only */
    } JhPpsTrace;

    enum JhPpsMismatch
    {
        JH_NOT_PPS = 1,
        JH_POINT = 2,
        JH_CABLE_UNKNOWN = 4,
        JH_CABLE_LIMIT = 8,
        JH_IDENTITY_MISSING = 16,
        JH_PDP_UNKNOWN = 32,
        JH_PDP_LIMIT = 64
    };
    int jh_power_decode(uint32_t source_word, JhPowerOffer *out);
    /* Returns a set of reasons a saved point cannot be confirmed against one
     * source word. Zero means internally consistent, never device acceptance. */
    int jh_pps_check(uint32_t source_word, const JhPpsTrace *trace);
    /* Validate a saved Request against its own source entry. No RDO generation.
     * The selected position is read from the stored request. The measured contract
     * must agree independently with the decoded position, voltage, and current. */
    int jh_contract_check(const uint32_t *source_words, uint32_t count, uint32_t saved_request, uint32_t index_1based,
                          uint32_t expected_type, const JhPpsTrace *trace);
    /* Common fixed 5 V baseline from source, static sink, and board policy ceilings.
     * Returns milliamps of evidence overlap, zero if there is no overlap.
     * This is an audit result, not a current setting or active contract. */
    uint32_t jh_fixed5_overlap(uint32_t source_word, uint32_t sink_word, uint32_t policy_mv, uint32_t policy_ma);
#ifdef __cplusplus
}
#endif
#endif
