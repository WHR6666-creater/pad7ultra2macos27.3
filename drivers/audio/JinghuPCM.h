/* Read-only host PCM replay. No audio device, bus, driver callback or firmware.
 * Only caller-owned synthetic samples are accepted by the host harness.
 * The result is a summary, never a PCM stream or routing configuration. */
#ifndef JINGHU_PCM_H
#define JINGHU_PCM_H
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif


enum jh_pcm_op {
    JHA_OPEN = 1, JHA_VOLUME, JHA_START, JHA_PERIOD, JHA_MUTE,
    JHA_UNMUTE, JHA_STOP, JHA_CLOSE
};
enum jh_pcm_rc {
    JHA_OK, JHA_INPUT, JHA_FORMAT, JHA_BYTES, JHA_CLOCK, JHA_STATE, JHA_VALUE, JHA_INCOMPLETE
};
enum { JHA_MAX_PERIODS = 64, JHA_MAX_EVENTS = 512, JHA_S16LE = 1, JHA_FL_FR = 1 };

typedef struct {
    uint32_t format, rate, channels, position, period_frames, ring_periods, periods;
} jh_pcm_geometry;

typedef struct {
    uint32_t op, frame;
    uint64_t ns;
    uint32_t value; /* Only VOLUME has an argument, linear Q15 from 0 to 32768. */
} jh_pcm_event;

typedef struct {
    uint32_t frames, muted_periods, final_q15, period_q15[JHA_MAX_PERIODS];
    uint32_t peak[2], first_frame[2], nonzero[2];
    int64_t signed_sum[2], weighted_sum[2];
    uint64_t absolute_sum[2];
} jh_pcm_result;

/* Timeline starts at frame 0. Each PERIOD consumes exactly 960 frames.
 * Buffer, events, geometry and result are disjoint. Any error clears result. */
int jh_pcm_replay(const jh_pcm_geometry *geometry, const uint8_t *pcm, size_t pcm_bytes,
                  const jh_pcm_event *events, size_t count, jh_pcm_result *result);

#ifdef __cplusplus
}
#endif
#endif
