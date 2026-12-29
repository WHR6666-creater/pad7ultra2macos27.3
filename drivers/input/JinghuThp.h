#ifndef JINGHU_THP_H
#define JINGHU_THP_H
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum {
    JH_ROWS = 51, JH_COLS = 76, JH_CELLS = JH_ROWS * JH_COLS,
    JH_CONTACTS = 10, JH_MAX_ID = 2 * JH_CONTACTS,
    JH_WIDTH = 3200, JH_HEIGHT = 2136
};

typedef struct {
    uint32_t rotation, threshold, min_area, max_area, max_jump_px;
} JhTuning;

typedef struct {
    uint32_t id, x, y, area;
} JhContact;

enum { JH_UP = 0, JH_DOWN, JH_MOVE, JH_HOLD };
typedef struct {
    JhContact contact;
    uint32_t phase;
} JhEvent;

typedef struct {
    uint64_t sequence;
    uint32_t width, height, active, count;
    JhEvent events[JH_MAX_ID];
} JhBatch;

typedef struct {
    uint64_t sequence;
    JhTuning tuning;
    uint32_t count;
    JhContact previous[JH_CONTACTS];
} JhTracker;

typedef struct {
    uint16_t queue[JH_CELLS];
    uint8_t marked[JH_CELLS];
} JhScratch;

typedef enum {
    JH_THP_OK, JH_THP_ARGUMENT, JH_THP_SEQUENCE, JH_THP_CAPACITY
} JhThpStatus;

/* Preallocate scratch off-stack. The caller supplies a normalized 51-row by 76-column
   native uint16_t matrix, in landscape orientation. No wire format is implied. */
JhThpStatus jh_thp_init(JhTracker *tracker, const JhTuning *tuning);
JhThpStatus jh_thp_frame(JhTracker *tracker, JhScratch *scratch, uint64_t sequence,
                         const uint16_t *cells, uint32_t cell_count, JhBatch *out);

#ifdef __cplusplus
}
#endif
#endif
