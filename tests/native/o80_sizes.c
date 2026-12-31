/* Cross-check sizeof/offsetof before letting the high-level host replay call C. */
#include "O80Transfer.h"

void host_sizes(uint64_t *result)
{
    result[0] = sizeof(O80Image);
    result[1] = sizeof(O80Plan);
    result[2] = sizeof(O80Map);
    result[3] = sizeof(O80Layout);
    result[4] = sizeof(jh_span);
    result[5] = sizeof(O80Scratch);
    result[6] = sizeof(O80Transfer);
    result[7] = offsetof(O80Plan, grants);
    result[8] = offsetof(O80Scratch, allowed);
    result[9] = offsetof(O80Transfer, args);
    result[10] = offsetof(O80Transfer, view);
}

#include "O80Idle.h"
#include "O80Demand.h"
#include "O80Blit.h"

void host_policy_sizes(uint64_t *result)
{
    result[0] = sizeof(O80Inventory);
    result[1] = sizeof(O80Capacity);
    result[2] = sizeof(O80Wake);
    result[3] = sizeof(O80Schedule);
    result[4] = sizeof(O80IdleRequest);
    result[5] = sizeof(O80IdleHint);
    result[6] = sizeof(O80Rect);
    result[7] = sizeof(O80Frame);
    result[8] = sizeof(O80Surface);
    result[9] = sizeof(O80Copy);
    result[10] = offsetof(O80Inventory, handoff);
    result[11] = offsetof(O80Frame, rects);
    result[12] = offsetof(O80Schedule, wake_count);
    result[13] = offsetof(O80Copy, rows);
    result[14] = sizeof(O80Demand);
    result[15] = sizeof(O80VoteHistory);
    result[16] = sizeof(O80Advice);
    result[17] = offsetof(O80Demand, cycles);
}

#include "O80Dual.h"
#include "O80Panel.h"
#include "O80Speakers.h"
#include "O80Quiet.h"
#include "O80Color.h"
#include "O80Light.h"
#include "O80Startup.h"

void host_experience_sizes(uint64_t *result)
{
    result[0] = sizeof(O80PanelSample);
    result[1] = sizeof(O80PanelState);
    result[2] = sizeof(O80PanelPlan);
    result[3] = sizeof(O80StorageLayout);
    result[4] = sizeof(O80Space);
    result[5] = sizeof(O80Budget);
    result[6] = sizeof(O80AmpPath);
    result[7] = sizeof(O80AmpCheck);
    result[8] = sizeof(O80SpeakerInput);
    result[9] = sizeof(O80SpeakerState);
    result[10] = sizeof(O80SpeakerBlock);
    result[11] = offsetof(O80PanelSample, acq_hz);
    result[12] = offsetof(O80PanelState, observed_hz);
    result[13] = offsetof(O80SpeakerInput, amps);
    result[14] = offsetof(O80AmpCheck, session);
    result[15] = offsetof(O80SpeakerState, ring);
    result[16] = offsetof(O80SpeakerBlock, slots);
    result[17] = offsetof(O80Budget, status);
}
