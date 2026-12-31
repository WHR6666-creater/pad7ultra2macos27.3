/* SPDX-License-Identifier: MIT */
#include "O80Panel.h"

static uint32_t hz_bit(uint32_t hz)
{
    return hz == 60u ? O80_HZ60 : hz == 90u ? O80_HZ90 : hz == 120u ? O80_HZ120 : 0;
}

uint32_t o80_panel_variant(uint32_t id)
{
    switch (id) {
    case 0x00: case 0x10: case 0x11: return 1;
    case 0x40: case 0x41: case 0x50: return 2;
    case 0x80: case 0x81: case 0xc0: return 3;
    default: return 0;
    }
}

static int fail(O80PanelState *s)
{
    s->inhibited = 1;
    s->pending = 0;
    return 0;
}

static uint32_t select_rate(const O80PanelSample *p)
{
    uint32_t cap = p->saver ? 60u : p->ceiling_hz;
    uint32_t fps = p->fps_milli, want = 60u;
    if (p->scene == O80_SCENE_INTERACTIVE) want = 120u;
    if (p->scene == O80_SCENE_VIDEO || p->scene == O80_SCENE_ANIMATION) {
        if (fps > 90000u || (fps >= 23970u && fps <= 24000u) ||
            (fps >= 47940u && fps <= 48000u)) want = 120u;
        else if (fps > 60000u || fps == 45000u) want = 90u;
    }
    if (want == 120u && cap >= 120u && (p->allowed & O80_HZ120)) return 120u;
    if (want == 90u && cap >= 90u && (p->allowed & O80_HZ90)) return 90u;
    if (want == 90u && cap == 120u && (p->allowed & O80_HZ120)) return 120u;
    if (want == 120u && cap >= 90u && (p->allowed & O80_HZ90) &&
        (p->scene == O80_SCENE_INTERACTIVE || fps > 90000u)) return 90u;
    return 60u;
}

static int valid_scan(const O80PanelSample *p)
{
    return p->checked == O80_PANEL_READY && o80_panel_variant(p->build_id) &&
           (p->allowed & O80_HZ60) && p->allowed <= 7u && hz_bit(p->ceiling_hz) &&
           p->ceiling_dbv >= O80_DBV_MIN && p->ceiling_dbv <= O80_DBV_NORMAL_MAX &&
           p->source == O80_SOURCE_SCAN && p->acq_hz == p->left_hz &&
           p->left_hz == p->right_hz && (p->allowed & hz_bit(p->left_hz)) &&
           p->left_dbv == p->right_dbv && p->left_dbv >= O80_DBV_MIN &&
           p->left_dbv <= O80_DBV_NORMAL_MAX && p->left_ack == p->right_ack &&
           p->scene <= O80_SCENE_ANIMATION && p->saver <= 1u &&
           (p->scene < O80_SCENE_VIDEO ? !p->fps_milli :
            p->fps_milli >= 1000u && p->fps_milli <= 120000u) &&
           (!p->target_dbv || (p->target_dbv >= O80_DBV_MIN && p->target_dbv <= O80_DBV_NORMAL_MAX));
}

