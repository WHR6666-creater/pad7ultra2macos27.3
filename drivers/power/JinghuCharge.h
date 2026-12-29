#ifndef JINGHU_CHARGE_H
#define JINGHU_CHARGE_H
#include "JinghuPps.h"

#ifdef __cplusplus
extern "C"
{
#endif

    /* O80 + HW-200500C02 USB-C sink telemetry. These are internal event codes,
     * never transmitted PD headers.  The platform must provide decoded events
     * from the same captured session, in strict order, without dropped entries.
     * No hardware access, current controls, RDO generator or policy override. */
    enum JhEventKind
    {
        JH_ATTACH = 1,
        JH_SOURCE_CAPS,
        JH_REQUEST_SEEN,
        JH_ACCEPT_SEEN,
        JH_PS_READY,
        JH_SAMPLE,
        JH_REJECT_SEEN,
        JH_PROTECTION,
        JH_RELEASED,
        JH_DETACH,
        JH_RESET,
        JH_EXPIRED,
        JH_ROLE_LOST
    };
    enum JhChargePhase
    {
        JH_OFFLINE = 0,
        JH_ATTACHED,
        JH_CAPS_KNOWN,
        JH_PENDING,
        JH_ACCEPTED,
        JH_OBSERVED,
        JH_INHIBITED,
        JH_DISCONTINUITY
    };
    enum JhChargeResult
    {
        JH_EVENT_OK = 0,
        JH_BAD_EVENT = 1,
        JH_STALE = 2,
        JH_BAD_PHASE = 3,
        JH_BAD_SOURCE = 4,
        JH_BAD_POINT = 5,
        JH_BAD_METER = 6,
        JH_GAP = 7
    };

    typedef struct
    {
        uint32_t attach_id, sequence, event;
        uint32_t cable_ma, marker_5a, source_pdp_mw;
        uint32_t count, words[7];
        uint32_t request_seen, index, kind, mv, ma;
        uint32_t usb_mw;
        int32_t battery_mw; /* positive charging, negative discharging */
    } JhChargeEvent;

    typedef struct
    {
        uint32_t attach_id, sequence, phase;
        uint32_t cable_ma, marker_5a, source_pdp_mw;
        uint32_t count, words[7];
        uint32_t kind, mv, ma; /* pending or observed; public only if OBSERVED */
        uint32_t observed_mw, usb_mw;
        int32_t battery_mw;
        uint32_t sample_valid, fault, protection_latched;
    } JhChargeState;

    /* Pass a zero-initialized state. No success result implies hardware support.
     * Invalid input clears evidence. Only a later distinct attach can recover. */
    int jh_charge_event(JhChargeState *state, const JhChargeEvent *event);
#ifdef __cplusplus
}
#endif
#endif
