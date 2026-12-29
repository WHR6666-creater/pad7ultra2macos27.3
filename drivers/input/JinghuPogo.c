#include "JinghuPogo.h"

static uint32_t read_pair(const uint8_t *p) {
    return p[0] + 256u * p[1];
}

static int32_t signed_pair(const uint8_t *p) {
    const int32_t value = (int32_t)read_pair(p);
    return value < 32768 ? value : value - 65536;
}

void jh_pogo_drop(JhPogo *state) {
    const JhPogo empty = {0};
    if (state) *state = empty;
}

static int read_keys(JhPogo *s, const uint8_t *packet) {
    uint32_t i, j;
    if (packet[2]) return 0;
    s->modifiers = packet[1];
    for (i = 0; i < 6; ++i) {
        const uint32_t usage = packet[i + 3];
        if (usage && (usage < 4 || usage >= 0xe0)) return 0;
        for (j = 0; j < i; ++j)
            if (usage && usage == s->keys[j]) return 0;
        s->keys[i] = usage;
    }
    return 1;
}

static int read_pad(JhPogo *s, const uint8_t *p) {
    uint32_t i, j;
    if (p[26] > 3 || p[1] > 3) return 0;
    s->pad_buttons = p[1];
    s->contacts = 0;
    for (i = 0; i < 3; ++i) {
        const uint8_t *slot = p + 2 + i * 8;
        JhPadContact finger;
        if ((slot[0] & 5u) != 5u) continue;
        finger.id = slot[1];
        finger.pressure = read_pair(slot + 2);
        finger.x = read_pair(slot + 4);
        finger.y = read_pair(slot + 6);
        if (finger.x > 3683 || finger.y > 2175) return 0;
        for (j = 0; j < s->contacts; ++j)
            if (finger.id == s->fingers[j].id) return 0;
        s->fingers[s->contacts++] = finger;
    }
    for (i = s->contacts; i < 3; ++i) {
        const JhPadContact clear = {0};
        s->fingers[i] = clear;
    }
    return s->contacts <= p[26];
}

JhPogoStatus jh_pogo_frame(JhPogo *state, uint32_t open, const uint8_t *frame, uint32_t size) {
    static const uint8_t report[] = {2, 5, 6, 25, 34, 35};
    static const uint8_t length[] = {8, 9, 5, 27, 16, 32};
    uint32_t i = 3, seen = 0, muted = 0;
    JhPogo next;
    if (!state) return JH_POGO_MALFORMED;
    if (open != 1) {
        jh_pogo_drop(state);
        return JH_POGO_INACTIVE;
    }
    if (!frame || size != 68 || (frame[0] & 127u) != 87u ||
        (frame[2] != 0x39 && frame[2] != 0x4a && frame[2] != 0x5b && frame[2] != 0x6c))
        goto error;
    next = *state;
    next.dx = next.dy = next.wheel = 0;
    while (i < size && frame[i]) {
        const uint8_t *p = frame + i;
        uint32_t kind = 0;
        while (kind < 6 && report[kind] != p[0]) ++kind;
        if (kind == 6 || size - i < length[kind]) goto error;
        i += length[kind];
        if (kind >= 4) {
            if (p[2] != 0x38 || p[3] != 0x80) goto error;
            if (p[4] == 0xa2) {
                if ((seen & 16u) || p[5] != 4) goto error;
                seen |= 16u;
                next.linked = (p[9] & 0x43u) == 3u;
                if (!next.linked) muted = 1;
            } else if (p[4] == 0xa4) {
                if ((seen & 32u) || p[5] != 3 || p[8] > 1) goto error;
                seen |= 32u;
                next.covered = p[8];
                if (next.covered) muted = 1;
            } else goto error;
            continue;
        }
        if (seen & (1u << kind)) goto error;
        seen |= 1u << kind;
        if (!next.linked || next.covered) muted = 1;
        switch (kind) {
        case 0:
            if (p[1] > 31) goto error;
            next.mouse_buttons = p[1];
            next.dx = signed_pair(p + 2);
            next.dy = signed_pair(p + 4);
            next.wheel = signed_pair(p + 6);
            break;
        case 1:
            if (!read_keys(&next, p)) goto error;
            break;
        case 2:
            next.consumer[0] = read_pair(p + 1);
            next.consumer[1] = read_pair(p + 3);
            if (next.consumer[0] && next.consumer[0] == next.consumer[1]) goto error;
            break;
        default:
            if (!read_pad(&next, p)) goto error;
        }
    }
    while (i < size)
        if (frame[i++] != 0) goto error;
    if (!seen) goto error;
    if (muted || !next.linked || next.covered) {
        jh_pogo_drop(state);
        state->covered = next.covered;
        return JH_POGO_INACTIVE;
    }
    *state = next;
    return JH_POGO_OK;
error:
    jh_pogo_drop(state);
    return JH_POGO_MALFORMED;
}
