#ifndef JINGHU_PD_SESSION_H
#define JINGHU_PD_SESSION_H
#include "JinghuCharge.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Offline timeline of one already recorded cable attachment. Only the
 * EXCHANGE item accepts a saved normalized SOP transaction. No transport,
 * request creation, protection control or charging interface. */
enum JhPdSessionKind {
    JH_PDS_OPEN = 1, JH_PDS_EXCHANGE, JH_PDS_STATUS, JH_PDS_METER,
    JH_PDS_PROTECTED, JH_PDS_RELEASED, JH_PDS_RESET, JH_PDS_EXPIRED,
    JH_PDS_ROLE_LOST, JH_PDS_DETACH
};

enum JhPdSessionError {
    JH_PDS_OK, JH_PDS_ARGUMENT, JH_PDS_IDENTITY, JH_PDS_TIME, JH_PDS_FIELDS,
    JH_PDS_CAPTURE, JH_PDS_SEQUENCE, JH_PDS_PHASE, JH_PDS_STATUS_CONFLICT,
    JH_PDS_MEASUREMENT, JH_PDS_ENDED
};

typedef struct {
    uint64_t begin_ns, request_ns, accept_ns, end_ns;
    uint32_t stream, sequence, op, generation;
    uint32_t cable_ma, marker_5a, pdp_mw;
    uint32_t kind, mv, ma, usb_mw;
    int32_t battery_mw;
} JhPdSessionItem;

typedef struct {
    JhChargeState charge;
    uint64_t end_ns;
    uint32_t stream, sequence, generation, has_ids;
    uint32_t revision, source_role, last_source, last_sink;
    uint32_t status_seen, ended, fault;
} JhPdSession;

/* Begin with a zero-initialized state. Any error fails closed and ends the
 * evidence stream, retaining the protection latch. All calls serialized. */
int jh_pd_session_step(JhPdSession *state, const JhPdSessionItem *item,
                       const uint8_t *saved_sop, uint32_t length);

#ifdef __cplusplus
}
#endif
#endif
