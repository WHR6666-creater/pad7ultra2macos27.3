/* SPDX-License-Identifier: MIT
 * Passive XNU startup observer. Does not map memory, program the OLED, start
 * a timer or change the firmware console. The same probe is used on hosts.
 */
#ifdef O80_XNU_STARTUP
#include <kern/startup.h>
#include <pexpert/pexpert.h>
#include <pexpert/device_tree.h>
#endif
#include "O80Startup.h"

static int equal_token(const uint8_t *s, uint32_t n, const char *v, uint32_t count)
{
    if (count != n + 1u) return 0;
    for (uint32_t i = 0; i < n; ++i)
        if (s[i] != (uint8_t)v[i]) return 0;
    return 1;
}

static uint32_t identity(const uint8_t *raw, uint32_t n)
{
    /* UniXNU can prefix the hardware list with OS identity strings. Do not
     * match prefixes, truncated values, a SoC name alone, or mixed boards. */
    static const char shipping[] = "XiaoMi,Xring_o1-o80-pad";
    static const char source[] = "XiaoMi,Franklin1-o80-pad";
    static const char vendor[] = "xiaomi,";
    uint32_t mask = 0;
    if (!raw || !n || n > 1024u || raw[n - 1u]) return 0;
    for (uint32_t i = 0; i < n;) {
        uint32_t begin = i, bit = 0;
        while (i < n && raw[i]) {
            if (raw[i] <= 32u || raw[i] > 126u) return 0;
            ++i;
        }
        uint32_t count = i - begin;
        if (!count || count > 127u) return 0;
        if (equal_token(raw + begin, count, shipping, sizeof(shipping))) bit = 1u;
        else if (equal_token(raw + begin, count, source, sizeof(source))) bit = 2u;
        else if (count >= sizeof(vendor) - 1u) {
            uint32_t k = 0;
            while (k < sizeof(vendor) - 1u && (raw[begin + k] | 32u) == (uint8_t)vendor[k]) ++k;
            if (k == sizeof(vendor) - 1u) return 0;
        }
        if (bit & mask) return 0;
        mask |= bit;
        ++i;
    }
    return mask;
}

int o80_console_probe(const void *compatible, uint32_t length,
                      const struct o80_console *video, struct o80_console_info *out)
{
    if (!out) return O80_BAD_LAYOUT;
    *out = (struct o80_console_info){0};
    uint32_t match = identity(compatible, length);
    if (!match) return O80_OTHER_BOARD;
    if (!video || video->present != 1u) return O80_NO_CONSOLE;
    if (video->width != 3200u || video->height != 2136u) return O80_NON_NATIVE;
    if ((video->depth != 32u && video->depth != 30u) || video->rotation > 3u ||
        video->scale > 3u || (video->row_bytes & 3u) || video->row_bytes < 4u * video->width ||
        video->row_bytes > UINT32_MAX || (video->offset & 3u)) return O80_BAD_LAYOUT;
    uint64_t bytes = video->height * video->row_bytes;
    if (video->offset > UINT64_MAX - bytes ||
        (video->length ? video->length < video->offset + bytes : video->offset != 0))
        return O80_BAD_LAYOUT;
    out->width = (uint32_t)video->width;
    out->height = (uint32_t)video->height;
    out->pitch = (uint32_t)video->row_bytes;
    out->depth = (uint32_t)video->depth;
    out->rotation = video->rotation;
    out->scale = video->scale;
    out->identity_mask = match;
    return O80_CONSOLE_MATCH;
}

#ifdef O80_XNU_STARTUP
static void
jinghu_observe_console(void)
{
    DTEntry root;
    const void *compatible = NULL;
    unsigned len = 0;
    PE_Video video = {0};
    struct o80_console_info info;
    if (SecureDTLookupEntry(NULL, "/", &root) != kSuccess ||
        SecureDTGetProperty(root, "compatible", &compatible, &len) != kSuccess)
        return;
    int present = PE_current_console(&video) == 0 && video.v_baseAddr != 0;
    struct o80_console v = {
        video.v_width, video.v_height, video.v_depth, video.v_rowBytes,
        video.v_offset, video.v_length, video.v_rotate, video.v_scale, (uint32_t)present
    };
    int state = o80_console_probe(compatible, len, &v, &info);
    if (state == O80_OTHER_BOARD) return;
    kprintf("jinghu: console observation=%d width=%u height=%u pitch=%u depth=%u\n",
            state, info.width, info.height, info.pitch, info.depth);
}
STARTUP(EARLY_BOOT, STARTUP_RANK_MIDDLE, jinghu_observe_console);
#endif
