/* Only copies in-memory samples. No GOP callbacks or EFI entry point. */
/* clang-format off */
/* The firmware package expects foundational declarations first. */
#include <stdint.h>
#include <stddef.h>
#include <Uefi.h>
#include <Guid/Fdt.h>
#include <Pi/PiBootMode.h>
#include <Pi/PiHob.h>
#include <Library/BaseMemoryLib.h>
#include <Protocol/GraphicsOutput.h>
#include "BootArgs.h"
#include "BootVideo.h"
#include "../../drivers/display/JinghuGop.h"
/* clang-format on */

#define FIELD(T, M) ((UINT32)offsetof(T, M))
#define INFO EFI_GRAPHICS_OUTPUT_MODE_INFORMATION
#define MODE EFI_GRAPHICS_OUTPUT_PROTOCOL_MODE
#define DESCRIPTOR EFI_MEMORY_DESCRIPTOR
#define GOP EFI_GRAPHICS_OUTPUT_PROTOCOL

_Static_assert(sizeof(EFI_HOB_GENERIC_HEADER) == 8, "HOB header");
_Static_assert(sizeof(EFI_HOB_GUID_TYPE) == 24, "GUID HOB");
_Static_assert(offsetof(EFI_HOB_GUID_TYPE, Name) == 8, "GUID position");
_Static_assert(EFI_HOB_TYPE_GUID_EXTENSION == 4, "GUID type");
_Static_assert(sizeof(EFI_HOB_HANDOFF_INFO_TABLE) == 56, "PHIT size");

_Static_assert(sizeof(EFI_CONFIGURATION_TABLE) == 24, "Configuration table");
_Static_assert(offsetof(EFI_CONFIGURATION_TABLE, VendorTable) == 16, "Table pointer");
_Static_assert(EfiACPIReclaimMemory == 9 && EfiBootServicesData == 4, "DTB memory types");
_Static_assert(EFI_MEMORY_WB == 8, "WB attribute");

int jh_uefi_table_probe(uint8_t out[16])
{
    static const EFI_GUID guid = FDT_TABLE_GUID;
    const uint8_t *p = (const uint8_t *)&guid;
    if (!out)
        return 0;
    for (unsigned i = 0; i < 16U; i++)
        out[i] = p[i];
    return 1;
}

/* Read directly from the object symbol on the host, never execute target code. */
const UINT32 jh_uefi_abi[] = {sizeof(UINTN),
                              sizeof(BOOLEAN),
                              sizeof(DESCRIPTOR),
                              FIELD(DESCRIPTOR, PhysicalStart),
                              FIELD(DESCRIPTOR, VirtualStart),
                              FIELD(DESCRIPTOR, NumberOfPages),
                              FIELD(DESCRIPTOR, Attribute),
                              sizeof(INFO),
                              FIELD(INFO, PixelFormat),
                              FIELD(INFO, PixelsPerScanLine),
                              sizeof(MODE),
                              FIELD(MODE, Info),
                              FIELD(MODE, SizeOfInfo),
                              FIELD(MODE, FrameBufferBase),
                              FIELD(MODE, FrameBufferSize),
                              sizeof(GOP),
                              FIELD(GOP, Mode),
                              PixelBlueGreenRedReserved8BitPerColor,
                              EfiLoaderCode,
                              EfiLoaderData,
                              EfiBootServicesCode,
                              EfiBootServicesData,
                              EfiConventionalMemory,
                              EFI_PAGE_SIZE,
                              sizeof(DARWIN_BOOT_ARGS),
                              FIELD(DARWIN_BOOT_ARGS, Video),
                              FIELD(DARWIN_BOOT_ARGS, DeviceTree),
                              FIELD(DARWIN_BOOT_ARGS, MemorySizeActual)};

int jh_uefi_video(const JhGopMode *s, uint32_t present, uint64_t info_size, uint64_t out[6])
{
    INFO info = {0};
    MODE mode = {0};
    GOP gop = {0};
    EFI_STATUS status;
    if (!s || !out || present > 3)
        return -1;
    info.HorizontalResolution = s->width;
    info.VerticalResolution = s->height;
    info.PixelFormat = (EFI_GRAPHICS_PIXEL_FORMAT)s->format;
    info.PixelsPerScanLine = s->pixels_per_line;
    mode.FrameBufferBase = s->base;
    mode.FrameBufferSize = s->size;
    mode.SizeOfInfo = info_size;
    mode.Info = (present & 2) ? &info : NULL;
    gop.Mode = (present & 1) ? &mode : NULL;
    status = DarwinBootVideoFromGop(&gop, out);
    if (status == EFI_SUCCESS)
        return 1;
    if (status == EFI_UNSUPPORTED)
        return 2;
    if (status == EFI_COMPROMISED_DATA)
        return 3;
    return -2;
}
