/* SPDX-License-Identifier: MIT */
#include "O80Quiet.h"

/* This state machine never issues PSCI or powers down the ADSP. Each bit
 * is a separate acknowledgement from the corresponding service. */
static int veto(O80Quiesce *s, O80PowerAction *out)
{
    if (s) {
        s->phase = O80_PM_RESET;
        s->confirmed = 0;
    }
    if (out) {
        *out = (O80PowerAction){0};
        out->phase = O80_PM_RESET;
        out->clear_caches = out->keep_muted = 1;
    }
    return 0;
}

static int complete(const O80PowerEvent *e)
{
    return (!(e->confirmed & O80_PM_DISPLAY) || (e->scan_fenced == 1u && e->both_links == 1u)) &&
           (!(e->confirmed & O80_PM_AUDIO) || (e->audio_silent == 1u && e->amp_protected == 1u)) &&
           (!(e->confirmed & O80_PM_STORAGE) || e->storage_idle == 1u);
}

int o80_quiesce_step(O80Quiesce *s, const O80PowerEvent *e, O80PowerAction *out)
{
    if (!s || !e || !out || !e->session || !e->seq || !e->token || !e->now_us ||
        e->session < s->session || e->confirmed > O80_PM_ALL || e->busy > O80_PM_ALL ||
        (e->confirmed & e->busy) || e->oem_allowed != 1u || !(e->wake_mask & O80_WAKE_POWER) ||
        e->wake_mask > 7u || !complete(e)) return veto(s, out);
    *out = (O80PowerAction){0};
    if (e->session > s->session) {
        if (e->seq != 1u || e->event != O80_PM_REQUEST || s->phase == O80_PM_SUSPENDED ||
            s->phase == O80_PM_DRAIN || s->phase == O80_PM_READY || s->phase == O80_PM_RESTORE)
            return veto(s, out);
        *s = (O80Quiesce){0};
        s->session = e->session;
    }
    if (e->seq != s->seq + 1u || e->now_us <= s->last_us || s->phase == O80_PM_RESET)
        return veto(s, out);
    s->seq = e->seq;
    s->last_us = e->now_us;
    if (e->event == O80_PM_REQUEST) {
        if (s->phase != O80_PM_RUNNING || e->token <= s->token || e->confirmed ||
            e->reason || e->deadline_us <= e->now_us) return veto(s, out);
        s->token = e->token;
        s->since_us = e->now_us;
        s->deadline = e->deadline_us;
        s->wake_mask = e->wake_mask;
        s->phase = O80_PM_DRAIN;
        s->confirmed = 0;
    } else {
        if (e->token != s->token || s->wake_mask != e->wake_mask ||
            e->event == O80_PM_ABORT) return veto(s, out);
        if (e->event == O80_PM_RESUME) {
            if (s->phase != O80_PM_SUSPENDED || e->confirmed || !e->reason ||
                !(e->reason & s->wake_mask) || (e->reason & (e->reason - 1u)) ||
                e->deadline_us <= e->now_us) return veto(s, out);
            s->phase = O80_PM_RESTORE;
            s->confirmed = 0;
            s->deadline = e->deadline_us;
            s->since_us = e->now_us;
            out->clear_caches = 1;
        } else {
            if (e->now_us >= s->deadline || e->deadline_us != s->deadline || e->reason ||
                (s->confirmed & e->confirmed) != s->confirmed) return veto(s, out);
            if (e->event == O80_PM_CONFIRM) {
                if (s->phase != O80_PM_DRAIN && s->phase != O80_PM_RESTORE)
                    return veto(s, out);
                s->confirmed = e->confirmed;
                if (s->confirmed == O80_PM_ALL) {
                    if (s->phase == O80_PM_RESTORE) {
                        s->phase = O80_PM_RUNNING;
                        out->resume_panel = 1;
                    } else {
                        s->phase = O80_PM_READY;
                    }
                }
            } else if (e->event == O80_PM_COMMIT && s->phase == O80_PM_READY &&
                       e->confirmed == O80_PM_ALL && !e->busy) {
                s->phase = O80_PM_SUSPENDED;
                out->can_request = out->clear_caches = 1;
            } else return veto(s, out);
        }
    }
    out->phase = s->phase;
    out->missing = O80_PM_ALL ^ s->confirmed;
    out->keep_muted = s->phase != O80_PM_RUNNING;
    return 1;
}
