/* Local policy comparison with the pinned MdePkg. No services, entry
 * point, serialized pointer dereference, allocation or table installation.
 * Caller owns each buffer, has parsed the complete synthetic FDT first,
 * and supplies the exact size of the destination page span.
 */
/* clang-format off */
#include <Uefi.h>
#include <Library/BaseMemoryLib.h>
/* clang-format on */

_Static_assert(sizeof(UINTN) == 8 && EFI_PAGE_SIZE == 4096, "page geometry");
_Static_assert(EfiBootServicesData == 4 && EfiACPIReclaimMemory == 9, "DTB lifetime");
_Static_assert(SIZE_2MB == 2097152U, "tree limit");

/* A zero return means no copy, and leaves destination untouched. A positive
 * return is the hypothetical EFI allocation type for the test, never a grant.
 */
UINT32 jh_uefi_fdt_policy(const UINT8 *src, UINT32 n, UINT8 *dst, UINT32 cap, UINT32 candidate)
{
    UINTN a = (UINTN)src, b = (UINTN)dst;
    if (!src || !dst || n < 40U || n > SIZE_2MB || candidate > 1U ||
        cap != EFI_SIZE_TO_PAGES(n) * EFI_PAGE_SIZE ||
        a > MAX_UINTN - n || b > MAX_UINTN - cap || (a < b + cap && b < a + n))
        return 0;
    if (src[0] != 0xd0 || src[1] != 0x0d || src[2] != 0xfe || src[3] != 0xed ||
        (((UINT32)src[4] << 24) | ((UINT32)src[5] << 16) |
         ((UINT32)src[6] << 8) | src[7]) != n)
        return 0;
    for (UINT32 i = 0; i < n; i++)
        dst[i] = src[i];
    if (cap > n)
        ZeroMem(dst + n, cap - n);
    return candidate ? EfiACPIReclaimMemory : EfiBootServicesData;
}
