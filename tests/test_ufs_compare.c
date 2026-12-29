/* Optional test-only adapter to the pinned O1UfsTransport.h. This file is
 * compiled separately from the standalone O80 model. No firmware access. */
#include <stdint.h>
#include <string.h>
#include <O1UfsTransport.h>

int jh_mu_compare(const uint8_t *capacity, uint8_t lun, uint8_t tag,
                  uint64_t first, uint32_t blocks, uint64_t scratch,
                  const uint8_t *upiu, const uint8_t *prdt, const uint8_t *response)
{
    O1_UFS_CAPACITY media;
    O1_UFS_REQUEST req;
    O1_UFS_COMPLETION status;
    uint8_t list[O1_UFS_UTRD_BYTES], command[O1_UFS_UCD_BYTES];
    /* Token for a separate fictional descriptor address inside this test. */
    const uint64_t descriptor = 4096;
    if (!capacity || !upiu || !prdt || !response || lun > 3 || !blocks || blocks > 16)
        return 1;
    if (O1UfsParseCapacity16(capacity, 32, &media) != O1_UFS_VALID ||
        media.BlockSize != 4096 || media.LastLba > UINT32_MAX)
        return 2;
    if (O1UfsPrepareRead(lun, tag, first, blocks, media.LastLba,
                         media.BlockSize, &req) != O1_UFS_VALID || req.Cdb[0] != 0x28)
        return 3;
    if (O1UfsBuildDescriptors(&req, descriptor, scratch, list, sizeof(list),
                               command, sizeof(command)) != O1_UFS_VALID)
        return 4;
    if (memcmp(command, upiu, 32) != 0 ||
        memcmp(command + O1_UFS_PRDT_OFFSET, prdt, O1_UFS_PRDT_BYTES) != 0)
        return 5;
    list[8] = 0; /* Model a successful completion in a local array. */
    if (O1UfsVerifyUtrd(&req, descriptor, list, sizeof(list), response, 32,
                        &status) != O1_UFS_VALID || status.Outcome != O1_UFS_OUTCOME_COMPLETED)
        return 6;
    return 0;
}
