#include "JinghuRaw.h"

static uint32_t word(const uint8_t *data) {
    return data[0] + 256u * data[1];
}

static int header_ok(const uint8_t *data, uint32_t size) {
    uint32_t total = 0, i;
    if (!(data[0] & 128u) || word(data + 3) != size || !data[10] || data[10] > 16) return 0;
    for (i = 0; i < 14; ++i) total += data[i];
    return total == word(data + 14);
}

static JhRawStatus locate(const uint8_t *data, uint32_t size, uint32_t *offset) {
    uint32_t check = 0, i, cursor = 16;
    if (size < 16u + 12u + 2u * JH_CELLS + 4u || size > 9600u || size % 2)
        return JH_RAW_LENGTH;
    if (!header_ok(data, size)) return JH_RAW_HEADER;
    for (i = 0; i < size - 4; i += 2) check += word(data + i);
    if (check != word(data + size - 4) + 65536u * word(data + size - 2))
        return JH_RAW_CHECKSUM;
    *offset = 0;
    for (i = 0; i < data[10]; ++i) {
        uint32_t span;
        if (cursor + 4 > size - 4) return JH_RAW_TLV;
        span = word(data + cursor);
        if (span < 4 || span > size - 4 - cursor) return JH_RAW_TLV;
        if (word(data + cursor + 2) == 10) {
            if (*offset || span != 12 + 2 * JH_CELLS) return JH_RAW_TLV;
            *offset = cursor + 12;
        }
        cursor += span;
    }
    return (*offset && cursor == size - 4) ? JH_RAW_OK : JH_RAW_TLV;
}

JhRawStatus jh_raw_decode(uint32_t source, const uint8_t *data, uint32_t size, JhRaw *out) {
    uint32_t offset = 0, i, sum = 0, low = UINT16_MAX, high = 0;
    if (!out) return JH_RAW_ARGUMENT;
    out->source = 0;
    if (!data) return JH_RAW_ARGUMENT;
    if (source == JH_LINUX_FIELD_LE) {
        if (size != 9100) return JH_RAW_LENGTH;
        if (header_ok(data, size)) return JH_RAW_HEADER;
        offset = 186;
    } else if (source == JH_WOA_FULL_LE) {
        JhRawStatus status = locate(data, size, &offset);
        if (status != JH_RAW_OK) return status;
    } else {
        return JH_RAW_ARGUMENT;
    }
    for (i = 0; i < JH_CELLS; ++i) {
        uint32_t value = word(data + offset + 2 * i);
        if (value < 3000 || value > 25000) return JH_RAW_SAMPLES;
        sum += value;
        if (value > high) high = value;
        if (value < low) low = value;
    }
    if (low == high || sum / JH_CELLS < 4000 || sum / JH_CELLS > 24000)
        return JH_RAW_SAMPLES;
    for (i = 0; i < JH_CELLS; ++i) out->cells[i] = (int16_t)word(data + offset + 2 * i);
    out->sequence = source == JH_WOA_FULL_LE ? data[1] : UINT32_MAX;
    out->matrix_offset = offset;
    out->source = source;
    return JH_RAW_OK;
}

static int32_t upper_median(const int32_t *data, uint32_t step, uint32_t count) {
    int32_t sorted[JH_COLS] = {0};
    uint32_t i;
    if (count == 0 || count > JH_COLS) return 0;
    for (i = 0; i < count; ++i) {
        uint32_t j = i;
        const int32_t v = data[i * step];
        while (j && sorted[j - 1] > v) {
            sorted[j] = sorted[j - 1];
            --j;
        }
        sorted[j] = v;
    }
    return sorted[count / 2];
}

JhRawStatus jh_raw_filter(const JhRaw *raw, const int16_t *baseline, uint32_t count,
                         JhFilterScratch *scratch, uint16_t *out, uint32_t flip_rows) {
    uint32_t i, r, c;
    if (!raw || !baseline || count != JH_CELLS || !scratch || !out || flip_rows > 1 ||
        (raw->source != JH_LINUX_FIELD_LE && raw->source != JH_WOA_FULL_LE)) return JH_RAW_ARGUMENT;
    for (i = 0; i < JH_CELLS; ++i) {
        const int32_t d = (int32_t)baseline[i] - raw->cells[i];
        if (baseline[i] < 3000 || baseline[i] > 25000 ||
            raw->cells[i] < 3000 || raw->cells[i] > 25000 ||
            d < -4500 || d > 4500) return JH_RAW_SAMPLES;
        scratch->delta[i] = d;
    }
    for (r = 0; r < JH_ROWS; ++r) {
        const int32_t common = upper_median(&scratch->delta[r * JH_COLS], 1, JH_COLS);
        for (c = 0; c < JH_COLS; ++c) scratch->delta[r * JH_COLS + c] -= common;
    }
    for (c = 0; c < JH_COLS; ++c) {
        const int32_t common = upper_median(&scratch->delta[c], JH_COLS, JH_ROWS);
        for (r = 0; r < JH_ROWS; ++r) {
            const uint32_t row = flip_rows ? (JH_ROWS - 1u - r) : r;
            const int32_t v = scratch->delta[r * JH_COLS + c] - common;
            out[row * JH_COLS + c] = v > 0 ? (uint16_t)v : 0;
        }
    }
    return JH_RAW_OK;
}
