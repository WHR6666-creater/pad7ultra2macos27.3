/* MiCode O1_cpu.dtsi at 0b426219. Frequencies in Hz, nominal OPP cost in uW,
 * variant masks. The last three common-SoC entries exceed the Pad 7 Ultra
 * product ceiling and are deliberately absent. No voltage table is used. */
#include "O80Demand.h"

typedef struct { uint32_t hz, uw, mask; } Point;
static const Point little[] = {
    {334230000u, 27000u, 15u},
    {417790000u, 30500u, 15u},
    {557060000u, 36400u, 15u},
    {643200000u, 40000u, 15u},
    {835200000u, 53000u, 15u},
    {1036800000u, 69400u, 15u},
    {1228800000u, 85000u, 15u},
    {1411200000u, 111300u, 15u},
    {1603200000u, 139000u, 15u},
    {1795200000u, 172000u, 15u},
};
static const Point middle_low[] = {
    {417790000u, 52000u, 15u},
    {557060000u, 64000u, 15u},
    {691200000u, 81000u, 15u},
    {844800000u, 94000u, 15u},
    {1017600000u, 127000u, 15u},
    {1200000000u, 154000u, 15u},
    {1363200000u, 174000u, 15u},
    {1536000000u, 211000u, 15u},
    {1718400000u, 260000u, 15u},
    {1891200000u, 337000u, 15u},
};
static const Point middle[] = {
    {691200000u, 85000u, 15u},
    {816000000u, 101000u, 15u},
    {940800000u, 122000u, 15u},
    {1142400000u, 158000u, 15u},
    {1344000000u, 200000u, 15u},
    {1555200000u, 256000u, 15u},
    {1728000000u, 301000u, 15u},
    {1900800000u, 362000u, 15u},
    {2083200000u, 416000u, 15u},
    {2236800000u, 472000u, 15u},
    {2380800000u, 542000u, 15u},
    {2544000000u, 628600u, 15u},
    {2678400000u, 700000u, 15u},
    {2812800000u, 783000u, 15u},
    {2928000000u, 862000u, 15u},
    {3043200000u, 960000u, 15u},
    {3120000000u, 1025300u, 7u},
    {3196800000u, 1090700u, 7u},
    {3398400000u, 1263500u, 7u},
};
static const Point big[] = {
    {1891200000u, 1031000u, 15u},
    {2044800000u, 1117000u, 15u},
    {2198400000u, 1223000u, 15u},
    {2400000000u, 1453000u, 15u},
    {2592000000u, 1596000u, 15u},
    {2793600000u, 1873000u, 15u},
    {2976000000u, 2168000u, 15u},
    {3148800000u, 2509000u, 15u},
    {3264000000u, 2857000u, 15u},
    {3398400000u, 3219000u, 15u},
    {3542400000u, 3516900u, 6u},
    {3696000000u, 3930600u, 6u},
};

typedef struct { const Point *points; uint32_t count, lanes; } Domain;
#define GROUP(values, n) {values, (uint32_t)(sizeof(values)/sizeof(Point)), n}
static const Domain domains[] = {
    GROUP(little, 2), GROUP(middle_low, 2), GROUP(middle, 4), GROUP(big, 2)
};

static int feasible(const O80Demand *d, const Point *opp, uint32_t lanes,
                    uint64_t *score, uint32_t *finish)
{
    int change = opp->hz != d->current_hz;
    uint64_t peak = 0;
    uint64_t delay = change ? d->change_us : 0;
    for (uint32_t i = 0; i < lanes; ++i) {
        if (!d->cycles[i]) continue;
        uint64_t active = (d->cycles[i]*UINT64_C(1000000) + opp->hz-1) / opp->hz;
        if (active + delay + d->margin_us > d->deadline_us[i]) return 0;
        if (active > peak) peak = active;
    }
    /* Rank only within a shared domain. Nominal cost times its longest
     * busy interval is a comparison proxy, not a board energy measurement. */
    *score = peak * opp->uw + (change ? UINT64_C(1000)*d->change_nj : 0);
    *finish = (uint32_t)(peak + delay);
    return 1;
}

int o80_review_demand(const O80Demand *d, O80VoteHistory *h, O80Advice *out)
{
    if (out) *out = (O80Advice){0};
    if (!h) return 0;
    O80VoteHistory prior = *h;
    *h = (O80VoteHistory){0};
    if (!d || !out || !d->session || !d->sequence || d->cluster >= 4 ||
        d->checked != O80_VOTE_REQUIRED || !d->hw_bit || d->hw_bit > 8 ||
        (d->hw_bit & (d->hw_bit - 1)) || !d->allowed || !d->floor_hz ||
        d->floor_hz > d->current_hz || d->current_hz > d->ceiling_hz) return 0;
    const Domain *g = &domains[d->cluster];
    if (d->observed != (1u << g->lanes)-1u || (d->allowed >> g->count)) return 0;
    uint32_t work = 0;
    for (uint32_t lane = 0; lane < 4; ++lane) {
        if ((lane >= g->lanes && d->cycles[lane]) ||
            ((d->cycles[lane] == 0) != (d->deadline_us[lane] == 0))) return 0;
        work |= d->cycles[lane];
    }

    const Point *current = 0;
    for (uint32_t i = 0; i < g->count; ++i) {
        const Point *op = g->points + i;
        if (op->hz == d->current_hz && (op->mask & d->hw_bit) && (d->allowed & (1u<<i)))
            current = op;
    }
    if (!current) return 0;
    if (!work || d->urgent) return 1;
    uint64_t best;
    uint32_t finish;
    if (!feasible(d, current, g->lanes, &best, &finish)) return 1;
    out->reference_score = best;
    uint32_t candidate = 0;
    for (uint32_t i = 0; i < g->count; ++i) {
        const Point *op = g->points + i;
        uint64_t cost;
        uint32_t time;
        if (op->hz < d->floor_hz || op->hz >= d->current_hz ||
            !(op->mask & d->hw_bit) || !(d->allowed & (1u << i))) continue;
        if (feasible(d, op, g->lanes, &cost, &time) && cost < best) {
            candidate = op->hz;
            best = cost;
            finish = time;
        }
    }
    out->candidate_score = best;
    out->worst_finish_us = finish;
    if (!candidate) return 1;
    uint32_t streak = 1;
    if (prior.session == d->session && prior.sequence == d->sequence-1 &&
        prior.cluster == d->cluster && prior.hw_bit == d->hw_bit && prior.allowed == d->allowed &&
        prior.floor_hz == d->floor_hz && prior.ceiling_hz == d->ceiling_hz &&
        prior.current_hz == d->current_hz && prior.candidate_hz == candidate &&
        prior.consecutive && prior.consecutive <= O80_CONFIRM_WINDOWS)
        streak = prior.consecutive < O80_CONFIRM_WINDOWS ? prior.consecutive+1 : prior.consecutive;
    *h = (O80VoteHistory){d->session, d->sequence, d->cluster, d->hw_bit, d->allowed,
                          d->floor_hz, d->ceiling_hz, d->current_hz, candidate, streak};
    out->confirmed_windows = streak;
    if (streak == O80_CONFIRM_WINDOWS) out->lower_hz = candidate;
    return 1;
}
