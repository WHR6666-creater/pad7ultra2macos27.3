/* SPDX-License-Identifier: MIT */
#ifndef O80_LIGHT_H
#define O80_LIGHT_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { O80_LIGHT_POINTS = 6, O80_MAX_MLUX = 100000000 };

typedef struct {
    uint64_t revision;
    uint32_t build_id, measured;
    uint32_t mlux[O80_LIGHT_POINTS], dbv[O80_LIGHT_POINTS];
} O80LightCurve;

typedef struct {
    uint64_t session, now_us, captured_us;
    uint32_t build_id, sensor_bits, current_dbv, maximum_dbv;
    uint32_t active, automatic, valid_source, user_dbv;
} O80LightSample;

typedef struct {
    uint64_t session, revision, last_us, last_sensor_us, next_change_us, since;
    uint32_t recent[3], fill, pos, anchor, have_anchor, direction, build_id, automatic;
} O80LightState;

typedef struct {
    uint32_t propose_dbv, filtered_mlux, filtered_valid;
} O80LightPlan;

/* Integer conversion for the 32-bit floating point ALS wire value, in lux.
 * Caller supplies a measured, panel-specific curve. No factory values assumed. */
int o80_millilux(uint32_t bits, uint32_t *mlux);
int o80_light_step(O80LightState *s, const O80LightSample *p,
                   const O80LightCurve *curve, O80LightPlan *out);
#ifdef __cplusplus
}
#endif
#endif
