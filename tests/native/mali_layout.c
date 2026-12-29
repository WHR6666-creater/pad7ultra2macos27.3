/* Compile-time host layout checks against the pinned, unmodified BSD header only.
   This translation unit has no entry point, runtime calls or device I/O. */
#include <stddef.h>
#include "../../refs/liang1228/UniXNU-xring-o1-common/42939304126d8d211d0a5f234c2f0ec7cd6487be/drivers/XringMaliCsf/XringMaliCsfABI.h"

#define ASSERT_EQ(expr, n) _Static_assert((expr) == (n), #expr)
ASSERT_EQ(XRING_MALI_ABI_VERSION, 2);
ASSERT_EQ(XRING_MALI_METHOD_MAX, 24);
ASSERT_EQ(XRING_MALI_METHOD_GROUP_CREATE, 14);
ASSERT_EQ(XRING_MALI_METHOD_GROUP_SUBMIT, 16);
ASSERT_EQ(XRING_MALI_METHOD_BO_CPU_SYNC, 22);
ASSERT_EQ(XRING_MALI_METHOD_SCANOUT_WRITE_BEGIN, 23);
ASSERT_EQ(XRING_MALI_METHOD_SCANOUT_WRITE_END, 24);
ASSERT_EQ(offsetof(XringMaliAbiDeviceInfo, abi_version), 0);
ASSERT_EQ(offsetof(XringMaliAbiDeviceInfo, shader_present), 64);
ASSERT_EQ(offsetof(XringMaliAbiDeviceInfo, flags), 112);
ASSERT_EQ(offsetof(XringMaliAbiDeviceInfo, max_subqueues), 172);
ASSERT_EQ(offsetof(XringMaliAbiDeviceInfo, timestamp_frequency), 176);
ASSERT_EQ(offsetof(XringMaliAbiGroupCreate, ring_bytes), 44);
ASSERT_EQ(offsetof(XringMaliAbiGroupCreateReply, subqueue_count), 28);
ASSERT_EQ(offsetof(XringMaliAbiGroupSubmit, stream_size), 16);
ASSERT_EQ(offsetof(XringMaliAbiGroupSubmit, subqueue_idx), 20);
ASSERT_EQ(offsetof(XringMaliAbiGroupSubmit, flags), 28);
ASSERT_EQ(offsetof(XringMaliAbiGroupWait, reserved), 28);
ASSERT_EQ(offsetof(XringMaliAbiBoCpuSync, direction), 24);
ASSERT_EQ(sizeof(XringMaliAbiScanoutWriteBegin), 16);
ASSERT_EQ(offsetof(XringMaliAbiScanoutWriteBegin, alias_count), 8);
ASSERT_EQ(offsetof(XringMaliAbiScanoutWriteBegin, reserved), 12);
ASSERT_EQ(sizeof(XringMaliAbiScanoutWriteEnd), 16);
ASSERT_EQ(offsetof(XringMaliAbiScanoutWriteEnd, gpu_status), 8);
