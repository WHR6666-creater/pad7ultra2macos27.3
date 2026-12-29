#ifndef JINGHU_POGO_H
#define JINGHU_POGO_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Diagnostic RX68 replay subset. No bus, firmware, power, or OS event delivery. */
typedef struct {
    uint32_t id, x, y, pressure;
} JhPadContact;

typedef struct {
    uint32_t linked, covered, modifiers, keys[6], consumer[2];
    uint32_t mouse_buttons, pad_buttons, contacts;
    JhPadContact fingers[3];
    int32_t dx, dy, wheel;
} JhPogo;

typedef enum {
    JH_POGO_OK, JH_POGO_MALFORMED, JH_POGO_INACTIVE
} JhPogoStatus;

/* Caller starts with a zero state, provides an independent posture decision, and
   observes old -> new even on error. Errors atomically revoke all held input. */
void jh_pogo_drop(JhPogo *state);
JhPogoStatus jh_pogo_frame(JhPogo *state, uint32_t open, const uint8_t *frame, uint32_t size);

#ifdef __cplusplus
}
#endif
#endif
