#include "O80Idle.h"

/* Earliest closing interval first. Each point satisfies every window containing
 * it. For closed intervals, the selected disjoint windows are a lower bound on
 * the number of wakes. Deadlines with zero slack cannot move. */
int o80_batch_wakes(uint64_t now_us, const O80Wake *req, uint32_t n, O80Schedule *out)
{
    if (!out) return 0;
    O80Schedule empty = {0};
    *out = empty;
    if (n > O80_WAKE_MAX || (n && !req)) return 0;
    uint64_t pending = 0;
    for (uint32_t i = 0; i < n; ++i) {
        const O80Wake *r = req + i;
        if (r->release_us < now_us || r->tolerance_us > UINT64_MAX - r->release_us ||
            r->kind < O80_BACKGROUND || r->kind > O80_ALARM ||
            (r->kind > O80_STATS && r->tolerance_us)) return 0;
        pending |= UINT64_C(1) << i;
    }
    while (pending) {
        uint64_t point = UINT64_MAX;
        for (uint32_t i = 0; i < n; ++i) {
            if (!(pending & (UINT64_C(1) << i))) continue;
            uint64_t end = req[i].release_us + req[i].tolerance_us;
            if (end < point) point = end;
        }
        ++out->wake_count;
        for (uint32_t i = 0; i < n; ++i) {
            uint64_t bit = UINT64_C(1) << i;
            if ((pending & bit) && req[i].release_us <= point) {
                out->when_us[i] = point;
                if (point != req[i].release_us) ++out->deferred;
                pending &= ~bit;
            }
        }
    }
    return 1;
}

/* MiCode dijun-v-oss O1_cpu.dtsi. Timings in microseconds, affinity groups
 * L / ML / M / B. Verification compares the tables to the pinned source.
 * Do not program the suspend parameters. All declared states stop the timer. */
typedef struct { uint32_t entry, exit, residency; } IdleTiming;
typedef struct { uint32_t mask; IdleTiming core, cluster; } Cluster;
static const Cluster topology[4] = {
    {0x003u, {210, 390, 3920}, {410, 1250, 9630}},
    {0x00cu, {140, 280,  880}, {650,  750, 2100}},
    {0x0f0u, { 90, 290,  590}, {600,  850, 1650}},
    {0x300u, { 60, 180,  360}, {550,  800, 3790}}
};

static int fits(const IdleTiming *t, const O80IdleRequest *r)
{
    /* Conservative: demand the full residency in addition to both transitions. */
    return r->max_exit_us >= t->exit &&
           r->deadline_us - r->now_us >= t->entry + t->residency + t->exit;
}

int o80_idle_hint(const O80IdleRequest *r, O80IdleHint *out)
{
    if (!out) return 0;
    O80IdleHint none = {0};
    *out = none;
    if (!r || r->cpu >= 10 || (r->online & ~(uint32_t)O80_CPU_MASK) ||
        (r->idle & ~r->online) || (r->ready & ~(uint32_t)O80_IDLE_VALID) ||
        r->deadline_us < r->now_us) return 0;
    uint32_t bit = 1u << r->cpu;
    if (!(r->online & bit)) return 0;
    const uint32_t required = O80_TIMER_BROADCAST | O80_TIMER_VERIFIED | O80_CORE_VERIFIED;
    if (r->pending || !(r->idle & bit) || (r->ready & required) != required) return 1;
    const Cluster *group = &topology[r->cpu < 2 ? 0 : r->cpu < 4 ? 1 : r->cpu < 8 ? 2 : 3];
    /* No implicit opt-in for a missing sibling or an offline processor. */
    int whole = r->ready == O80_IDLE_VALID && (r->idle & group->mask) == group->mask &&
                fits(&group->cluster, r);
    const IdleTiming *t = whole ? &group->cluster : &group->core;
    if (!fits(t, r)) return 1;
    out->wake_by_us = r->deadline_us - t->exit;
    out->state = whole ? O80_CLUSTER_HINT : O80_CORE_HINT;
    out->participants = whole ? group->mask : bit;
    out->entry_us = t->entry;
    out->exit_us = t->exit;
    out->minimum_us = t->residency;
    return 1;
}
