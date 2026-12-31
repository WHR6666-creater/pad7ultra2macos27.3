/* SPDX-License-Identifier: MIT */
#include "O80Light.h"
#include "O80Panel.h"

int o80_millilux(uint32_t bits, uint32_t *out)
{
    if (!out) return 0;
    *out = 0;
    /* IEEE binary32. Reject negative, infinity, NaN and over-range data.
     * 0x47c35000 is exactly 100000 lux. Subnormals round to zero. */
    if (bits > 0x47c35000u) return 0;
    uint32_t e = bits >> 23;
    if (e < 116u) return 1;
    uint64_t v = ((bits & 0x7fffffu) | 0x800000u) * UINT64_C(1000);
    uint32_t shift = 150u - e;
    *out = (uint32_t)((v + (UINT64_C(1) << (shift - 1u))) >> shift);
    return 1;
}

static int valid_curve(const O80LightCurve *c, uint32_t build_id)
{
    if (!c || !c->revision || c->measured != 1u || c->build_id != build_id ||
        c->mlux[0] || c->mlux[O80_LIGHT_POINTS-1] > O80_MAX_MLUX) return 0;
    for (uint32_t i = 0; i < O80_LIGHT_POINTS; ++i) {
        if (c->dbv[i] < O80_DBV_MIN || c->dbv[i] > O80_DBV_NORMAL_MAX) return 0;
        if (i && (c->mlux[i-1] >= c->mlux[i] || c->dbv[i-1] > c->dbv[i])) return 0;
    }
    return 1;
}

static uint32_t level(const O80LightCurve *c, uint32_t x)
{
    for (uint32_t i = 1; i < O80_LIGHT_POINTS; ++i) {
        if (x > c->mlux[i]) continue;
        uint64_t n = (uint64_t)(x - c->mlux[i-1]) * (c->dbv[i] - c->dbv[i-1]);
        uint32_t d = c->mlux[i] - c->mlux[i-1];
        return c->dbv[i-1] + (uint32_t)((n + d / 2u) / d);
    }
    return c->dbv[O80_LIGHT_POINTS-1];
}

static uint32_t median(const uint32_t *x)
{
    uint32_t a = x[0], b = x[1], c = x[2];
    if (a > b) { uint32_t tmp = b; b = a; a = tmp; }
    if (c > b) return b;
    return c < a ? a : c;
}

static int discard(O80LightState *s)
{
    if (s) {
        s->fill = s->pos = s->have_anchor = s->direction = 0;
        s->next_change_us = 0;
    }
    return 0;
}

int o80_light_step(O80LightState *s, const O80LightSample *p,
                   const O80LightCurve *curve, O80LightPlan *out)
{
    if (out) *out = (O80LightPlan){0};
    if (!p || !s || !out || !p->session || p->session < s->session ||
        !p->now_us || p->now_us > UINT64_MAX - 100000u || p->active > 1u ||
        p->automatic > 1u || !o80_panel_variant(p->build_id)) return discard(s);
    if (p->session != s->session) {
        *s = (O80LightState){0};
        s->session = p->session;
        s->build_id = p->build_id;
    }
    if (p->now_us <= s->last_us || p->build_id != s->build_id ||
        p->current_dbv < O80_DBV_MIN || p->current_dbv > O80_DBV_NORMAL_MAX ||
        p->maximum_dbv < O80_DBV_MIN || p->maximum_dbv > O80_DBV_NORMAL_MAX)
        return discard(s);
    s->last_us = p->now_us;
    if (!p->active) {
        discard(s);
        s->last_us = UINT64_MAX;
        return 1;
    }
    if (p->automatic != s->automatic) {
        discard(s);
        s->automatic = p->automatic;
    }
    uint32_t desired = p->user_dbv;
    if (p->automatic) {
        uint32_t mlux = 0;
        if (p->user_dbv || p->valid_source != 1u || !valid_curve(curve, p->build_id) ||
            p->captured_us <= s->last_sensor_us || p->captured_us > p->now_us ||
            p->now_us - p->captured_us > 500000u || !o80_millilux(p->sensor_bits, &mlux))
            return discard(s);
        if (curve->revision != s->revision || p->captured_us - s->last_sensor_us > 1000000u) {
            discard(s);
            s->revision = curve->revision;
        }
        s->last_sensor_us = p->captured_us;
        s->recent[s->pos] = mlux;
        s->pos = (s->pos + 1u) % 3u;
        if (s->fill < 3u) ++s->fill;
        if (s->fill < 3u) return 1;
        uint32_t m = median(s->recent);
        out->filtered_mlux = m;
        out->filtered_valid = 1;
        if (!s->have_anchor) {
            s->anchor = m;
            s->have_anchor = 1;
        }
        uint32_t diff = m > s->anchor ? m - s->anchor : s->anchor - m;
        uint32_t direction = diff < 500u + s->anchor / 10u ? 0u : (m > s->anchor ? 1u : 2u);
        if (direction != s->direction) {
            s->direction = direction;
            s->since = p->captured_us;
        }
        /* Reject a transient shadow. React more quickly to a brighter environment. */
        if (direction && p->captured_us - s->since >= (direction == 1u ? 300000u : 1200000u)) {
            s->anchor = m;
            s->direction = 0;
        }
        if (p->now_us < s->next_change_us && p->current_dbv <= p->maximum_dbv) return 1;
        desired = level(curve, s->anchor);
        if (desired > p->current_dbv + 192u) desired = p->current_dbv + 192u;
        if (desired + 96u < p->current_dbv) desired = p->current_dbv - 96u;
    } else if (desired < O80_DBV_MIN || desired > O80_DBV_NORMAL_MAX) {
        return discard(s);
    }
    if (desired > p->maximum_dbv) desired = p->maximum_dbv;
    if (desired != p->current_dbv) {
        out->propose_dbv = desired;
        s->next_change_us = p->now_us + 100000u;
    }
    return 1;
}
