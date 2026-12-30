/* Software-only O1 demand review. No voltage, clock, PSCI or register writes. */
#ifndef O80_DEMAND_H
#define O80_DEMAND_H
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif

enum {
    O80_OPP_TABLE_CONFIRMED = 1, O80_OEM_LIMITS_VALID = 2,
    O80_DEMAND_VALID = 4, O80_TRANSITION_KNOWN = 8, O80_SAMPLE_FRESH = 16,
    O80_VOTE_REQUIRED = 31, O80_CONFIRM_WINDOWS = 3
};

/* One synchronized epoch for an entire shared clock domain. Arrays are
 * cluster-local (2, 2, 4, 2 CPUs, ascending CPU number). Each non-idle lane
 * has its own measured demand bound and deadline relative to the sample.
 * Supply conservative, board-confirmed transition time/energy bounds.
 * hw_bit is a one-hot OPP variant. allowed is the current firmware bitmap,
 * indexed in O1_cpu.dtsi order. Unknown limits must not be guessed. */
typedef struct {
    uint64_t session, sequence;
    uint32_t cluster, hw_bit, allowed, observed;
    uint32_t floor_hz, ceiling_hz, current_hz, checked;
    uint32_t change_us, change_nj, margin_us, urgent;
    uint32_t cycles[4], deadline_us[4];
} O80Demand;

/* Initialized to zero by the caller. Do not share across domains. */
typedef struct {
    uint64_t session, sequence;
    uint32_t cluster, hw_bit, allowed, floor_hz, ceiling_hz, current_hz;
    uint32_t candidate_hz, consecutive;
} O80VoteHistory;

typedef struct {
    uint64_t reference_score, candidate_score;
    uint32_t lower_hz, worst_finish_us, confirmed_windows;
} O80Advice;

/* Returns zero on invalid evidence. lower_hz == 0 always means abstain.
 * History is discarded on uncertainty or urgent work, never a stale vote. */
int o80_review_demand(const O80Demand *d, O80VoteHistory *history, O80Advice *advice);
#ifdef __cplusplus
}
#endif
#endif
