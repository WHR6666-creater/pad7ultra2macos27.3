#include "JinghuPps.h"
#include <stddef.h>

int jh_power_decode(uint32_t w, JhPowerOffer *out)
{
    JhPowerOffer d = {0u, 0u, 0u, 0u, 0u};
    if (out == NULL)
        return JH_INVALID;
    *out = d;
    if ((w >> 30) == 0u)
    {
        d.kind = JH_FIXED;
        d.min_mv = ((w >> 10) & 1023u) * 50u;
        d.max_mv = d.min_mv;
        d.max_ma = (w & 1023u) * 10u;
        if (d.min_mv < 5000u || d.max_mv > 20000u)
            return JH_INVALID;
    }
    else if ((w >> 28) == 12u)
    {
        /* SPR PPS source APDO: 26:25, 16 and 7 are reserved. */
        if ((w & 0x06010080u) != 0u)
            return JH_INVALID;
        d.kind = JH_PPS;
        d.power_limited = (w >> 27) & 1u;
        d.min_mv = ((w >> 8) & 255u) * 100u;
        d.max_mv = ((w >> 17) & 255u) * 100u;
        d.max_ma = (w & 127u) * 50u;
        if (d.min_mv < 3300u || d.min_mv > d.max_mv || d.max_mv > 21000u)
            return JH_INVALID;
    }
    else
    {
        return JH_OTHER;
    }
    if (d.max_ma == 0u || d.max_ma > 5000u)
        return JH_INVALID;
    *out = d;
    return JH_DECODED;
}

int jh_pps_check(uint32_t w, const JhPpsTrace *t)
{
    JhPowerOffer d;
    int reason = 0;
    int decoded = jh_power_decode(w, &d);
    if (t == NULL || decoded == JH_INVALID || (t->cable_ma != 0u && t->cable_ma != 3000u && t->cable_ma != 5000u) ||
        t->marker_5a > 1u || (t->marker_5a != 0u && t->cable_ma != 5000u) || t->source_pdp_mw > 240000u ||
        t->observed_mv < 3300u || t->observed_mv > 21000u || t->observed_mv % 20u || t->observed_ma == 0u ||
        t->observed_ma > 5000u || t->observed_ma % 50u)
        return JH_INVALID;
    if (decoded != JH_DECODED || d.kind != JH_PPS)
        return JH_NOT_PPS;
    if (t->observed_mv < d.min_mv || t->observed_mv > d.max_mv || t->observed_ma > d.max_ma)
        reason |= JH_POINT;
    if (t->cable_ma == 0u)
        reason |= JH_CABLE_UNKNOWN;
    else if (t->observed_ma > t->cable_ma)
        reason |= JH_CABLE_LIMIT;
    if (t->observed_ma > 3000u && !t->marker_5a)
        reason |= JH_IDENTITY_MISSING;
    if (d.power_limited && !t->source_pdp_mw)
        reason |= JH_PDP_UNKNOWN;
    if (t->source_pdp_mw && t->observed_mv * t->observed_ma > t->source_pdp_mw * 1000u)
        reason |= JH_PDP_LIMIT;
    return reason;
}

int jh_contract_check(const uint32_t *words, uint32_t count, uint32_t saved, uint32_t index, uint32_t kind,
                      const JhPpsTrace *t)
{
    JhPowerOffer offer, selected = {0u, 0u, 0u, 0u, 0u};
    uint32_t i, last_mv = 0u;
    uint32_t op, max;
    if (words == NULL || t == NULL || count == 0u || count > 7u || index == 0u || index > count ||
        ((saved >> 28) & 7u) != index || (saved & 0x8c700000u) != 0u || (kind != JH_FIXED && kind != JH_PPS))
        return JH_INVALID;
    for (i = 0u; i < count; ++i)
    {
        if (jh_power_decode(words[i], &offer) != JH_DECODED)
            return JH_INVALID;
        if (i == 0u && (offer.kind != JH_FIXED || offer.max_mv != 5000u))
            return JH_INVALID;
        if (offer.kind == JH_FIXED)
        {
            if (offer.max_mv <= last_mv)
                return JH_INVALID;
            last_mv = offer.max_mv;
        }
        else if (i + 1u != count)
        {
            /* Only the single-APDO source under review is supported. */
            return JH_INVALID;
        }
        if (i + 1u == index)
            selected = offer;
    }
    if (selected.kind != kind)
        return JH_INVALID;
    if (kind == JH_PPS)
    {
        if ((saved & 0x180u) != 0u || ((saved >> 9) & 2047u) * 20u != t->observed_mv ||
            (saved & 127u) * 50u != t->observed_ma)
            return JH_INVALID;
        return jh_pps_check(words[index - 1u], t);
    }
    op = ((saved >> 10) & 1023u) * 10u;
    max = (saved & 1023u) * 10u;
    if (t->observed_mv != selected.max_mv || t->observed_ma != op || op == 0u || op > max || max > selected.max_ma ||
        (t->cable_ma != 3000u && t->cable_ma != 5000u) || t->marker_5a > 1u ||
        (t->marker_5a != 0u && t->cable_ma != 5000u) || t->source_pdp_mw > 240000u)
        return JH_INVALID;
    if (max > t->cable_ma)
        return JH_CABLE_LIMIT;
    if (max > 3000u && t->marker_5a == 0u)
        return JH_IDENTITY_MISSING;
    if (t->source_pdp_mw && max * selected.max_mv > t->source_pdp_mw * 1000u)
        return JH_PDP_LIMIT;
    return 0;
}

uint32_t jh_fixed5_overlap(uint32_t source_word, uint32_t sink_word, uint32_t policy_mv, uint32_t policy_ma)
{
    JhPowerOffer source, sink;
    uint32_t ma;
    if (policy_mv < 5000u || policy_mv > 5500u || policy_ma > 3000u ||
        jh_power_decode(source_word, &source) != JH_DECODED || jh_power_decode(sink_word, &sink) != JH_DECODED ||
        source.kind != JH_FIXED || sink.kind != JH_FIXED || source.max_mv != 5000u || sink.max_mv != 5000u)
        return 0u;
    ma = source.max_ma < sink.max_ma ? source.max_ma : sink.max_ma;
    return ma < policy_ma ? ma : policy_ma;
}
