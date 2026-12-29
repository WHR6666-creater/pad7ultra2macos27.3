#include "JinghuDigitizer.h"

/* HID short items. Two independent application collections. Axis and pressure
   ranges are logical only. Scan Time uses SI seconds with exponent -4. */
#define DG_MAX16 0x27,0xff,0xff,0,0
#define DG_SCAN 0x09,0x56,DG_MAX16,0x75,16,0x55,0x0c,0x66,1,0x10,0x81,2,0x55,0,0x65,0
#define DG_PREFIX(app,id,max) 0x05,0x0d,0x09,app,0xa1,1,0x85,id,0x15,0,0x95,1, \
    0x09,0x54,0x25,max,0x75,8,0x81,2,DG_SCAN
#define DG_TIP 0x05,0x0d,0x09,0x22,0xa1,2,0x09,0x42,0x25,1,0x75,1,0x81,2
#define DG_FEATURE(id,max) 0x05,0x0d,0x85,id,0x09,0x55,0x25,max,0x75,8,0xb1,2,0xc0
#define DG_SCREEN_SLOT DG_TIP,0x09,0x51,0x25,20,0x75,5,0x81,2,0x25,1,0x75,2,0x81,3, \
    0x05,1,DG_MAX16,0x75,16,0x09,0x30,0x81,2,0x09,0x31,0x81,2,0xc0
#define DG_PAD_SLOT DG_TIP,0x75,7,0x81,3,0x09,0x51,0x26,255,0,0x75,8,0x81,2, \
    0x05,1,0x75,12,0x09,0x30,0x26,0x63,0x0e,0x81,2,0x09,0x31,0x26,0x7f,8,0x81,2, \
    0x05,0x0d,0x09,0x30,DG_MAX16,0x75,16,0x81,2,0xc0

static const uint8_t screen_description[] = {
    DG_PREFIX(4,1,10),
    DG_SCREEN_SLOT, DG_SCREEN_SLOT, DG_SCREEN_SLOT, DG_SCREEN_SLOT, DG_SCREEN_SLOT,
    DG_FEATURE(2,10)
};
static const uint8_t pad_description[] = {
    DG_PREFIX(5,3,3),
    0x05,9,0x09,1,0x25,1,0x75,1,0x81,2,0x09,2,0x81,2,0x75,6,0x81,3,
    DG_PAD_SLOT, DG_PAD_SLOT, DG_PAD_SLOT,
    DG_FEATURE(4,3)
};

static uint32_t bounded_copy(const uint8_t *src, uint32_t n, uint8_t *out, uint32_t size) {
    uint32_t i;
    if (!out) return size ? 0u : n;
    if (size < n) return 0;
    for (i = 0; i < n; ++i) out[i] = src[i];
    return n;
}

uint32_t jh_digitizer_descriptor(uint32_t kind, uint8_t *out, uint32_t capacity) {
    if (kind == JH_DIG_SCREEN)
        return bounded_copy(screen_description, (uint32_t)sizeof(screen_description), out, capacity);
    if (kind == JH_DIG_PAD)
        return bounded_copy(pad_description, (uint32_t)sizeof(pad_description), out, capacity);
    return 0;
}

uint32_t jh_digitizer_feature(uint32_t kind, uint8_t *out, uint32_t capacity) {
    static const uint8_t screen[] = {2,10};
    static const uint8_t pad[] = {4,3};
    if (kind == JH_DIG_SCREEN) return bounded_copy(screen, 2, out, capacity);
    if (kind == JH_DIG_PAD) return bounded_copy(pad, 2, out, capacity);
    return 0;
}

static uint32_t limit(uint32_t kind) {
    return kind == JH_DIG_SCREEN ? 10u : (kind == JH_DIG_PAD ? 3u : 0u);
}

