/* Metadata-only O80 host prototype. No device, allocation, address or command-stream APIs. */
#include "JinghuMaliBridge.h"

enum {
    RESOURCE = 1u, ALIASES = 2u, COUNT = 4u, QUEUE = 8u, FLAGS = 16u, STATUS = 32u,
    ABI = 64u, COMMAND = 128u, FENCE = 256u, OFFSET = 512u, LENGTH = 1024u
};

typedef struct { uint32_t selector, in_bytes, out_bytes, permitted; } Rule;

/* Indexed by host operation, not by selector. A zero selector marks an abstract local event. */
static const Rule rules[] = {
    {0, 0, 0, 0},
    {1, 0, 184, ABI | COUNT}, {14, 48, 32, COUNT}, {19, 16, 24, 0},
    {13, 24, 16, RESOURCE | LENGTH}, {6, 40, 8, RESOURCE},
    {22, 32, 0, RESOURCE | FLAGS | OFFSET | LENGTH},
    {23, 16, 0, COMMAND | ALIASES | COUNT}, {16, 32, 16, COMMAND | QUEUE | FLAGS},
    {0, 0, 0, COMMAND | QUEUE | STATUS | FENCE}, {17, 32, 16, COMMAND | QUEUE | STATUS | FENCE},
    {24, 16, 0, COMMAND | STATUS}, {0, 0, 0, COMMAND}, {0, 0, 0, COMMAND}, {0, 0, 0, COMMAND},
    {7, 16, 0, RESOURCE}, {3, 8, 0, RESOURCE}, {20, 8, 0, 0}, {15, 8, 0, 0},
    {25, 0, 0, 0}, {26, 0, 0, 0}, {0, 0, 0, COMMAND}
};

int jhmb_alias_contract(uint32_t variant, uint32_t selector, uint32_t count, uint32_t metadata_bytes,
                        uint32_t writable_offscreen, uint32_t read_only, uint32_t writable_scanout)
{
    uint32_t limit;
    uint32_t header;
    if (variant != JHMB_STANDARD && variant != JHMB_PERF_V26B) return JHMB_UNSUPPORTED;
    if (selector == 23u) {
        limit = JHMB_MAX_BUFFERS; /* Deliberate local limit, not a KMD maximum. */
        header = 16u;
    } else if (variant == JHMB_PERF_V26B && (selector == 25u || selector == 26u)) {
        limit = selector == 25u ? 32u : 64u;
        header = 8u;
    } else {
        return JHMB_UNSUPPORTED;
    }
    if (!count || count > limit) return JHMB_ALIASES;
    if (metadata_bytes != header + count * 8u) return JHMB_LAYOUT;
    if (writable_offscreen > count || read_only > count || writable_scanout > count ||
        writable_offscreen + read_only + writable_scanout != count) return JHMB_RESOURCE;
    /* Stricter than a transport success. Do not credit unprocessed records as synchronized. */
    if ((selector == 23u && writable_scanout != count) ||
        (selector == 25u && writable_offscreen != count) ||
        (selector == 26u && writable_scanout != 0u)) return JHMB_COHERENCY;
    return JHMB_OK;
}

static uint32_t fields(const JhMbEvent *e)
{
    uint32_t bits = 0;
    if (e->resource) bits |= RESOURCE;
    if (e->aliases) bits |= ALIASES;
    if (e->count) bits |= COUNT;
    if (e->queue) bits |= QUEUE;
    if (e->flags) bits |= FLAGS;
    if (e->status) bits |= STATUS;
    if (e->abi) bits |= ABI;
    if (e->command) bits |= COMMAND;
    if (e->fence) bits |= FENCE;
    if (e->offset) bits |= OFFSET;
    if (e->length) bits |= LENGTH;
    return bits;
}

static int shape(const JhMbEvent *e)
{
    const Rule *r;
    uint32_t required;
    if (e->op == 0u || e->op >= sizeof(rules) / sizeof(rules[0])) return JHMB_INVALID;
    if (e->op == JHMB_WRITTEN || e->op == JHMB_DIRTY || e->selector == 25u || e->selector == 26u)
        return JHMB_UNSUPPORTED;
    r = &rules[e->op];
    if (e->selector != r->selector || e->reserved || (fields(e) & ~r->permitted)) return JHMB_LAYOUT;
    required = r->in_bytes;
    if (e->op == JHMB_BEGIN) {
        uint32_t n = 0u;
        uint32_t bits = e->aliases;
        if (!bits || bits >= (1u << JHMB_MAX_BUFFERS)) return JHMB_ALIASES;
        while (bits) {
            n += bits & 1u;
            bits >>= 1u;
        }
        if (e->count != n) return JHMB_ALIASES;
        required += 8u * n;
    }
    if (e->input_bytes != required || e->output_bytes != r->out_bytes) return JHMB_LAYOUT;
    if ((r->permitted & RESOURCE) && (!e->resource || e->resource > JHMB_MAX_BUFFERS)) return JHMB_RESOURCE;
    if ((r->permitted & COMMAND) && !e->command) return JHMB_COMMAND;
    return JHMB_OK;
}

