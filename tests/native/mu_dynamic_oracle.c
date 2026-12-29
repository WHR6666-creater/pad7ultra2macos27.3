/* Detached host differential oracle. The generated, hash-checked header ends
 * immediately after O1ParseRamFromFdt. No PA helpers or firmware code. */
#include <stddef.h>
#include <stdint.h>
#ifdef JH_MU_ABI
#include <Uefi.h>
#else
typedef uint8_t UINT8;
typedef uint32_t UINT32;
typedef uint64_t UINT64;
typedef int32_t INT32;
typedef char CHAR8;
typedef int BOOLEAN;
#define IN
#define OUT
#define CONST const
#define TRUE 1
#define FALSE 0
#endif
#include "MuParserOnly.h"

/* Called only for bounded synthetic DTBs generated and structurally checked
 * in our Python process. No file or device entry point. */
int mu_dynamic_oracle(const UINT8 *blob, size_t size, UINT64 result[3])
{
    if (!blob || !result || size < 40 || size > (2u << 20) || O1ReadBe32(blob + 4) != size)
        return 0;
    return O1ParseRamFromFdt(blob, &result[0], &result[1], &result[2]);
}
