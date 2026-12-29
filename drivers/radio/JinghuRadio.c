#include "JinghuRadio.h"
#include <stddef.h>

uint32_t jh_radio_uart_issues(uint32_t stream, const JhRadioUart *u)
{
    uint32_t flags = 0u;
    if (u == NULL) return 15u;
    if (!stream || u->host_stream != stream || u->peer_stream != stream)
        flags |= JH_U_CORRELATION;
    if (u->host_runtime != 1u || u->peer_runtime != 1u) flags |= JH_U_STAGE;
    if (u->host_baud != u->peer_baud ||
        (u->host_baud != 3000000u && u->host_baud != 4000000u &&
         u->host_baud != 12000000u)) flags |= JH_U_BAUD;
    if (u->host_flow != 1u || u->peer_flow != 1u) flags |= JH_U_FLOW;
    return flags;
}

static int ranges_valid(const JhRadioRange *r)
{
    uint32_t i, j;
    const uint64_t bus_limit = 4294967296ULL;
    for (i = 0u; i < 3u; ++i) {
        const JhRadioRange *p = &r[i];
        if (p->bank > 1u || p->wifi_owner != 1u || p->exclusive != 1u ||
            p->size == 0u || p->size > UINT64_MAX - p->pa ||
            p->bus >= bus_limit || p->size > bus_limit - p->bus) return 0;
        for (j = 0u; j < i; ++j) {
            const JhRadioRange *q = &r[j];
            if ((p->pa < q->pa + q->size && q->pa < p->pa + p->size) ||
                (p->bus < q->bus + q->size && q->bus < p->bus + p->size)) return 0;
        }
    }
    return 1;
}

int jh_radio_init(const JhRadioConfig *config, JhRadioState *out)
{
    JhRadioState fresh = {0};
    if (out == NULL) return JH_R_ARGUMENT;
    *out = fresh;
    if (config == NULL || !config->stream || config->proofs > 511u ||
        !ranges_valid(config->ranges)) return JH_R_CONFIG;
    fresh.stream = config->stream;
    fresh.capacity = config->ranges[1].size;
    fresh.proofs = config->proofs;
    fresh.uart_issues = jh_radio_uart_issues(config->stream, &config->uart);
    if (fresh.uart_issues) fresh.proofs &= ~(uint32_t)JH_UART;
    *out = fresh;
    return JH_R_OK;
}

static uint32_t little32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8u) |
           ((uint32_t)p[2] << 16u) | ((uint32_t)p[3] << 24u);
}

static uint64_t little64(const uint8_t *p)
{
    return (uint64_t)little32(p) | ((uint64_t)little32(p + 4) << 32u);
}

static int canonical(const JhRadioEvent *e)
{
    uint32_t op = e->op;
    int has_client = (op <= JH_R_ARM || op == JH_R_WAKE || op >= JH_R_HID_ATTACH);
    int has_ticket = (op != JH_R_START && op != JH_R_QUIESCE && op != JH_R_FAULT);
    int has_session = (op == JH_R_HID_REPORT || op == JH_R_HID_DETACH);
    if (!e->stream || !e->position || op < JH_R_START || op > JH_R_HID_DETACH) return 0;
    if (has_client ? (e->client != JH_R_WIFI && e->client != JH_R_BT) : e->client != 0u) return 0;
    if (has_ticket != (e->ticket != 0u)) return 0;
    if (op != JH_R_SUBMIT && has_session != (e->value != 0u)) return 0;
    if (op >= JH_R_HID_ATTACH) {
        if (e->client != JH_R_BT || (e->flags != JH_R_KEYBOARD && e->flags != JH_R_MOUSE))
            return 0;
        if (op == JH_R_HID_REPORT)
            return e->used == (e->flags == JH_R_KEYBOARD ? 8u : 4u);
        return e->used == 0u;
    }
    if (e->used) return 0;
    if (op == JH_R_SUBMIT || op == JH_R_COMPLETE) return e->flags <= 1u;
    if (op == JH_R_SLEEP || op == JH_R_RESUME) return e->flags <= 3u;
    return !e->flags;
}

