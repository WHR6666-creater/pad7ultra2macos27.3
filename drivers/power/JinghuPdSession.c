#include "JinghuPdSession.h"
#include "JinghuPdCapture.h"
#include <stddef.h>

static int terminate(JhPdSession *s, int code)
{
    JhChargeState blank = {0};
    blank.protection_latched = s->charge.protection_latched;
    blank.phase = JH_DISCONTINUITY;
    s->charge = blank;
    s->status_seen = 0u;
    s->ended = 1u;
    s->fault = (uint32_t)code;
    return code;
}

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8u) |
           ((uint32_t)p[2] << 16u) | ((uint32_t)p[3] << 24u);
}

static int push(JhPdSession *s, JhChargeEvent *e, uint32_t op)
{
    if (s->charge.sequence == UINT32_MAX) return JH_PDS_SEQUENCE;
    e->attach_id = s->stream;
    e->sequence = s->charge.sequence + 1u;
    e->event = op;
    if (jh_charge_event(&s->charge, e) != JH_EVENT_OK)
        return op == JH_SAMPLE ? JH_PDS_MEASUREMENT : JH_PDS_PHASE;
    return JH_PDS_OK;
}

static int replay_exchange(JhPdSession *s, const JhPdSessionItem *item,
                           const uint8_t *data, uint32_t length)
{
    JhPdEvidence evidence;
    JhChargeEvent event = {0};
    uint32_t pos = 0u, i, request = 0u, src = 0u, sink = 0u, role, revision;
    if (s->charge.phase != JH_ATTACHED && s->charge.phase != JH_OBSERVED) return JH_PDS_PHASE;
    if (s->generation == UINT32_MAX || item->generation != s->generation + 1u)
        return JH_PDS_IDENTITY;
    if (jh_pd_capture(data, length, s->charge.cable_ma, s->charge.marker_5a,
                      item->pdp_mw, &evidence) != 0) return JH_PDS_CAPTURE;
    /* The independent capture decoder already rejected missing stages, non-SOP,
     * changed retransmissions, wrong roles, invalid offers and request fields.
     * Bind the decoded transaction to the *persistent* charge state as well. */
    if (data == NULL || length < 8u) return JH_PDS_CAPTURE;
    role = ((uint32_t)data[2] >> 5u) & 1u;
    revision = ((uint32_t)data[2] >> 6u) & 3u;
    while (pos < length) {
        uint32_t header, n, type, peer, id, data_role, bytes;
        const uint8_t *p = data + pos;
        if (length - pos < 4u) return JH_PDS_CAPTURE;
        header = (uint32_t)p[2] | ((uint32_t)p[3] << 8u);
        n = (header >> 12u) & 7u;
        bytes = 4u + n * 4u;
        if (bytes > length - pos || bytes != (uint32_t)p[0] + 1u) return JH_PDS_CAPTURE;
        type = header & 31u;
        peer = (header >> 8u) & 1u;
        id = (header >> 9u) & 7u;
        data_role = (header >> 5u) & 1u;
        if ((peer && data_role != role) || (!peer && data_role == role))
            return JH_PDS_SEQUENCE;
        if (type == 1u) {
            event.count = n;
            src = id;
            for (i = 0u; i < n; ++i) event.words[i] = word(p + 4u + i*4u);
        } else if (type == 2u) {
            if (n != 1u) return JH_PDS_CAPTURE;
            sink = id;
            request = word(p + 4);
        }
        pos += bytes;
    }
    if (s->has_ids && (revision != s->revision || role != s->source_role ||
        src != ((s->last_source + 1u) & 7u) || sink != ((s->last_sink + 1u) & 7u)))
        return JH_PDS_SEQUENCE;
    event.source_pdp_mw = item->pdp_mw;
    if (push(s, &event, JH_SOURCE_CAPS)) return JH_PDS_PHASE;
    event.request_seen = request;
    event.index = (request >> 28u) & 7u;
    event.kind = evidence.kind;
    event.mv = evidence.mv;
    event.ma = evidence.ma;
    if (push(s, &event, JH_REQUEST_SEEN) || push(s, &event, JH_ACCEPT_SEEN) ||
        push(s, &event, JH_PS_READY)) return JH_PDS_PHASE;
    if (s->charge.observed_mw != evidence.nominal_mw || s->charge.sample_valid)
        return JH_PDS_CAPTURE;
    s->revision = revision;
    s->source_role = role;
    s->last_source = (src + 2u) & 7u;
    s->last_sink = sink;
    s->has_ids = 1u;
    s->generation = item->generation;
    s->status_seen = 0u;
    return JH_PDS_OK;
}

