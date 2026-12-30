/* O80 software timer batching and idle opportunities. No SMCs, MMIO or timer writes. */
#ifndef O80_IDLE_H
#define O80_IDLE_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
enum {
    O80_WAKE_MAX = 64, O80_CPU_MASK = 0x3ff,
    O80_BACKGROUND = 1, O80_STATS, O80_INPUT, O80_AUDIO, O80_DISPLAY,
    O80_STORAGE, O80_CHARGE, O80_THERMAL, O80_ALARM
};
typedef struct {
    uint64_t release_us;
    uint32_t tolerance_us, kind;
} O80Wake;
typedef struct {
    uint64_t when_us[O80_WAKE_MAX]; /* indexed like input, not sorted */
    uint32_t wake_count, deferred;
} O80Schedule;

/* A non-zero tolerance is allowed only for explicitly deferrable work. */
int o80_batch_wakes(uint64_t now_us, const O80Wake *requests, uint32_t count, O80Schedule *out);

enum {
    O80_TIMER_BROADCAST = 1, O80_TIMER_VERIFIED = 2, O80_CORE_VERIFIED = 4,
    O80_CLUSTER_VERIFIED = 8, O80_CLUSTER_QUIET = 16, O80_IDLE_VALID = 31,
    O80_STAY_AWAKE = 0, O80_CORE_HINT = 1, O80_CLUSTER_HINT = 2
};

typedef struct {
    uint64_t now_us, deadline_us;     /* earliest event across the relevant participants */
    uint32_t cpu, online, idle, ready;
    uint32_t max_exit_us, pending;   /* pending work or unsafe transitions veto idle */
} O80IdleRequest;
typedef struct {
    uint64_t wake_by_us;
    uint32_t state, entry_us, exit_us, minimum_us, participants;
} O80IdleHint;

/* Relative opportunities only. The caller retains all OEM/firmware vetoes. */
int o80_idle_hint(const O80IdleRequest *r, O80IdleHint *out);
#ifdef __cplusplus
}
#endif
#endif
