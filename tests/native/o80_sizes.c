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
