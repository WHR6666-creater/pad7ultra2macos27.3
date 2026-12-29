/* Host-only harness. The only inputs are logical metadata events from project-owned tests. */
#include "../../drivers/graphics/JinghuMaliBridge.h"

static int changed(const JhMbState *a, const JhMbState *b)
{
    /* Compare defined fields only. Padding is not part of observable state. */
    if (a->stage != b->stage) return 1;
    if (a->mapped != b->mapped) return 1;
    if (a->prepared != b->prepared) return 1;
    if (a->synced_back != b->synced_back) return 1;
    if (a->active != b->active) return 1;
    if (a->queue != b->queue) return 1;
    if (a->requested != b->requested) return 1;
    if (a->submits != b->submits) return 1;
    if (a->completed_queues != b->completed_queues) return 1;
    if (a->successful_ends != b->successful_ends) return 1;
    if (a->failed_ends != b->failed_ends) return 1;
    if (a->presentation_requests != b->presentation_requests) return 1;
    if (a->present_calls != b->present_calls) return 1;
    if (a->synthetic_acks != b->synthetic_acks) return 1;
    if (a->discarded != b->discarded) return 1;
    if (a->timeouts != b->timeouts) return 1;
    if (a->steps != b->steps) return 1;
    if (a->last_command != b->last_command) return 1;
    if (a->intent_command != b->intent_command) return 1;
    if (a->pending_fence != b->pending_fence) return 1;
    if (a->last_fence[0] != b->last_fence[0]) return 1;
    if (a->last_fence[1] != b->last_fence[1]) return 1;
    for (uint32_t j = 0u; j < JHMB_MAX_BUFFERS; ++j)
        if (a->sizes[j] != b->sizes[j]) return 1;
    return 0;
}

/* Fixed host result order, independent of struct padding. */
uint32_t jhmb_event_size(void)
{
    return (uint32_t)sizeof(JhMbEvent);
}

int jhmb_replay(const JhMbEvent *events, uint32_t count, uint32_t *metrics, uint32_t slots)
{
    JhMbState state = {0};
    uint32_t i;
    int rc = JHMB_OK;
    if (!events || !metrics || slots != 11u || count > JHMB_MAX_STEPS) return JHMB_INVALID;
    for (i = 0; i < count; ++i) {
        const JhMbState previous = state;
        rc = jhmb_step(&state, &events[i]);
        if (rc != JHMB_OK) {
            if (changed(&previous, &state)) return -1;
            break;
        }
    }
    if (rc == JHMB_OK) rc = jhmb_finish(&state);
    metrics[0] = state.steps;
    metrics[1] = state.submits;
    metrics[2] = state.completed_queues;
    metrics[3] = state.successful_ends;
    metrics[4] = state.failed_ends;
    metrics[5] = state.presentation_requests;
    metrics[6] = state.present_calls;
    metrics[7] = state.synthetic_acks;
    metrics[8] = state.discarded;
    metrics[9] = state.timeouts;
    metrics[10] = state.stage == JHMB_CLOSED ? 1u : 0u;
    return rc;
}
