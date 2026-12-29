# UEFI 交接的 ARM64 对象与主机复算

在 Windows 上编译 13 个 AArch64 COFF 可重定位对象。每个对象独立编译两次，仅忽略 COFF 头的 4 字节时间戳比较，其余字节逐项一致。原始和归一化两种摘要均保留。未链接或执行 ARM 镜像。

[Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium/tree/afbb34fc538b63ded6b767e644f800c55313e854) 的 Mu_Basecore 指针固定到[微软基础树](https://github.com/microsoft/mu_basecore/tree/e6a6ed8c952a8562f220365c5a45259b2b105657)。只选 34 份头文件作对照。Mu-XringO1 没有给出配套底树的相同锁定关系，无法据此确认实机固件版本。对照采用 AArch64 的 ProcessorBind、Uefi.h、GOP 和 BaseLib 公共声明。

读取 ARM64 目标中的常量表，核对 28 个宽度、偏移和枚举值。EFI_MEMORY_DESCRIPTOR 核心布局为 40 字节，描述符步长仍以实际交接为准。GOP 信息为 36 字节，boot_args 为 1152 字节。另对 HOB 通用头 8 字节、GUID HOB 24 字节、PHIT 56 字节和两项常量做编译期断言。另核对配置表条目 24 字节、指针偏移、内存类型与属性和标准设备树 GUID。

| 独立对象 | .text 字节 | 定义函数数 | 外部引用 |
|---|---:|---:|---|
| fdt_policy | 260 | 1 | ZeroMem |
| video | 300 | 2 | ZeroMem |
| window | 4568 | 2 | ReadUnaligned64, WriteUnaligned64, memset |
| o1 | 2176 | 1 | 无 |
| gop | 268 | 1 | 无 |
| JinghuSpan | 408 | 1 | 无 |
| JinghuBoot | 4648 | 1 | jh_gop_validate |
| JinghuMemory | 444 | 1 | 无 |
| JinghuOutside | 1488 | 1 | memcpy, memset |
| JinghuHob | 4760 | 2 | 无 |
| JinghuDynamic | 664 | 1 | 无 |
| erhai-015 | 6836 | 3 | __chkstk |
| erhai-017 | 7604 | 4 | __chkstk |

一加 v0.15.0 与 v0.17.0 仅用作两份单独的解析器参考，不把其地址、硬件或板型带入 O80。O1 仅包含哈希核对过的动态 RAM 纯解析片段。另编入 DarwinBoot 内存窗口、视频头及 O80 自写内存与 GOP 单元。独立的 fdt_policy 只在自有缓冲区中对照设备树副本的保留类型。目标仅为可重定位的接口比较，未载入固件。

## 独立 x64 回放

在独立 Windows x64 测试库中使用同提交的 X64 类型头，给三种内存操作提供本地缓冲区实现。共复算 4146 组 GOP 参数，1550 组有效、517 组格式不支持、2079 组描述无效。192 组通用板级校验可接受 RGBX，但 DarwinBoot 要求 BGRX，交接仍应拒绝。另核对 12 棵合成树、24 张分阶段内存图、2000 张随机内存图。意外差异为 0。主机输入没有真实地址访问、服务调用、设备连接或显示输出。

[来源锁](sources.json) · [对象与结果](summary.json) · [实现](../../tools/uefi_objects.py) · [交接对照](../../tests/native/uefi_video.c)