static int valid_point(uint32_t kind, const JhDigitizerContact *p) {
    if (p->touching > 1u) return 0;
    if (kind == JH_DIG_SCREEN)
        return p->id >= 1u && p->id <= JH_MAX_ID && p->x <= 65535u &&
               p->y <= 65535u && !p->pressure;
    return p->id <= 255u && p->x <= 3683u && p->y <= 2175u &&
           p->pressure <= 65535u && (p->touching || !p->pressure);
}

static const JhDigitizerContact *lookup(const JhDigitizerContact *points,
                                       uint32_t count, uint32_t id) {
    uint32_t i;
    for (i = 0; i < count; ++i)
        if (points[i].id == id) return &points[i];
    return 0;
}

static int valid_state(const JhDigitizerState *s, uint32_t kind, uint64_t seq, uint32_t tick) {
    uint32_t i;
    if (!s || seq <= s->sequence || tick > 65535u || s->count > limit(kind) ||
        s->buttons > (kind == JH_DIG_PAD ? 3u : 0u)) return 0;
    if (!s->sequence) return !s->kind && !s->count && !s->buttons;
    if (s->kind != kind) return 0;
    for (i = 0; i < s->count; ++i) {
        const JhDigitizerContact *p = &s->active[i];
        if (!valid_point(kind,p) || !p->touching || (i && p[-1].id >= p->id)) return 0;
    }
    return 1;
}

static int insert(JhDigitizerState *s, JhDigitizerContact p) {
    uint32_t pos = s->count;
    if (pos >= limit(s->kind) || !valid_point(s->kind,&p) || !p.touching ||
        lookup(s->active,pos,p.id)) return 0;
    while (pos && s->active[pos - 1u].id > p.id) {
        s->active[pos] = s->active[pos - 1u];
        --pos;
    }
    s->active[pos] = p;
    ++s->count;
    return 1;
}

static void write16(uint8_t *dst, uint32_t value) {
    dst[0] = (uint8_t)value;
    dst[1] = (uint8_t)(value >> 8);
}

static void store_point(uint32_t kind, uint8_t *dst, const JhDigitizerContact *p) {
    if (kind == JH_DIG_SCREEN) {
        dst[0] = (uint8_t)(p->touching | (p->id << 1));
        write16(dst + 1,p->x);
        write16(dst + 3,p->y);
    } else {
        dst[0] = (uint8_t)p->touching;
        dst[1] = (uint8_t)p->id;
        dst[2] = (uint8_t)p->x;
        dst[3] = (uint8_t)((p->x >> 8) | (p->y << 4));
        dst[4] = (uint8_t)(p->y >> 4);
        write16(dst + 5,p->pressure);
    }
}

static int append_group(const JhDigitizerState *next, uint32_t tick,
                        const JhDigitizerContact *points, uint32_t count,
                        JhDigitizerPackets *out) {
    const int pad = next->kind == JH_DIG_PAD;
    const uint32_t slots = pad ? 3u : 5u;
    uint32_t pos = 0;
    if (count > limit(next->kind)) return 0;
    do {
        uint32_t i;
        uint8_t *b;
        if (out->count >= JH_DIG_PACKETS) return 0;
        b = out->data[out->count];
        out->length[out->count++] = pad ? 26u : 29u;
        b[0] = (uint8_t)(pad ? 3u : 1u);
        b[1] = (uint8_t)(pos ? 0u : count);
        write16(b + 2,tick);
        if (pad) b[4] = (uint8_t)next->buttons;
        for (i = 0; i < slots && pos < count; ++i) {
            store_point(next->kind,b + (pad ? 5u + 7u*i : 4u + 5u*i),&points[pos]);
            ++pos;
        }
    } while (pos < count);
    return 1;
}

/* Turnover can contain ten UP plus ten new DOWN records. Never advertise
   twenty simultaneous contacts. First retire old IDs and retain survivors,
   then expose the complete new set. Do not invent a second scan timestamp. */
