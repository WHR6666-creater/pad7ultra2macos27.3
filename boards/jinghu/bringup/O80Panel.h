/* SPDX-License-Identifier: MIT */
#ifndef O80_PANEL_H
#define O80_PANEL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum {
    O80_HZ60 = 1, O80_HZ90 = 2, O80_HZ120 = 4,
    O80_PANEL_MATCH = 1, O80_PANEL_TABLE = 2, O80_PANEL_DPU_VSYNC = 4,
    O80_PANEL_TWO_LINKS = 8, O80_PANEL_OEM_LIMITS = 16, O80_PANEL_FRESH = 32,
    O80_PANEL_READY = 63,
    O80_DBV_MIN = 15, O80_DBV_NORMAL_MAX = 8191,
    O80_SCENE_STILL = 0, O80_SCENE_INTERACTIVE, O80_SCENE_VIDEO, O80_SCENE_ANIMATION,
    O80_WAIT = 0, O80_HOLD, O80_TRANSITION, O80_QUIET,
    O80_SOURCE_SCAN = 1, O80_SOURCE_TE, O80_SOURCE_TOUCH
};

/* Software policy only. One serial consumer per panel. Sequence and time are
 * strictly monotonic within a session. The phase after a fault, blank, wake or
 * external mode change must start with a larger session and sequence one.
 * acq_hz comes only from independently measured DPU scans, never TE or input.
 * OEM ceiling changes take priority. No high-brightness mode or register I/O.
 */
typedef struct {
    uint64_t session, seq, now_us, left_ack, right_ack;
    uint32_t checked, build_id, allowed, ceiling_hz, ceiling_dbv, active;
    uint32_t acq_hz, source, left_hz, right_hz, left_dbv, right_dbv;
    uint32_t scene, fps_milli, saver, target_dbv; /* 0 = keep observed brightness */
} O80PanelSample;

typedef struct {
    uint64_t session, seq, last_us, change_since, last_change, pending, requested_at, committed;
    uint32_t build_id, inhibited, observed_hz, observed_dbv, requested_hz, requested_dbv;
    uint32_t candidate_hz;
} O80PanelState;

typedef struct {
    uint64_t id;
    uint32_t action, hz, dbv, expected_te_hz, refresh_changed, relatch_brightness;
} O80PanelPlan;

uint32_t o80_panel_variant(uint32_t build_id);
int o80_panel_step(O80PanelState *state, const O80PanelSample *in, O80PanelPlan *out);

/* Schedule content against actual scan numbers. Rational frame rates preserve
 * 24000/1001 and 30000/1001 timing without floating point or periodic timers. */
int o80_frame_at_scan(uint64_t scan, uint32_t hz, uint32_t fps_num, uint32_t fps_den,
                      uint64_t *frame, uint32_t *present);

#ifdef __cplusplus
}
#endif
#endif
