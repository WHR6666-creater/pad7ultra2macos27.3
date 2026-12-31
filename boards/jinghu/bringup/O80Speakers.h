/* SPDX-License-Identifier: MIT */
#ifndef O80_SPEAKERS_H
#define O80_SPEAKERS_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* One stereo stream, four TDM slots, eight protected amplifier paths.
 * Output is a memory-only pre-DSP reference. It is NOT a hardware activation
 * command, a frequency crossover, an acoustic calibration or an Atmos decoder.
 * All eight endpoints must have matching, fresh evidence on each service call.
 * Serialize producer and consumer. Do not pass MMIO, DMA or overlapping buffers.
 */
enum {
    O80_WUL, O80_WUR, O80_TUL, O80_TUR, O80_WDL, O80_WDR, O80_TDL, O80_TDR,
    O80_AMPS = 8, O80_AUDIO_SLOTS = 4, O80_BLOCK = 480, O80_PRIME = 1920,
    O80_RING = 3840, O80_GAIN_ONE = 32768,
    O80_PA_ID = 1, O80_PA_PROFILE = 2, O80_PA_FACTORY = 4, O80_PA_DSP = 8,
    O80_PA_DSP_ROUTE = 16, O80_PA_TEMP = 32, O80_PA_LIMITER = 64, O80_PA_SUPPLY = 128,
    O80_PA_L45_DELTA = 256, O80_PA_BASIC = 255,
    O80_AUDIO_SESSION = 1, O80_AUDIO_CLOCK = 2, O80_AUDIO_DMA = 4,
    O80_AUDIO_OEM = 8, O80_AUDIO_ROUTE = 16, O80_AUDIO_READY = 31,
    O80_PA43 = 43, O80_PA45 = 45,
    O80_PA_STOP = 0, O80_PA_BUFFER, O80_PA_LIVE, O80_PA_XRUN, O80_PA_FAULT
};

typedef struct {
    uint32_t name, family, bus, address, channel, slot, calibration;
} O80AmpPath;
typedef struct {
    O80AmpPath path;
    uint64_t session, cycle;
    /* profile and calibration are 1-based evidence labels, never raw calibration data. */
    uint32_t verified, fault, profile, calibration, gain_limit;
} O80AmpCheck;
typedef struct {
    uint64_t session, cycle, at_us;
    uint32_t rate, channels, bits, ready, volume, muted, active;
    O80AmpCheck amps[O80_AMPS]; /* any order */
} O80SpeakerInput;
typedef struct {
    uint64_t session, cycle, last_us;
    uint32_t head, queued, primed, stopped, gain;
    int16_t ring[O80_RING * 2];
} O80SpeakerState;
typedef struct {
    uint32_t state, mask, accepted_frames, remaining, gain, processing;
    int16_t slots[O80_BLOCK][O80_AUDIO_SLOTS];
} O80SpeakerBlock;

int o80_speaker_path(uint32_t name, O80AmpPath *out);
/* A cycle services one 10 ms block. The optional producer span may contain
 * 0..1920 frames. A cold start or underrun needs four blocks of lead.
 * Silence, underrun and stop never leave old samples in the returned block.
 * A fault or explicit stop requires a new, strictly increasing session. */
int o80_speaker_cycle(O80SpeakerState *s, const O80SpeakerInput *p, const int16_t *pcm,
                      size_t sample_count, O80SpeakerBlock *out);
#ifdef __cplusplus
}
#endif
#endif