static uint32_t finish(JhDigitizerState *s, const JhDigitizerState *next,
                       uint32_t tick, JhDigitizerPackets *out) {
    JhDigitizerPackets packed = {0};
    JhDigitizerContact group[JH_CONTACTS] = {{0}};
    uint32_t i, n = 0;
    int split;
    for (i = 0; i < s->count; ++i) {
        const JhDigitizerContact *old = &s->active[i];
        if (!lookup(next->active,next->count,old->id)) {
            group[n] = *old;
            group[n].touching = 0;
            group[n].pressure = 0;
            ++n;
        }
    }
    split = n + next->count > limit(next->kind);
    for (i = 0; i < next->count; ++i) {
        if (!split || lookup(s->active,s->count,next->active[i].id)) {
            if (n >= limit(next->kind)) return 0;
            group[n++] = next->active[i];
        }
    }
    if (!append_group(next,tick,group,n,&packed)) return 0;
    if (split && !append_group(next,tick,next->active,next->count,&packed)) return 0;
    *out = packed;
    *s = *next;
    return 1;
}

uint32_t jh_digitizer_touch(JhDigitizerState *state, const JhDigitizerReport *logical,
                            uint32_t scan_tick, JhDigitizerPackets *out) {
    const JhDigitizerPackets empty = {0};
    JhDigitizerState next = {0};
    uint32_t i, seen = 0, old_seen = 0;
    if (!out) return 0;
    *out = empty;
    if (!logical || !valid_state(state,JH_DIG_SCREEN,logical->sequence,scan_tick) ||
        logical->count > JH_MAX_ID || logical->active > JH_CONTACTS) return 0;
    next.kind = JH_DIG_SCREEN;
    next.sequence = logical->sequence;
    for (i = 0; i < logical->count; ++i) {
        const JhDigitizerPoint *v = &logical->points[i];
        const JhDigitizerContact *old;
        JhDigitizerContact p = {v->contact_id,v->touching,v->x_absolute,v->y_absolute,0};
        if (!valid_point(next.kind,&p) || v->phase > JH_HOLD ||
            (seen & (1u << p.id)) || p.touching != (uint32_t)(v->phase != JH_UP)) return 0;
        seen |= 1u << p.id;
        old = lookup(state->active,state->count,p.id);
        if (old) {
            const int moved = p.x != old->x || p.y != old->y;
            if (v->phase == JH_DOWN || moved != (v->phase == JH_MOVE)) return 0;
            ++old_seen;
        } else if (v->phase != JH_DOWN) return 0;
        if (p.touching && !insert(&next,p)) return 0;
    }
    if (old_seen != state->count || next.count != logical->active) return 0;
    return finish(state,&next,scan_tick,out);
}

uint32_t jh_digitizer_pad(JhDigitizerState *state, const JhPogo *logical,
                          uint64_t sequence, uint32_t scan_tick, JhDigitizerPackets *out) {
    const JhDigitizerPackets empty = {0};
    JhDigitizerState next = {0};
    uint32_t i;
    if (!out) return 0;
    *out = empty;
    if (!logical || !valid_state(state,JH_DIG_PAD,sequence,scan_tick) ||
        logical->linked > 1u || logical->covered > 1u || logical->contacts > 3u ||
        logical->pad_buttons > 3u || ((!logical->linked || logical->covered) &&
        (logical->pad_buttons || logical->contacts))) return 0;
    next.kind = JH_DIG_PAD;
    next.sequence = sequence;
    next.buttons = logical->pad_buttons;
    for (i = 0; i < logical->contacts; ++i) {
        const JhPadContact *f = &logical->fingers[i];
        JhDigitizerContact p = {f->id,1,f->x,f->y,f->pressure};
        if (!insert(&next,p)) return 0;
    }
    return finish(state,&next,scan_tick,out);
}

static uint32_t read16(const uint8_t *b) {
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8);
}

