# Apple ARM 板级交叉编译

已用 [官方 Zig 0.17.1](https://ziglang.org/download/) 中的 clang version 22.1.8 实际生成 Mach-O 可重定位目标文件与 Darwin 静态库。用[官方清单](https://ziglang.org/download/index.json)的 SHA-256 和签名复核。编译器仅在工程 build 下使用，未安装。

| 目标 | C 对象 | 导出定义 | 待平台提供 |
|---|---:|---:|---|
| arm64-apple-macos27.3 | 24 | 46 | ___stack_chk_fail, ___stack_chk_guard, _bzero, _memcpy |
| arm64e-apple-macos27.3 | 24 | 46 | ___stack_chk_fail, ___stack_chk_guard, _bzero, _memcpy |
| arm64e-apple-ios27.0 | 24 | 46 | ___stack_chk_fail, ___stack_chk_guard, _bzero, _memcpy |

复算每个文件的 Mach-O 类型、CPU 子类型、目标版本、段边界和符号表。逐成员核对静态库和 Darwin 符号索引归属，C++ 调用端引用每个 C 接口并另测充电结构布局。目标系统版本字段是编译参数，不能证明具备 26C62 系统。

使用锁定的 DarwinBoot BootArgs.h、XNU ARM64 boot.h 及设备树声明独立编译布局断言。提供临时基础类型、不引入完整 SDK。三个编译目标的交接结构均为 1152 字节、8 字节对齐。13 组字段的宽度与偏移以及视频和树结构已核对。探针对象与驱动库分开。

另以 26C62 候选配置的 ARM64e 内核平台参数做隔离对照。它使用 iOS 27.0 部署平台并定义 XNU_TARGET_OS_OSX，目标用户空间仍为 macOS 27.3。没有获取 iOS 或 macOS 系统。

## 尚未满足的构建条件

公开的 XNU kalloc.h 涉及的内建函数中，本编译器缺少 __builtin_xnu_type_signature, __builtin_xnu_type_summary, __builtin_xnu_types_compatible。参见 [UniXNU 构建要求](https://unixnu.com/guide/requirements) 与 [macOS 适配说明](https://unixnu.com/porting/macos)。尚无完整内核、目标 SDK、硬件资源、驱动链接、可启动文件或平板执行结果。这些对象未在平板上运行。部分整数函数另有[主机指令回放](../arm-replay/summary.md)。

[每个对象的校验值与符号](build.json) · [布局探针](../../tests/native/arm_boot_layout.c)
