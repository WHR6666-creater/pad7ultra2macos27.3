#include "JinghuThp.h"

static int valid_tuning(const JhTuning *t) {
    return t && t->threshold > 0 && t->threshold <= UINT16_MAX &&
           t->min_area > 0 && t->min_area <= t->max_area && t->max_area <= JH_CELLS &&
           t->max_jump_px > 0 && t->max_jump_px <= 4096u &&
           (t->rotation == 0 || t->rotation == 90 || t->rotation == 180 || t->rotation == 270);
}

JhThpStatus jh_thp_init(JhTracker *tracker, const JhTuning *tuning) {
    JhTracker state = {0};
    if (!tracker || !valid_tuning(tuning)) return JH_THP_ARGUMENT;
    state.tuning = *tuning;
    *tracker = state;
    return JH_THP_OK;
}

static uint32_t project(uint64_t weighted, uint64_t weight, uint32_t bins, uint32_t extent) {
    const uint64_t denominator = weight * (bins - 1u);
    return (uint32_t)((weighted * (extent - 1u) + denominator / 2u) / denominator);
}

static void rotate(JhContact *pt, uint32_t rotation) {
    const uint32_t x = pt->x, y = pt->y;
    if (rotation == 90u) {
        pt->x = JH_HEIGHT - 1u - y;
        pt->y = x;
    } else if (rotation == 180u) {
        pt->x = JH_WIDTH - 1u - x;
        pt->y = JH_HEIGHT - 1u - y;
    } else if (rotation == 270u) {
        pt->x = y;
        pt->y = JH_WIDTH - 1u - x;
    }
}

static JhThpStatus segment(const JhTuning *t, const uint16_t *cells, JhScratch *scratch,
                           JhContact *points, uint32_t *total) {
    uint32_t i;
    uint16_t *q = scratch->queue;
    uint8_t *seen = scratch->marked;
    *total = 0;
    for (i = 0; i < JH_CELLS; ++i) seen[i] = 0;
    for (i = 0; i < JH_CELLS; ++i) {
        uint32_t front = 0, tail = 0;
        uint64_t wx = 0, wy = 0, weight = 0;
        JhContact *point;
        if (seen[i] || cells[i] < t->threshold) continue;
        seen[i] = 1;
        q[tail++] = (uint16_t)i;
        while (front < tail) {
            const int pos = q[front++], row = pos / JH_COLS, col = pos % JH_COLS;
            int r, c;
            wx += (uint64_t)cells[pos] * (uint32_t)col;
            wy += (uint64_t)cells[pos] * (uint32_t)row;
            weight += cells[pos];
            for (r = row - 1; r <= row + 1; ++r) {
                if (r < 0 || r >= JH_ROWS) continue;
                for (c = col - 1; c <= col + 1; ++c) {
                    const int idx = r * JH_COLS + c;
                    if (c < 0 || c >= JH_COLS || seen[idx] || cells[idx] < t->threshold) continue;
                    /* Mark on insertion, so every cell enters at most once. */
                    seen[idx] = 1;
                    q[tail++] = (uint16_t)idx;
                }
            }
        }
        if (tail < t->min_area || tail > t->max_area) continue;
        if (*total == JH_CONTACTS) return JH_THP_CAPACITY;
        point = &points[(*total)++];
        point->id = 0;
        point->area = tail;
        point->x = project(wx, weight, JH_COLS, JH_WIDTH);
        point->y = project(wy, weight, JH_ROWS, JH_HEIGHT);
        rotate(point, t->rotation);
    }
    return JH_THP_OK;
}

static int64_t distance2(JhContact a, JhContact b) {
    const int64_t dx = (int64_t)a.x - b.x, dy = (int64_t)a.y - b.y;
    return dx * dx + dy * dy;
}

/* Rectangular Hungarian assignment. Each previous point can instead take a dummy
   column. One lost match costs more than all admissible distances combined. */
