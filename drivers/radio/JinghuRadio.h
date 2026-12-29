#ifndef JINGHU_RADIO_H
#define JINGHU_RADIO_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Host replay only. No MMIO, transport, hardware timing or firmware API.
 * Serialize calls on one state, initialize once for a fresh synthetic stream.
 * JHR1 is a project-owned 40-byte observation record, not a device format. */
enum JhRadioProof {
    JH_RAIL = 1, JH_CLK32K = 2, JH_PCIE = 4, JH_ENDPOINT = 8, JH_UART = 16,
    JH_DMA_PATH = 32, JH_WAKE_WIFI = 64, JH_WAKE_BT = 128, JH_SLEEP_PROOF = 256
};
enum JhRadioPhase {
    JH_RADIO_OFF, JH_RADIO_ACTIVE, JH_RADIO_QUIESCING, JH_RADIO_ASLEEP,
    JH_RADIO_WAKING, JH_RADIO_QUARANTINED
};
enum JhRadioOp {
    JH_R_START = 1, JH_R_READY, JH_R_STOP, JH_R_RESET, JH_R_SUBMIT, JH_R_COMPLETE,
    JH_R_ARM, JH_R_QUIESCE, JH_R_SLEEP, JH_R_WAKE, JH_R_RESUME, JH_R_FAULT,
    JH_R_TIMEOUT, JH_R_HID_ATTACH, JH_R_HID_REPORT, JH_R_HID_DETACH
};
enum JhRadioResult {
    JH_R_OK, JH_R_ARGUMENT, JH_R_RECORD, JH_R_FIELDS, JH_R_GENERATION,
    JH_R_LATCHED, JH_R_STALE, JH_R_SLEEP_RACED, JH_R_SLEEP_UNCONFIRMED,
    JH_R_WAKE_UNARMED, JH_R_RESUME_UNCONFIRMED, JH_R_TRANSITION, JH_R_START_BUSY,
    JH_R_DMA_SYNC, JH_R_DMA_BUSY, JH_R_WAKE_INCOMPLETE, JH_R_MISSING,
    JH_R_DUPLICATE, JH_R_STANDALONE, JH_R_DMA_CLIENT, JH_R_DMA_LENGTH,
    JH_R_DMA_PUBLISH, JH_R_PEER_RESET, JH_R_PEER_POWER,
    JH_R_HID_DUPLICATE, JH_R_HID_STALE, JH_R_HID_PACKET, JH_R_EXHAUSTED,
    JH_R_CONFIG
};
enum JhRadioIds {
    JH_R_WIFI = 1, JH_R_BT = 2, JH_R_KEYBOARD = 1, JH_R_MOUSE = 2, JH_R_BYTES = 40
};
enum JhUartIssue {
    JH_U_CORRELATION = 1, JH_U_STAGE = 2, JH_U_BAUD = 4, JH_U_FLOW = 8
};

typedef struct {
    uint64_t pa, bus, size;
    uint32_t bank, wifi_owner, exclusive;
} JhRadioRange;

typedef struct {
    uint32_t host_stream, peer_stream, host_runtime, peer_runtime;
    uint32_t host_baud, peer_baud, host_flow, peer_flow;
} JhRadioUart;

typedef struct {
    uint32_t stream, proofs;
    JhRadioRange ranges[3]; /* descriptor, payload, EMI */
    JhRadioUart uart;
} JhRadioConfig;

typedef struct {
    uint64_t capacity, serial, wifi, bt, dma, cycle;
    uint64_t hid_serial, keyboard, mouse;
    uint32_t stream, proofs, uart_issues, position, phase, pending, armed;
    uint32_t keys, modifiers, buttons;
} JhRadioState;

typedef struct {
    uint64_t ticket, value;
    uint32_t stream, position, op, client, flags, used;
    uint8_t data[8];
} JhRadioEvent;

typedef struct {
    uint64_t ticket;
    uint32_t keys_down, keys_up, modifiers_down, modifiers_up, buttons_down, buttons_up;
    int32_t dx, dy, wheel;
} JhRadioReceipt;

/* UART flags classify evidence only; no baud is selected by this API. */
uint32_t jh_radio_uart_issues(uint32_t stream, const JhRadioUart *uart);
int jh_radio_init(const JhRadioConfig *config, JhRadioState *out);
int jh_radio_decode(const uint8_t *record, uint32_t size, JhRadioEvent *out);
/* An error leaves state unchanged and clears the receipt. A fault record
 * releases logical HID state but retains all resource tickets for inspection. */
int jh_radio_step(JhRadioState *state, const uint8_t *record, uint32_t size,
                  JhRadioReceipt *receipt);

#ifdef __cplusplus
}
#endif
#endif
