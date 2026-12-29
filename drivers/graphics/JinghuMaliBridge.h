/* Project-owned host model. These fields are logical events, never wire messages. */
#ifndef JINGHU_MALI_BRIDGE_H
#define JINGHU_MALI_BRIDGE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define JHMB_MAX_BUFFERS 8u
#define JHMB_MAX_STEPS 1024u

/* Private event kinds. Only selector and the two length fields refer to the public ABI. */
enum JhMbOp {
    JHMB_QUERY = 1, JHMB_GROUP, JHMB_HEAP, JHMB_IMPORT, JHMB_MAP, JHMB_SYNC,
    JHMB_BEGIN, JHMB_SUBMIT, JHMB_RESULT, JHMB_WAIT, JHMB_END, JHMB_REQUEST,
    JHMB_DISPLAY_ACK, JHMB_DROP, JHMB_UNMAP, JHMB_FREE, JHMB_HEAP_CLOSE, JHMB_GROUP_CLOSE,
    JHMB_WRITTEN, JHMB_DIRTY, JHMB_PRESENT
};

enum JhMbResult {
    JHMB_OK = 0, JHMB_INVALID, JHMB_UNSUPPORTED, JHMB_LAYOUT, JHMB_ORDER,
    JHMB_RESOURCE, JHMB_RANGE, JHMB_ALIASES, JHMB_COMMAND, JHMB_FENCE,
    JHMB_COHERENCY, JHMB_INCOMPLETE
};

enum JhMbStage {
    JHMB_NEW = 0, JHMB_QUERIED, JHMB_GROUP_OPEN, JHMB_IDLE, JHMB_WRITING,
    JHMB_PENDING, JHMB_TIMED_OUT, JHMB_RENDERED, JHMB_FAILED,
    JHMB_RETIRED, JHMB_PRESENT_SENT, JHMB_ABORTED, JHMB_HEAP_CLOSED, JHMB_CLOSED
};

/* RESULT and WAIT outcomes are local test tags. END uses the public status values 4/5. */
enum JhMbOutcome { JHMB_DONE = 1, JHMB_TIMEOUT, JHMB_FAULT };

typedef struct {
    uint32_t op, selector, input_bytes, output_bytes;
    uint32_t resource, aliases, count, queue, flags, status, reserved, abi;
    uint64_t command, fence, offset, length;
} JhMbEvent;

typedef struct {
    uint32_t stage, mapped, prepared, synced_back, active, queue, requested;
    uint32_t submits, completed_queues, successful_ends, failed_ends;
    uint32_t presentation_requests, present_calls, synthetic_acks, discarded, timeouts, steps;
    uint64_t last_command, intent_command, pending_fence, last_fence[2], sizes[JHMB_MAX_BUFFERS];
} JhMbState;

/* Only classify lengths and aggregate resource roles. A match never performs a sync. */
enum JhMbVariant { JHMB_STANDARD = 1, JHMB_PERF_V26B = 2 };
int jhmb_alias_contract(uint32_t variant, uint32_t selector, uint32_t count, uint32_t metadata_bytes,
                        uint32_t writable_offscreen, uint32_t read_only, uint32_t writable_scanout);

/* Start from all-zero state. A rejected event must not mutate state. */
int jhmb_step(JhMbState *state, const JhMbEvent *event);
int jhmb_finish(const JhMbState *state);

#ifdef __cplusplus
}
#endif
#endif
