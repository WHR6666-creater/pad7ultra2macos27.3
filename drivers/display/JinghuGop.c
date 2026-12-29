#include "JinghuGop.h"

JhGopStatus jh_gop_validate(const JhGopMode *mode, JhGopLayout *out) {
    JhGopLayout temp = {0};
    if (!mode || !out) return JH_GOP_ARGUMENT;
    *out = temp;
    if (!mode->width || !mode->height || !mode->base || (mode->base & 3u))
        return JH_GOP_GEOMETRY;
    /* EFI PixelRedGreenBlueReserved8BitPerColor and PixelBlueGreenRedReserved8BitPerColor.
       BitMask and BltOnly need a separate contract. */
    if (mode->format > 1u) return JH_GOP_FORMAT;
    if (mode->rotation != 0u && mode->rotation != 90u &&
        mode->rotation != 180u && mode->rotation != 270u) return JH_GOP_ROTATION;
    if (mode->pixels_per_line < mode->width) return JH_GOP_PITCH;
    temp.pitch_bytes = (uint64_t)mode->pixels_per_line * 4u;
    if (mode->height > UINT64_MAX / temp.pitch_bytes ||
        mode->size > UINT64_MAX - mode->base) return JH_GOP_OVERFLOW;
    temp.required_bytes = temp.pitch_bytes * mode->height;
    if (temp.required_bytes > mode->size) return JH_GOP_SIZE;
    temp.end_exclusive = mode->base + mode->size;
    temp.logical_width = mode->rotation % 180u ? mode->height : mode->width;
    temp.logical_height = mode->rotation % 180u ? mode->width : mode->height;
    *out = temp;
    return JH_GOP_OK;
}
