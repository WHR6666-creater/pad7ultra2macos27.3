/* SPDX-License-Identifier: MIT */
#ifndef O80_STARTUP_H
#define O80_STARTUP_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Values copied from PE_Video. No framebuffer address or pointer escapes. */
struct o80_console {
    uint64_t width, height, depth, row_bytes, offset, length;
    uint32_t rotation, scale, present;
};

enum o80_console_status {
    O80_OTHER_BOARD = 0,
    O80_NO_CONSOLE = 1,
    O80_NON_NATIVE = 2,
    O80_BAD_LAYOUT = 3,
    O80_CONSOLE_MATCH = 4
};

struct o80_console_info {
    uint32_t width, height, pitch, depth, rotation, scale, identity_mask;
};

/* compatible is a bounded ADT string list. This does not authenticate hardware. */
int o80_console_probe(const void *compatible, uint32_t length,
                      const struct o80_console *video, struct o80_console_info *out);

#ifdef __cplusplus
}
#endif
#endif