static int apply(JhPdSession *s, const JhPdSessionItem *v, const uint8_t *data, uint32_t length)
{
    JhChargeEvent e = {0};
    uint32_t kind, op = v->op;
    if (!v->stream || !v->sequence || s->sequence == UINT32_MAX ||
        v->sequence != s->sequence + 1u ||
        (!s->sequence ? op != JH_PDS_OPEN : (v->stream != s->stream || op == JH_PDS_OPEN)))
        return JH_PDS_IDENTITY;
    if (v->begin_ns < s->end_ns || v->end_ns < v->begin_ns ||
        v->end_ns > 86400000000000ULL) return JH_PDS_TIME;
    if (op != JH_PDS_OPEN && (v->cable_ma || v->marker_5a)) return JH_PDS_FIELDS;
    if (op != JH_PDS_EXCHANGE && (data || length || v->request_ns || v->accept_ns || v->pdp_mw))
        return JH_PDS_FIELDS;
    if (op != JH_PDS_STATUS && (v->kind || v->mv || v->ma)) return JH_PDS_FIELDS;
    if (op != JH_PDS_METER && (v->usb_mw || v->battery_mw)) return JH_PDS_FIELDS;
    if (op != JH_PDS_EXCHANGE && op != JH_PDS_METER && v->end_ns != v->begin_ns)
        return JH_PDS_TIME;
    if (op == JH_PDS_EXCHANGE) {
        if (!(v->begin_ns < v->request_ns && v->request_ns < v->accept_ns &&
              v->accept_ns < v->end_ns)) return JH_PDS_TIME;
        return replay_exchange(s, v, data, length);
    }
    if (op == JH_PDS_STATUS || op == JH_PDS_METER) {
        if (!s->generation || v->generation != s->generation) return JH_PDS_IDENTITY;
        if (s->charge.phase != JH_OBSERVED) return JH_PDS_PHASE;
        if (op == JH_PDS_STATUS) {
            if (v->kind != s->charge.kind || v->mv != s->charge.mv || v->ma != s->charge.ma)
                return JH_PDS_STATUS_CONFLICT;
            s->status_seen = 1u;
            return JH_PDS_OK;
        }
        if (!s->status_seen) return JH_PDS_PHASE;
        if (v->end_ns == v->begin_ns || (v->end_ns - v->begin_ns) % 1000000u != 0u)
            return JH_PDS_TIME;
        if (v->battery_mw < -2147483647) return JH_PDS_MEASUREMENT;
        e.usb_mw = v->usb_mw;
        e.battery_mw = v->battery_mw;
        return push(s, &e, JH_SAMPLE);
    }
    if (v->generation) return JH_PDS_FIELDS;
    switch (op) {
        case JH_PDS_OPEN:
            s->stream = v->stream;
            e.cable_ma = v->cable_ma;
            e.marker_5a = v->marker_5a;
            kind = JH_ATTACH;
            break;
        case JH_PDS_PROTECTED: kind = JH_PROTECTION; break;
        case JH_PDS_RELEASED: kind = JH_RELEASED; break;
        case JH_PDS_RESET: s->has_ids = 0u; kind = JH_RESET; break;
        case JH_PDS_EXPIRED: kind = JH_EXPIRED; break;
        case JH_PDS_ROLE_LOST: s->ended = 1u; kind = JH_ROLE_LOST; break;
        case JH_PDS_DETACH: s->ended = 1u; kind = JH_DETACH; break;
        default: return JH_PDS_FIELDS;
    }
    s->status_seen = 0u;
    return push(s, &e, kind);
}

int jh_pd_session_step(JhPdSession *s, const JhPdSessionItem *item,
                       const uint8_t *saved_sop, uint32_t length)
{
    JhPdSession next;
    int rc;
    if (s == NULL) return JH_PDS_ARGUMENT;
    if (item == NULL) return terminate(s, JH_PDS_ARGUMENT);
    if (s->ended) return terminate(s, JH_PDS_ENDED);
    if (item->op == JH_PDS_PROTECTED) s->charge.protection_latched = 1u;
    next = *s;
    rc = apply(&next, item, saved_sop, length);
    if (rc) return terminate(s, rc);
    next.end_ns = item->end_ns;
    next.sequence = item->sequence;
    *s = next;
    return JH_PDS_OK;
}