static int load_point(uint32_t kind, const uint8_t *b, JhDigitizerContact *p) {
    p->touching = b[0] & 1u;
    if (kind == JH_DIG_SCREEN) {
        if (b[0] & 0xc0u) return 0;
        p->id = (uint32_t)b[0] >> 1;
        p->x = read16(b + 1);
        p->y = read16(b + 3);
        p->pressure = 0;
    } else {
        if (b[0] & 0xfeu) return 0;
        p->id = b[1];
        p->x = read16(b + 2) & 4095u;
        p->y = read16(b + 3) >> 4;
        p->pressure = read16(b + 5);
    }
    return valid_point(kind,p);
}

/* Validate the canonical order: released IDs first, then active IDs. Both
   runs are strictly increasing. This also rejects swapped continuations. */
static int load_group(uint32_t kind, const JhDigitizerPackets *in, uint32_t *cursor,
                      JhDigitizerScan *frame) {
    const int pad = kind == JH_DIG_PAD;
    const uint32_t slots = pad ? 3u : 5u, size = pad ? 7u : 5u;
    uint32_t used = 0;
    do {
        const uint8_t *b;
        uint32_t i, index = *cursor;
        if (index >= in->count || in->length[index] != (pad ? 26u : 29u)) return 0;
        b = in->data[index];
        if (b[0] != (pad ? 3u : 1u)) return 0;
        if (!used) {
            if (b[1] > limit(kind)) return 0;
            frame->count = b[1];
            frame->scan_tick = read16(b + 2);
            frame->buttons = pad ? b[4] : 0u;
            if (frame->buttons > 3u) return 0;
        } else if (b[1] || read16(b + 2) != frame->scan_tick ||
                   (pad && b[4] != frame->buttons)) return 0;
        for (i = 0; i < slots; ++i) {
            const uint8_t *src = b + (pad ? 5u : 4u) + size*i;
            if (used < frame->count) {
                JhDigitizerContact *p = &frame->points[used];
                if (!load_point(kind,src,p) || lookup(frame->points,used,p->id)) return 0;
                if (used) {
                    const JhDigitizerContact *prior = &frame->points[used - 1u];
                    if (prior->touching > p->touching ||
                        (prior->touching == p->touching && prior->id >= p->id)) return 0;
                }
                frame->active += p->touching;
                ++used;
            } else {
                uint32_t j;
                for (j = 0; j < size; ++j) if (src[j]) return 0;
            }
        }
        *cursor = index + 1u;
    } while (used < frame->count);
    frame->groups = 1;
    return 1;
}

uint32_t jh_digitizer_decode(uint32_t kind, const JhDigitizerPackets *input,
                             JhDigitizerScan *out) {
    JhDigitizerScan result = {0};
    uint32_t cursor = 0;
    if (!out) return 0;
    *out = result;
    if (!input || !limit(kind) || !input->count || input->count > JH_DIG_PACKETS ||
        !load_group(kind,input,&cursor,&result)) return 0;
    if (cursor < input->count) {
        JhDigitizerScan second = {0};
        const uint32_t released = result.count - result.active;
        uint32_t i;
        if (!load_group(kind,input,&cursor,&second) || cursor != input->count ||
            result.scan_tick != second.scan_tick || result.buttons != second.buttons ||
            second.active != second.count || released + second.count <= limit(kind) ||
            released + second.count > JH_MAX_ID) return 0;
        for (i = 0; i < result.count; ++i) {
            const JhDigitizerContact *p = &result.points[i];
            const JhDigitizerContact *match = lookup(second.points,second.count,p->id);
            if (p->touching) {
                if (!match || p->x != match->x || p->y != match->y ||
                    p->pressure != match->pressure) return 0;
            } else if (match) return 0;
        }
        for (i = 0; i < second.count; ++i) result.points[released + i] = second.points[i];
        result.count = released + second.count;
        result.active = second.count;
        result.groups = 2;
    }
    *out = result;
    return 1;
}
