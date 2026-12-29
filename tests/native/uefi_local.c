/* Synthetic x64 harness only. Defines only the three userspace buffer operations. */
#include <Uefi.h>

/* BaseLib uses the EFI calling conventions and types above. */
#include <Library/BaseLib.h>
#include <Library/BaseMemoryLib.h>

#if !defined(MDE_CPU_X64)
#error The harness is only built for the host
#endif

VOID *EFIAPI ZeroMem(VOID *p, UINTN n)
{
    UINT8 *s = (UINT8 *)p;
    while (n)
        s[--n] = 0;
    return p;
}

UINT64 EFIAPI ReadUnaligned64(const VOID *p)
{
    const UINT8 *s = (const UINT8 *)p;
    UINT64 v = 0;
    for (UINT32 i = 0; i < 8; ++i)
        v |= (UINT64)s[i] << (8 * i);
    return v;
}

UINT64 EFIAPI WriteUnaligned64(VOID *p, UINT64 v)
{
    UINT8 *s = (UINT8 *)p;
    for (UINT32 i = 0; i < 8; ++i)
        s[i] = (UINT8)(v >> (8 * i));
    return v;
}
