/* Software attenuation and measurement only. No writes to the PCM input. */
#include "JinghuPCM.h"

enum phase { NEW, OPENED, RUNNING, STOPPED, CLOSED };

static int32_t read_s16le(const uint8_t *p) {
    const int32_t raw = (int32_t)p[0] + (int32_t)p[1] * 256;
    return (raw < 32768) ? raw : raw - 65536;
}

static void observe(jh_pcm_result *r, const uint8_t *pcm, uint32_t gain) {
    /* Max 61440 frames. Even weighted signed sums fit in int64. */
    const uint32_t end = r->frames + 960u;
    for (uint32_t f = r->frames; f < end; ++f) {
        for (uint32_t c = 0; c < 2; ++c) {
            const int32_t sample = read_s16le(pcm + f * 4u + c * 2u);
            const int32_t scaled = (sample * (int32_t)gain) / 32768;
            const uint32_t mag = (uint32_t)(scaled < 0 ? -scaled : scaled);
            if (mag != 0) {
                if (r->nonzero[c] == 0) r->first_frame[c] = f;
                ++r->nonzero[c];
                if (mag > r->peak[c]) r->peak[c] = mag;
            }
            r->absolute_sum[c] += mag;
            r->signed_sum[c] += scaled;
            r->weighted_sum[c] += (int64_t)scaled * (int64_t)(f+1u);
        }
    }
    r->frames = end;
}

int jh_pcm_replay(const jh_pcm_geometry *g, const uint8_t *pcm, size_t pcm_bytes,
                  const jh_pcm_event *events, size_t count, jh_pcm_result *result) {
    jh_pcm_result r = {0};
    if (!result) return JHA_INPUT;
    *result = r;
    if (!g || !pcm || !events || !count || count > JHA_MAX_EVENTS) return JHA_INPUT;
    if (g->format != JHA_S16LE || g->rate != 48000 || g->channels != 2 ||
        g->position != JHA_FL_FR || g->period_frames != 960 || g->ring_periods != 4 ||
        !g->periods || g->periods > JHA_MAX_PERIODS) return JHA_FORMAT;
    if (pcm_bytes != g->periods * 3840u) return JHA_BYTES;
    r.first_frame[0] = UINT32_MAX;
    r.first_frame[1] = UINT32_MAX;
    enum phase state = NEW;
    uint32_t period = 0;
    int muted = 0, has_level = 0;
    for (size_t i = 0; i < count; ++i) {
        const jh_pcm_event e = events[i];
        if (e.frame != r.frames || e.ns != (uint64_t)period * 20000000ULL) return JHA_CLOCK;
        if ((e.op != JHA_VOLUME && e.value != 0) || e.value > 32768) return JHA_VALUE;
        switch (e.op) {
        case JHA_OPEN:
            if (state != NEW) return JHA_STATE;
            state = OPENED;
            break;
        case JHA_VOLUME:
            if (state != OPENED && state != RUNNING) return JHA_STATE;
            r.final_q15 = e.value;
            has_level = 1;
            break;
        case JHA_START:
            if (state != OPENED || !has_level) return JHA_STATE;
            state = RUNNING;
            break;
        case JHA_PERIOD:
            if (state != RUNNING || period >= g->periods) return JHA_STATE;
            if (muted) ++r.muted_periods;
            r.period_q15[period] = muted ? 0u : r.final_q15;
            observe(&r, pcm, r.period_q15[period]);
            ++period;
            break;
        case JHA_MUTE:
            if (state != RUNNING || muted) return JHA_STATE;
            muted = 1;
            break;
        case JHA_UNMUTE:
            if (state != RUNNING || !muted) return JHA_STATE;
            muted = 0;
            break;
        case JHA_STOP:
            if (state != RUNNING || period != g->periods) return JHA_INCOMPLETE;
            state = STOPPED;
            break;
        case JHA_CLOSE:
            if (state != STOPPED) return JHA_STATE;
            state = CLOSED;
            break;
        default:
            return JHA_STATE;
        }
    }
    if (state != CLOSED || period != g->periods) return JHA_INCOMPLETE;
    *result = r;
    return JHA_OK;
}
