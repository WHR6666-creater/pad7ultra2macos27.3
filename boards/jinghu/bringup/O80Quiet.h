/* SPDX-License-Identifier: MIT */
#ifndef O80_QUIET_H
#define O80_QUIET_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Board power transaction, independently confirmed fences. The output never
 * authorizes sleep on its own. Platform policy and wake IRQ tests are mandatory. */
enum {
    O80_PM_DISPLAY = 1, O80_PM_AUDIO = 2, O80_PM_STORAGE = 4,
    O80_PM_RADIO = 8, O80_PM_WAKE = 16, O80_PM_ALL = 31,
    O80_PM_REQUEST = 1, O80_PM_CONFIRM, O80_PM_COMMIT, O80_PM_RESUME, O80_PM_ABORT,
    O80_PM_RUNNING = 0, O80_PM_DRAIN, O80_PM_READY, O80_PM_SUSPENDED,
    O80_PM_RESTORE, O80_PM_RESET,
    O80_WAKE_POWER = 1, O80_WAKE_LID = 2, O80_WAKE_RTC = 4
};

typedef struct {
    uint64_t session, seq, token, now_us, deadline_us;
    uint32_t event, confirmed, busy, wake_mask, reason, oem_allowed;
    uint32_t audio_silent, amp_protected, scan_fenced, both_links, storage_idle;
} O80PowerEvent;
typedef struct {
    uint64_t session, seq, token, since_us, last_us, deadline;
    uint32_t phase, confirmed, wake_mask;
} O80Quiesce;
typedef struct {
    uint32_t phase, missing, can_request, clear_caches, keep_muted, resume_panel;
} O80PowerAction;

int o80_quiesce_step(O80Quiesce *s, const O80PowerEvent *e, O80PowerAction *out);
#ifdef __cplusplus
}
#endif
#endif
