#include "JinghuPdCapture.h"
#include "JinghuCharge.h"
#include <stddef.h>

static uint32_t le16(const uint8_t *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8);
}

static uint32_t le32(const uint8_t *b)
{
    return le16(b) | (le16(b + 2) << 16);
}

static int equal_bytes(const uint8_t *a, const uint8_t *b, uint32_t len)
{
    uint32_t i;
    for (i = 0u; i < len; ++i)
        if (a[i] != b[i])
            return 0;
    return 1;
}

int jh_pd_capture(const uint8_t *b, uint32_t size, uint32_t cable_ma, uint32_t marker_5a, uint32_t pdp_mw,
                  JhPdEvidence *out)
{
    JhPdEvidence zero = {0u, 0u, 0u, 0u, 0u, 0u};
    JhChargeState state = {0};
    JhChargeEvent ev = {0};
    uint32_t used = 0u, step = 0u, duplicates = 0u, last_source_id = 0u, revision = 0u;
    uint32_t previous = 0u, previous_len = 0u, source_role = 0u;
    if (!out)
        return 1;
    *out = zero;
    if (!b || size == 0u || size > 384u)
        return 1;
    ev.attach_id = 1u;
    ev.sequence = 1u;
    ev.event = JH_ATTACH;
    ev.cable_ma = cable_ma;
    ev.marker_5a = marker_5a;
    if (jh_charge_event(&state, &ev) != 0)
        return 2;
    while (used < size)
    {
        uint32_t length, header, count, type, mid, src, rev, i;
        if (size - used < 4u || step + duplicates >= 12u)
            return 3;
        length = (uint32_t)b[used] + 1u;
        if (length < 4u || length > 32u || length > size - used || b[used + 1u] != 0u)
            return 3;
        header = le16(b + used + 2u);
        count = (header >> 12) & 7u;
        type = header & 31u;
        mid = (header >> 9) & 7u;
        src = (header >> 8) & 1u;
        rev = (header >> 6) & 3u;
        if (length != 4u + 4u * count || (header & 0x8000u) || (rev != 1u && rev != 2u))
            return 4;
        if (step != 0u && previous_len == length && equal_bytes(b + previous, b + used, length))
        {
            duplicates++;
            used += length;
            continue;
        }
        if (step >= 4u || src != (step == 1u ? 0u : 1u))
            return 5;
        if (step == 0u)
        {
            revision = rev;
            source_role = (header >> 5) & 1u;
        }
        /* Both initial data-role orientations are valid. No role swap is
         * present in a contiguous four-message capture. */
        if (rev != revision || ((header >> 5) & 1u) != (src ? source_role : 1u - source_role))
            return 5;
        if (src && step != 0u && mid != ((last_source_id + 1u) & 7u))
            return 5;
        if (src)
            last_source_id = mid;
        ev.sequence = step + 2u;
        if (step == 0u)
        {
            if (type != 1u || !count)
                return 6;
            ev.event = JH_SOURCE_CAPS;
            ev.count = count;
            ev.source_pdp_mw = pdp_mw;
            for (i = 0u; i < count; ++i)
            {
                ev.words[i] = le32(b + used + 4u + 4u * i);
                if (rev == 1u && (ev.words[i] >> 30) == 3u)
                    return 6;
            }
        }
        else if (step == 1u)
        {
            JhPowerOffer selected;
            if (type != 2u || count != 1u)
                return 6;
            ev.event = JH_REQUEST_SEEN;
            ev.request_seen = le32(b + used + 4u);
            ev.index = (ev.request_seen >> 28) & 7u;
            if (ev.index == 0u || ev.index > state.count ||
                jh_power_decode(state.words[ev.index - 1u], &selected) != JH_DECODED)
                return 7;
            ev.kind = selected.kind;
            if (selected.kind == JH_FIXED)
            {
                ev.mv = selected.max_mv;
                ev.ma = ((ev.request_seen >> 10) & 1023u) * 10u;
            }
            else
            {
                ev.mv = ((ev.request_seen >> 9) & 2047u) * 20u;
                ev.ma = (ev.request_seen & 127u) * 50u;
            }
        }
        else
        {
            if (count || type != (step == 2u ? 3u : 6u))
                return 6;
            ev.event = (step == 2u ? JH_ACCEPT_SEEN : JH_PS_READY);
        }
        if (jh_charge_event(&state, &ev) != 0)
            return 8;
        step++;
        previous = used;
        previous_len = length;
        used += length;
    }
    if (step != 4u || state.phase != JH_OBSERVED || !state.observed_mw)
        return 9;
    out->kind = state.kind;
    out->mv = state.mv;
    out->ma = state.ma;
    out->nominal_mw = state.observed_mw;
    out->unique_events = step;
    out->duplicates = duplicates;
    return 0;
}