int jh_radio_decode(const uint8_t *record, uint32_t size, JhRadioEvent *out)
{
    JhRadioEvent e = {0};
    uint32_t i;
    if (out == NULL) return JH_R_ARGUMENT;
    *out = e;
    if (record == NULL || size != JH_R_BYTES || record[0] != 0x4au ||
        record[1] != 0x48u || record[2] != 0x52u || record[3] != 0x31u)
        return JH_R_RECORD;
    e.op = record[4];
    e.client = record[5];
    e.flags = record[6];
    e.used = record[7];
    e.stream = little32(record + 8);
    e.position = little32(record + 12);
    e.ticket = little64(record + 16);
    e.value = little64(record + 24);
    if (!canonical(&e)) return JH_R_FIELDS;
    for (i = 0u; i < 8u; ++i) {
        if (i >= e.used && record[32u+i]) return JH_R_FIELDS;
        e.data[i] = record[32u+i];
    }
    *out = e;
    return JH_R_OK;
}

static void release_all(JhRadioState *s)
{
    s->keyboard = s->mouse = 0u;
    s->keys = s->modifiers = s->buttons = 0u;
}

static int32_t signed_byte(uint8_t b)
{
    return b < 128u ? (int32_t)b : (int32_t)b - 256;
}

static int hid_event(JhRadioState *s, const JhRadioEvent *e, JhRadioReceipt *out)
{
    int keyboard = e->flags == JH_R_KEYBOARD;
    uint64_t *session = keyboard ? &s->keyboard : &s->mouse;
    if (s->phase != JH_RADIO_ACTIVE || s->pending) return JH_R_TRANSITION;
    if (s->bt != e->ticket) return JH_R_STALE;
    if (e->op == JH_R_HID_ATTACH) {
        if (*session) return JH_R_HID_DUPLICATE;
        if (s->hid_serial == UINT64_MAX) return JH_R_EXHAUSTED;
        *session = ++s->hid_serial;
        out->ticket = *session;
        return JH_R_OK;
    }
    if (e->value != *session) return JH_R_HID_STALE;
    if (e->op == JH_R_HID_DETACH) {
        *session = 0u;
        if (keyboard) s->keys = s->modifiers = 0u;
        else s->buttons = 0u;
        return JH_R_OK;
    }
    if (keyboard) {
        uint32_t i, keys = 0u;
        if (e->data[1]) return JH_R_HID_PACKET;
        for (i = 2u; i < 8u; ++i) {
            uint32_t code = e->data[i], bit;
            if (!code) continue;
            /* Only anonymous function-key test usages are accepted. */
            if (code < 0x3au || code > 0x45u) return JH_R_HID_PACKET;
            bit = 1u << (code - 0x3au);
            if (keys & bit) return JH_R_HID_PACKET;
            keys |= bit;
        }
        s->keys = keys;
        s->modifiers = e->data[0];
    } else {
        if (e->data[0] > 31u) return JH_R_HID_PACKET;
        s->buttons = e->data[0];
        out->dx = signed_byte(e->data[1]);
        out->dy = signed_byte(e->data[2]);
        out->wheel = signed_byte(e->data[3]);
    }
    return JH_R_OK;
}

static int issue(JhRadioState *s, uint64_t *value, JhRadioReceipt *out)
{
    if (s->serial == UINT64_MAX) return JH_R_EXHAUSTED;
    *value = ++s->serial;
    out->ticket = *value;
    return JH_R_OK;
}