static void match(const JhTracker *tracker, JhContact *points, uint32_t count, int *by_id) {
    const int n = (int)tracker->count, m = n + (int)count;
    const int64_t gate = (int64_t)tracker->tuning.max_jump_px * tracker->tuning.max_jump_px;
    const int64_t missed = (JH_CONTACTS + 1) * (gate + 1);
    int64_t u[JH_CONTACTS + 1] = {0}, v[JH_MAX_ID + 1] = {0};
    int owners[JH_MAX_ID + 1] = {0}, via[JH_MAX_ID + 1] = {0};
    int i, j;
    for (i = 1; i <= n; ++i) {
        int col = 0;
        int64_t best[JH_MAX_ID + 1];
        uint8_t used[JH_MAX_ID + 1] = {0};
        owners[0] = i;
        for (j = 1; j <= m; ++j) best[j] = INT64_MAX;
        do {
            const int row = owners[col];
            int next = 0;
            int64_t delta = INT64_MAX;
            used[col] = 1;
            for (j = 1; j <= m; ++j) {
                int64_t cost = missed, reduced;
                if (used[j]) continue;
                if (j <= (int)count) {
                    cost = distance2(tracker->previous[row - 1], points[j - 1]);
                    if (cost > gate) cost = 2 * missed;
                }
                reduced = cost - u[row] - v[j];
                if (reduced < best[j]) {
                    best[j] = reduced;
                    via[j] = col;
                }
                if (best[j] < delta) {
                    delta = best[j];
                    next = j;
                }
            }
            for (j = 0; j <= m; ++j) {
                if (used[j]) {
                    u[owners[j]] += delta;
                    v[j] -= delta;
                } else {
                    best[j] -= delta;
                }
            }
            col = next;
        } while (owners[col] != 0);
        do {
            const int prior = via[col];
            owners[col] = owners[prior];
            col = prior;
        } while (col);
    }
    for (j = 1; j <= (int)count; ++j) {
        if (owners[j]) {
            const uint32_t id = tracker->previous[owners[j] - 1].id;
            points[j - 1].id = id;
            by_id[id] = j;
        }
    }
}

JhThpStatus jh_thp_frame(JhTracker *tracker, JhScratch *scratch, uint64_t sequence,
                         const uint16_t *cells, uint32_t cell_count, JhBatch *out) {
    JhContact points[JH_CONTACTS];
    JhTracker next = {0};
    JhBatch batch = {0};
    int by_id[JH_MAX_ID + 1] = {0};
    const JhContact *old[JH_MAX_ID + 1] = {0};
    uint32_t i, count, id;
    JhThpStatus status;
    if (!out) return JH_THP_ARGUMENT;
    *out = batch;
    if (!tracker || !scratch || !cells || cell_count != JH_CELLS ||
        !valid_tuning(&tracker->tuning) || tracker->count > JH_CONTACTS) return JH_THP_ARGUMENT;
    if (sequence <= tracker->sequence) return JH_THP_SEQUENCE;
    batch.width = tracker->tuning.rotation % 180u ? JH_HEIGHT : JH_WIDTH;
    batch.height = tracker->tuning.rotation % 180u ? JH_WIDTH : JH_HEIGHT;
    for (i = 0; i < tracker->count; ++i) {
        const JhContact *p = &tracker->previous[i];
        if (!p->id || p->id > JH_MAX_ID || old[p->id] ||
            p->x >= batch.width || p->y >= batch.height) return JH_THP_ARGUMENT;
        old[p->id] = p;
    }
    status = segment(&tracker->tuning, cells, scratch, points, &count);
    if (status != JH_THP_OK) return status;
    match(tracker, points, count, by_id);
    /* Reuse IDs only after their UP frame. This prevents ambiguous transitions. */
    id = 1;
    for (i = 0; i < count; ++i) {
        if (points[i].id) continue;
        while (id <= JH_MAX_ID && (old[id] || by_id[id])) ++id;
        if (id > JH_MAX_ID) return JH_THP_CAPACITY;
        points[i].id = id;
        by_id[id] = (int)i + 1;
    }
    next.tuning = tracker->tuning;
    next.sequence = batch.sequence = sequence;
    batch.active = count;
    for (id = 1; id <= JH_MAX_ID; ++id) {
        if (old[id] && !by_id[id]) {
            JhEvent *event = &batch.events[batch.count++];
            event->contact = *old[id];
            event->phase = JH_UP;
        }
    }
    for (id = 1; id <= JH_MAX_ID; ++id) {
        if (by_id[id]) {
            JhEvent *event = &batch.events[batch.count++];
            const JhContact current = points[by_id[id] - 1];
            event->contact = current;
            event->phase = !old[id] ? JH_DOWN :
                (distance2(*old[id], current) ? JH_MOVE : JH_HOLD);
            next.previous[next.count++] = current;
        }
    }
    *out = batch;
    *tracker = next;
    return JH_THP_OK;
}
