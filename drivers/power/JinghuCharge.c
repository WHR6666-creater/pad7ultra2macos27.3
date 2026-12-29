#include "JinghuCharge.h"
#include <stddef.h>

static void clear_contract(JhChargeState *s)
{
    s->kind = 0u;
    s->mv = 0u;
    s->ma = 0u;
    s->observed_mw = 0u;
    s->usb_mw = 0u;
    s->battery_mw = 0;
    s->sample_valid = 0u;
}

static void invalidate_caps(JhChargeState *s)
{
    uint32_t i;
    clear_contract(s);
    s->count = 0u;
    s->source_pdp_mw = 0u;
    for (i = 0u; i < 7u; ++i)
        s->words[i] = 0u;
}

static int fail(JhChargeState *s, int code)
{
    invalidate_caps(s);
    s->phase = JH_DISCONTINUITY;
    s->fault = (uint32_t)code;
    return code;
}

static int within_public_table(const JhChargeEvent *e)
{
    uint32_t i, last = 0u;
    JhPowerOffer d;
    if (e->count == 0u || e->count > 7u || e->source_pdp_mw > 240000u)
        return 0;
    for (i = 0u; i < e->count; ++i)
    {
        if (jh_power_decode(e->words[i], &d) != JH_DECODED)
            return 0;
        if (i == 0u && (d.kind != JH_FIXED || d.min_mv != 5000u))
            return 0;
        if (d.kind == JH_FIXED)
        {
            if (d.min_mv <= last)
                return 0;
            switch (d.min_mv)
            {
            case 5000u:
            case 9000u:
            case 12000u:
            case 15000u:
                if (d.max_ma > 3000u)
                    return 0;
                break;
            case 20000u:
                if (d.max_ma > 3250u)
                    return 0;
                break;
            default:
                return 0;
            }
            last = d.min_mv;
        }
        else if (i + 1u != e->count || d.min_mv < 3400u || d.max_mv > 21000u || d.max_ma > 3250u)
            return 0;
    }
    return 1;
}

int jh_charge_event(JhChargeState *s, const JhChargeEvent *e)
{
    uint32_t i;
    JhPpsTrace t;
    if (!s)
        return JH_BAD_EVENT;
    if (e && e->event == JH_PROTECTION)
        s->protection_latched = 1u;
    if (!e || !e->attach_id || !e->sequence)
        return fail(s, JH_BAD_EVENT);
    if (e->event == JH_ATTACH)
    {
        if (e->attach_id <= s->attach_id || (s->phase != JH_OFFLINE && s->phase != JH_DISCONTINUITY))
            return fail(s, JH_STALE);
        s->attach_id = e->attach_id;
        s->sequence = e->sequence;
        if ((e->cable_ma != 3000u && e->cable_ma != 5000u) || e->marker_5a > 1u ||
            (e->marker_5a && e->cable_ma != 5000u))
            return fail(s, JH_BAD_EVENT);
        invalidate_caps(s);
        s->cable_ma = e->cable_ma;
        s->marker_5a = e->marker_5a;
        s->phase = s->protection_latched ? JH_INHIBITED : JH_ATTACHED;
        s->fault = 0u;
        return JH_EVENT_OK;
    }
    if (s->phase == JH_DISCONTINUITY || s->phase == JH_OFFLINE || s->attach_id != e->attach_id ||
        e->sequence <= s->sequence)
        return fail(s, JH_STALE);
    if (e->sequence - s->sequence != 1u)
        return fail(s, JH_GAP);
    s->sequence = e->sequence;
    switch (e->event)
    {
    case JH_DETACH:
    case JH_ROLE_LOST:
        invalidate_caps(s);
        s->phase = JH_OFFLINE;
        s->cable_ma = 0u;
        s->marker_5a = 0u;
        break;
    case JH_PROTECTION:
        invalidate_caps(s);
        s->phase = JH_INHIBITED;
        break;
    case JH_RELEASED:
        if (s->phase != JH_INHIBITED)
            return fail(s, JH_BAD_PHASE);
        s->protection_latched = 0u;
        invalidate_caps(s);
        s->phase = JH_ATTACHED;
        break;
    case JH_RESET:
    case JH_EXPIRED:
        invalidate_caps(s);
        if (s->phase != JH_INHIBITED)
            s->phase = JH_ATTACHED;
        break;
    case JH_REJECT_SEEN:
        if (s->phase != JH_PENDING)
            return fail(s, JH_BAD_PHASE);
        clear_contract(s);
        s->phase = JH_CAPS_KNOWN;
        break;
    case JH_SOURCE_CAPS:
        if (s->phase == JH_INHIBITED)
            return fail(s, JH_BAD_PHASE);
        if (!within_public_table(e))
            return fail(s, JH_BAD_SOURCE);
        invalidate_caps(s);
        s->source_pdp_mw = e->source_pdp_mw;
        s->count = e->count;
        for (i = 0u; i < e->count; ++i)
            s->words[i] = e->words[i];
        s->phase = JH_CAPS_KNOWN;
        break;
    case JH_REQUEST_SEEN:
        if (s->phase != JH_CAPS_KNOWN && s->phase != JH_OBSERVED)
            return fail(s, JH_BAD_PHASE);
        t.cable_ma = s->cable_ma;
        t.marker_5a = s->marker_5a;
        t.source_pdp_mw = s->source_pdp_mw;
        t.observed_mv = e->mv;
        t.observed_ma = e->ma;
        if (jh_contract_check(s->words, s->count, e->request_seen, e->index, e->kind, &t) != 0)
            return fail(s, JH_BAD_POINT);
        clear_contract(s);
        s->mv = e->mv;
        s->ma = e->ma;
        s->kind = e->kind;
        s->phase = JH_PENDING;
        break;
    case JH_ACCEPT_SEEN:
        if (s->phase != JH_PENDING)
            return fail(s, JH_BAD_PHASE);
        s->phase = JH_ACCEPTED;
        break;
    case JH_PS_READY:
        if (s->phase != JH_ACCEPTED)
            return fail(s, JH_BAD_PHASE);
        s->observed_mw = (s->mv * s->ma) / 1000u;
        s->phase = JH_OBSERVED;
        break;
    case JH_SAMPLE:
        if (s->phase != JH_OBSERVED)
            return fail(s, JH_BAD_PHASE);
        if (e->usb_mw > s->observed_mw || (e->battery_mw > 0 && (uint32_t)e->battery_mw > e->usb_mw))
            return fail(s, JH_BAD_METER);
        s->usb_mw = e->usb_mw;
        s->battery_mw = e->battery_mw;
        s->sample_valid = 1u;
        break;
    default:
        return fail(s, JH_BAD_EVENT);
    }
    return JH_EVENT_OK;
}
