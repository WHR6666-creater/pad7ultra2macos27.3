#include "JinghuHid.h"

static uint32_t normalized(uint32_t position, uint32_t extent) {
    return (uint32_t)(((uint64_t)position * 65535u + (extent - 1u) / 2u) / (extent - 1u));
}

int jh_hid_encode(const JhBatch *batch, JhDigitizerReport *report) {
    JhDigitizerReport result = {0};
    uint32_t seen = 0, i;
    if (!report) return 0;
    *report = result;
    if (!batch || !batch->sequence || batch->count > JH_MAX_ID ||
        batch->active > JH_CONTACTS || batch->active > batch->count ||
        batch->count - batch->active > JH_CONTACTS ||
        !((batch->width == JH_WIDTH && batch->height == JH_HEIGHT) ||
          (batch->width == JH_HEIGHT && batch->height == JH_WIDTH))) return 0;
    result.sequence = batch->sequence;
    result.count = batch->count;
    for (i = 0; i < batch->count; ++i) {
        const JhEvent *e = &batch->events[i];
        JhDigitizerPoint *d = &result.points[i];
        if (!e->contact.id || e->contact.id > JH_MAX_ID ||
            (seen & (1u << e->contact.id)) || e->phase > JH_HOLD ||
            e->contact.x >= batch->width || e->contact.y >= batch->height) return 0;
        seen |= 1u << e->contact.id;
        d->contact_id = e->contact.id;
        d->phase = e->phase;
        d->touching = e->phase != JH_UP;
        result.active += d->touching;
        d->x_absolute = normalized(e->contact.x, batch->width);
        d->y_absolute = normalized(e->contact.y, batch->height);
    }
    if (result.active != batch->active) return 0;
    *report = result;
    return 1;
}
