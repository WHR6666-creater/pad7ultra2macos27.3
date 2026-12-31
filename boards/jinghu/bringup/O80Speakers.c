/* SPDX-License-Identifier: MIT */
#include "O80Speakers.h"

/* Logical descriptors only. A sound-channel is not a bus identity. */
static const O80AmpPath paths[O80_AMPS] = {
    {O80_WUL, O80_PA43, 0, 0x40, 0, 3, 0}, {O80_WUR, O80_PA43, 0, 0x41, 1, 1, 1},
    {O80_TUL, O80_PA45, 0, 0x30, 2, 3, 4}, {O80_TUR, O80_PA45, 0, 0x31, 3, 1, 5},
    {O80_WDL, O80_PA43, 1, 0x42, 0, 0, 2}, {O80_WDR, O80_PA43, 1, 0x43, 1, 2, 3},
    {O80_TDL, O80_PA45, 1, 0x32, 2, 0, 6}, {O80_TDR, O80_PA45, 1, 0x33, 3, 2, 7}
};

int o80_speaker_path(uint32_t name, O80AmpPath *out)
{
    if (!out) return 0;
    *out = (O80AmpPath){0};
    if (name >= O80_AMPS) return 0;
    *out = paths[name];
    return 1;
}

static int all_paths(const O80SpeakerInput *p, uint32_t *cap)
{
    uint32_t mask = 0, limit = p->volume;
    for (uint32_t i = 0; i < O80_AMPS; ++i) {
        const O80AmpCheck *a = &p->amps[i];
        const O80AmpPath *v = &a->path;
        if (v->name >= O80_AMPS || (mask & (1u << v->name))) return 0;
        const O80AmpPath *r = &paths[v->name];
        uint32_t required = O80_PA_BASIC;
        if (r->family == O80_PA45) required |= O80_PA_L45_DELTA;
        if (v->family != r->family || v->bus != r->bus || v->address != r->address ||
            v->channel != r->channel || v->slot != r->slot || v->calibration != r->calibration ||
            a->profile != r->name + 1u || a->calibration != r->calibration + 1u ||
            a->session != p->session || a->cycle != p->cycle || a->fault ||
            a->verified != required || !a->gain_limit || a->gain_limit > O80_GAIN_ONE) return 0;
        if (a->gain_limit < limit) limit = a->gain_limit;
        mask |= 1u << v->name;
    }
    *cap = limit;
    return mask == 0xffu;
}

static void flush_audio(O80SpeakerState *s)
{
    s->head = s->queued = s->primed = s->gain = 0;
    for (uint32_t i = 0; i < O80_RING * 2u; ++i) s->ring[i] = 0;
}

static int stop_audio(O80SpeakerState *s)
{
    if (s) {
        flush_audio(s);
        s->stopped = 1;
    }
    return 0;
}

int o80_speaker_cycle(O80SpeakerState *s, const O80SpeakerInput *p, const int16_t *pcm,
                      size_t sample_count, O80SpeakerBlock *out)
{
    if (out) {
        *out = (O80SpeakerBlock){0};
        out->state = O80_PA_FAULT;
    }
    if (!s || !p || !out || !p->session || !p->cycle || !p->at_us ||
        p->session < s->session || p->active > 1u) return stop_audio(s);
    if (s->session != p->session) {
        flush_audio(s);
        s->session = p->session;
        s->stopped = 0;
        s->cycle = 0;
        s->last_us = 0;
    }
    if (s->stopped || p->cycle != s->cycle + 1u || p->at_us <= s->last_us) return stop_audio(s);
    if (!p->active) {
        stop_audio(s);
        out->state = O80_PA_STOP;
        return 1;
    }
    uint32_t cap = 0;
    if (p->ready != O80_AUDIO_READY || p->rate != 48000u || p->channels != 2u ||
        p->bits != 16u || p->muted > 1u || p->volume > O80_GAIN_ONE ||
        !all_paths(p, &cap) || s->head >= O80_RING || s->queued > O80_RING ||
        s->gain > O80_GAIN_ONE || s->primed > 1u ||
        sample_count > O80_PRIME * 2u || (sample_count & 1u) || (!pcm && sample_count) ||
        sample_count / 2u > O80_RING - s->queued) return stop_audio(s);
    uint64_t elapsed = p->at_us - s->last_us;
    s->cycle = p->cycle;
    s->last_us = p->at_us;
    if (p->cycle > 1u && elapsed > 20000u) {
        flush_audio(s);
        out->state = O80_PA_XRUN;
        return 1;
    }
    /* Drop queued content on mute. Unmuting cannot replay old frames. */
    if (p->muted || !cap) {
        if (s->primed || s->queued || s->gain) flush_audio(s);
        out->state = O80_PA_STOP;
        return 1;
    }
    uint32_t frames = (uint32_t)(sample_count / 2u);
    for (uint32_t i = 0; i < frames; ++i) {
        uint32_t dst = ((s->head + s->queued + i) % O80_RING) * 2u;
        s->ring[dst] = pcm[2u * i];
        s->ring[dst+1u] = pcm[2u * i+1u];
    }
    s->queued += frames;
    out->accepted_frames = frames;
    if (s->primed && s->queued < O80_BLOCK) {
        flush_audio(s);
        out->state = O80_PA_XRUN;
        return 1;
    }
    if (!s->primed && s->queued < O80_PRIME) {
        out->state = O80_PA_BUFFER;
        out->remaining = s->queued;
        return 1;
    }
    s->primed = 1;
    uint32_t start = s->gain > cap ? cap : s->gain;
    /* Ramp up across 480 frames. A lower protection limit takes effect on
     * sample zero. No multiplier exceeds unity. ADSP owns actual crossover. */
    for (uint32_t i = 0; i < O80_BLOCK; ++i) {
        uint32_t idx = s->head * 2u;
        int32_t q = (int32_t)(start + (cap - start) * (i + 1u) / O80_BLOCK);
        int16_t left = (int16_t)((int32_t)s->ring[idx] * q / O80_GAIN_ONE);
        int16_t right = (int16_t)((int32_t)s->ring[idx+1u] * q / O80_GAIN_ONE);
        out->slots[i][0] = left;
        out->slots[i][1] = right;
        out->slots[i][2] = right;
        out->slots[i][3] = left;
        s->ring[idx] = s->ring[idx+1u] = 0;
        s->head = (s->head + 1u) % O80_RING;
    }
    s->queued -= O80_BLOCK;
    s->gain = cap;
    out->state = O80_PA_LIVE;
    out->mask = 0xffu;
    out->gain = cap;
    out->remaining = s->queued;
    out->processing = 1;
    return 1;
}