static int resource_step(JhMbState *s, const JhMbEvent *e)
{
    const uint32_t index = e->resource - 1u;
    const uint32_t bit = 1u << index;
    const uint64_t size = s->sizes[index];
    if (e->op == JHMB_SYNC) {
        uint64_t length;
        if (!size || !(s->mapped & bit)) return JHMB_RESOURCE;
        if (e->flags > 1u || e->offset >= size || e->length > size - e->offset) return JHMB_RANGE;
        length = e->length ? e->length : size - e->offset;
        /* Explicit BO sync only. Partial ranges never prove visibility for an entire scanout. */
        if (e->flags == 0u) {
            if (s->stage != JHMB_IDLE) return JHMB_ORDER;
            if (length == size) s->prepared |= bit;
        } else {
            if (s->stage != JHMB_RENDERED || !(s->active & bit)) return JHMB_ORDER;
            if (length == size) s->synced_back |= bit;
        }
        return JHMB_OK;
    }
    if (s->stage != JHMB_IDLE || s->requested) return JHMB_ORDER;
    switch (e->op) {
    case JHMB_IMPORT:
        if (size) return JHMB_RESOURCE;
        if (!e->length || e->length > 268435456u || (e->length % 4096u)) return JHMB_RANGE;
        s->sizes[index] = e->length;
        break;
    case JHMB_MAP:
        if (!size || (s->mapped & bit)) return JHMB_RESOURCE;
        s->mapped |= bit;
        break;
    case JHMB_UNMAP:
        if (!(s->mapped & bit)) return JHMB_RESOURCE;
        s->mapped &= ~bit;
        s->prepared &= ~bit;
        break;
    case JHMB_FREE:
        if (!size || (s->mapped & bit)) return JHMB_RESOURCE;
        s->sizes[index] = 0u;
        break;
    default:
        return JHMB_INVALID;
    }
    return JHMB_OK;
}

static int queue_step(JhMbState *s, const JhMbEvent *e)
{
    if (e->command != s->last_command) return JHMB_COMMAND;
    if (e->queue > 1u || e->queue != s->queue) return JHMB_ORDER;
    if (e->op == JHMB_SUBMIT) {
        if (s->stage != JHMB_WRITING || e->flags != 1u) return JHMB_ORDER;
        s->stage = JHMB_PENDING;
        ++s->submits;
        return JHMB_OK;
    }
    if (e->op == JHMB_RESULT) {
        if (s->stage != JHMB_PENDING) return JHMB_ORDER;
        if (e->fence <= s->last_fence[e->queue]) return JHMB_FENCE;
        if (e->status == JHMB_TIMEOUT) {
            s->pending_fence = e->fence;
            s->stage = JHMB_TIMED_OUT;
            ++s->timeouts;
            return JHMB_OK;
        }
    } else {
        /* Only the same timed-out submission may use GROUP_WAIT. No speculative resubmission. */
        if (s->stage != JHMB_TIMED_OUT) return JHMB_ORDER;
        if (!s->pending_fence || e->fence < s->pending_fence) return JHMB_FENCE;
    }
    if (e->status != JHMB_DONE && e->status != JHMB_FAULT) return JHMB_FENCE;
    s->last_fence[e->queue] = e->fence;
    s->pending_fence = 0u;
    if (e->status == JHMB_FAULT) {
        s->stage = JHMB_FAILED;
    } else {
        ++s->completed_queues;
        ++s->queue;
        s->stage = s->queue == 2u ? JHMB_RENDERED : JHMB_WRITING;
    }
    return JHMB_OK;
}

static void release_frame(JhMbState *s)
{
    s->prepared &= ~s->active;
    s->active = 0u;
    s->synced_back = 0u;
    s->queue = 0u;
    s->intent_command = 0u;
    s->requested = 0u;
    s->stage = JHMB_IDLE;
}

