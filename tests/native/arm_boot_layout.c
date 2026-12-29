/* Compile-only test. Use the actual pinned public DarwinBoot and XNU headers.
 * Freestanding type declarations are supplied by the inspector, never SDK files. */
/* clang-format off */
/* The ARM pexpert prototypes require bool before the kernel declarations. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <BootArgs.h>
#include <pexpert/arm64/boot.h>
#include <pexpert/device_tree.h>
/* clang-format on */

#if !defined(__APPLE__) || !defined(__aarch64__) || __SIZEOF_POINTER__ != 8
#error wrong target
#endif
#define MATCH(A, B)                                                                                                    \
    _Static_assert(offsetof(DARWIN_BOOT_ARGS, A) == offsetof(boot_args, B), "offset of " #B);                          \
    _Static_assert(sizeof(((DARWIN_BOOT_ARGS *)0)->A) == sizeof(((boot_args *)0)->B), "width of " #B)
MATCH(Revision, Revision);
MATCH(Version, Version);
MATCH(VirtualBase, virtBase);
MATCH(PhysicalBase, physBase);
MATCH(MemorySize, memSize);
MATCH(TopOfKernelData, topOfKernelData);
MATCH(Video, Video);
MATCH(MachineType, machineType);
MATCH(DeviceTree, deviceTreeP);
MATCH(DeviceTreeLength, deviceTreeLength);
MATCH(CommandLine, CommandLine);
MATCH(BootFlags, bootFlags);
MATCH(MemorySizeActual, memSizeActual);
_Static_assert(sizeof(boot_args) == sizeof(DARWIN_BOOT_ARGS), "handoff width");
_Static_assert(_Alignof(boot_args) == _Alignof(DARWIN_BOOT_ARGS), "handoff alignment");
_Static_assert(sizeof(DeviceTreeNode) == 8 && sizeof(DeviceTreeNodeProperty) == 36, "ADT element sizes");
_Static_assert(sizeof(DTMemoryMapRange) == 16, "ADT physical range");
_Static_assert(offsetof(DeviceTreeNodeProperty, length) == 32, "ADT length position");
_Static_assert(kBootArgsRevision2 == 2 && kBootArgsVersion2 == 2, "arm64 arguments");
#define VIDEO(k, f) _Static_assert(offsetof(Boot_Video, f) == 8u * (k), "video " #f)
VIDEO(0, v_baseAddr);
VIDEO(1, v_display);
VIDEO(2, v_rowBytes);
VIDEO(3, v_width);
VIDEO(4, v_height);
VIDEO(5, v_depth);
#define O(F) ((uint32_t)offsetof(boot_args, F))
/* Embedded in a separate object; the host parser reads it without executing. */
const uint32_t jh_abi_evidence[] = {(uint32_t)sizeof(boot_args),
                                    (uint32_t) _Alignof(boot_args),
                                    O(Revision),
                                    O(Version),
                                    O(virtBase),
                                    O(physBase),
                                    O(memSize),
                                    O(topOfKernelData),
                                    O(Video),
                                    O(machineType),
                                    O(deviceTreeP),
                                    O(deviceTreeLength),
                                    O(CommandLine),
                                    O(bootFlags),
                                    O(memSizeActual),
                                    (uint32_t)sizeof(DeviceTreeNode),
                                    (uint32_t)sizeof(DeviceTreeNodeProperty),
                                    (uint32_t)sizeof(DTMemoryMapRange),
                                    BOOT_LINE_LENGTH};
