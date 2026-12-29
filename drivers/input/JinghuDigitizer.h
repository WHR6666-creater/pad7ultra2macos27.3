#ifndef JINGHU_DIGITIZER_H
#define JINGHU_DIGITIZER_H
#include "JinghuHid.h"
#include "JinghuPogo.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Offline report images only. No OS registration or transport. */
enum {
    JH_DIG_SCREEN = 1, JH_DIG_PAD = 2, JH_DIG_PACKETS = 4, JH_DIG_BYTES = 29
};

typedef struct {
    uint32_t id, touching, x, y, pressure;
} JhDigitizerContact;

typedef struct {
    uint64_t sequence;
    uint32_t kind, count, buttons;
    JhDigitizerContact active[JH_CONTACTS];
} JhDigitizerState;

typedef struct {
    uint32_t count, length[JH_DIG_PACKETS];
    uint8_t data[JH_DIG_PACKETS][JH_DIG_BYTES];
} JhDigitizerPackets;

typedef struct {
    uint32_t scan_tick, buttons, count, active, groups;
    JhDigitizerContact points[JH_MAX_ID];
} JhDigitizerScan;

/* A null output with zero capacity queries length. Otherwise return the number
   of bytes copied, or zero without a partial copy. */
uint32_t jh_digitizer_descriptor(uint32_t kind, uint8_t *out, uint32_t capacity);
uint32_t jh_digitizer_feature(uint32_t kind, uint8_t *out, uint32_t capacity);

/* Supply separate, zero-initialized state per stream. The caller provides the
   observed scan tick in units of 100 us, modulo 65536, and strictly increasing
   sample numbers. Output never aliases state or input. Returns 1 on success.
   Failure clears output and preserves state. A turnover beyond the declared
   maximum uses two bounded report groups at a single source timestamp. */
uint32_t jh_digitizer_touch(JhDigitizerState *state, const JhDigitizerReport *logical,
                            uint32_t scan_tick, JhDigitizerPackets *out);
uint32_t jh_digitizer_pad(JhDigitizerState *state, const JhPogo *logical,
                          uint64_t sequence, uint32_t scan_tick, JhDigitizerPackets *out);
uint32_t jh_digitizer_decode(uint32_t kind, const JhDigitizerPackets *input,
                             JhDigitizerScan *out);

#ifdef __cplusplus
}
#endif
#endif
