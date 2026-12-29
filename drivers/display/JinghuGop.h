#ifndef JINGHU_GOP_H
#define JINGHU_GOP_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Normalized EFI GOP mode, physical frame buffer, no mapping or register access. */
typedef struct {
    uint64_t base, size;
    uint32_t width, height, pixels_per_line, format, rotation;
} JhGopMode;

typedef struct {
    uint64_t pitch_bytes, required_bytes, end_exclusive;
    uint32_t logical_width, logical_height;
} JhGopLayout;

typedef enum {
    JH_GOP_OK, JH_GOP_ARGUMENT, JH_GOP_GEOMETRY, JH_GOP_FORMAT,
    JH_GOP_ROTATION, JH_GOP_PITCH, JH_GOP_OVERFLOW, JH_GOP_SIZE
} JhGopStatus;

JhGopStatus jh_gop_validate(const JhGopMode *mode, JhGopLayout *out);

#ifdef __cplusplus
}
#endif
#endif
