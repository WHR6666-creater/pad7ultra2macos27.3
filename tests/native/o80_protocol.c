/* Protocol contract test only. There are no physical volumes or boot services here.
 * The temporary .inc is extracted at test time from the unmodified pinned RunXnu.
 */
#include <Uefi.h>
#include <Protocol/UniXNULoader.h>
#include <stddef.h>

_Static_assert(sizeof(UNIXNU_LOADER_BOOT_REQUEST) == 72, "64-bit request");
_Static_assert(offsetof(UNIXNU_LOADER_BOOT_REQUEST, KernelPath) == 8, "kernel path");
_Static_assert(offsetof(UNIXNU_LOADER_BOOT_REQUEST, DeviceTree) == 24, "FDT");
_Static_assert(offsetof(UNIXNU_LOADER_BOOT_REQUEST, Ramdisk) == 40, "ramdisk");
_Static_assert(offsetof(UNIXNU_LOADER_BOOT_REQUEST, Kexts) == 56, "v2 tail");
_Static_assert(offsetof(UNIXNU_LOADER_BOOT_REQUEST, KextCount) == 64, "count");
_Static_assert(offsetof(UNIXNU_LOADER_PROTOCOL, Boot) == 8, "callback");
_Static_assert(UNIXNU_LOADER_REVISION == 0x20000, "v2");

/* Only Config and Entry are host stand-ins. Request, callback, protocol and
   LocateProtocol all use the original headers. */
typedef struct { UINTN Marker; } UNIXNU_CONFIG;
typedef struct { EFI_HANDLE Volume; CONST CHAR16 *Path; CONST CHAR16 *Args; } UNIXNU_ENTRY;
static EFI_BOOT_SERVICES services;
static EFI_BOOT_SERVICES *gBS = &services;
EFI_GUID gUniXNULoaderProtocolGuid = UNIXNU_LOADER_PROTOCOL_GUID;
static UNIXNU_LOADER_PROTOCOL loader;
static UNIXNU_CONFIG config;
static UNIXNU_ENTRY entry;
static UNIXNU_LOADER_KEXT staged;
static CHAR16 path[] = {'t','e','s','t',0};
static CHAR16 args[] = {'t',0};
static UINT8 tree[80], disk[88];
static UINTN locate_count, stage_count, callback_count, free_count, failed, mode;

static EFI_STATUS EFIAPI locate(EFI_GUID *protocol, VOID *registration, VOID **interface)
{
    if (protocol != &gUniXNULoaderProtocolGuid || registration || !interface) {
        failed = 1;
        return EFI_INVALID_PARAMETER;
    }
    ++locate_count;
    if (mode == 1) return EFI_NOT_FOUND;
    *interface = &loader;
    return EFI_SUCCESS;
}

static void ZeroMem(VOID *dst, UINTN n)
{
    UINT8 *p = dst;
    for (UINTN i = 0; i < n; ++i) p[i] = 0;
}

static void UniXNULog(const char *text, ...) { (void)text; }

static EFI_STATUS UniXNUStageKexts(UNIXNU_CONFIG *cfg, UNIXNU_ENTRY *item,
                                  UNIXNU_LOADER_KEXT **out, UINTN *count)
{
    ++stage_count;
    if (cfg != &config || item != &entry || !out || !count) {
        failed = 1;
        return EFI_INVALID_PARAMETER;
    }
    if (mode == 4) return EFI_OUT_OF_RESOURCES;
    *count = mode == 5 || mode == 7;
    *out = *count ? &staged : NULL;
    return EFI_SUCCESS;
}

static void UniXNUFreeKexts(UNIXNU_LOADER_KEXT *items, UINTN count)
{
    ++free_count;
    if (count != (mode == 5 || mode == 7) || items != (count ? &staged : NULL)) failed = 1;
}

#include "RunXnu.test.inc"

static EFI_STATUS EFIAPI inspect(UNIXNU_LOADER_PROTOCOL *self,
                                 const UNIXNU_LOADER_BOOT_REQUEST *request)
{
    ++callback_count;
    if (self != &loader || !request || free_count ||
        request->Volume != entry.Volume || request->KernelPath != path ||
        request->BootArgs != entry.Args || request->DeviceTree != tree ||
        request->DeviceTreeSize != sizeof(tree) || request->Ramdisk != disk ||
        request->RamdiskSize != sizeof(disk) ||
        request->KextCount != (mode == 7) ||
        request->Kexts != (mode == 7 ? &staged : NULL)) failed = 1;
    /* Every host callback deliberately returns. No successful boot is claimed. */
    return EFI_ABORTED;
}

int o80_protocol_test(void)
{
    services.LocateProtocol = locate;
    entry.Volume = &config;
    entry.Path = path;
    for (mode = 0; mode < 9; ++mode) {
        locate_count = stage_count = free_count = callback_count = failed = 0;
        entry.Args = mode == 8 ? NULL : args;
        loader.Revision = mode == 2 ? 0 : (mode == 5 || mode == 6) ?
                          UNIXNU_LOADER_REVISION_1 : UNIXNU_LOADER_REVISION;
        loader.Boot = mode == 3 ? NULL : inspect;
        EFI_STATUS result = RunXnu(&config, &entry, tree, sizeof(tree), disk, sizeof(disk));
        EFI_STATUS expected = mode == 4 ? EFI_OUT_OF_RESOURCES :
                              (mode >= 1 && mode <= 5) ? EFI_UNSUPPORTED : EFI_ABORTED;
        if (failed || result != expected || locate_count != 1 ||
            stage_count != (mode == 0 || mode >= 4) ||
            callback_count != (mode == 0 || mode >= 6) ||
            free_count != (mode == 0 || mode >= 5)) return (int)mode + 1;
    }
    return 0;
}
#if defined(O80_HOST_MAIN)
int main(void) { return o80_protocol_test(); }
#endif