static int transition(JhMbState *s, const JhMbEvent *e)
{
    if (rules[e->op].permitted & RESOURCE) return resource_step(s, e);
    switch (e->op) {
    case JHMB_QUERY:
        if (s->stage != JHMB_NEW) return JHMB_ORDER;
        if (e->abi != 2u || e->count < 2u || e->count > 4u) return JHMB_UNSUPPORTED;
        s->stage = JHMB_QUERIED;
        break;
    case JHMB_GROUP:
        if (s->stage != JHMB_QUERIED || e->count != 2u) return JHMB_ORDER;
        s->stage = JHMB_GROUP_OPEN;
        break;
    case JHMB_HEAP:
        if (s->stage != JHMB_GROUP_OPEN) return JHMB_ORDER;
        s->stage = JHMB_IDLE;
        break;
    case JHMB_REQUEST:
        if (s->stage != JHMB_IDLE || s->requested) return JHMB_ORDER;
        if (e->command <= s->last_command) return JHMB_COMMAND;
        s->requested = 1u;
        s->intent_command = e->command;
        ++s->presentation_requests;
        break;
    case JHMB_BEGIN:
        if (s->stage != JHMB_IDLE) return JHMB_ORDER;
        if (e->command <= s->last_command || (s->requested && s->intent_command != e->command))
            return JHMB_COMMAND;
        if ((s->mapped & e->aliases) != e->aliases) return JHMB_RESOURCE;
        if ((s->prepared & e->aliases) != e->aliases) return JHMB_COHERENCY;
        s->last_command = e->command;
        s->active = e->aliases;
        s->stage = JHMB_WRITING;
        break;
    case JHMB_SUBMIT:
    case JHMB_RESULT:
    case JHMB_WAIT:
        return queue_step(s, e);
    case JHMB_END:
        if (s->last_command != e->command) return JHMB_COMMAND;
        if (e->status == 4u && s->stage == JHMB_RENDERED) {
            if (s->synced_back != s->active) return JHMB_COHERENCY;
            s->stage = JHMB_RETIRED;
            ++s->successful_ends;
        } else if (e->status == 5u && s->stage == JHMB_FAILED) {
            s->stage = JHMB_ABORTED;
            ++s->failed_ends;
        } else {
            return JHMB_ORDER;
        }
        break;
    case JHMB_PRESENT:
        if (s->stage != JHMB_RETIRED || !s->requested) return JHMB_ORDER;
        if (s->intent_command != e->command || s->last_command != e->command) return JHMB_COMMAND;
        ++s->present_calls;
        s->stage = JHMB_PRESENT_SENT;
        break;
    case JHMB_DISPLAY_ACK:
        if (s->stage != JHMB_PRESENT_SENT) return JHMB_ORDER;
        if (s->last_command != e->command) return JHMB_COMMAND;
        ++s->synthetic_acks;
        release_frame(s);
        break;
    case JHMB_DROP:
        if (s->stage != JHMB_ABORTED && s->stage != JHMB_RETIRED) return JHMB_ORDER;
        if (s->last_command != e->command) return JHMB_COMMAND;
        ++s->discarded;
        release_frame(s);
        break;
    case JHMB_HEAP_CLOSE:
        if (s->stage != JHMB_IDLE || s->requested) return JHMB_ORDER;
        for (uint32_t i = 0u; i < JHMB_MAX_BUFFERS; ++i)
            if (s->sizes[i]) return JHMB_RESOURCE;
        s->stage = JHMB_HEAP_CLOSED;
        break;
    case JHMB_GROUP_CLOSE:
        if (s->stage != JHMB_HEAP_CLOSED) return JHMB_ORDER;
        s->stage = JHMB_CLOSED;
        break;
    default:
        return JHMB_UNSUPPORTED;
    }
    return JHMB_OK;
}

int jhmb_step(JhMbState *state, const JhMbEvent *event)
{
    int rc;
    if (!state || !event || state->steps >= JHMB_MAX_STEPS) return JHMB_INVALID;
    rc = shape(event);
    if (rc != JHMB_OK) return rc;
    /* Each transition validates before mutation. The host harness checks rejected calls field by field. */
    rc = transition(state, event);
    if (rc == JHMB_OK) ++state->steps;
    return rc;
}

int jhmb_finish(const JhMbState *s)
{
    if (!s || s->stage != JHMB_CLOSED || s->requested || s->active || s->mapped ||
        s->pending_fence || s->present_calls != s->synthetic_acks ||
        s->successful_ends + s->failed_ends != s->discarded + s->synthetic_acks)
        return JHMB_INCOMPLETE;
    return JHMB_OK;
}
