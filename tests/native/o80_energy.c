/* Same self-contained cases on x64 Windows/Linux and AArch64 user mode. */
#include "O80Idle.h"
#include "O80Blit.h"
#include "O80Demand.h"
#if !defined(O80_LINUX_ENTRY)
#include <stdio.h>
#endif
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

static int idle_tests(void)
{
    O80Schedule out;
    O80Wake q[64] = {{40, 60, O80_STATS}, {100, 0, O80_INPUT}, {50, 15, O80_BACKGROUND},
                      {101, 0, O80_AUDIO}, {64, 0, O80_CHARGE}};
    CHECK(o80_batch_wakes(40, q, 5, &out));
    CHECK(out.wake_count == 3 && out.deferred == 2 && out.when_us[1] == 100 &&
          out.when_us[3] == 101 && out.when_us[2] == 64 && out.when_us[0] == 64);
    for (uint32_t i = O80_INPUT; i <= O80_ALARM; ++i) {
        q[1] = (O80Wake){49, 1, i};
        CHECK(!o80_batch_wakes(40, q, 5, &out) && !out.wake_count && !out.when_us[0]);
    }
    for (uint32_t i = 0; i < 64; ++i) q[i] = (O80Wake){UINT64_MAX-i, i, O80_STATS};
    CHECK(o80_batch_wakes(0, q, 64, &out) && out.wake_count == 1 && out.deferred == 63);
    CHECK(out.when_us[63] == UINT64_MAX);
    q[0].tolerance_us = 1;
    CHECK(!o80_batch_wakes(0, q, 64, &out) && !out.deferred);
    CHECK(!o80_batch_wakes(0, q, 65, &out));
    CHECK(o80_batch_wakes(0, NULL, 0, &out) && !out.wake_count);
    CHECK(!o80_batch_wakes(0, NULL, 1, &out));
    CHECK(!o80_batch_wakes(0, q, 1, NULL));
    for (uint32_t i = 0; i < 10; ++i) {
        O80IdleRequest r = {100, 1000100, i, O80_CPU_MASK, O80_CPU_MASK, O80_IDLE_VALID, 2000, 0};
        O80IdleHint h;
        CHECK(o80_idle_hint(&r, &h) && h.state == O80_CLUSTER_HINT &&
              (h.participants & (1u << i)) && h.wake_by_us == r.deadline_us-h.exit_us);
        uint32_t siblings = h.participants ^ (1u << i);
        r.idle ^= siblings;
        CHECK(o80_idle_hint(&r, &h) && h.state == O80_CORE_HINT);
        r.deadline_us = r.now_us + h.entry_us + h.exit_us + h.minimum_us;
        r.max_exit_us = h.exit_us;
        CHECK(o80_idle_hint(&r, &h) && h.state == O80_CORE_HINT);
        --r.deadline_us;
        CHECK(o80_idle_hint(&r, &h) && !h.state && !h.wake_by_us);
        ++r.deadline_us;
        --r.max_exit_us;
        CHECK(o80_idle_hint(&r, &h) && !h.state);
        r.max_exit_us = 2000;
        r.deadline_us = UINT64_MAX;
        r.pending = 1;
        CHECK(o80_idle_hint(&r, &h) && !h.state);
        r.pending = 0;
        r.ready = O80_IDLE_VALID ^ O80_TIMER_BROADCAST;
        CHECK(o80_idle_hint(&r, &h) && !h.state);
        r.online ^= 1u << i;
        CHECK(!o80_idle_hint(&r, &h));
    }
    return 0;
}

