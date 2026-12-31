/* Transient QEMU-only transfer. The runner generates VirtLayout.h from the
 * independently verified layout of our one open-source kernel. */
#if !defined(O80_VIRT_TEST) || !defined(O80_ISOLATED_LOADER)
#error "Only build in the RAM-only virtual firmware test"
#endif
#include <Uefi.h>
#include "VirtLayout.h"

extern const UINT8 TestKernel[];
UINT64 EFIAPI DarwinCurrentEl(VOID);
VOID EFIAPI DarwinEnter(UINT64 args, UINT64 entry, UINT64 base,
                        UINT64 span, UINT64 video, UINT64 video_size);

static EFI_MEMORY_DESCRIPTOR scratch[2048];

static int extent(const EFI_MEMORY_DESCRIPTOR *d, UINT32 type, UINT64 *end)
{
    if (d->Type != type || !(d->Attribute & EFI_MEMORY_WB) || (d->Attribute & EFI_MEMORY_RUNTIME) ||
        d->PhysicalStart < VIRT_RAM_MIN || d->PhysicalStart >= VIRT_RAM_END ||
        (d->PhysicalStart & 4095u) || !d->NumberOfPages ||
        d->NumberOfPages > (VIRT_RAM_END - d->PhysicalStart) / 4096u) return 0;
    *end = d->PhysicalStart + (d->NumberOfPages << 12);
    return 1;
}

static int guest_map(EFI_BOOT_SERVICES *bs, UINTN *size, UINTN *key, UINTN *stride)
{
    UINT32 version = 0;
    *size = sizeof(scratch);
    EFI_STATUS rc = bs->GetMemoryMap(size, scratch, key, stride, &version);
    return !EFI_ERROR(rc) && version == EFI_MEMORY_DESCRIPTOR_VERSION && *size <= sizeof(scratch) &&
           *stride >= sizeof(EFI_MEMORY_DESCRIPTOR) && !(*stride & 7u) &&
           *size >= *stride && !(*size % *stride);
}

static int guest_range(EFI_BOOT_SERVICES *bs, UINT64 bytes, EFI_MEMORY_TYPE type,
                       UINT64 grain, UINT64 offset, EFI_PHYSICAL_ADDRESS *at)
{
    UINTN size, stride, key;
    if (!guest_map(bs, &size, &key, &stride)) return 0;
    UINT64 longest = 0, candidate = 0;
    for (UINTN i = 0; i < size; i += stride) {
        EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)scratch + i);
        UINT64 end;
        if (!extent(d, EfiConventionalMemory, &end)) continue;
        UINT64 base = ((d->PhysicalStart + grain-1u) & ~(grain-1u)) + offset;
        if (base < d->PhysicalStart || base >= end || end-base < bytes) continue;
        if (end-base > longest) { longest = end-base; candidate = base; }
    }
    if (!longest) return 0;
    *at = candidate;
    return !EFI_ERROR(bs->AllocatePages(AllocateAddress, type, (bytes+4095u)>>12, at)) &&
           *at == candidate;
}

/* Require the final map to cover both full allocations. Firmware may split
 * or coalesce same-type descriptors. Gaps, aliases and runtime pages veto. */
static int final_owner(UINT64 where, UINT64 size, UINT32 type, UINTN count, UINTN stride)
{
    UINT64 end = where + ((size + 4095u) & ~(UINT64)4095u);
    for (UINT64 cursor = where; cursor < end;) {
        UINT64 cut = end;
        int found = 0;
        for (UINTN i = 0; i < count; i += stride) {
            EFI_MEMORY_DESCRIPTOR *d = (EFI_MEMORY_DESCRIPTOR *)((UINT8 *)scratch + i);
            if (d->PhysicalStart > cursor) {
                if (d->PhysicalStart < cut) cut = d->PhysicalStart;
            } else if ((cursor - d->PhysicalStart) >> 12 < d->NumberOfPages) {
                UINT64 hi = 0;
                if (found || !extent(d, type, &hi)) return 0;
                found = 1;
                if (hi < cut) cut = hi;
            }
        }
        if (!found || cut <= cursor) return 0;
        cursor = cut;
    }
    return 1;
}

static EFI_STATUS test_transfer(EFI_HANDLE image, EFI_SYSTEM_TABLE *st)
{
    EFI_BOOT_SERVICES *bs = st->BootServices;
    EFI_PHYSICAL_ADDRESS main, fb;
    if (DarwinCurrentEl() != 4 || VIRT_USED > VIRT_SPAN ||
        VIRT_DRAM_OFFSET + 8u > VIRT_USED) return EFI_UNSUPPORTED;
    if (!guest_range(bs, VIRT_SPAN, EfiLoaderCode, 1u << 25, VIRT_BASE % (1u << 25), &main)) {
        st->ConOut->OutputString(st->ConOut, L"VIRT NO BANK\r\n");
        return EFI_OUT_OF_RESOURCES;
    }
    if (!guest_range(bs, VIRT_VIDEO_BYTES, EfiLoaderData, 16384u, 0, &fb)) {
        st->ConOut->OutputString(st->ConOut, L"VIRT NO FB\r\n");
        bs->FreePages(main, VIRT_SPAN >> 12);
        return EFI_OUT_OF_RESOURCES;
    }
    UINT8 *dst = (UINT8 *)(UINTN)main;
    bs->CopyMem(dst, (VOID *)TestKernel, VIRT_USED);
    UINT64 param = main + (VIRT_ARGS - VIRT_BASE), top = main + VIRT_USED;
    /* Keep the Mach-O and all virtual addresses intact. Fill only the
     * physical fields of our synthetic ADT and BootArgs for this boot. */
    bs->CopyMem((UINT8 *)(UINTN)param + 16, &main, sizeof main);
    bs->CopyMem((UINT8 *)(UINTN)param + 32, &top, sizeof top);
    bs->CopyMem((UINT8 *)(UINTN)param + 40, &fb, sizeof fb);
    bs->CopyMem(dst + VIRT_DRAM_OFFSET, &main, sizeof main);
    st->ConOut->OutputString(st->ConOut, L"O80 VIRT GET MAP\r\n");
    for (UINTN i = 0; i < 3u; ++i) {
        UINTN size, stride, key;
        if (!guest_map(bs, &size, &key, &stride) ||
            !final_owner(main, VIRT_SPAN, EfiLoaderCode, size, stride) ||
            !final_owner(fb, VIRT_VIDEO_BYTES, EfiLoaderData, size, stride)) {
            if (!i) {
                st->ConOut->OutputString(st->ConOut, L"VIRT BAD MAP\r\n");
                bs->FreePages(fb, (VIRT_VIDEO_BYTES + 4095u) >> 12);
                bs->FreePages(main, VIRT_SPAN >> 12);
                return EFI_ABORTED;
            }
            break;
        }
        EFI_STATUS status = bs->ExitBootServices(image, key);
        if (status == EFI_SUCCESS) {
            DarwinEnter(param, main + (VIRT_ENTRY - VIRT_BASE), main, VIRT_SPAN, fb, VIRT_VIDEO_BYTES);
            break;
        }
        if (status != EFI_INVALID_PARAMETER) break;
    }
    for (;;) { __asm__ volatile ("wfe"); }
}
