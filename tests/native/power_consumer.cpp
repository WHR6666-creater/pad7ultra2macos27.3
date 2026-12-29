// Ordinary C++ call site for the C ABI. Host executable, no I/O or OS SDK calls.
#include "../../drivers/power/JinghuCharge.h"
#include "../../drivers/power/JinghuPdCapture.h"
#if defined(_MSC_VER)
#include <stddef.h>
#define JH_OFF(t, f) offsetof(t, f)
#else
#define JH_OFF(t, f) __builtin_offsetof(t, f)
#endif

static_assert(sizeof(JhPowerOffer) == 20 && alignof(JhPowerOffer) == 4, "offer layout");
static_assert(sizeof(JhPpsTrace) == 20 && alignof(JhPpsTrace) == 4, "point layout");
static_assert(sizeof(JhChargeState) == 92 && alignof(JhChargeState) == 4, "state layout");
static_assert(sizeof(JhChargeEvent) == 84 && alignof(JhChargeEvent) == 4, "event layout");
static_assert(sizeof(JhPdEvidence) == 24 && alignof(JhPdEvidence) == 4, "evidence layout");
static_assert(JH_OFF(JhChargeEvent, words) == 28 && JH_OFF(JhChargeEvent, request_seen) == 56, "event packet fields");
static_assert(JH_OFF(JhChargeEvent, battery_mw) == 80, "signed meter field");
static_assert(JH_OFF(JhChargeState, observed_mw) == 68, "state contract");
static_assert(JH_OFF(JhChargeState, protection_latched) == 88, "state protection");
static_assert(JH_OFF(JhPdEvidence, duplicates) == 20, "packet counters");

int main()
{
    const uint32_t source = 0x0001912cu;
    const uint32_t sink = 0x000190c8u;
    JhPowerOffer offer{};
    JhPpsTrace point{3000u, 0u, 0u, 5000u, 2000u};
    JhChargeState state{};
    JhChargeEvent event{};
    JhPdEvidence observed{};
    if (jh_power_decode(source, &offer) != JH_DECODED || offer.kind != JH_FIXED)
        return 1;
    if (jh_fixed5_overlap(source, sink, 5500u, 3000u) != 2000u)
        return 2;
    if (jh_pps_check(source, &point) != JH_NOT_PPS)
        return 3;
    if (jh_contract_check(&source, 1u, 0u, 1u, JH_FIXED, &point) == 0)
        return 4;
    if (jh_pd_capture(nullptr, 0u, 3000u, 0u, 0u, &observed) == 0 || observed.nominal_mw)
        return 5;
    event.attach_id = 1u;
    event.sequence = 1u;
    event.event = JH_ATTACH;
    event.cable_ma = 3000u;
    if (jh_charge_event(&state, &event) || state.phase != JH_ATTACHED || state.observed_mw)
        return 6;
    event.sequence = 2u;
    event.event = JH_PROTECTION;
    if (jh_charge_event(&state, &event) || state.phase != JH_INHIBITED || !state.protection_latched)
        return 7;
    return 0;
}