static int demand_tests(void)
{
    O80Demand d = {0};
    O80VoteHistory h = {0};
    O80Advice a;
    d.session = 42;
    d.cluster = 0;
    d.hw_bit = 1;
    d.allowed = 1023;
    d.observed = 3;
    d.floor_hz = 334230000;
    d.current_hz = d.ceiling_hz = 1795200000;
    d.checked = 31;
    d.cycles[0] = 1000000;
    d.deadline_us[0] = 4000;
    d.change_us = 10;
    d.margin_us = 50;
    for (uint32_t i = 1; i <= 3; ++i) {
        d.sequence = i;
        CHECK(o80_review_demand(&d, &h, &a) && a.confirmed_windows == i);
        CHECK((i == 3) == (a.lower_hz != 0));
    }
    CHECK(a.lower_hz >= d.floor_hz && a.lower_hz < d.current_hz &&
          a.worst_finish_us + d.margin_us <= d.deadline_us[0] &&
          a.candidate_score < a.reference_score);
    d.sequence = 6;
    CHECK(o80_review_demand(&d, &h, &a) && a.confirmed_windows == 1 && !a.lower_hz);
    d.sequence++;
    d.session++;
    CHECK(o80_review_demand(&d, &h, &a) && a.confirmed_windows == 1 && !a.lower_hz);
    ++d.sequence;
    d.urgent = 1;
    CHECK(o80_review_demand(&d, &h, &a) && !a.lower_hz && !h.consecutive);
    d.urgent = 0;
    ++d.sequence;
    d.cycles[1] = 1750000;
    d.deadline_us[1] = 1030;
    CHECK(o80_review_demand(&d, &h, &a) && !a.lower_hz && !a.confirmed_windows);
    d.cycles[1] = d.deadline_us[1] = 0;
    d.change_nj = UINT32_MAX;
    CHECK(o80_review_demand(&d, &h, &a) && !a.lower_hz && !a.confirmed_windows);
    d.change_nj = 0;
    d.ceiling_hz--;
    CHECK(!o80_review_demand(&d, &h, &a) && !a.lower_hz);
    d.ceiling_hz++;
    d.observed = 1;
    CHECK(!o80_review_demand(&d, &h, &a) && !a.lower_hz);
    d.observed = 3;
    d.hw_bit = 3;
    CHECK(!o80_review_demand(&d, &h, &a));
    d.hw_bit = 1;
    d.allowed = 511;
    CHECK(!o80_review_demand(&d, &h, &a));
    d.cluster = 3;
    d.allowed = 4095;
    d.floor_hz = 1891200000;
    d.current_hz = d.ceiling_hz = 3696000000u;
    CHECK(!o80_review_demand(&d, &h, &a)); /* unavailable hardware variant */
    d.hw_bit = 2;
    CHECK(o80_review_demand(&d, &h, &a));
    d.allowed |= 1u << 12;
    CHECK(!o80_review_demand(&d, &h, &a) && !h.consecutive);
    CHECK(!o80_review_demand(NULL, &h, &a));
    CHECK(!o80_review_demand(&d, NULL, &a));
    CHECK(!o80_review_demand(&d, &h, NULL));
    return 0;
}

int o80_energy_tests(void)
{
    int status = demand_tests();
    if (status) return status;
    status = idle_tests();
    if (status) return status;
    uint32_t front[88], back[80];
    for (uint32_t i=0; i<88; ++i) front[i] = 0xabcdef;
    for (uint32_t i=0; i<80; ++i) back[i] = i;
    O80Rect damage[] = {{4,2,4,5}, {0,3,3,2}, {2,3,4,1}, {2,3,4,1}};
    O80Surface surface = {0};
    O80Frame f = {41,0,1,8,8,10,11,3,0,NULL};
    O80Copy done;
#define COPY() o80_copy_frame(&surface, &f, back, 80, front, 88, &done)
    CHECK(COPY() && done.kind == O80_FULL && done.pixels == 64);
    f.previous = 1;
    CHECK(COPY() && done.kind == O80_SKIP && !done.pixels);
    f.count = 4;
    f.rects = damage;
    f.current = 2;
    for (uint32_t y=0; y<8; ++y)
        for (uint32_t x=0; x<8; ++x)
            if ((x>=4 && y>=2 && y<7) || y==3 || (x<3 && y==4)) back[y*10+x] ^= 511;
    CHECK(COPY() && done.kind == O80_PARTIAL && done.pixels == 27 && done.rows == 5);
    for (uint32_t y=0; y<8; ++y)
        for (uint32_t x=0; x<11; ++x)
            CHECK(front[y*11+x] == (x<8 ? back[y*10+x] : 0xabcdef));
    f.previous = 2;
    f.current = 3;
    back[24] = 0;
    uint32_t original = front[26];
    damage[3].width = UINT32_MAX;
    CHECK(!COPY() && !done.pixels && surface.token == 2 && front[26] == original);
    damage[3].width = 1;
    f.flags = O80_DAMAGE_COMPLETE;
    CHECK(!COPY() && surface.token == 2 && front[26] == original);
    f.flags = O80_COPY_READY;
    CHECK(COPY() && done.kind == O80_FULL);
    f.flags = 3;
    f.epoch++;
    CHECK(COPY() && done.kind == O80_FULL);
    CHECK(!o80_copy_frame(&surface, &f, front, 80, front+1, 87, &done));
    CHECK(!o80_copy_frame(&surface, &f, back, 77, front, 88, &done));
    f.current = 1;
    CHECK(!COPY() && !done.rows && surface.token == 3);
#undef COPY
    return 0;
}

#if !defined(O80_LINUX_ENTRY)
int main(void)
{
    int n = o80_energy_tests();
    if (n) fprintf(stderr, "power test failed at line %d\n", n);
    else puts("PASS energy: 10 CPUs, timer deadlines, damaged rows and padding");
    return n;
}
#endif