static int transition(JhRadioState *s, const JhRadioEvent *e, JhRadioReceipt *out)
{
    const uint32_t client = e->client, op = e->op;
    const uint64_t t = e->ticket;
    uint64_t *owner = client == JH_R_WIFI ? &s->wifi : &s->bt;
    uint32_t mask;
    if (s->phase == JH_RADIO_QUARANTINED) return JH_R_LATCHED;
    if (op == JH_R_FAULT || op == JH_R_TIMEOUT) {
        if (op == JH_R_TIMEOUT && t != s->dma && t != s->cycle &&
            !(s->pending == JH_R_WIFI && t == s->wifi) &&
            !(s->pending == JH_R_BT && t == s->bt)) return JH_R_STALE;
        s->phase = JH_RADIO_QUARANTINED;
        release_all(s);
        return JH_R_OK;
    }
    if (op >= JH_R_HID_ATTACH) return hid_event(s, e, out);
    if (op == JH_R_SLEEP || op == JH_R_WAKE || op == JH_R_RESUME) {
        if (t != s->cycle) return JH_R_STALE;
        if (op == JH_R_SLEEP) {
            if (s->phase != JH_RADIO_QUIESCING) return JH_R_SLEEP_RACED;
            if (e->flags != 3u) return JH_R_SLEEP_UNCONFIRMED;
            s->phase = JH_RADIO_ASLEEP;
        } else if (op == JH_R_WAKE) {
            if (!(s->armed & client) || (s->phase != JH_RADIO_QUIESCING &&
                s->phase != JH_RADIO_ASLEEP)) return JH_R_WAKE_UNARMED;
            s->phase = JH_RADIO_WAKING;
        } else {
            if (s->phase != JH_RADIO_WAKING || e->flags != 3u) return JH_R_RESUME_UNCONFIRMED;
            s->phase = JH_RADIO_ACTIVE;
            s->cycle = 0u;
            s->armed = 0u;
        }
        return JH_R_OK;
    }
    if (s->phase != JH_RADIO_OFF && s->phase != JH_RADIO_ACTIVE) return JH_R_TRANSITION;
    if (op == JH_R_READY) {
        if (s->pending != client || *owner != t) return JH_R_STALE;
        s->pending = 0u;
        return JH_R_OK;
    }
    if (s->pending) return JH_R_START_BUSY;
    if (op == JH_R_COMPLETE) {
        if (client != JH_R_WIFI || t != s->dma) return JH_R_STALE;
        if (!e->flags) return JH_R_DMA_SYNC;
        s->dma = 0u;
        return JH_R_OK;
    }
    if (s->dma) return JH_R_DMA_BUSY;
    if (op == JH_R_QUIESCE) {
        mask = (s->wifi ? 1u : 0u) | (s->bt ? 2u : 0u);
        if (!mask || mask != s->armed) return JH_R_WAKE_INCOMPLETE;
        if (!(s->proofs & JH_SLEEP_PROOF)) return JH_R_MISSING;
        s->phase = JH_RADIO_QUIESCING;
        release_all(s);
        return issue(s, &s->cycle, out);
    }
    if (op == JH_R_START) {
        if (*owner) return JH_R_DUPLICATE;
        mask = JH_RAIL | JH_CLK32K;
        if ((s->proofs & mask) != mask) return JH_R_MISSING;
        if (client == JH_R_WIFI) mask = JH_PCIE | JH_ENDPOINT | JH_DMA_PATH;
        else {
            if (!s->wifi) return JH_R_STANDALONE;
            mask = JH_UART;
        }
        if ((s->proofs & mask) != mask) return JH_R_MISSING;
        s->phase = JH_RADIO_ACTIVE;
        s->pending = client;
        return issue(s, owner, out);
    }
    if (*owner != t) return JH_R_STALE;
    if (op == JH_R_ARM) {
        mask = client == JH_R_WIFI ? JH_WAKE_WIFI : JH_WAKE_BT;
        if (!(s->proofs & mask)) return JH_R_MISSING;
        s->armed |= client;
    } else if (op == JH_R_SUBMIT) {
        if (client != JH_R_WIFI) return JH_R_DMA_CLIENT;
        if (!e->value || e->value > s->capacity) return JH_R_DMA_LENGTH;
        if (!e->flags) return JH_R_DMA_PUBLISH;
        return issue(s, &s->dma, out);
    } else if (op == JH_R_RESET) {
        if (s->wifi && s->bt) return JH_R_PEER_RESET;
        s->armed = 0u;
        s->pending = client;
        return issue(s, owner, out);
    } else if (op == JH_R_STOP) {
        if (client == JH_R_WIFI && s->bt) return JH_R_PEER_POWER;
        if (client == JH_R_BT) release_all(s);
        *owner = 0u;
        s->armed &= ~client;
        if (!s->wifi && !s->bt) s->phase = JH_RADIO_OFF;
    } else return JH_R_FIELDS;
    return JH_R_OK;
}

int jh_radio_step(JhRadioState *state, const uint8_t *record, uint32_t size,
                  JhRadioReceipt *receipt)
{
    JhRadioState next;
    JhRadioReceipt delta = {0};
    JhRadioEvent e;
    int rc;
    if (receipt == NULL) return JH_R_ARGUMENT;
    *receipt = delta;
    if (state == NULL || !state->stream || !state->capacity) return JH_R_ARGUMENT;
    rc = jh_radio_decode(record, size, &e);
    if (rc != JH_R_OK) return rc;
    if (e.stream != state->stream || state->position == UINT32_MAX ||
        e.position != state->position + 1u) return JH_R_GENERATION;
    next = *state;
    rc = transition(&next, &e, &delta);
    if (rc != JH_R_OK) return rc;
    next.position = e.position;
    delta.keys_down = next.keys & ~state->keys;
    delta.keys_up = state->keys & ~next.keys;
    delta.modifiers_down = next.modifiers & ~state->modifiers;
    delta.modifiers_up = state->modifiers & ~next.modifiers;
    delta.buttons_down = next.buttons & ~state->buttons;
    delta.buttons_up = state->buttons & ~next.buttons;
    *state = next;
    *receipt = delta;
    return JH_R_OK;
}