int o80_panel_step(O80PanelState *s, const O80PanelSample *p, O80PanelPlan *out)
{
    if (out) *out = (O80PanelPlan){0};
    if (!s) return 0;
    if (!p || !out || !p->session || !p->seq || !p->now_us || p->active > 1u ||
        p->session < s->session) return fail(s);
    if (p->session > s->session) {
        *s = (O80PanelState){0};
        s->session = p->session;
        if (p->seq != 1u || p->left_ack || p->right_ack) return fail(s);
        s->build_id = p->build_id;
        s->observed_hz = p->left_hz;
        s->observed_dbv = p->left_dbv;
    }
    if (s->inhibited || p->seq != s->seq + 1u || p->now_us <= s->last_us) return fail(s);
    s->seq = p->seq;
    s->last_us = p->now_us;
    if (!p->active) {
        s->pending = 0;
        s->inhibited = 1;
        out->action = O80_QUIET;
        return 1;
    }
    if (!valid_scan(p) || p->build_id != s->build_id) return fail(s);
    if (s->pending) {
        if (p->now_us - s->requested_at > 250000u) return fail(s);
        if (p->left_ack == s->committed) {
            if (s->requested_hz > p->ceiling_hz || s->requested_dbv > p->ceiling_dbv ||
                !(p->allowed & hz_bit(s->requested_hz))) return fail(s);
            if (p->left_hz != s->observed_hz || p->left_dbv != s->observed_dbv) return fail(s);
            out->action = O80_WAIT;
            return 1;
        }
        if (p->left_ack != s->pending || s->requested_hz != p->left_hz ||
            s->requested_dbv != p->left_dbv) return fail(s);
        /* A completed transition is an observation. Apply a newly lowered
         * OEM ceiling below, in this same step, without waiting for dwell. */
        s->committed = s->pending;
        s->pending = 0;
        if (s->observed_hz != p->left_hz) s->last_change = p->now_us;
        s->observed_hz = p->left_hz;
        s->observed_dbv = p->left_dbv;
    }
    if (s->committed != p->left_ack || s->observed_hz != p->left_hz ||
        s->observed_dbv != p->left_dbv) return fail(s);

    uint32_t target = select_rate(p), dbv = p->target_dbv ? p->target_dbv : p->left_dbv;
    if (target != s->candidate_hz) {
        s->candidate_hz = target;
        s->change_since = p->now_us;
    }
    /* A downshift on static content waits 1.5 s. Interactive input and
     * reduced OEM ceilings can preempt this hold immediately. */
    uint64_t wait_us = p->scene == O80_SCENE_STILL ? 1500000u : 350000u;
    if (target != p->left_hz && p->left_hz <= p->ceiling_hz && !p->saver &&
        p->scene != O80_SCENE_INTERACTIVE &&
        (p->now_us - s->change_since < wait_us ||
         (s->last_change && p->now_us - s->last_change < 500000u))) target = p->left_hz;
    if (dbv > p->ceiling_dbv) dbv = p->ceiling_dbv;
    /* Never combine a brightness increase with a refresh transition. Preserve
     * the last confirmed level on both links unless a lower limit applies. */
    if (target != p->left_hz)
        dbv = p->left_dbv < p->ceiling_dbv ? p->left_dbv : p->ceiling_dbv;
    if (target == p->left_hz && dbv == p->left_dbv) {
        out->action = O80_HOLD;
        return 1;
    }
    s->pending = p->seq;
    s->requested_at = p->now_us;
    s->requested_hz = target;
    s->requested_dbv = dbv;
    out->action = O80_TRANSITION;
    out->id = p->seq;
    out->hz = target;
    out->dbv = dbv;
    out->expected_te_hz = target == 60u && o80_panel_variant(p->build_id) == 3u ? 120u : target;
    out->refresh_changed = target != p->left_hz;
    out->relatch_brightness = out->refresh_changed;
    return 1;
}

int o80_frame_at_scan(uint64_t scan, uint32_t hz, uint32_t num, uint32_t den,
                      uint64_t *frame, uint32_t *present)
{
    if (frame) *frame = 0;
    if (present) *present = 0;
    if (!frame || !present || !hz_bit(hz) || !den || den > 1000000u ||
        num < den || num > den * 120u) return 0;
    uint64_t divisor = (uint64_t)hz * den;
    uint64_t periods = scan / divisor;
    uint64_t partial = (scan % divisor) * num;
    uint64_t tail = partial / divisor;
    if (periods > (UINT64_MAX - tail) / num) return 0;
    *frame = periods * num + tail;
    *present = scan == 0u || partial % divisor < num;
    return 1;
}
